#!/usr/bin/env python3
"""Mark two fixed RangeCall auctions against late spot on a 0.75 WETH order."""

import argparse
import json
import runpy
from collections import Counter
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, getcontext, localcontext
from decimal import Decimal as D
from functools import cache
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parent
getcontext().prec = 90
Q96, WETH, USDC = 2**96, 10**18, 10**6
TARGET, FIT = 3 * WETH // 4, "2026-11-15"
RESERVES = (20, 134)
CEILINGS = {20: 10 * USDC, 134: 24_484_533}  # exact Safe bid maximum in each calibration branch
TICK = D("1.0001")


def read(path):
    return json.loads(path.read_text())


def ceil_div(x, y):
    return -(-x // y)


@cache
def bounds(tick):
    """Fork lot-sizing boundary, then v4 TickMath boundary for the same positive even tick."""
    assert 0 < tick <= 887272 and tick % 2 == 0
    half = tick // 2
    ideal = ceil_div(Q96 * 10001**half, 10000**half)
    ratio = 1 << 128
    for bit in range(1, tick.bit_length()):
        if tick & (1 << bit):
            # TickMath's precomputed Q128 reciprocal multipliers are rounded to nearest.
            factor = (D(1 << 128) / TICK ** (1 << (bit - 1))).to_integral_value(
                rounding=ROUND_HALF_EVEN
            )
            ratio = ratio * int(factor) >> 128
    return ideal, ceil_div((2**256 - 1) // ratio, 2**32)


def offer_rows():
    first = [r["call"]["119"] for r in read(RESEARCH / "v4-holdout/results.json")["daily"]]
    second = read(RESEARCH / "rangecall-v4/results.json")["policies"]["119"]
    rows = first + second
    assert [r["date"] for r in rows] == [str(date(2026, 11, 5) + timedelta(days=i)) for i in range(28)]
    return rows


def priced(row, mark, reserves=RESERVES, ceilings=CEILINGS, *, liquidity=None):
    day, height, _, utc, sqrt_string = mark
    midnight = (date.fromisoformat(day) - date(1970, 1, 1)).days * 86400
    assert row["date"] == day and 23 * 3600 + 59 * 60 <= utc - midnight < 86400
    sqrt = int(sqrt_string)
    spot = D(10**12) * Q96**2 / sqrt**2  # human USDC/WETH
    far_ideal, lower = bounds(row["far"])
    near_ideal, upper = bounds(row["near"])
    if liquidity is None:
        liquidity = WETH * Q96 // (near_ideal - far_ideal)
    sale_base = liquidity * (upper - lower) // Q96

    def strike(base):
        return ceil_div(ceil_div(base * Q96, upper) * Q96, upper)

    notional = strike(sale_base)
    cap = (sale_base * Q96 // upper) * Q96 // lower * (upper - lower) // upper
    outcome = row["outcome"]
    offered = outcome in ("exercise", "lapse", "latch")
    available = None
    cash = bought = paid = 0
    if outcome in ("exercise", "latch"):
        # Cap closure fully converts range principal; procurement may happen later.
        terminal = lower if outcome == "latch" else sqrt
        if outcome == "exercise":
            assert row["closeBlock"] == height and lower < terminal < upper
        available = liquidity * (terminal - lower) // Q96
        quote = liquidity * Q96 * (upper - terminal) // upper // terminal
        cash = min(cap, max(0, quote - strike(sale_base - available)))
        bought = min(TARGET, available)
        paid = strike(bought)
    residual = TARGET - bought
    full_cost = D(TARGET) * spot / WETH
    gross = full_cost - (D(residual) * spot / WETH + D(paid - cash) / USDC)
    rows = []
    for bps in reserves:
        premium = 0
        if offered:
            elapsed = row["bidTimeUTC"] - 3600
            assert 0 <= elapsed < 3600
            reserve = ceil_div(notional * bps, 10000)
            start = max(reserve, min(cap, 4 * reserve))
            premium = start - (start - reserve) * elapsed // 3600
        buyer = gross - D(premium) / USDC
        writer = D(premium + paid - cash) / USDC - D(bought) * spot / WETH
        assert abs(buyer + writer) < D("1e-75")
        rows.append(
            {
                "date": day,
                "reserveBps": bps,
                "bidBlock": row["bidBlock"],
                "bidSecondUTC": row.get("bidTimeUTC"),
                "optionCloseBlock": row.get("closeBlock"),
                "lateBlock": height,
                "lateUSDCperWETH": spot,
                "availableBaseAtExerciseOrCapWei": available,
                "outcome": outcome,
                "eligible": offered,
                "insideFittedBidCeiling": offered and premium <= ceilings[bps],
                "premiumUSDC6": premium,
                "cashUSDC6": cash,
                "strikeUSDC6": paid,
                "baseWei": bought,
                "spotWei": residual,
                "fullSpotUSDC": full_cost,
                "acquisitionUSDC": full_cost - buyer,
                "buyerUSDC": buyer,
                "writerVsPlainUSDC": writer,
                "buyerUSDCWithFittedCeiling": buyer if offered and premium <= ceilings[bps] else D(0),
            }
        )
    return rows


def summary(rows):
    for label, selected in [
        ("Nov05–18 ex fit", [x for x in rows if x["date"] < "2026-11-19" and x["date"] != FIT]),
        ("Nov19–Dec02", [x for x in rows if x["date"] >= "2026-11-19"]),
        ("Pooled ex fit", [x for x in rows if x["date"] != FIT]),
        ("Nov15 fit only", [x for x in rows if x["date"] == FIT]),
    ]:
        for bps in RESERVES:
            group = [x for x in selected if x["reserveBps"] == bps]
            sold = [x for x in group if x["eligible"]]
            print(
                f"{label:16} {bps:3} bps  {len(sold)}/{len(group)} eligible  "
                f"buyer/offer {mean(x['buyerUSDC'] for x in group):+.6f}  "
                f"writer/offer {mean(x['writerVsPlainUSDC'] for x in group):+.6f}  "
                f"buyer/sale {mean(x['buyerUSDC'] for x in sold):+.6f}  "
                f"buyer wins {sum(x['buyerUSDC'] > 0 for x in sold)}  "
                f"inside example ceiling {sum(x['insideFittedBidCeiling'] for x in sold)}  "
                f"capped buyer/offer {mean(x['buyerUSDCWithFittedCeiling'] for x in group):+.6f}"
            )
    ex_fit = [x for x in rows if x["date"] != FIT and x["reserveBps"] == 134]
    print("Outside fit:", dict(Counter(x["outcome"] for x in ex_fit)))
    best = max(ex_fit, key=lambda x: x["buyerUSDC"])
    print(f"Best buyer date at 134 bps: {best['date']} {best['buyerUSDC']:+.6f} USDC")


def check_marks(marks, url):
    with localcontext():
        archive = runpy.run_path(str(RESEARCH / "v4-term-replay/replay.py"))
    with TemporaryDirectory() as directory:
        chain = archive["Chain"](url, Path(directory))
        assert int(chain.rpc("eth_chainId", []), 16) == 1
        for day, h, digest, utc, sqrt in marks:
            t = (date.fromisoformat(day) - date(1970, 1, 1)).days * 86400 + 86340
            assert chain.block(h) == (utc, digest) and chain.block(h - 1)[0] < t <= utc
            call = {"to": archive["STATE"], "data": "0xc815641c" + archive["POOL"][2:]}
            assert archive["WORDS"](
                chain.rpc("eth_call", [call, {"blockHash": digest, "requireCanonical": True}])
            )[0] == int(sqrt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json", action="store_true", help="output every mark, cash transfer and residual"
    )
    parser.add_argument(
        "--check-rpc", metavar="ARCHIVE_URL", help="verify all 28 late marks at their block hashes"
    )
    args = parser.parse_args()
    marks = read(HERE / "marks.json")
    if args.check_rpc:
        check_marks(marks, args.check_rpc)
    assert len(marks) == 28
    rows = [x for row, mark in zip(offer_rows(), marks) for x in priced(row, mark)]
    safe = read(RESEARCH / "rangecall-fork/safe-example.json")
    recorded = safe["outcomes"]["safe.twin.split"]
    fit = [x for x in rows if x["date"] == FIT]
    assert fit[0]["premiumUSDC6"] == safe["premiumUSDC"]
    for tagged, filename in zip(fit, ("original", "repriced")):
        signed = read(RESEARCH / f"rangecall-fork/joint/{filename}.json")
        terms = signed["joint"]
        assert terms["reserveBps"] == tagged["reserveBps"] and signed["target"] == TARGET
        assert terms["bidMaxUSDC"] == CEILINGS[tagged["reserveBps"]]
        assert tagged["bidSecondUTC"] - 3600 == terms["elapsedAuctionSeconds"]
        assert signed["premiumUSDC"] == tagged["premiumUSDC6"]
        assert signed["receipts"]["safe.bid"]["timestamp"] == safe["receipts"]["safe.bid"]["timestamp"]
    assert [fit[0][k] for k in ("baseWei", "spotWei", "cashUSDC6", "strikeUSDC6")] == [
        recorded[k] for k in ("baseFromRange", "baseFromSpot", "claim", "strike")
    ]
    if args.json:
        print(json.dumps(rows, default=str, indent=2))
    else:
        summary(rows)


if __name__ == "__main__":
    main()
