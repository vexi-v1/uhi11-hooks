#!/usr/bin/env python3
"""Compare separate holder-signed exercise and ordinary exact-output swaps."""

import json
import sys

sys.dont_write_bytecode = True
from common import (
    CASES,
    EXERCISE,
    build_project,
    demo,
    exact_strike,
    gas_summary,
    setup,
    signed_receipt,
    snapshot,
    spot_quote,
)


def native_balance(env):
    return int(env.node.rpc("eth_getBalance", env.buyer, "latest"), 16)


def holder_right(env):
    return demo.words(env.node.call(env.buyer, env.hook, "balanceOf(address,uint256)", env.buyer, 1))[0]


def exercise_route(env, quantity, missing_spot_approval=False):
    node = env.node
    with snapshot(node):
        if missing_spot_approval:
            node.send(env.buyer, env.quote, "approve(address,uint256)", env.swaps, 0)
        parent = node.rpc("eth_getBlockByNumber", "latest", False)
        before = env.wallet(env.buyer)
        manager_before = env.wallet(env.manager)
        native_before = native_balance(env)
        remainder = env.request - quantity
        quoted_spot = spot_quote(env, remainder)
        strike = exact_strike(env, quantity)

        raw_exercise = node.send(
            env.buyer, env.hook, EXERCISE, 1, quantity, quantity, env.claim, strike, "0x"
        )
        exercise = signed_receipt(node, raw_exercise)
        after_exercise = env.wallet(env.buyer)
        series = demo.words(node.call(env.buyer, env.hook, "receipt(uint256)", 1))
        demo.check(
            series[9] == env.claim and series[11:13] == [quantity, strike] and holder_right(env) == 0,
            "Exercise quantities or right consumption differ",
        )
        demo.check(
            after_exercise == [before[0] + quantity, before[1] + env.claim - strike]
            and spot_quote(env, remainder) == quoted_spot,
            "Exercise changed the independent spot quote or balances",
        )

        transactions = [exercise]
        if remainder:
            calldata = demo.calldata(
                demo.SWAP,
                env.plain,
                f"(false,{remainder},{demo.MAX_SQRT_PRICE_MINUS_ONE})",
                "(false,false)",
                "0x",
            )
            raw_spot = node.tx(env.buyer, calldata, env.swaps, expected_status=int(not missing_spot_approval))
            spot = signed_receipt(node, raw_spot)
            demo.check(
                spot["parentHash"] == exercise["blockHash"]
                and spot["timestamp"] == exercise["timestamp"] + 1,
                "Spot must follow exercise in the direct child block",
            )
            transactions.append(spot)

        after = env.wallet(env.buyer)
        manager_after = env.wallet(env.manager)
        gas = sum(tx["gas"] for tx in transactions)
        demo.check(
            all(tx["signer"] == env.buyer for tx in transactions)
            and exercise["parentHash"] == parent["hash"]
            and native_before - native_balance(env)
            == sum(tx["gas"] * tx["gasPriceWei"] for tx in transactions),
            "Signer, parent or native gas debit differs",
        )
        if missing_spot_approval:
            demo.check(
                after == after_exercise and transactions[-1]["status"] == 0 and holder_right(env) == 0,
                "Failed spot should leave the partial exercise settled",
            )
        else:
            demo.check(
                after == [before[0] + env.request, before[1] + env.claim - strike - quoted_spot],
                "Final holder delivery or debit differs from the exact-output quote",
            )
        demo.check(
            all(before[i] + manager_before[i] == after[i] + manager_after[i] for i in (0, 1)),
            "Holder and PoolManager token transfers do not conserve both assets",
        )
        return dict(
            before=before,
            afterExercise=after_exercise,
            after=after,
            managerBefore=manager_before,
            managerAfter=manager_after,
            physical=quantity,
            remainingToBuy=remainder,
            strike=strike,
            cashClaim=env.claim,
            ordinarySpotQuote=quoted_spot,
            allInDebit=before[1] - after[1],
            writerPots=series[13:15],
            gas=gas,
            transactions=transactions,
            rightAfter=holder_right(env),
        )


def compare(env):
    quantity = min(env.request, env.inventory)
    demo.check(holder_right(env) == 1 and env.claim > 0, "Expected a live payable right")
    split = exercise_route(env, quantity)
    cash = exercise_route(env, 0)
    first_split, first_cash = split["transactions"][0], cash["transactions"][0]
    demo.check(
        all(
            first_split[k] == first_cash[k]
            for k in ("parentHash", "timestamp", "baseFeeWei", "nonce", "signer")
        )
        and split["before"] == cash["before"]
        and split["managerBefore"] == cash["managerBefore"],
        "Choices do not start at the same holder state",
    )
    demo.check(
        split["writerPots"] == [cash["writerPots"][0] - quantity, cash["writerPots"][1] + split["strike"]],
        "Writer pots fail to reconcile the physical base and gross strike",
    )
    result = dict(
        chainId=31337,
        parentHash=first_split["parentHash"],
        holder=env.buyer,
        spotPool=env.plain,
        closingSqrtX96=env.closing_sqrt,
        openingBuyerWallet=env.opening_buyer_wallet,
        bid=signed_receipt(env.node, env.bid),
        premium=env.premium,
        requested=env.request,
        remaining=env.inventory,
        split=split,
        cashAndSpot=cash,
        **gas_summary(split["gas"], cash["gas"], cash["allInDebit"] - split["allInDebit"]),
    )
    if env.case == "stress600":
        result["missingSpotAllowance"] = exercise_route(env, quantity, missing_spot_approval=True)
    return result


if __name__ == "__main__":
    build_project()
    print(json.dumps([dict(case=case, **setup(case, compare)) for case in CASES], indent=2))
