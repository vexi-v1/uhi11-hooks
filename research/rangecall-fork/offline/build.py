"""Build the bounded reviewer checkpoint from public archive reads and disposable local signers."""

import argparse
from collections import defaultdict
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from safe_prepared import fork as f
from replay import receive
from safe_batch import SafeHolder
import safe_batch
from safe_plans import CLI, holder_plans

sys.path.insert(0, str(CLI.parent))
from safe_prepare import RUNTIMES, PROXY_HASH


def as_call(raw):
    tx = json.loads(f.demo.cast("decode-transaction", "--json", raw))
    assert int(tx["chainId"], 16) == 31337
    return {"from": tx["signer"], "to": tx["to"], "data": tx["input"], "gas": hex(15_000_000)}


class CheckpointHolder(SafeHolder):
    def decide(
        self,
        hook,
        lens,
        markets,
        quote,
        wallet,
        quantity,
        mark,
        anchors,
        premium,
        writer,
        plain_exit,
        presenter=None,
    ):
        n = self.n
        head = n.rpc("eth_getBlockByNumber", "latest", False)
        parent, timestamp = head["hash"], n.timestamp
        plans = holder_plans(self, hook, lens, quantity, f.pool_id(markets["twin"]), parent)
        snapshot = n.rpc("evm_snapshot")
        result = super().decide(
            hook, lens, markets, quote, wallet, quantity, mark, anchors, premium, writer, plain_exit
        )
        assert n.rpc("evm_revert", snapshot)
        n.timestamp = timestamp
        assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent
        exported = bytes.fromhex(n.rpc("anvil_dumpState")[2:])
        state = json.loads(gzip.decompress(exported))
        touched = defaultdict(set)

        def collect(tx):
            access = n.rpc("eth_createAccessList", tx, "latest")
            assert "error" not in access, access.get("error")
            for item in access["accessList"]:
                touched[item["address"].lower()].update(item["storageKeys"])
            for address in (tx["from"], tx["to"]):
                touched[address.lower()]  # Include caller and destination even if intrinsically warm.

        def raw(label):
            return result["receipts"][label]["rawSigned"]

        plain_raw, writer_raw = raw("plain.sameMarkWithdrawal"), raw("writer.redeem.twin")
        collect(as_call(plain_raw))
        writer_tx = as_call(writer_raw)
        initial_writer = wallet(writer)
        routes = {}
        for name, label in [("inventory", "safe.twin.split"), ("cash", "safe.twin.cashSpot")]:
            branch = n.rpc("evm_snapshot")
            payment = as_call(raw(label))
            collect(payment)
            auth = result["safeSignatures"][label]
            assert auth["innerHash"] == plans[label]["safeTransactionHash"]
            n.rpc("evm_setNextBlockTimestamp", timestamp + 1)
            tx_hash = n.rpc("eth_sendRawTransaction", raw(label))
            assert receive(n, tx_hash)["status"] == "0x1"
            collect(writer_tx)
            before = wallet(writer)
            assert before == initial_writer
            redeemable = f.demo.words(n.call(writer, hook, "redeem(uint256)", 1))
            n.rpc("evm_setNextBlockTimestamp", timestamp + 2)
            tx_hash = n.rpc("eth_sendRawTransaction", writer_raw)
            assert receive(n, tx_hash)["status"] == "0x1"
            assert wallet(writer) == [a + b for a, b in zip(before, redeemable)]
            assert n.rpc("evm_revert", branch)
            assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent
            outcome = result["outcomes"][label]
            routes[name] = dict(
                authorization=auth,
                safeTransaction=plans[label]["safeTransaction"],
                calldata=payment["data"],
                writerRedemption=redeemable,
                expected={
                    k: outcome[k]
                    for k in (
                        "baseFromRange",
                        "baseFromSpot",
                        "strike",
                        "claim",
                        "netUSDC",
                        "officialQuoteUSDC",
                    )
                },
            )

        runtime = {}
        for addr in [*RUNTIMES, f.STATE, f.USDC, f.WETH, hook, self.address]:
            addr = addr.lower()
            # Compare canonical deployments to the historical block, then keep the local contracts from setup.
            code = n.rpc("eth_getCode", addr, "latest")
            assert code != "0x"
            runtime[addr] = f.demo.cast("keccak", code)
            if addr not in (self.address.lower(), hook.lower()):
                assert n.rpc("eth_getCode", addr, hex(26_423_850)) == code
            if addr in RUNTIMES:
                assert runtime[addr] == RUNTIMES[addr]
            touched[addr]
        assert runtime[self.address.lower()] == PROXY_HASH

        # Read the union at the unspent parent. A read taken after one route can otherwise contaminate its sibling.
        for addr, keys in touched.items():
            account = dict(
                nonce=int(n.rpc("eth_getTransactionCount", addr, "latest"), 16),
                balance=n.rpc("eth_getBalance", addr, "latest"),
                code=n.rpc("eth_getCode", addr, "latest"),
            )
            existing = state["accounts"].setdefault(addr, {**account, "storage": {}})
            assert all(existing[k] == v for k, v in account.items())
            for key in sorted(keys):
                value = n.rpc("eth_getStorageAt", addr, key, "latest")
                if key in existing["storage"]:
                    assert int(existing["storage"][key], 16) == int(value, 16)
                existing["storage"][key] = value
        state_bytes = gzip.compress(
            json.dumps(state, sort_keys=True, separators=(",", ":")).encode(), mtime=0
        )
        manifest = dict(
            version=1,
            foundry="1.3.5",
            chainId=31337,
            reference=anchors,
            parent=parent,
            parentTimestamp=timestamp,
            safe=self.address,
            owner=self.owner,
            writer=writer,
            hook=hook,
            target=quantity,
            premiumUSDC=premium,
            closingUSDCperWETH=str(mark),
            initial=result["initial"],
            runtime=runtime,
            touchedAccounts=len(touched),
            touchedStorageKeys=sum(map(len, touched.values())),
            stateSha256=hashlib.sha256(state_bytes).hexdigest(),
            routes=routes,
            writerRaw=writer_raw,
            initialWriter=initial_writer,
            plain=dict(signed=plain_raw, **result["plainWriterControl"]),
        )
        return manifest, state_bytes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for the checkpoint and manifest")
    dest = parser.parse_args().output
    if not __debug__:
        parser.error("Run with Python assertions enabled")
    if dest.exists():
        parser.error("Choose a new output directory")
    data = json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())
    row = next(
        day["call"]["119"] for day in data["daily"] if day["call"]["119"]["exactOutcome"] == "exercise"
    )
    assert row["date"] == "2026-11-15" and row["closeBlock"] == 26_423_850
    subprocess.run(
        ["forge", "build", "--quiet"],
        cwd=f.ROOT,
        env={**os.environ, "FOUNDRY_PROFILE": "default"},
        check=True,
    )
    with patch.object(safe_batch, "SafeHolder", CheckpointHolder), f.fork(row["closeBlock"]) as node:
        manifest, state_bytes = f.run(node, row, True)
    dest.mkdir(parents=True)
    (dest / "state.json.gz").write_bytes(state_bytes)
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Saved both choices at {manifest['parent']}. Checkpoint SHA-256 {manifest['stateSha256']}")


if __name__ == "__main__":
    main()
