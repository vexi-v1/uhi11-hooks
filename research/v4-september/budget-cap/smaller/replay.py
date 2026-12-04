"""Verify the September 27 token-funded and fee-funded lots at fixed wallet capital and term."""

import argparse
from fractions import Fraction
from functools import cache
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import settle
from verify import verify

DATE = "2026-09-27"


@cache
def original():
    return settle.selection(DATE)


@cache
def tick_prices():
    return tuple(map(settle.f.sqrt_even_tick, original()[2]["ticks"]))


def sized_case(percent):
    qualified, term, original_day, original_routes = original()
    day = dict(original_day)
    routes = dict(original_routes, bidOnly=dict(original_routes["bidOnly"]))
    day["liquidity"] = day["liquidity"] * percent // 100
    lo, hi = tick_prices()
    q = settle.d.Q96
    base = day["liquidity"] * (hi - lo) // q

    def ceil_div(value, denominator):
        return (value + denominator - 1) // denominator

    notional = ceil_div(ceil_div(base * q, hi) * q, hi)
    cap = (base * q // hi) * q // lo * (hi - lo) // hi
    converted = day["liquidity"] * q * (hi - lo) // hi // lo
    reserve = (notional * 10 + 9_999) // 10_000
    start = max(reserve, min(cap, 4 * reserve))

    def ask(second):
        return start - (start - reserve) * (second - 3600) // 3600

    day.update(
        ask=ask(term["bidTimeUTC"] - 1), premium=ask(term["bidTimeUTC"]), claim=min(cap, converted - notional)
    )
    routes["bidOnly"]["retained"] = settle.MORNING - day["premium"]
    return qualified, term, day, routes


def remaining(percent):
    _, _, day, routes = sized_case(percent)
    return settle.MORNING + settle.RELEASE - day["premium"] + day["claim"] - routes["wait"]["cost"]


def dated_fees(sample):
    day = original()[2]
    marks = sample["gasMarks"]
    fees = {}
    for phase, tx in (
        ("bid", sample["bid"]["routes"]["bidOnly"]["bid"]["tx"]),
        ("late", sample["late"]["fill"]["tx"]),
    ):
        mark = marks[phase]
        assert mark["hash"] == day[phase]["hash"]
        quote = Fraction(tx["gasUsed"] * (mark["base"] + mark["p50Tip"]) * 2**192, day[phase]["sqrt"] ** 2)
        fees[phase] = quote
    return fees


def first_with_fees(anchor):
    cost = sum(dated_fees(anchor).values())
    return next(percent for percent in range(1, 101) if remaining(percent) >= cost)


def audit(sample, percent):
    _, _, day, _ = case = sized_case(percent)
    verify(sample, case, approval_controls=False)
    wallet_cash = remaining(percent)
    assert sample["late"]["fill"]["after"]["tokens"] == [settle.T, wallet_cash]
    s = sample["late"]
    assert (
        s["bid"]["before"]["native"] - s["bid"]["after"]["native"]
        == s["bid"]["tx"]["gasUsed"] * settle.f.GAS_PRICE
    )
    for label, pool_key in zip(("writer.deposit", "plain.deposit"), s["poolKeys"]):
        tx = s["setups"][label]
        modified = settle.event(
            tx,
            settle.f.MANAGER,
            "ModifyLiquidity(bytes32,address,int24,int24,int256,bytes32)",
            settle.f.pool_id(pool_key),
            tx["receipt"]["to"],
        )
        assert modified[:3] == [*day["ticks"], day["liquidity"]]
    opening = s["setups"]["series.open"]
    terms = settle.event(
        opening,
        s["hook"],
        "SeriesOpened(uint256,address,int24,int24,uint40,uint40,uint40,uint16,uint128)",
        1,
        opening["signer"],
    )
    assert terms[-2:] == [10, 2 * 10**18]
    assert (
        s["bid"]["tx"]["signer"].lower() == s["fill"]["tx"]["signer"].lower() == sample["bid"]["owner"].lower()
    )
    fees = dated_fees(sample)
    for phase, tx in (("bid", sample["bid"]["routes"]["bidOnly"]["bid"]["tx"]), ("late", s["fill"]["tx"])):
        print(
            phase,
            tx["hash"],
            tx["gasUsed"],
            "gas",
            f"{float(fees[phase] / 10**6):.9f} USDC at historical base plus median tip",
        )
    print(
        f"{percent}% lot: {wallet_cash} USDC atoms left in the Safe. "
        f"After the owner's two fees {float((wallet_cash - sum(fees.values())) / 10**6):+.9f} USDC."
    )
    return wallet_cash - sum(fees.values())


def capture(percent, path):
    case = sized_case(percent)
    sample = settle.mine(case, writer_liquidity=case[2]["liquidity"], approval_controls=False)
    with path.open("xb") as out:
        out.write(gzip.compress(json.dumps(sample, separators=(",", ":")).encode(), mtime=0))
    return sample


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mine", type=Path, help="new output file for one private replay")
    parser.add_argument(
        "--with-fees",
        action="store_true",
        help="mine the grid point selected by the measured token-boundary fees",
    )
    parser.add_argument("--anchor", type=Path, default=HERE / "receipts.json.gz")
    parser.add_argument("--funded", type=Path, default=HERE / "with-fees.json.gz")
    args = parser.parse_args()
    if args.mine and args.mine.exists():
        parser.error("Choose a fresh output file")
    if args.with_fees and not args.mine:
        parser.error("--with-fees selects which capture to mine")
    anchor = capture(24, args.mine) if args.mine and not args.with_fees else settle.read(args.anchor)
    assert remaining(23) == -650732 and remaining(24) == 2453
    assert audit(anchor, 24) < 0
    if args.mine and not args.with_fees:
        return
    first = first_with_fees(anchor)
    threshold = sum(dated_fees(anchor).values())
    assert all(remaining(p) < threshold for p in range(1, first)) and remaining(first) >= threshold
    print(
        f"At the 24% measured fees, {first - 1}% leaves {remaining(first - 1)} USDC atoms. First funded is {first}%."
    )
    funded = capture(first, args.mine) if args.mine else settle.read(args.funded)
    assert audit(funded, first) >= 0, (
        "Measured fees exhaust this candidate. Retain it and assess the next 1% step."
    )


if __name__ == "__main__":
    main()
