#!/usr/bin/env python3
"""Find the full fee-share interval for a writer and a downside-focused LP on the frozen 28 terms."""

import json
import subprocess
import sys
from decimal import Decimal as D, getcontext
from pathlib import Path
from statistics import mean

getcontext().prec = 45
HERE = Path(__file__).resolve().parent
STUDIES = HERE.parent
PIPS = 1_000_000
CAP = 500_000
BASELINE = 265_000


def load():
    portfolio = json.loads((STUDIES / "floorrange-cash/results.json").read_text())
    entry = json.loads(
        subprocess.check_output(
            [sys.executable, str(STUDIES / "floorrange-entry/replay.py"), "--json"]
        ),
        parse_float=D,
    )
    cash_share = D(portfolio["cashShare"])
    assert abs(cash_share - D("0.03414368")) < D("0.00000001")
    data = {"low": [], "high": []}
    for cash, writer in zip(portfolio["daily"], entry["daily"]):
        assert cash["day"] == writer["day"] and writer["fills"]["all"]
        for i, (side, rows) in enumerate(data.items()):
            p = {key: D(v) for key, v in cash[side].items()}
            assert abs(p["writerFee"] - writer["writerFeeUSDC"][i]) < D("1e-10")
            assert abs(p["protection"] - writer["grossLPProtectionUSDC"]) < D("1e-10")
            assert abs(p["plainCash"] - (1000 * cash_share + (1 - cash_share) * p["plain"])) < D(
                "1e-20"
            )
            assert abs(
                p["plain"] + p["protection"] - p["postFee"] * BASELINE / PIPS - p["covered"]
            ) < D("1e-20")
            assert p["postFee"] > 0
            costs = (
                writer["carryUSDC"] + writer["fundAndCloseGasUSDC"] + writer["standingApprovalUSDC"]
            )
            rows.append(
                dict(
                    day=cash["day"],
                    plain=p["plain"],
                    cash=p["plainCash"],
                    cover=p["protection"],
                    fee=p["postFee"],
                    costs=costs,
                )
            )
    assert len(entry["daily"]) == len(portfolio["daily"]) == 28
    return data, portfolio, entry


def leftmost(predicate):
    """First passing integer pip, or None if no contract-permitted share passes."""
    if not predicate(CAP):
        return None
    lo, hi = -1, CAP
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if predicate(mid):
            hi = mid
        else:
            lo = mid
    assert predicate(hi) and (hi == 0 or not predicate(hi - 1))
    return hi


def rightmost(predicate):
    reverse = leftmost(lambda value: predicate(CAP - value))
    return None if reverse is None else CAP - reverse


def interval(lower, upper):
    return [lower, upper] if lower is not None and upper is not None and lower <= upper else None


def intersect(ranges):
    if not all(ranges):
        return None
    return interval(max(a for a, _ in ranges), min(b for _, b in ranges))


def money(value):
    return format(value, ".9f")


def analyze(rows, compare_rows=None):
    k = len(rows) * 3 // 14

    def bottom(values):
        return mean(sorted(values)[:k])

    controls = rows if compare_rows is None else compare_rows
    assert [r["day"] for r in controls] == [r["day"] for r in rows]
    plain_tail = bottom(r["plain"] for r in controls)
    cash_tail = bottom(r["cash"] for r in controls)
    fee = mean(r["fee"] for r in rows)
    transfer = mean(r["cover"] for r in rows)
    costs = mean(r["costs"] for r in rows)

    def tail(share):
        return bottom(r["plain"] + r["cover"] - r["fee"] * share / PIPS for r in rows)

    def writer(share):
        return fee * share / PIPS - transfer - costs

    lo = leftmost(lambda share: writer(share) >= 0)
    free_lo = leftmost(lambda share: fee * share / PIPS >= transfer)
    plain_hi = rightmost(lambda share: tail(share) >= plain_tail)
    cash_hi = rightmost(lambda share: tail(share) >= cash_tail)
    allowed_lp = min(plain_hi, cash_hi) if plain_hi is not None and cash_hi is not None else None

    def at(share):
        payout = fee * share / PIPS
        covered_tail = tail(share)
        return dict(
            sharePips=share,
            writerAfterCost=money(writer(share)),
            coveredMeanMinusPlain=money(transfer - payout),
            coveredTailMinusPlain=money(covered_tail - plain_tail),
            coveredTailMinusCash=money(covered_tail - cash_tail),
            coveredTail=money(covered_tail),
        )

    return dict(
        terms=len(rows),
        tailCount=k,
        feePotMeanUSDC=money(fee),
        protectionMeanUSDC=money(transfer),
        carryAndGasMeanUSDC=money(costs),
        writerRequiredPct=money(100 * (transfer + costs) / fee),
        writerFloorPips=lo,
        writerZeroCostFloorPips=free_lo,
        lpPlainCeilingPips=plain_hi,
        lpCashCeilingPips=cash_hi,
        jointAllowedPips=interval(lo, allowed_lp),
        jointAllowedIfWriterCostZeroPips=interval(free_lo, allowed_lp),
        jointAllowedAgainstPlainOnly=interval(lo, plain_hi),
        plainTail=money(plain_tail),
        cashTail=money(cash_tail),
        atZero=at(0),
        atPublishedShare=at(BASELINE),
        atCap=at(CAP),
        atWriterFloor=(at(lo) if lo is not None else None),
        atLPCeiling=(at(allowed_lp) if allowed_lp is not None else None),
    )


def main():
    rows, original, entry = load()
    groups = {"early": slice(0, 14), "late": slice(14, 28), "pooled": slice(0, 28)}
    out = {
        name: {side: analyze(x[selection]) for side, x in rows.items()}
        for name, selection in groups.items()
    }
    for window, old, label in [
        ("early", "training", "Nov 5–18"),
        ("late", "validation", "Nov 19–Dec 2"),
    ]:
        for i, side in enumerate(("low", "high")):
            record = out[window][side]
            reference = original["summary"][old][side]
            assert abs(
                D(record["atPublishedShare"]["coveredTail"])
                - D(reference["covered"]["worstThreeMean"])
            ) < D("1e-8")
            assert abs(D(record["cashTail"]) - D(reference["plainCash"]["worstThreeMean"])) < D(
                "1e-8"
            )
            assert abs(
                D(record["atPublishedShare"]["writerAfterCost"])
                - entry["summary"][label]["all"]["perFillUSDC"]["writerNet"][i]
            ) < D("1e-8")
    results = dict(capPips=CAP, pipsPerUnit=PIPS, cashSleeve=original["cashShare"], windows=out)
    results["jointAtBothFeeEndpoints"] = {
        name: intersect([v["low"]["jointAllowedPips"], v["high"]["jointAllowedPips"]])
        for name, v in out.items()
    }
    results["acceptedInBothSeparateFortnights"] = {
        side: intersect([out[n][side]["jointAllowedPips"] for n in ("early", "late")])
        for side in rows
    }
    # Upper fee endpoints maximize covered LP wealth and writer revenue on every day.
    # Lower control wealth supplies an upper bound on the LP advantage under any in-range fees.
    favorable = {}
    for name, g in groups.items():
        upper = analyze(rows["high"][g], rows["low"][g])
        favorable[name] = {
            k: upper[k]
            for k in (
                "writerFloorPips",
                "lpCashCeilingPips",
                "jointAllowedPips",
                "jointAllowedIfWriterCostZeroPips",
            )
        }
    results["optimisticIndependentFeeEndpoints"] = favorable
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
