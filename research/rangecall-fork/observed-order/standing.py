"""Compare each qualifying pre-registered CoW sell order with its original daily RangeCall term."""

import argparse
import gzip
import json
import os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

from market import FINITE, LOT, RANGES, RESEARCH, V4, decode, signed, valuations

BASE = FINITE["STUDY"]
Q96 = 2**96


def compare(chain, order, wallet, day, term, premium):
    h = order["block"]
    assert chain.block(h) == (order["timestamp"], order["blockHash"])
    bid = day["bid"]["block"]
    assert bid == term["bidBlock"] and bid < h <= day["close"]["block"]
    assert (
        order["registrationBeforeOrAtBid"] and order["bidOnchain"]["filledAmount"] == 0
    )
    assert (
        order["transfer"]["paymentAndReceiptMatch"]
        and order["receiver"] == order["owner"]
    )
    signed_terms = order["orderbook"]
    assert wallet["recoveredSigner"] == order["owner"] and wallet["confirmedDirect"]
    assert signed_terms["partiallyFillable"] and signed_terms["kind"] == "sell"
    assert signed_terms["validTo"] >= order["timestamp"]
    max_sell, min_weth = int(signed_terms["sellAmount"]), int(signed_terms["buyAmount"])
    filled_spend, q = order["sold"], order["bought"]
    assert filled_spend * min_weth <= q * max_sell
    lo, hi = term["far"], term["near"]
    lot = LOT(hi, lo)

    def page(block):
        items = RANGES["get_logs"](chain, RANGES["SWAP"], block, min(block + 359, h))
        assert len(items) < 900
        return items

    with ThreadPoolExecutor(4) as workers:
        swaps = [
            s for batch in workers.map(page, range(bid + 1, h + 1, 360)) for s in batch
        ]
    indices = [RANGES["log_key"](s) for s in swaps]
    assert indices == sorted(set(indices))
    cap = next((log for log in swaps if signed(decode(log["data"])[4]) < lo), None)
    cap_block = int(cap["blockNumber"], 16) if cap else None
    available = order["bidBalances"]["usdc"]
    points = {}
    for label, height in (("bid", bid), ("fillParent", h - 1), ("fillBlockClose", h)):
        closed = cap_block is not None and cap_block <= height
        state = valuations(chain, height, q, lot, closed, premium)
        assert state["timestamp"] < day["close"]["timestamp"] + 60
        if label == "bid":
            assert state["tick"] - hi >= 50 and state["hash"] == day["bid"]["hash"]
        if closed:
            assert term["outcome"] == "latch" and cap_block == term["closeBlock"]
        # After a latch the comparison for the writer ends at the matched instant of the latch.
        mark = Decimal(10**12) * Q96**2 / Decimal(state["sqrtPriceX96"]) ** 2
        writer_atoms = Decimal(
            premium + state["grossStrike"] - state["claim"]
        ) - Decimal(state["deliverableForOrder"]) * mark / Decimal(10**12)
        cash_plus_spot = premium + state["fullUsdc"] - state["claim"]
        state.update(
            signedLimitForThisAmountAtoms=q * max_sell // min_weth,
            directSpotWithinSignedLimit=state["fullUsdc"] * min_weth <= q * max_sell,
            routeIncludingPremiumWithinSignedLimit=state["allInCostBeforeGas"]
            * min_weth
            <= q * max_sell,
            premiumCashPlusDirectSpot=cash_plus_spot,
            originalFillPlusNetPremiumAtSelectedQuantity=(
                filled_spend + premium - state["claim"] if label != "bid" else None
            ),
            rangeRouteCheaperThanDirectByAtoms=state["fullUsdc"]
            - state["allInCostBeforeGas"],
            physicalExerciseAvailable=not closed
            and int(state["deliverableForOrder"]) > 0,
            cashOnlyCallAvailable=state["claim"] > 0,
            matchedWriterDeltaIfPhysicalOrLatchedUSDC=format(
                writer_atoms / 10**6, ".6f"
            ),
            matchedWriterDeltaIfOnlyCashUSDC=(
                format(Decimal(premium - state["claim"]) / 10**6, ".6f")
                if state["claim"]
                else None
            ),
        )
        points[label] = state
    remaining = max(0, available - premium)
    # Keep every real transfer through the selected fill. A premium is one extra
    # debit at the bid. The most negative hypothetical balance sets the new cash needed.
    flows = [v for v in wallet["usdcTransfers"] if bid < v["block"] <= h]
    assert wallet["walletStates"]["bid"]["usdc"] == available and flows
    after_debit = [available - premium] + [f["after"] - premium for f in flows]
    first_short = next((f for f in flows if f["after"] < premium), None)
    return {
        "date": day["date"],
        "uid": order["uid"],
        "fillTx": order["tx"],
        "created": signed_terms["creationDate"],
        "validTo": signed_terms["validTo"],
        "sellAmount": max_sell,
        "minBuyWeth": str(min_weth),
        "fillPaid": filled_spend,
        "fillReceivedWeth": str(q),
        "auctionPremium": premium,
        "dayEndPolicyOutcome": term["outcome"],
        "walletAtBid": order["bidBalances"],
        "originalFullOrderFundedAtBid": available >= max_sell,
        "originalFullOrderFundedAfterPremium": remaining >= max_sell,
        "selectedQuantityAloneFundedFromBidCashAfterPremium": remaining >= filled_spend,
        "extraUsdcToPreserveTransfersThroughFill": max(0, -min(after_debit)),
        "firstCashShortfallTx": first_short["tx"] if first_short else None,
        "firstFillSold": wallet["fillsForUID"][0]["sold"],
        "walletWethBeforeSelectedFill": str(
            wallet["walletStates"]["beforeSelected"]["weth"]
        ),
        "walletWethAtDayEnd": str(wallet["walletStates"]["close"]["weth"]),
        "bidBalanceAfterPremium": remaining,
        "rangeTicks": [lo, hi],
        "lotLiquidity": lot.liquidity,
        "swapsThroughFill": len(swaps),
        "firstCapBlock": cap_block,
        "firstCapTx": cap["transactionHash"] if cap else None,
        "observations": points,
    }


def run(chain, report):
    days = {d["date"]: d for d in report["days"]}
    terms = {r["date"]: r for r in BASE["offer_rows"]()}
    marks = {
        m[0]: m
        for m in json.loads((RESEARCH / "rangecall-reserve/marks.json").read_text())
    }
    entries = [r for r in report["candidates"] if r["registrationBeforeOrAtBid"]]
    assert int(chain.rpc("eth_chainId", []), 16) == 1 and len(entries) == 2
    wallets = {w["uid"]: w for w in report["registered"]}
    rows = []
    for order in entries:
        date = order["date"]
        term = terms[date]
        baseline = BASE["priced"](term, marks[date])[0]
        assert (
            baseline["eligible"]
            and baseline["insideFittedBidCeiling"]
            and baseline["reserveBps"] == 20
        )
        rows.append(
            compare(
                chain,
                order,
                wallets[order["uid"]],
                days[date],
                term,
                baseline["premiumUSDC6"],
            )
        )
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--orders",
        type=Path,
        default=RESEARCH / "call-demand/cow-buyers/bid-window/results.json.gz",
    )
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument(
        "--rpc",
        default=os.getenv(
            "UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"
        ),
    )
    args = p.parse_args()
    print(
        json.dumps(
            run(
                V4["Chain"](args.rpc, args.cache),
                json.loads(gzip.decompress(args.orders.read_bytes())),
            ),
            indent=2,
        )
    )
