"""Capture separate signed cap claim and permissionless lapsed close on the local demo."""

import json
import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
m = runpy.run_path(str(ROOT / "demo/rangecall/run.py"))
ref = json.loads((ROOT / "demo/rangecall/example-receipt.json").read_text())
data = {}


def read_units(receipt, sender, call, n):
    tx = n.rpc("eth_getTransactionByHash", receipt["transactionHash"])
    assert int(receipt["status"], 16) == 1 and int(tx["r"], 16) and int(tx["s"], 16)
    assert tx["from"].lower() == sender.lower() and tx["input"] == call
    return {
        k: receipt[k]
        for k in ("transactionHash", "blockNumber", "status", "gasUsed", "from", "to")
    }


with m["fresh_node"]() as n:
    orig = n.call

    def sample(who, to, sig, *argv):
        if sig.startswith("prepareExerciseWithMinBase") and not data:
            hook = argv[0]
            holder = who
            trader = n.rpc("eth_accounts")[4]
            quote = ref["quoteToken"]
            base = ref["baseToken"]
            router = ref["buyerComparison"]["spotReceipt"]["to"]
            key = f"({base},{quote},500,10,{hook})"
            snap = n.rpc("evm_snapshot")
            t = n.timestamp
            n.send(
                trader,
                router,
                m["SWAP"],
                key,
                f"(false,{-(10**26)},{2**96 * 11 // 10})",
                "(false,false)",
                "0x",
            )

            def bal():
                return m["words"](orig(holder, quote, "balanceOf(address)", holder))[0]

            before = bal()
            claim = n.send(holder, hook, "claim(uint256)", 1)
            after = bal()
            assert after > before
            assert m["words"](
                orig(holder, hook, "balanceOf(address,uint256)", holder, 1)
            ) == [0]
            data["capClaim"] = read_units(
                claim, holder, m["calldata"]("claim(uint256)", 1), n
            )
            data["claimPayout"] = after - before
            if not n.rpc("evm_revert", snap):
                raise RuntimeError("Failed to restore local comparison branch")
            n.timestamp = t
            snap = n.rpc("evm_snapshot")
            n.timestamp = t + 2 * 86400
            before = bal()
            close = n.send(holder, hook, "close(uint256)", 1)
            assert bal() == before
            data["voluntaryLapsedClose"] = read_units(
                close, holder, m["calldata"]("close(uint256)", 1), n
            )
            if not n.rpc("evm_revert", snap):
                raise RuntimeError("Failed to restore local comparison branch")
            n.timestamp = t
        return orig(who, to, sig, *argv)

    n.call = sample
    exercise = m["exercise_demo"](n)
    assert exercise["exerciseTx"] == ref["exerciseTx"]
    print(json.dumps(data, indent=2))
