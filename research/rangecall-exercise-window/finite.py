#!/usr/bin/env python3
"""Check full-size outside offers at the frozen model's five physical execution blocks."""

import argparse
import json
import runpy
import tempfile
from decimal import Decimal as D
from decimal import localcontext
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODEL = runpy.run_path(str(HERE / "replay.py"))
with localcontext():
    QUOTES = runpy.run_path(str(HERE.parent / "rangecall-reserve/finite/quote.py"))
    ARCHIVE = runpy.run_path(str(HERE.parent / "v4-term-replay/replay.py"))
USDC, TARGET = MODEL["USDC"], MODEL["TARGET"]


def acquire(url, dates):
    registry = MODEL["read"](HERE.parent / "rangecall-fork/v3/quotes.json")["tiers"]
    addresses = {fee: data["address"] for fee, data in registry.items()}
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        chain = ARCHIVE["Chain"](url, Path(tmp))
        for r in dates:
            height = r["executionBlock"]
            timestamp, digest = chain.block(height)
            a = r["earlyAttempt"]
            mark = [r["date"], height, digest, timestamp, a["attemptSqrt"]]
            out.append(QUOTES["fetch"](url, mark, 0, addresses))
    return out


def evaluate(rows, samples):
    early = [r for r in rows if r["activeOutcome"] == "early"]
    assert len(samples) == len(early) == 5
    outside = {}
    for sample, row in zip(samples, early):
        assert row["executionBlock"] == row["earlyAttempt"]["signal"] + 1
        assert (sample["date"], sample["block"], sample["sqrtPriceX96"]) == (
            row["date"],
            row["executionBlock"],
            row["earlyAttempt"]["attemptSqrt"],
        )
        assert row["physicalWei"] == TARGET and row["spotWei"] == 0
        assert set(sample["quotes"]) == {str(TARGET)}
        amount, venue = QUOTES["best"](TARGET, sample)
        outside[row["date"]] = (D(amount) / USDC, venue)
    late_samples = MODEL["read"](HERE.parent / "rangecall-reserve/finite/quotes.json")
    samples_by_date = {s["date"]: s for s in late_samples}
    # The previously mined six-route comparison archived the five public quotes at the fitted close.
    previous = MODEL["read"](HERE.parent / "rangecall-fork/v3/hybrid-original.json")
    fit = MODEL["BASE"]["FIT"]
    marks = MODEL["read"](HERE.parent / "rangecall-reserve/marks.json")
    assert (fit, previous["anchor"]["block"], previous["anchor"]["hash"]) == tuple(marks[10][:3])
    fit_prices = {}
    for size, quantity in (("full", TARGET), ("tail", previous["hookPlusSpot"]["spotWETH"])):
        routes = previous["mixedRoutes"]["inputs"][size]
        prices = [v for k, v in routes.items() if k.startswith("v3.") or k == "v4.historical"]
        assert len(prices) == 5
        fit_prices[quantity] = min(prices)

    def late_cost(date, quantity):
        if date == fit:
            return fit_prices[quantity]
        return QUOTES["best"](quantity, samples_by_date[date])[0]

    result = []
    for r in rows:
        day = r["date"]
        late = D(late_cost(day, TARGET)) / USDC
        late_holder = (
            D(
                r["premiumUSDC6"]
                + r["baselineStrikeUSDC6"]
                - r["baselineCashUSDC6"]
                + late_cost(day, TARGET - r["baselinePhysicalWei"])
            )
            / USDC
        )
        if day in outside:
            now, venue = outside[day]
            paid = D(r["premiumUSDC6"] + r["strikeUSDC6"] - r["cashUSDC6"]) / USDC
        else:
            assert r["spotWei"] == TARGET and r["activeOutcome"] in ("latch", "lapse")
            now, venue = late, "same late order"
            paid = now + D(r["premiumUSDC6"] - r["cashUSDC6"]) / USDC
        result.append(
            {
                "date": day,
                "ordinaryVenue": venue,
                "ordinarySameUSDC": now,
                "ordinaryLateUSDC": late,
                "buyerCostUSDC": paid,
                "vsSameUSDC": now - paid,
                "vsLateUSDC": late - paid,
                "vsLateHolderUSDC": late_holder - paid,
            }
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", type=Path, help="capture the 25 historical quotes into a new file")
    parser.add_argument("--rpc", default=QUOTES["URL"])
    parser.add_argument("--input", type=Path, default=HERE / "quotes.json")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    _, rows = MODEL["evaluate"]()
    if args.refresh:
        if args.refresh.exists():
            parser.error("Choose a new output path")
        samples = acquire(args.rpc, [r for r in rows if r["activeOutcome"] == "early"])
        with args.refresh.open("x") as out:
            out.write(json.dumps(samples, indent=2) + "\n")
    else:
        samples = MODEL["read"](args.input)
    result = evaluate(rows, samples)
    if args.json:
        print(json.dumps(result, default=str, indent=2))
    else:
        for name, group in [
            ("Nov05–18", result[:14]),
            ("Nov19–Dec02", result[14:]),
            ("All28", result),
            ("ExNov15", [r for r in result if r["date"] != MODEL["BASE"]["FIT"]]),
        ]:
            same = sum(r["vsSameUSDC"] for r in group) / len(group)
            late = sum(r["vsLateUSDC"] for r in group) / len(group)
            holder = sum(r["vsLateHolderUSDC"] for r in group) / len(group)
            print(
                f"{name} ({len(group)}): buyer vs same spot {same:+.6f}, vs late spot {late:+.6f}, "
                f"vs late holder {holder:+.6f} USDC/offer"
            )


if __name__ == "__main__":
    main()
