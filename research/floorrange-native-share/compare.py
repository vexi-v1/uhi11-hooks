"""Find integer-pip quotes that clear the writer and both downside-sensitive LP hurdles."""

import json
import runpy
from decimal import Decimal as D
from decimal import getcontext
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
R = HERE.parent
S = runpy.run_path(str(R / "floorrange-share/compare.py"))
getcontext().prec = 70
Q96, Q128, USDC, PIPS = 2**96, 2**128, D(10**6), 10**6
CASH = D(json.loads((R / "floorrange-cash/results.json").read_text())["cashShare"])
METER = json.loads((R / "v4-term-replay/atomic-writer-gas.json").read_text())
AUCTION = 265916


def term(o, side, notional=1000):
    if o["selected"] is None:
        return {
            "date": o["date"],
            "plain": D(notional),
            "cash": D(notional),
            "protection": D(0),
            "carry": D(0),
            "gas": D(0),
            "split": lambda p: (D(0), D(notional)),
        }
    sel = o["selected"]
    lot = int(sel["lot"])
    units = lambda a: [int(v) * lot // Q128 for v in a]
    price = D(Q96**2) / int(o["exitSqrt"]) ** 2

    def mark(tokens):
        return (tokens[0] + tokens[1] * price) / USDC

    raw_pre = o["preGrowthX128"]
    raw_post = o["postGrowthX128"][side]
    pre, post = units(raw_pre), units(raw_post)
    passive = units([int(a) + int(b) for a, b in zip(raw_pre, raw_post)])
    principal = mark(o["closingPrincipalRaw"])
    plain = principal + mark(passive)
    cover = (
        D(o["floorPayoutAtoms"]) / USDC - D(o["closingPrincipalRaw"][1]) * price / USDC
        if o["exercise"]
        else D(0)
    )
    assert cover >= 0

    def split(share):
        cut = [f * share // PIPS for f in post]
        # Single LP harvests accumulated pre-funding and post-funding fees on exercise/exit.
        retained = [(b * Q128 // lot + (a - w) * Q128 // lot) * lot // Q128 for b, a, w in zip(pre, post, cut)]
        return mark(cut), principal + cover + mark(retained)

    def gas(block, units):
        return (block[2] + block[3]) * units * (D(Q96) / int(block[4])) ** 2 / USDC

    path = "full_exercise" if o["exercise"] else "no_exercise"
    costs = gas(o["fundGas"], METER["guarded_funding"]["gas_used"]) + gas(
        o["closeGas"], METER["closes"][path]["combined"]["gas_used"]
    )
    if o["approvalGas"]:
        costs += gas(o["approvalGas"], METER["approval"]["gas_used"])
    assert o["fundingSharePips"] == AUCTION
    return {
        "date": o["date"],
        "plain": plain,
        "cash": D(notional) * CASH + (1 - CASH) * plain,
        "protection": cover,
        "carry": sel["escrowAtoms"] / USDC * D(".05") * o["escrowSeconds"] / (365 * 86400),
        "gas": costs,
        "split": split,
    }


def summary(rows, controls, tail_count=None):
    k = 3 * len(rows) // 14 if tail_count is None else tail_count
    assert 0 < k <= len(rows)

    def tail(vals):
        return mean(sorted(vals)[:k])

    plain_tail = tail(r["plain"] for r in controls)
    cash_tail = tail(r["cash"] for r in controls)

    def economics(p):
        values = [r["split"](p) for r in rows]
        net = mean(v[0] - r["protection"] - r["carry"] - r["gas"] for r, v in zip(rows, values))
        covered = tail(v[1] for v in values)
        return net, covered

    lo = S["leftmost"](lambda p: economics(p)[0] >= 0)
    free = S["leftmost"](lambda p: economics(p)[0] + mean(r["gas"] + r["carry"] for r in rows) >= 0)
    plain_hi = S["rightmost"](lambda p: economics(p)[1] >= plain_tail)
    cash_hi = S["rightmost"](lambda p: economics(p)[1] >= cash_tail)
    both = min(plain_hi, cash_hi) if plain_hi is not None and cash_hi is not None else None

    def at(p):
        if p is None:
            return None
        net, covered = economics(p)
        return {
            "sharePips": p,
            "writerNet": net,
            "coveredTail": covered,
            "gapPlain": covered - plain_tail,
            "gapCash": covered - cash_tail,
            "coveredMeanVsPlain": mean(r["split"](p)[1] - r["plain"] for r in rows),
        }

    full_fee = mean(r["split"](PIPS)[0] for r in rows)
    avg = lambda key: mean(r[key] for r in rows)
    return {
        "days": len(rows),
        "tailSize": k,
        "plainTail": plain_tail,
        "cashTail": cash_tail,
        "postFeeMean": full_fee,
        "protectionMean": avg("protection"),
        "carryMean": avg("carry"),
        "gasMean": avg("gas"),
        "writerSharePctBeforeTokenRounding": 100 * (avg("protection") + avg("carry") + avg("gas")) / full_fee,
        "writerMinimumPips": lo,
        "lpPlainMaxPips": plain_hi,
        "lpCashMaxPips": cash_hi,
        "writerZeroCostFloorPips": free,
        "allowedIfWriterCostsZero": S["interval"](free, both),
        "allowedPips": S["interval"](lo, both),
        "againstPlainOnly": S["interval"](lo, plain_hi),
        "atDutch": at(AUCTION),
        "atWriter": at(lo),
        "atMaxLP": at(both),
        "atCap": at(500000),
        "atZero": at(0),
    }


def result(obs):
    by = [[term(o, side) for o in obs] for side in (0, 1)]
    out = {}
    for label, part in [("first14", slice(0, 14)), ("last14", slice(14, 28)), ("all28", slice(0, 28))]:
        low, high = [r[part] for r in by]
        out[label] = {"low": summary(low, low), "high": summary(high, high)}
        # Bounds for *any* fee path between the endpoints, allowing favorable correlations.
        best = summary(high, low)
        out[label]["optimisticAcrossEndpoints"] = {
            k: best[k] for k in ("writerMinimumPips", "lpPlainMaxPips", "lpCashMaxPips", "allowedPips")
        }
    daily = []
    for o, a, b in zip(obs, *by):
        row = {
            "date": o["date"],
            "exercise": o.get("exercise"),
            "protection": a["protection"],
            "carry": a["carry"],
            "gas": a["gas"],
        }
        row["bounds"] = []
        for r in [a, b]:
            fee, wealth = r["split"](AUCTION)
            row["bounds"].append(
                {
                    "writerFee": fee,
                    "writerNet": fee - r["protection"] - r["carry"] - r["gas"],
                    "plain": r["plain"],
                    "cash": r["cash"],
                    "covered": wealth,
                    "coveredMinusPlain": wealth - r["plain"],
                }
            )
        daily.append(row)
    return {"dutchPips": AUCTION, "cashShare": str(CASH), "periods": out, "daily": daily}


if __name__ == "__main__":
    data = json.loads((HERE / "observations.json").read_text())
    print(json.dumps(result(data), default=lambda x: format(x, ".9f"), indent=2))
