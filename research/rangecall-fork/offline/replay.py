"""Sign and mine one new local relayer transaction for a pre-authorized Safe choice, without an archive."""

import argparse
from contextlib import contextmanager, nullcontext
from decimal import Decimal
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from safe_prepared import fork as f
from safe_batch import verify_settlement_legs
from safe_order_proof import recover_signed_call
from safe_prepare import MULTISEND, PROXY_HASH, RUNTIMES

d = f.demo
WEI, MICRO = 10**18, 10**6
PUBLISHED_MANIFEST = "e18d97ba3e0ddb295b46517d3f34375446d7082e24103fdfdf31507c1d6f81bd"


def amounts(wallet):
    return f"{Decimal(wallet[0]) / WEI:f} WETH / {Decimal(wallet[1]) / MICRO:f} USDC"


@contextmanager
def restored(state, timestamp):
    with tempfile.TemporaryDirectory(prefix="uhi-closed-", dir="/tmp") as directory:
        tmp = Path(directory)
        statefile, ipc = tmp / "state.json", tmp / "node.ipc"
        statefile.write_bytes(gzip.decompress(state))
        # This process has no upstream or fork URL. Its new random development accounts have local Anvil gas.
        args = [
            "anvil",
            "--chain-id",
            "31337",
            "--hardfork",
            "prague",
            "--timestamp",
            str(timestamp),
            "--load-state",
            str(statefile),
            "--port",
            "0",
            "--host",
            "127.0.0.1",
            "--ipc",
            str(ipc),
            "--mnemonic-random",
            "12",
            "--quiet",
        ]
        with subprocess.Popen(
            args,
            cwd=directory,
            env={"PATH": os.environ["PATH"], "LC_ALL": "C"},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as child:
            try:
                for _ in range(200):
                    if child.poll() is not None:
                        raise RuntimeError("Anvil failed to load the checkpoint")
                    if ipc.exists():
                        break
                    time.sleep(0.05)
                else:
                    raise RuntimeError("Anvil IPC did not open")
                yield d.Node(ipc)
            finally:
                if child.poll() is None:
                    child.terminate()


def wallet(n, address):
    return [d.words(n.call(address, token, "balanceOf(address)", address))[0] for token in (f.WETH, f.USDC)]


def receive(n, tx_hash):
    for _ in range(200):
        receipt = n.rpc("eth_getTransactionReceipt", tx_hash)
        if receipt:
            return receipt
        time.sleep(0.03)
    raise RuntimeError(f"Anvil did not mine {tx_hash}")


def mined_control(n, raw, timestamp, actor):
    tx = json.loads(d.cast("decode-transaction", "--json", raw))
    assert int(tx["chainId"], 16) == 31337 and tx["signer"].lower() == actor.lower()
    n.rpc("evm_setNextBlockTimestamp", timestamp)
    h = n.rpc("eth_sendRawTransaction", raw)
    receipt = receive(n, h)
    assert h == tx["hash"] == receipt["transactionHash"] and receipt["status"] == "0x1"
    return receipt


def run(m, state, name):
    if not __debug__:
        raise ValueError("Python assertions must be enabled")
    assert m["version"] == 1 and m["chainId"] == 31337 and m["target"] == 750_000_000_000_000_000
    assert m["reference"]["close"]["block"] == 26_423_850 and m["reference"]["close"]["hash"] == f.CLOSE_HASH
    if hashlib.sha256(state).hexdigest() != m["stateSha256"]:
        raise ValueError("Checkpoint SHA-256 mismatch")
    route, safe, owner, writer, hook = m["routes"][name], m["safe"], m["owner"], m["writer"], m["hook"]
    start, timestamp = m["initial"], m["parentTimestamp"]
    with restored(state, timestamp) as n:
        relay = n.rpc("eth_accounts")[0]
        assert relay.lower() not in {safe.lower(), owner.lower(), writer.lower()}
        assert n.rpc("eth_chainId") == "0x7a69"
        head = n.rpc("eth_getBlockByNumber", "latest", False)
        assert head["hash"] == m["parent"] and int(head["timestamp"], 16) == timestamp
        for addr, expected in {**m["runtime"], **RUNTIMES, safe.lower(): PROXY_HASH}.items():
            code = n.rpc("eth_getCode", addr, "latest")
            assert code != "0x" and d.cast("keccak", code) == expected
        assert d.words(n.call(relay, safe, "getOwners()")) == [32, 1, int(owner, 16)]
        nonce = lambda: d.words(n.call(relay, safe, "nonce()"))[0]
        right = lambda: d.words(n.call(relay, hook, "balanceOf(address,uint256)", safe, 1))[0]
        assert nonce() == start["safeNonce"] and right() == 1 and wallet(n, safe) == start["wallet"]
        writer_before = wallet(n, writer)
        assert writer_before == m["initialWriter"]

        # Replay the previously signed ordinary LP withdrawal on a sibling, before the chosen route moves spot.
        plain = m["plain"]
        lp = json.loads(d.cast("decode-transaction", "--json", plain["signed"]))["signer"]
        branch = n.rpc("evm_snapshot")
        plain_before = wallet(n, lp)
        assert plain_before == plain["before"]
        plain_receipt = mined_control(n, plain["signed"], timestamp + 1, lp)
        plain_after = wallet(n, lp)
        plain_delta = [a - b for a, b in zip(plain_after, plain_before)]
        assert plain_delta == plain["proceeds"] and n.rpc("evm_revert", branch)
        assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == m["parent"]

        tx, auth = route["safeTransaction"], route["authorization"]
        assert tx["to"].lower() == MULTISEND and tx["operation"] == 1 and auth["nonce"] == nonce()
        digest = recover_signed_call(n, safe, owner, auth, tx["to"], tx["data"], 1, route["calldata"])
        print(f"Choice         {name} | Safe previously authorized {digest}")
        print(f"Fresh relayer  {relay} | chain 31337 | local gas price 1 gwei", flush=True)
        eth_before = int(n.rpc("eth_getBalance", relay, "latest"), 16)
        n.timestamp = timestamp
        receipt = n.tx(relay, route["calldata"], safe)
        h = receipt["transactionHash"]
        raw = n.rpc("eth_getRawTransactionByHash", h)
        item = dict(
            hash=h,
            rawSigned=raw,
            signer=relay,
            chainId=31337,
            receipt=receipt,
            blockHash=receipt["blockHash"],
        )
        outer = f.verify_envelope(item)
        block = n.rpc("eth_getBlockByHash", receipt["blockHash"], False)
        assert outer["input"] == route["calldata"] and outer["to"].lower() == safe.lower()
        assert (
            block["parentHash"] == m["parent"]
            and block["transactions"] == [h]
            and int(block["timestamp"], 16) == timestamp + 1
        )
        success = d.cast("keccak", "ExecutionSuccess(bytes32,uint256)")
        assert any(
            l["address"].lower() == safe.lower() and l["topics"][:2] == [success, digest]
            for l in receipt["logs"]
        )
        swap = d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
        (swap_log,) = [
            l
            for l in receipt["logs"]
            if l["address"].lower() == f.MANAGER.lower()
            and l["topics"][:2] == [swap, start["pools"]["twin"]["poolId"]]
        ]
        expected = route["expected"]
        delta0, delta1 = d.words(swap_log["data"])[:2]
        assert delta0 - 2**256 == -expected["officialQuoteUSDC"] and delta1 == expected["baseFromSpot"]
        verify_settlement_legs(f, item, m, expected, swap_log, True)
        after = wallet(n, safe)
        assert after == [start["wallet"][0] + m["target"], start["wallet"][1] - expected["netUSDC"]]
        assert nonce() == start["safeNonce"] + 1 and right() == 0
        gas = int(receipt["gasUsed"], 16)
        assert int(receipt["effectiveGasPrice"], 16) == 10**9
        assert eth_before - int(n.rpc("eth_getBalance", relay, "latest"), 16) == gas * 10**9
        writer_at_exercise = wallet(n, writer)
        assert writer_at_exercise == writer_before
        writer_receipt = mined_control(n, m["writerRaw"], timestamp + 2, writer)
        writer_after = wallet(n, writer)
        proceeds = [a - b for a, b in zip(writer_after, writer_at_exercise)]
        assert proceeds == route["writerRedemption"]
        difference = (
            Decimal(proceeds[0] - plain_delta[0]) * Decimal(m["closingUSDCperWETH"]) / WEI
            + Decimal(proceeds[1] - plain_delta[1]) / MICRO
        )
        print(f"Mined          {h} | {gas:,} gas | status 1")
        print(f"Holder         {amounts(start['wallet'])} -> {amounts(after)}")
        print(
            f"Net payment    {Decimal(expected['netUSDC']) / MICRO:f} USDC | premium paid earlier {Decimal(m['premiumUSDC']) / MICRO:f} USDC"
        )
        print(f"Writer wallet  {amounts(writer_before)} -> {amounts(writer_at_exercise)} at exercise")
        print(f"After redeem   {amounts(writer_after)} | withdrawn {amounts(proceeds)}")
        print(f"Ordinary LP    {amounts(plain_before)} -> {amounts(plain_after)} on sibling withdrawal")
        print(f"Writer vs LP   {difference:+.6f} USDC at close before gas (previously signed withdrawals)")
        return dict(
            route=name,
            historicalAnchor=f.CLOSE_HASH,
            localParent=m["parent"],
            relay=relay,
            ownerAuthorization=auth,
            localTransaction=item,
            gasUsed=gas,
            # The v4 Swap reports signed deltas for the caller; the ordinary pool holds the opposite side.
            spotPoolChange=[-delta1, 2**256 - delta0],
            walletBefore=start["wallet"],
            walletAfter=after,
            writerWallet=dict(address=writer, before=writer_before, afterExercise=writer_at_exercise,
                              afterRedemption=writer_after),
            ordinaryWallet=dict(address=lp, before=plain_before, afterWithdrawal=plain_after),
            writerProceeds=proceeds,
            ordinaryProceeds=plain_delta,
            writerReceipt=writer_receipt,
            ordinaryReceipt=plain_receipt,
        )


def compare_choices(manifest, state):
    inventory, cash = (run(manifest, state, name) for name in ("inventory", "cash"))
    assert inventory["localParent"] == cash["localParent"]
    assert inventory["walletBefore"] == cash["walletBefore"]
    assert inventory["ordinaryWallet"] == cash["ordinaryWallet"]
    assert inventory["writerWallet"]["before"] == cash["writerWallet"]["before"]
    mark = Decimal(manifest["closingUSDCperWETH"])
    changes = {}
    print("\nInventory choice minus cash choice at the common closing price")
    for account, label, key in (
        ("holder", "Holder", "walletAfter"),
        ("writer", "Writer after redemption", "writerProceeds"),
        ("spotPool", "Ordinary spot pool", "spotPoolChange"),
    ):
        weth, usdc = (a - b for a, b in zip(inventory[key], cash[key], strict=True))
        value = Decimal(weth).scaleb(-18) * mark + Decimal(usdc).scaleb(-6)
        changes[account] = {"wethWei": weth, "usdcAtoms": usdc, "markedUSDC": str(value)}
        print(f"{label:<25} {value:+.6f} USDC")
    for token in ("wethWei", "usdcAtoms"):
        assert sum(row[token] for row in changes.values()) == 0

    def paid(receipt):
        return int(receipt["gasUsed"], 16) * int(receipt["effectiveGasPrice"], 16)

    gas = {
        "holderRelayer": paid(inventory["localTransaction"]["receipt"]) - paid(cash["localTransaction"]["receipt"]),
        "writerRedemption": paid(inventory["writerReceipt"]) - paid(cash["writerReceipt"]),
    }
    print("Gas cost difference for the two paying wallets, valued at the same mark")
    for label, key in (("Holder's relayer", "holderRelayer"), ("Writer redemption", "writerRedemption")):
        print(f"{label:<25} {Decimal(gas[key]).scaleb(-18) * mark:+.6f} USDC")
    return {"inventory": inventory, "cash": cash, "tokenChanges": changes,
            "extraGasCostWei": gas, "closingUSDCperWETH": str(mark)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("choice", choices=("inventory", "cash", "compare"),
                        help="execute one choice, or both on independent copies and reconcile who receives the difference")
    parser.add_argument("--fixture", type=Path, default=HERE / "fixture")
    parser.add_argument("--fetch-foundry", action="store_true",
                        help="download verified Foundry 1.3.5 binaries for this run on macOS or glibc Linux")
    parser.add_argument(
        "--evidence", type=Path, help="New JSON file for the fresh signed envelope, receipt and controls"
    )
    opts = parser.parse_args()
    if not __debug__:
        parser.error("Run with Python assertions enabled")
    if opts.evidence and opts.evidence.exists():
        parser.error("Choose a new path for --evidence")
    fixture = opts.fixture
    manifest = (fixture / "manifest.json").read_bytes()
    if (
        fixture.resolve() == (HERE / "fixture").resolve()
        and hashlib.sha256(manifest).hexdigest() != PUBLISHED_MANIFEST
    ):
        raise ValueError("Published manifest SHA-256 mismatch")
    parsed = json.loads(manifest)
    state = (fixture / "state.json.gz").read_bytes()
    if opts.fetch_foundry:
        from foundry_release import temporary_foundry
        toolchain = temporary_foundry()
    else:
        if not all(shutil.which(name) for name in ("anvil", "cast")):
            parser.error("Install Foundry 1.3.5, or add --fetch-foundry for a temporary download.")
        toolchain = nullcontext()
    with toolchain:
        result = compare_choices(parsed, state) if opts.choice == "compare" else run(parsed, state, opts.choice)
    if opts.evidence:
        with opts.evidence.open("x") as output:
            output.write(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
