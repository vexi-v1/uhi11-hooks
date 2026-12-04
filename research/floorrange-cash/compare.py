#!/usr/bin/env python3
"""Evaluate a cash sleeve on matched daily FloorRange positions, trained only on the first fortnight."""

import argparse
import json
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path
from statistics import mean

BASE = D(1000)
SHARE = D("0.265")
SIDES = ("low", "high")
STRATEGIES = ("covered", "plain", "plainCash")
ZERO = D(0)


def read(path):
    return json.loads(path.read_text(), parse_float=D)


def load_rows(repo, pre):
    pre = {r["day"]: r for r in pre}
    rows = [
        r["floor"] for r in read(repo / "research/v4-holdout/results.json")["daily"]
    ]
    rows.extend(read(repo / "research/v4-term-replay/results.json")["daily"])
    expected = [str(date(2026, 11, 5) + timedelta(days=i)) for i in range(28)]
    assert [r["day"] for r in rows] == expected and sorted(pre) == expected
    for row in rows:
        before = pre[row["day"]]
        assert ZERO <= before["preFeeLowBp"] <= before["preFeeHighBp"]
        assert [
            before[k] for k in ("openBlock", "fundingBeforeBlock", "exitBlock")
        ] == [row[k] for k in ("opening", "funded", "exit")]
        assert abs(
            before["fundingDepthUSDC"] - row["active_liquidity_equivalent_usdc"]
        ) < D("1e-8")
        row["before"] = before
    return rows


def portfolios(term, cash_share, pre_at_open=False):
    amount = term["matched_principal_per_1000"]
    depth = term["active_liquidity_equivalent_usdc"]
    dilution = depth / (depth + BASE)
    protection = BASE * term["protection_bp"] / 10000
    by_bound = {}
    for bound in SIDES:
        pre_depth = term["before"]["openingDepthUSDC"] if pre_at_open else depth
        before_funding_fees = (
            BASE
            * term["before"]["preFee" + bound.title() + "Bp"]
            * pre_depth
            / (pre_depth + BASE)
            / 10000
        )
        after_funding_fees = BASE * term["fees_" + bound + "_bp"] * dilution / 10000
        fees = before_funding_fees + after_funding_fees
        writer_fee = after_funding_fees * SHARE
        plain = amount + fees
        covered = plain + protection - writer_fee
        cash = BASE * cash_share + (1 - cash_share) * plain
        by_bound[bound] = {
            "plain": plain,
            "covered": covered,
            "plainCash": cash,
            "plainFee": fees,
            "coveredFee": fees - writer_fee,
            "cashFee": (1 - cash_share) * fees,
            "writerFee": writer_fee,
            "preFee": before_funding_fees,
            "postFee": after_funding_fees,
            "protection": protection,
        }
        assert abs((cash - plain) - cash_share * (BASE - plain)) < D("1e-20")
        assert abs((covered - plain) - (protection - writer_fee)) < D("1e-20")
    return {
        "day": term["day"],
        "up": term["marked_eth_exit"] > term["marked_eth_open"],
        "exercise": term["trigger"],
        **by_bound,
    }


def metrics(p, tag, bound):
    ordered = sorted(p, key=lambda row: row[bound][tag])
    tail = ordered[:3]
    return {
        "mean": mean(r[bound][tag] for r in p),
        "worst": tail[0][bound][tag],
        "worstDay": tail[0]["day"],
        "worstThreeMean": mean(r[bound][tag] for r in tail),
        "worstThreeDays": [r["day"] for r in tail],
    }


def fit(rows):
    portfolio = [portfolios(r, ZERO) for r in rows]
    plain = metrics(portfolio, "plain", "low")["worstThreeMean"]
    target = metrics(portfolio, "covered", "low")["worstThreeMean"]
    if plain >= target:
        return ZERO
    if plain >= BASE or target > BASE:
        raise ValueError("A cash sleeve cannot reach the training target")
    return (target - plain) / (BASE - plain)


def summary(p):
    out = {}
    for bound in SIDES:
        d = {tag: metrics(p, tag, bound) for tag in STRATEGIES}
        up = [r for r in p if r["up"]]
        for tag in STRATEGIES:
            d[tag]["upDayMeanValue"] = mean(r[bound][tag] for r in up) if up else None
            d[tag]["realizedWinCountVsPlain"] = sum(
                r[bound][tag] > r[bound]["plain"] for r in p
            )
        d["WETHUpDays"] = [r["day"] for r in up]
        d["meanFees"] = {
            k: mean(r[bound][k] for r in p)
            for k in (
                "plainFee",
                "coveredFee",
                "cashFee",
                "writerFee",
                "preFee",
                "postFee",
            )
        }
        d["cashVsCoveredWins"] = sum(
            r[bound]["plainCash"] > r[bound]["covered"] for r in p
        )
        d["upDaysCashDragVsPlain"] = mean(
            r[bound]["plain"] - r[bound]["plainCash"] for r in up
        )
        d["upDaysCoveredDragVsPlain"] = mean(
            r[bound]["plain"] - r[bound]["covered"] for r in up
        )
        d["upDaysCashDragVsCovered"] = mean(
            r[bound]["covered"] - r[bound]["plainCash"] for r in up
        )
        d["worstCashDeficitVsCovered"] = min(
            (r[bound]["plainCash"] - r[bound]["covered"], r["day"]) for r in p
        )
        d["exerciseDates"] = {
            r["day"]: {tag: r[bound][tag] for tag in STRATEGIES}
            for r in p
            if r["exercise"]
        }
        out[bound] = d
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    p.add_argument(
        "--pre-fees", type=Path, default=Path(__file__).with_name("prefees.json")
    )
    p.add_argument("--json", action="store_true")
    args = p.parse_args()
    rows = load_rows(args.repo, read(args.pre_fees))
    cash_share = fit(rows[:14])
    all_p = [portfolios(r, cash_share) for r in rows]
    if cash_share > 0:
        cash_tail = metrics(all_p[:14], "plainCash", "low")["worstThreeMean"]
        covered_tail = metrics(all_p[:14], "covered", "low")["worstThreeMean"]
        assert abs(cash_tail - covered_tail) < D("1e-20")
    totals = {
        w: summary(x) for w, x in [("training", all_p[:14]), ("validation", all_p[14:])]
    }
    alternative = [portfolios(r, cash_share, pre_at_open=True) for r in rows]
    sensitivity = {
        w: summary(x)
        for w, x in [("training", alternative[:14]), ("validation", alternative[14:])]
    }
    result = {
        "cashShare": cash_share,
        "openingUSDC": BASE,
        "summary": totals,
        "daily": all_p,
        "openingDepthForPreFundingAtLockedCashShare": sensitivity,
    }
    if args.json:
        print(json.dumps(result, indent=2, default=str))
        return
    print(
        f"Cash sleeve: {100 * cash_share:.6f}% ({BASE * cash_share:.6f} USDC); portfolio deploys {BASE * (1 - cash_share):.6f} USDC."
    )
    for name, bds in totals.items():
        print(name)
        for tag in STRATEGIES:
            print(
                tag,
                {
                    metric: [f"{bds[b][tag][metric]:.6f}" for b in SIDES]
                    for metric in ("mean", "worst", "worstThreeMean", "upDayMeanValue")
                },
            )
        for metric in (
            "upDaysCashDragVsPlain",
            "upDaysCashDragVsCovered",
            "upDaysCoveredDragVsPlain",
            "cashVsCoveredWins",
        ):
            print(metric, [bds[b][metric] for b in SIDES])
        print("exercise", [x for x in bds["low"]["exerciseDates"]])
        print("WETH up", len(bds["low"]["WETHUpDays"]))


if __name__ == "__main__":
    main()
