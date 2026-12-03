#!/usr/bin/env python3
"""Compare two signed transactions from the same fixed-function wallet on local Anvil."""

import argparse
import json
import os
import runpy
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DEMO = runpy.run_path(str(ROOT / "demo/rangecall/run.py"))
REF = json.loads((ROOT / "demo/rangecall/example-receipt.json").read_text())
UNIT = 10**18


def fixture_bytecode():
    """Compile only the test wallet outside the real build tree."""
    with tempfile.TemporaryDirectory(prefix="rangecall-wallet-fixture-") as td:
        folder = Path(td)
        (folder / "src").mkdir()
        shutil.copyfile(HERE / "HolderDecision.sol", folder / "src/HolderDecision.sol")
        (folder / "foundry.toml").write_text(
            '[profile.default]\nsolc_version="0.8.26"\noptimizer=true\noptimizer_runs=800\n'
            'evm_version="cancun"\nbytecode_hash="none"\n'
        )
        build(folder)
        artifact = folder / "out/HolderDecision.sol/HolderDecision.json"
        return json.loads(artifact.read_text())["bytecode"]["object"]


def build(folder):
    subprocess.run(
        ["forge", "build", "--offline", "--quiet"],
        cwd=folder,
        check=True,
        env={**os.environ, "FOUNDRY_PROFILE": "default"},
    )


def h(val):
    return int(val, 16)


def info(n, receipt, owner, expected):
    hashed = receipt["transactionHash"]
    tx = n.rpc("eth_getTransactionByHash", hashed)
    raw = n.rpc("eth_getRawTransactionByHash", hashed)
    block = n.rpc("eth_getBlockByHash", receipt["blockHash"], False)
    assert int(receipt["status"], 16) == 1 and all(h(tx[k]) for k in ("r", "s"))
    assert (
        tx["input"] == expected
        and tx["from"].lower() == owner.lower()
        and DEMO["cast"]("keccak", raw) == hashed
    )
    assert block["transactions"] == [hashed]
    return {
        "signedRaw": raw,
        "signedTransaction": tx,
        "receipt": receipt,
        "parentHash": block["parentHash"],
        "gasUsed": h(receipt["gasUsed"]),
        "timestamp": h(block["timestamp"]),
        "baseFeeWei": h(block["baseFeePerGas"]),
    }


def compare(n, wallet_bytecode):
    out = {}
    original = n.call

    def intercept(who, to, sig, *argv):
        response = original(who, to, sig, *argv)
        if not sig.startswith("prepareExerciseWithMinBase") or out:
            return response
        out["chainId"] = h(n.rpc("eth_chainId"))
        whole = n.rpc("evm_snapshot")
        start_t = n.timestamp
        hook = argv[0]
        owner = who
        quote = REF["quoteToken"]
        base = REF["baseToken"]
        router = REF["buyerComparison"]["spotReceipt"]["to"]
        cash, strike = DEMO["words"](response)[1:3]
        spot_cost = REF["buyerComparison"]["spotQuotePaid"]
        init = (
            wallet_bytecode
            + DEMO["cast"](
                "abi-encode",
                "ctor(address,address,address,address)",
                base,
                quote,
                hook,
                router,
            )[2:]
        )
        deploy = n.tx(owner, init)
        wallet = deploy["contractAddress"]

        def balance(tok, acct):
            return DEMO["words"](original(owner, tok, "balanceOf(address)", acct))[0]

        def state():
            return {
                "right": DEMO["words"](
                    original(owner, hook, "balanceOf(address,uint256)", wallet, 1)
                )[0],
                "base": balance(base, wallet),
                "quote": balance(quote, wallet),
            }

        EOA_initial = balance(quote, owner)
        transfer = n.send(
            owner, quote, "transfer(address,uint256)", wallet, EOA_initial
        )
        assignment = n.send(
            owner, hook, "transfer(address,uint256,uint256)", wallet, 1, 1
        )
        a = n.send(owner, wallet, "approveHook()")
        b = n.send(owner, wallet, "approveRouter()")
        out.update(
            owner=owner,
            wallet=wallet,
            hook=hook,
            spotRouter=router,
            base=base,
            quote=quote,
            initial=state(),
            setup={
                k: {"gas": h(t["gasUsed"]), "hash": t["transactionHash"]}
                for k, t in [
                    ("walletDeploy", deploy),
                    ("fundWallet", transfer),
                    ("moveRight", assignment),
                    ("hookAllowance", a),
                    ("routerAllowance", b),
                ]
            },
        )
        assert out["initial"] == {"right": 1, "base": 0, "quote": EOA_initial}
        assert EOA_initial == REF["holderWalletBefore"][1]
        shared = n.rpc("eth_getBlockByNumber", "latest", False)
        snap = n.rpc("evm_snapshot")
        saved = n.timestamp
        for mode in (True, False):
            if not mode:
                if not n.rpc("evm_revert", snap):
                    raise RuntimeError("Could not restore the contract-wallet branch")
                n.timestamp = saved
                n.rpc(
                    "anvil_setNextBlockBaseFeePerGas",
                    hex(out["physical"]["baseFeeWei"]),
                )
            assert (
                n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == shared["hash"]
                and state() == out["initial"]
            )
            # Each route uses its own exact executable maximum: strike on physical, exact spot input on cash+spot.
            call = DEMO["calldata"](
                "exercise(bool,uint256,uint256)",
                str(mode).lower(),
                cash,
                (strike if mode else spot_cost),
            )
            mined = n.tx(owner, call, wallet)
            rec = info(n, mined, owner, call)
            assert rec["signedTransaction"]["to"].lower() == wallet.lower()
            after = state()
            cost = EOA_initial - after["quote"]
            assert after["right"] == 0 and after["base"] == 100 * UNIT
            assert balance(quote, owner) == balance(base, owner) == 0
            event = DEMO["cast"](
                "keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)"
            )
            logs = [
                e
                for e in mined["logs"]
                if e["address"].lower() == hook.lower() and e["topics"][0] == event
            ]
            assert len(logs) == 1 and h(logs[0]["topics"][2]) == int(wallet, 16)
            bought, paid, claimed, mark = DEMO["words"](logs[0]["data"])
            assert (bought, paid, claimed) == (
                (100 * UNIT, strike, cash) if mode else (0, 0, cash)
            )
            if not mode:
                event = DEMO["cast"](
                    "keccak",
                    "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)",
                )
                swaps = [
                    e
                    for e in mined["logs"]
                    if e["address"].lower() == REF["poolManager"].lower()
                    and e["topics"][0] == event
                ]
                assert len(swaps) == 1 and DEMO["words"](swaps[0]["data"])[:2] == [
                    100 * UNIT,
                    2**256 - spot_cost,
                ]
            assert cost == (strike - cash if mode else spot_cost - cash)
            rec.update(
                wallet=after,
                netQuotePaid=cost,
                baseBoughtAtStrike=bought,
                strikePaid=paid,
                cashClaim=claimed,
                priceX96=mark,
            )
            out["physical" if mode else "cashThenSpot"] = rec
        left, right = out["physical"], out["cashThenSpot"]
        for k in ("parentHash", "baseFeeWei", "timestamp"):
            assert left[k] == right[k]
        assert (
            left["signedTransaction"]["nonce"] == right["signedTransaction"]["nonce"]
            and left["priceX96"] == right["priceX96"]
        )
        assert (
            right["netQuotePaid"] - left["netQuotePaid"]
            == REF["buyerComparison"]["existingHolderComparison"][
                "extraQuoteForCashOnlyThenSpot"
            ]
        )
        if not n.rpc("evm_revert", whole):
            raise RuntimeError("Could not restore the EOA comparison")
        n.timestamp = start_t
        return response

    n.call = intercept
    eoa = DEMO["exercise_demo"](n)
    assert eoa["exerciseTx"] == REF["exerciseTx"]
    eg = eoa["buyerComparison"]["existingHolderComparison"]
    out["eoa"] = {
        "physical": eoa["gasUsed"],
        "cashOnly": eg["gasUsedCashOnly"],
        "spot": eg["gasUsedSpot"],
        "physicalHash": eoa["exerciseTx"],
    }
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit full local receipts and signed raw transactions",
    )
    args = parser.parse_args()
    build(ROOT)
    code = fixture_bytecode()
    with DEMO["fresh_node"]() as n:
        evidence = compare(n, code)
    if args.json:
        print(json.dumps(evidence, indent=2))
        return
    for name in ("physical", "cashThenSpot"):
        r = evidence[name]
        amount = r["netQuotePaid"]
        print(
            f"{name}: {r['gasUsed']:,} gas; {amount // UNIT}.{amount % UNIT:018d} QUOTE paid; "
            f"{r['receipt']['transactionHash']}"
        )
    g = evidence["eoa"]
    print(
        f"EOA control: direct physical {g['physical']:,} gas; separate cash and spot {g['cashOnly'] + g['spot']:,} gas."
    )


if __name__ == "__main__":
    main()
