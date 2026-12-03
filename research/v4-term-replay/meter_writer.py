#!/usr/bin/env python3
"""Measure local writer transactions on the signed FloorRange demo's disposable Anvil."""

import argparse
import contextlib
import json
import runpy
import sys
from pathlib import Path

DEMO = Path(__file__).resolve().parents[2] / "demo/floorrange/run.py"


def meter(demo, chain):
    original_write = chain.write
    tags = {}
    fork = None
    baseline = demo["exercise_demo"]

    def tracked_write(sender, target, sig, *args):
        nonlocal fork
        receipt = original_write(sender, target, sig, *args)
        tx = chain.rpc("eth_getTransactionByHash", receipt["transactionHash"])
        if (
            not tx
            or not int(tx["r"], 16)
            or not int(tx["s"], 16)
            or tx["from"].lower() != sender.lower()
        ):
            raise RuntimeError(
                "expected a signed transaction from the requested local wallet"
            )
        tags[receipt["transactionHash"]] = {
            "signature": sig,
            "selector": tx["input"][:10],
            "hash": receipt["transactionHash"],
            "block": int(receipt["blockNumber"], 16),
            "from": tx["from"],
            "to": tx["to"],
            "gas_used": int(receipt["gasUsed"], 16),
        }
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
    args = parser.parse_args()
    demo = runpy.run_path(str(DEMO))
    main_fn = demo["main"]
    baseline = demo["exercise_demo"]

    def run(chain, present=False):
        # Use the ordinary runner's local startup, wallet isolation and clean shutdown.
        measured = meter({**demo, "exercise_demo": baseline}, chain)
        with args.output.open("x") as out:
            print(json.dumps(measured, indent=2), file=out)
        return measured

    main_fn.__globals__["exercise_demo"] = run
    sys.argv = [str(DEMO)]
    with contextlib.redirect_stdout(sys.stderr):
        main_fn()


if __name__ == "__main__":
    main()
