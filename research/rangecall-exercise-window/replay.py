#!/usr/bin/env python3
"""Replay the first guarded premium-covering exercise, with one confirmed block of delay."""

import argparse
import itertools
import json
import runpy
from collections import Counter
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parent
BASE = runpy.run_path(str(RESEARCH / "rangecall-reserve/replay.py"))
Q96, WETH, USDC, TARGET = [BASE[k] for k in ("Q96", "WETH", "USDC", "TARGET")]
read, ceil_div = BASE["read"], BASE["ceil_div"]
GWEI = 10**9


def spot(sqrt):
    return D(10**12 * Q96**2) / sqrt**2


def spot_cost(wei, sqrt):
    return D(wei) / WETH * spot(sqrt)


def spot_cap(wei, sqrt):
    return ceil_div(wei * Q96**2, sqrt**2)


def gas_cost(units, sqrt):
    return spot_cost(units * GWEI, sqrt)


def signed_gas():
    entry = read(RESEARCH / "rangecall-fork/safe-entry-example.json")["receipts"]
    safe = read(RESEARCH / "rangecall-fork/safe-example.json")["receipts"]
    rollback = read(RESEARCH / "rangecall-fork/safe-rollback.json")
    failed = rollback["rejection"]["signed"]
    assert failed["status"] == 0
    result = {
        "bid": entry["safe.bid"]["gasUsed"],
        "physical": entry["safe.twin.split"]["gasUsed"],
        "spot": entry["safe.entry.fullSpot"]["gasUsed"],
        "cashSpot": safe["safe.twin.cashSpot"]["gasUsed"],
        "failed": failed["gasUsed"],
    }
    assert result["bid"] + result["physical"] - result["spot"] == 689185
    return result


class Lot:
    def __init__(self, near, far):
        upper_ideal, self.upper = BASE["bounds"](near)
        lower_ideal, self.lower = BASE["bounds"](far)
        self.liquidity = WETH * Q96 // (upper_ideal - lower_ideal)
        self.base0 = self.liquidity * (self.upper - self.lower) // Q96
        self.cap = (
            self.base0 * Q96 // self.upper * Q96 // self.lower * (self.upper - self.lower) // self.upper
        )

    def strike(self, base):
        return ceil_div(ceil_div(base * Q96, self.upper) * Q96, self.upper)

    def exercise(self, sqrt, request):
        clipped = min(self.upper, max(self.lower, sqrt))
        remaining = self.liquidity * (clipped - self.lower) // Q96
        quote = self.liquidity * Q96 * (self.upper - clipped) // self.upper // clipped
        claim = min(self.cap, max(0, quote - self.strike(self.base0 - remaining)))
        physical = min(remaining, request)
        return physical, claim, self.strike(physical)


def first_attempt(records, day, row, baseline, lot, gas):
    by_block = {h: (low, int(sqrt)) for h, low, sqrt in records}
    late_decision = day["previous"]["block"]
    premium = D(baseline["premiumUSDC6"]) / USDC
    for h, (lowest, sqrt) in by_block.items():
        if h >= late_decision or lowest < row["far"]:
            break
        if sqrt >= lot.upper:
            continue
        assert lot.lower <= sqrt
        base, claim, strike = lot.exercise(sqrt, TARGET)
        if not base:
            continue
        gross = spot_cost(base, sqrt) + D(claim - strike) / USDC
        gas_hurdle = gas_cost(gas["bid"] + gas["physical"] - gas["spot"], sqrt)
        if gross < premium + gas_hurdle:
            continue
        # An observed in-range block implies any swap in its child is retained by inputs.py.
        child_low, child_sqrt = by_block.get(h + 1, (None, sqrt))
        actual_base, actual_claim, actual_strike = lot.exercise(child_sqrt, base)
        residual = TARGET - base
        failures = []
        if child_low is not None and child_low < row["far"]:
            failures.append("cap latched")
        if actual_base < base:
            failures.append("less physical")
        if actual_claim < claim:
            failures.append("less cash")
        if actual_strike > strike:
            failures.append("strike over cap")
        if spot_cap(residual, child_sqrt) > spot_cap(residual, sqrt):
            failures.append("top-up over cap")
        return {
            "signal": h,
            "attempt": h + 1,
            "signalSqrt": str(sqrt),
            "attemptSqrt": str(child_sqrt),
            "gasHurdleUSDC": gas_hurdle,
            "grossAtSignalUSDC": gross,
            "plannedBaseWei": base,
            "minimumCashUSDC6": claim,
            "maximumStrikeUSDC6": strike,
            "maximumMarginalSpotUSDC6": spot_cap(residual, sqrt),
            "failedGuards": failures,
            "quotedChildBaseWei": actual_base,
            "quotedChildCashUSDC6": actual_claim,
            "quotedChildStrikeUSDC6": actual_strike,
            "physicalWei": actual_base if not failures else 0,
            "cashUSDC6": actual_claim if not failures else 0,
            "strikeUSDC6": actual_strike if not failures else 0,
        }
    return None


def row_for(day, events, row, mark, gas):
    baseline = BASE["priced"](row, mark)[0]
    assert baseline["reserveBps"] == 20 and baseline["insideFittedBidCeiling"]
    lot = Lot(row["near"], row["far"])
    late_sqrt, bid_sqrt = (int(day[x]["sqrt"]) for x in ("late", "bid"))
    premium = D(baseline["premiumUSDC6"]) / USDC
    outcome = baseline["outcome"]
    if outcome == "exercise":
        assert lot.exercise(late_sqrt, TARGET) == (
            baseline["baseWei"],
            baseline["cashUSDC6"],
            baseline["strikeUSDC6"],
        )
    if outcome == "latch":
        assert lot.exercise(lot.lower, TARGET)[1] == baseline["cashUSDC6"]
    if events:
        assert day["bid"]["block"] < events[0][0] <= events[-1][0] <= day["late"]["block"]
        assert all(a[0] < b[0] for a, b in itertools.pairwise(events))
    early = first_attempt(events, day, row, baseline, lot, gas)
    success = early and not early["failedGuards"]
    h, sqrt = (
        (early["attempt"], int(early["attemptSqrt"])) if success else (day["late"]["block"], late_sqrt)
    )
    base, cash, strike = (
        tuple(early[k] for k in ("physicalWei", "cashUSDC6", "strikeUSDC6"))
        if success
        else tuple(baseline[k] for k in ("baseWei", "cashUSDC6", "strikeUSDC6"))
    )
    mode = "early" if success else outcome
    same, late, bid = (spot_cost(TARGET, price) for price in (sqrt, late_sqrt, bid_sqrt))
    spend = premium + D(strike - cash) / USDC + spot_cost(TARGET - base, sqrt)
    writer = D(baseline["premiumUSDC6"] + strike - cash) / USDC - spot_cost(base, sqrt)
    assert abs(same - spend + writer) < D("1e-70")
    assert abs((same - spend) + (late - same) - (late - spend)) < D("1e-70")
    if not success:
        assert spend == baseline["acquisitionUSDC"] or abs(spend - baseline["acquisitionUSDC"]) < D("1e-70")

    # Cash/spot and no-top-up costs have distinct calldata in production. Treat these as illustrations.
    def execute_gas(kind, price):
        units = (
            gas["physical"]
            if kind in ("exercise", "early")
            else gas["cashSpot"]
            if kind == "latch"
            else gas["spot"]
        )
        return gas_cost(units, price)

    chooser_gas = gas_cost(gas["bid"], bid_sqrt) + execute_gas(mode, sqrt)
    if early and not success:
        chooser_gas += gas_cost(gas["failed"], int(early["attemptSqrt"]))
    late_holder_gas = gas_cost(gas["bid"], bid_sqrt) + execute_gas(outcome, late_sqrt)
    return {
        "date": row["date"],
        "lateOutcome": outcome,
        "activeOutcome": mode,
        "earlierTouched": bool(any(record[1] < row["near"] for record in events)),
        "earlyAttempt": early,
        "executionBlock": h,
        "premiumUSDC6": baseline["premiumUSDC6"],
        "physicalWei": base,
        "cashUSDC6": cash,
        "strikeUSDC6": strike,
        "spotWei": TARGET - base,
        "spendUSDC": spend,
        "sameSpotUSDC": same,
        "lateSpotUSDC": late,
        "bidSpotUSDC": bid,
        "sameTimeSavingUSDC": same - spend,
        "timingSavingUSDC": late - same,
        "vsLateSpotUSDC": late - spend,
        "vsBidSpotUSDC": bid - spend,
        "vsLateHolderUSDC": baseline["acquisitionUSDC"] - spend,
        "writerVsMatchedUSDC": writer,
        "lateWriterVsMatchedUSDC": baseline["writerVsPlainUSDC"],
        "baselinePhysicalWei": baseline["baseWei"],
        "baselineCashUSDC6": baseline["cashUSDC6"],
        "baselineStrikeUSDC6": baseline["strikeUSDC6"],
        "referenceGasUSDC": chooser_gas,
        "withGasVsSameUSDC": same - spend + gas_cost(gas["spot"], sqrt) - chooser_gas,
        "withGasVsBidUSDC": bid - spend + gas_cost(gas["spot"], bid_sqrt) - chooser_gas,
        "withGasVsLateUSDC": late - spend + gas_cost(gas["spot"], late_sqrt) - chooser_gas,
        "withGasVsLateHolderUSDC": baseline["acquisitionUSDC"] - spend + late_holder_gas - chooser_gas,
    }


def summarize(rows):
    keys = (
        "sameTimeSavingUSDC",
        "timingSavingUSDC",
        "vsLateSpotUSDC",
        "vsBidSpotUSDC",
        "vsLateHolderUSDC",
        "writerVsMatchedUSDC",
        "lateWriterVsMatchedUSDC",
        "withGasVsSameUSDC",
        "withGasVsLateUSDC",
        "withGasVsBidUSDC",
        "withGasVsLateHolderUSDC",
    )
    return dict(
        offers=len(rows),
        signals=sum(r["earlyAttempt"] is not None for r in rows),
        outcomes=dict(Counter(r["activeOutcome"] for r in rows)),
        physicalWETH=D(sum(r["physicalWei"] for r in rows)) / WETH,
        oldPhysicalWETH=D(sum(r["baselinePhysicalWei"] for r in rows)) / WETH,
        physicalDates=sum(r["physicalWei"] > 0 for r in rows),
        fullDates=sum(r["physicalWei"] == TARGET for r in rows),
        oldPhysicalDates=sum(r["baselinePhysicalWei"] > 0 for r in rows),
        oldFullDates=sum(r["baselinePhysicalWei"] == TARGET for r in rows),
        **{k: sum(r[k] for r in rows) / len(rows) for k in keys},
    )


def evaluate():
    gas = signed_gas()
    market = read(RESEARCH / "rangecall-distance/market.json")["days"]
    marks = read(RESEARCH / "rangecall-reserve/marks.json")
    blocks = read(HERE / "blocks.json")
    assert len(market) == len(marks) == len(blocks) == len(BASE["offer_rows"]()) == 28
    rows = [
        row_for(day, blocks[row["date"]], row, mark, gas)
        for day, row, mark in zip(market, BASE["offer_rows"](), marks)
    ]
    return gas, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    gas, rows = evaluate()
    lapsed_touches = [r for r in rows if r["lateOutcome"] == "lapse" and r["earlierTouched"]]
    assert len(lapsed_touches) == 6
    segments = {
        "Nov05–18": rows[:14],
        "Nov19–Dec02": rows[14:],
        "All28": rows,
        "ExNov15": [r for r in rows if r["date"] != BASE["FIT"]],
        "SixLapsedTouches": lapsed_touches,
    }
    result = {name: summarize(group) for name, group in segments.items()}
    if args.json:
        print(json.dumps({"gas": gas, "groups": result, "days": rows}, indent=2, default=str))
    else:
        for name, s in result.items():
            print(
                f"{name}: {s['signals']} signals, {s['outcomes']}, {s['physicalWETH']:.6f} WETH, "
                f"buyer vs same spot {s['sameTimeSavingUSDC']:+.6f}, timing {s['timingSavingUSDC']:+.6f}, "
                f"vs old policy {s['vsLateHolderUSDC']:+.6f}, writer {s['writerVsMatchedUSDC']:+.6f} USDC/offer"
            )


if __name__ == "__main__":
    main()
