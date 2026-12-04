#!/usr/bin/env python3
"""Measure local writer transactions on the signed FloorRange demo's disposable Anvil."""

import argparse
import contextlib
import json
import runpy
import sys
from pathlib import Path

DEMO = Path(__file__).resolve().parents[2] / "demo/floorrange/run.py"


def signed(chain, receipt, sender, signature):
    tx = chain.rpc("eth_getTransactionByHash", receipt["transactionHash"])
    if not tx or not int(tx["r"], 16) or not int(tx["s"], 16) or tx["from"].lower() != sender.lower():
        raise RuntimeError("expected a signed transaction from the requested local wallet")
    return {
        "signature": signature, "selector": tx["input"][:10], "hash": receipt["transactionHash"],
        "block": int(receipt["blockNumber"], 16), "block_hash": receipt["blockHash"],
        "from": tx["from"], "to": tx["to"], "gas_used": int(receipt["gasUsed"], 16),
    }


def measure_close(demo, chain, hook, writer):
    # Price both alternatives at the same local block header. Ethereum clears its
    # transaction access list between separate transactions even in the same block.
    close, claim, combined = "settleTerm(uint256)", "claim(uint256)", "settleAndClaim(uint256)"
    parent = chain.rpc("eth_getBlockByNumber", "latest", False)
    timestamp = int(parent["timestamp"], 16) + 1
    tokens = [f"0x{chain.read(hook, name)[0]:040x}" for name in ("currency0()", "currency1()")]

    def branch(signatures):
        snap = chain.rpc("evm_snapshot")
        chain.rpc("evm_setNextBlockTimestamp", timestamp)
        chain.rpc("anvil_setNextBlockBaseFeePerGas", "0x3b9aca00")
        chain.rpc("evm_setAutomine", False)
        try:
            txids = [chain.send(writer, hook, demo["calldata"](sig, 1), wait=False) for sig in signatures]
            chain.rpc("evm_mine")
        finally:
            chain.rpc("evm_setAutomine", True)
        receipts = [chain.receipt(txid) for txid in txids]
        block = chain.rpc("eth_getBlockByHash", receipts[0]["blockHash"], False)
        if (block["parentHash"] != parent["hash"] or int(block["timestamp"], 16) != timestamp
                or int(block["baseFeePerGas"], 16) != 10**9 or any(r["blockHash"] != block["hash"] for r in receipts)):
            raise RuntimeError("writer transactions must share the expected parent, time and base fee")
        measured = [signed(chain, receipt, writer, sig) for receipt, sig in zip(receipts, signatures)]
        events = [(log["address"], log["topics"], log["data"]) for r in receipts for log in r["logs"]]
        state = [chain.read(hook, "getTerm(uint256)", 1)]
        state += [[chain.balance(token, account) for token in tokens] for account in (writer, hook)]
        if not chain.rpc("evm_revert", snap):
            raise RuntimeError("could not restore the writer's pre-settlement portfolio")
        return measured, events, state

    separate, logs, balances = branch([close, claim])
    one, combined_logs, combined_balances = branch([combined])
    if logs != combined_logs or balances != combined_balances:
        raise RuntimeError("the combined call changed settlement events, final term or token balances")
    return {"parent": parent["hash"], "timestamp": timestamp, "separate": separate, "combined": one[0]}


def meter(demo, chain, atomic=False):
    original_write = chain.write
    tags, closes = {}, {}
    fork = None
    baseline = demo["exercise_demo"]
    writer = chain.rpc("eth_accounts")[3]

    def tracked_write(sender, target, sig, *args):
        nonlocal fork
        if atomic and sig == "settleTerm(uint256)":
            scenario = "no_exercise" if closes else "full_exercise"
            closes[scenario] = measure_close(demo, chain, target, writer)
        receipt = original_write(sender, target, sig, *args)
        tags[receipt["transactionHash"]] = signed(chain, receipt, sender, sig)
        if sig == "tradeAndSnapshot()":
            fork = chain.rpc("evm_snapshot")
        return receipt

    chain.write = tracked_write
    evidence = baseline(chain)
    writer = evidence["writer"]
    hook = evidence["hook"]
    writer_calls = [t for t in tags.values() if t["from"].lower() == writer.lower()]
    approval, funding, claim = writer_calls
    if (
        not approval["signature"].startswith("approve(")
        or funding["signature"] != "underwriteWithMinPrice(uint256,uint256,uint256)"
        or claim["hash"] != evidence["writerClaim"]
    ):
        raise RuntimeError("unexpected writer call sequence")
    settled = next(t for t in tags.values() if t["signature"] == "settleTerm(uint256)")
    deployer = chain.rpc("eth_accounts")[0]

    # After the main demo has finished, return to its traded, pre-exercise state.
    # Move above the entire range and let the still-open LP term expire. Its actual
    # final claim returns escrow and fees in both currencies, without any base purchase.
    if not fork or not chain.rpc("evm_revert", fork):
        raise RuntimeError("could not restore the pre-exercise local snapshot")

    def address(values):
        return f"0x{values[0]:040x}"

    check = evidence["comparisonContract"]
    swaps = address(chain.read(check, "router()"))
    base, quote = [
        address(chain.read(hook, sig)) for sig in ("currency0()", "currency1()")
    ]
    chain.write(deployer, quote, "approve(address,uint256)", swaps, demo["MAX"])
    slot = f"({base},{quote},3000,60,{hook})"
    key = demo["KEY"]
    chain.write(
        deployer,
        swaps,
        f"swap({key},(bool,int256,uint160),(bool,bool),bytes)",
        slot,
        f"(false,{-(10**25)},{(2**96) * 11 // 10})",
        "(false,false)",
        "0x",
    )
    chain.rpc("evm_increaseTime", 2 * 86400)
    if atomic:
        chain.rpc("evm_mine")  # Materialize the new expiry timestamp before sibling snapshots.
    second_settle = chain.write(deployer, hook, "settleTerm(uint256)", 1)
    bought, fee_base, fee_quote, escrow = chain.read(check, "writerAmounts()")
    before = [chain.balance(tok, writer) for tok in (base, quote)]
    second_claim = chain.write(writer, hook, "claim(uint256)", 1)
    after = [chain.balance(tok, writer) for tok in (base, quote)]
    if (
        bought
        or min(fee_base, fee_quote, escrow) <= 0
        or [y - x for x, y in zip(before, after)] != [fee_base, fee_quote + escrow]
    ):
        raise RuntimeError("unexercised writer claim did not reconcile")
    if atomic:
        return {"source": "Signed same-parent alternatives on local Anvil (31337)",
                "approval": approval, "guarded_funding": funding, "closes": closes}
    return {
        "source": "separate signed transactions on disposable local Anvil (31337)",
        "approval": approval,
        "guarded_funding": funding,
        "full_exercise_settlement": settled,
        "full_exercise_claim": claim,
        "no_exercise_settlement": tags[second_settle["transactionHash"]],
        "no_exercise_claim": tags[second_claim["transactionHash"]],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "output", type=Path, help="new file for measured receipt summaries"
    )
    parser.add_argument("--atomic", action="store_true", help="compare two writer-paid transactions with settleAndClaim")
    args = parser.parse_args()
    demo = runpy.run_path(str(DEMO))
    main_fn = demo["main"]
    baseline = demo["exercise_demo"]

    def run(chain, present=False):
        # Use the ordinary runner's local startup, wallet isolation and clean shutdown.
        measured = meter({**demo, "exercise_demo": baseline}, chain, args.atomic)
        with args.output.open("x") as out:
            print(json.dumps(measured, indent=2), file=out)
        return measured

    main_fn.__globals__["exercise_demo"] = run
    sys.argv = [str(DEMO)]
    with contextlib.redirect_stdout(sys.stderr):
        main_fn()


if __name__ == "__main__":
    main()
