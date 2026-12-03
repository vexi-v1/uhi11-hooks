"""Recover the outer and Safe signatures and reconcile both sides of the cap-claim acquisition offline."""

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
from fixture import DAY, LOT, POSITION, WETH_TARGET, D, fork
from safe_order_proof import (
    MULTI,
    ROUTER,
    event,
    multisend,
    recover_signed_call,
    router_call,
    topic,
)


def verify(s):
    plan = s["plan"]
    wallet, buyer, hook, base, quote = (s[k].lower() for k in ("safe", "owner", "hook", "base", "quote"))
    maximum, claim, quantity = (s[k] for k in ("maximum", "claim", "quantity"))
    before, between, atomic, separate, rejected = (
        s[k] for k in ("before", "between", "afterAtomic", "afterSeparate", "afterRejected")
    )
    assert s["manager"] == fork.MANAGER and s["chainId"] == plan["chainId"] == 31337
    assert plan["status"] == "prepared" and plan["simulation"]["status"] == "succeeded"
    assert plan["deadline"] >= plan["lastValidTimestamp"] > plan["block"]["timestamp"] > plan["seriesExpiry"]
    assert plan["route"] == "cashPlusSpot" and int(plan["exactRequestedBaseRaw"]) == quantity
    assert (
        plan["authorizations"]["hookAllowanceRaw"] is None and int(plan["authorizations"]["hookDueRaw"]) == 0
    )
    assert plan["lastValidTimestamp"] == min(before["permit"][1], plan["deadline"])
    assert int(plan["authorizations"]["erc20ToPermit2Raw"]) == before["tokenAllowance"] >= maximum
    assert int(plan["authorizations"]["permit2ToRouterRaw"]) == before["permit"][0] >= maximum
    assert (
        before["receipt"][9:11] == [claim, 0]
        and before["right"] == 1
        and before["nonce"] == int(plan["safeNonce"])
    )
    assert before["wallet"] == [0, maximum - claim] and 0 < claim < maximum
    assert (
        between["wallet"] == [0, maximum]
        and between["right"] == 0
        and between["nonce"] == before["nonce"] + 1
    )
    assert (
        between["ordinarySlot"] == before["ordinarySlot"]
        and atomic["ordinarySlot"] == separate["ordinarySlot"] != before["ordinarySlot"]
    )
    assert between["manager"] == [before["manager"][0], before["manager"][1] - claim]
    assert all(
        t["hook"] == before["hook"] and t["writer"] == before["writer"]
        for t in (between, atomic, separate, rejected)
    )
    for a in (atomic, separate):
        assert a["wallet"] == [quantity, 0] and a["manager"] == [
            before["manager"][0] - quantity,
            before["manager"][1] + maximum - claim,
        ]
        assert a["managerCredit"] == between["managerCredit"] == before["managerCredit"] - claim
        assert a["receipt"] == between["receipt"] == before["receipt"][:10] + [1] + before["receipt"][11:]
        assert a["right"] == 0
    assert atomic["nonce"] == before["nonce"] + 1 and separate["nonce"] == before["nonce"] + 2
    assert all(rejected[k] == v for k, v in before.items() if k != "ownerWei")
    for k in atomic:
        if k not in ("ownerWei", "nonce"):
            assert atomic[k] == separate[k]
    sell0 = int(base, 16) > int(quote, 16)
    if not s["source"].get("synthetic"):
        z = s["source"]
        assert base == fork.WETH.lower() and quote == fork.USDC.lower() and sell0
        assert z["cap"]["swap"] == LOT["capTouch"]["tx"] and z["cap"]["tick"] == LOT["capTouch"]["tick"]
        assert z["liquidity"] == LOT["liquidity"] and z["position"] == POSITION
        assert (
            z["closing"]["block"] == DAY["expiryBlock"] and z["closing"]["sqrt"] == before["ordinarySlot"][0]
        )
        assert before["receipt"][2:4] == [POSITION["lower"], POSITION["upper"]] and before["receipt"][
            6
        ] == int(LOT["wethWei"])
        assert before["receipt"][17] == z["cap"]["sqrt"] and claim == 1258477 and quantity == WETH_TARGET
        cap_event = event(
            z["capReceipt"]["logs"], hook, D.cast("keccak", "KnockedOut(uint256,uint256,uint160)"), topic(1)
        )
        assert D.words(cap_event["data"]) == [claim, z["cap"]["sqrt"]] and z["capReceipt"]["status"] == "0x1"
    else:
        assert not sell0
    calls = plan["innerCalls"]
    c1 = D.calldata("claim(uint256)", 1)

    def routed(limit):
        return router_call(s["plain"], sell0, base, quote, quantity, limit, plan["deadline"])

    c2 = routed(maximum)
    assert (
        calls[0]["to"].lower() == hook and calls[0]["data"] == c1 and calls[0]["action"] == "funded cap claim"
    )
    assert calls[1]["to"].lower() == ROUTER.lower() and calls[1]["data"] == c2
    assert int(calls[1]["maximumQuoteRaw"]) == maximum and int(calls[1]["exactBaseRaw"]) == quantity
    packed = multisend(calls)
    limited = routed(maximum - 1)
    bad = multisend([calls[0], dict(calls[1], data=limited)])
    reject = s["rejected"]
    assert reject["claimTrace"]["input"] == c1 and int(reject["claimTrace"]["output"], 16) == claim
    assert reject["routerTrace"]["input"] == limited and reject["limitError"] == D.calldata(
        "V4TooMuchRequested(uint256,uint256)", maximum - 1, maximum
    )
    assert reject["claimTrace"]["to"].lower() == hook
    assert (
        reject["routerTrace"]["to"].lower() == ROUTER.lower()
        and reject["routerTrace"]["output"] == reject["limitError"]
    )
    assert reject["receipt"]["logs"] == [] and reject["status"] == 0
    receipt = s["receipts"]
    auth = s["signatures"]
    assert (
        receipt["atomic"]["parentHash"]
        == receipt["claim"]["parentHash"]
        == reject["parentHash"]
        == plan["block"]["hash"]
    )
    assert receipt["spot"]["parentHash"] == receipt["claim"]["blockHash"]
    assert all(r["status"] == 1 for r in receipt.values())
    entries = [
        ("atomic", MULTI, packed, 1),
        ("claim", hook, c1, 0),
        ("spot", ROUTER, c2, 0),
        ("rejected", MULTI, bad, 1),
    ]
    with D.fresh_node() as evm:
        for label, to, calldata, op in entries:
            item = reject if label == "rejected" else receipt[label]
            signature = item["safeSignature"] if label == "rejected" else auth[label]
            assert signature["nonce"] == before["nonce"] + (label == "spot")
            signed = fork.verify_envelope(item)
            assert signed["signer"].lower() == buyer and signed["to"].lower() == wallet
            digest = recover_signed_call(evm, wallet, buyer, signature, to, calldata, op, signed["input"])
            if label == "atomic":
                assert digest == plan["safeTransactionHash"]
            if label != "rejected":
                event(
                    item["receipt"]["logs"],
                    wallet,
                    D.cast("keccak", "ExecutionSuccess(bytes32,uint256)"),
                    digest,
                )
    for logs in (
        receipt["atomic"]["receipt"]["logs"],
        receipt["claim"]["receipt"]["logs"] + receipt["spot"]["receipt"]["logs"],
    ):
        paid = event(
            logs, hook, D.cast("keccak", "ClaimPaid(uint256,address,uint256)"), topic(1), topic(wallet)
        )
        assert D.words(paid["data"]) == [claim]
        burn = event(
            logs,
            hook,
            D.cast("keccak", "Transfer(address,address,address,uint256,uint256)"),
            topic(wallet),
            topic(D.ZERO),
            topic(1),
        )
        assert D.words(burn["data"])[-1] == 1
        swap_topic = D.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
        (swap,) = [
            l
            for l in logs
            if l["address"].lower() == fork.MANAGER
            and l["topics"][:2] == [swap_topic, fork.pool_id(s["plain"])]
        ]
        deltas = [x - 2**256 if x >= 2**255 else x for x in D.words(swap["data"])[:2]]
        assert deltas == ([-maximum, quantity] if sell0 else [quantity, -maximum])
        moves = []
        for l in logs:
            t = l["topics"]
            if t[0] == D.cast("keccak", "Transfer(address,address,uint256)") and l["address"].lower() in (
                base,
                quote,
            ):
                moves.append((l["address"].lower(), t[1], t[2], int(l["data"], 16)))
        assert (quote, topic(fork.MANAGER), topic(wallet), claim) in moves
        assert (quote, topic(wallet), topic(fork.MANAGER), maximum) in moves
        assert (base, topic(fork.MANAGER), topic(wallet), quantity) in moves
    two = receipt["claim"]["gasUsed"] + receipt["spot"]["gasUsed"]
    one = receipt["atomic"]["gasUsed"]
    for after, gas in (
        (atomic, one),
        (separate, two),
        (between, receipt["claim"]["gasUsed"]),
        (rejected, reject["gasUsed"]),
    ):
        assert before["ownerWei"] - after["ownerWei"] == gas * fork.GAS_PRICE
    print(f"Claim {claim}, spot {maximum}, net {maximum - claim} raw QUOTE; {quantity} raw BASE received.")
    print(
        f"One signed Safe transaction: {one:,} gas; two: {two:,}; difference: {two - one:,}. {receipt['atomic']['hash']}"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("evidence", type=Path)
    verify(json.loads(p.parse_args().evidence.read_text()))
