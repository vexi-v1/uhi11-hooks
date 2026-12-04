"""Value physical first-touch and elective settlement in native units at the identical daily close."""

import argparse
import gzip
import json
import runpy
from decimal import Decimal as D
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
R = HERE.parent
O = runpy.run_path(str(R / "v4-october/floor/compare.py"))
BASE, A, M = O["BASE"], O["A"], O["METER"]
Q, UNIT, Q128 = 2**96, 10**6, 2**128


def local_exercise():
    r = json.loads((R.parent / "demo/floorrange/example-receipt.json").read_text())
    (tx,) = [x for x in r["selectedReceipts"] if x["transactionHash"] == r["exercise"]["hash"]]
    return int(tx["gasUsed"], 16)


def mark(pair, sqrt):
    return (pair[0] + D(pair[1]) * Q**2 / int(sqrt) ** 2) / UNIT


def gas(rate, units):
    return mark([0, units * (rate["base"] + rate["tip"])], rate["sqrt"])


def value(o, policy, side):
    x = o.get(policy) or o["ordinary"]
    lot = int(o["lot"])
    fee = lambda v: [g * lot // Q128 for g in v]
    common = o["ordinary"]["mark"]
    spare = 1000 - mark(o["openPaid"], o["openSqrt"])
    pre, post = o["pre"][side], x["post"][side]
    ordinary_fee = fee([g + h for g, h in zip(pre, post)])
    pre, post = fee(pre), fee(post)
    basis = mark(x["principal"], common) + spare
    ordinary = basis + mark(ordinary_fee, common)
    put = x["principal"][1] if x["exercise"] else 0
    paid = x["floorPaid"]
    transfer = [paid, -put]

    def split_tokens(p):
        writer = [v * p // UNIT for v in post]
        lp = [(a * Q128 // lot + (b - w) * Q128 // lot) * lot // Q128 for a, b, w in zip(pre, post, writer)]
        return writer, lp

    def split(p):
        w, lp = split_tokens(p)
        return mark(w, common), basis + mark(transfer, common) + mark(lp, common)

    w, lp = split_tokens(o["share"])
    w_fee, covered = split(o["share"])
    claim = x["claimIndex"]
    fund = o["fundIndex"]
    carry = A["carry"](dict(date=o["date"], escrowUSDC=o["escrowUSDC"], funding=fund, exit=claim))
    path = "full_exercise" if x["exercise"] else "no_exercise"
    g = gas(o["fundGas"], M["guarded_funding"]["gas_used"]) + gas(
        x["claimGas"], M["closes"][path]["combined"]["gas_used"]
    )
    if o["approvalGas"]:
        g += gas(o["approvalGas"], M["approval"]["gas_used"])
    same_time = mark(transfer, x["mark"])
    assert same_time >= 0
    cost = D(carry["aaveHigh"]) / UNIT
    gross = w_fee - mark(transfer, common)
    return dict(
        date=o["date"],
        plain=ordinary,
        cash=1000 * BASE["CASH"] + (1 - BASE["CASH"]) * ordinary,
        protection=mark(transfer, common),
        split=split,
        gas=g,
        carry=cost,
        covered=covered,
        writerGross=gross,
        writerNet=gross - g - cost,
        flat5=D(o["escrowUSDC"])
        / UNIT
        * D(".05")
        * (claim["timestamp"] - fund["timestamp"])
        / (365 * 86400),
        aaveLow=D(carry["aaveLow"]) / UNIT,
        aaveHigh=cost,
        claimBlock=claim["block"],
        exercise=x["exercise"],
        paidUSDC=paid,
        acquiredWETH=put,
        escrowReturnedUSDC=o["escrowUSDC"] - paid,
        writerFeeTokens=w,
        lpFeeTokens=lp,
        plainFeeTokens=ordinary_fee,
        plainPrincipalTokens=x["principal"],
        coveredPrincipalTokens=[x["principal"][0] + paid, x["principal"][1] - put],
        writerPrincipalPnLAtTouch=-same_time,
        writerPrincipalPnLAtDayClose=-mark(transfer, common),
        coveredMinusMatchedPlainAtTouch=mark(
            [paid + lp[0] - ordinary_fee[0], -put + lp[1] - ordinary_fee[1]], x["mark"]
        ),
        triggerGasUnitUSDC=gas(o["triggerGas"], 1) if o["touch"] else D(0),
    )


def analysis(rows, controls):
    result = BASE["summary"](rows, controls)
    both = (
        min(result["lpPlainMaxPips"], result["lpCashMaxPips"])
        if None not in (result["lpPlainMaxPips"], result["lpCashMaxPips"])
        else None
    )
    triggers = sum(r["exercise"] for r in rows)
    budget = None
    if both is not None and triggers:
        total = sum(r["split"](both)[0] - r["protection"] - r["gas"] - r["carry"] for r in rows)
        unit_cost = sum(r["triggerGasUnitUSDC"] for r in rows)
        budget = dict(
            sharePips=both,
            netUSDCPerTrigger=total / triggers,
            maxReimbursableEqualGasUnits=int(total // unit_cost) if total >= 0 and unit_cost else None,
        )
    return dict(
        writerMin=result["writerMinimumPips"],
        lpPlainMax=result["lpPlainMaxPips"],
        lpCashMax=result["lpCashMaxPips"],
        joint=result["allowedPips"],
        jointAgainstPlainOnly=result["againstPlainOnly"],
        jointIfAllCostsZero=result["allowedIfWriterCostsZero"],
        writerBudgetAtHighestLPShare=budget,
        coveredTailMinusCashAtZero=result["atZero"]["gapCash"],
    )


def summaries(block, days):
    n = len(days)
    k = n * 3 // 14
    tail = lambda values: mean(sorted(values)[:k])
    out = {}
    for side in (0, 1):
        rows = block[side]
        plain = rows["ordinary"]
        result = {}
        for name in ("elective", "automatic"):
            r = rows[name]
            result[name] = dict(
                exercises=sum(e["exercise"] for e in r),
                meanFloorUSDC=mean(D(e["paidUSDC"]) / UNIT for e in r),
                gasMeanUSDC=mean(e["gas"] for e in r),
                aaveMeanUSDC=mean(e["carry"] for e in r),
                writerNetMeanUSDC=mean(e["writerNet"] for e in r),
                writerNetIdleMeanUSDC=mean(e["writerGross"] - e["gas"] for e in r),
                writerNetFlat5MeanUSDC=mean(e["writerGross"] - e["gas"] - e["flat5"] for e in r),
                coveredMinusHoldMeanUSDC=mean(x["covered"] - y["plain"] for x, y in zip(r, plain)),
                coveredMinusHoldTailUSDC=tail(e["covered"] for e in r) - tail(e["plain"] for e in plain),
                coveredMinusCashTailUSDC=tail(e["covered"] for e in r) - tail(e["cash"] for e in plain),
                coveredMinusSameExitPlainMeanUSDC=mean(x["covered"] - x["plain"] for x in r),
                thresholds={
                    key: analysis([dict(e, carry=e[key]) for e in r], plain)
                    for key in ("aaveHigh", "aaveLow", "flat5")
                },
                thresholdIdle=analysis([dict(e, carry=D(0)) for e in r], plain),
                controlsAtOwnExitAndCash=analysis(r, r),
            )
        a, c = rows["automatic"], rows["elective"]
        touched = sum(bool(d["touch"]) for d in days)
        incremental = sum(
            (x["covered"] + x["writerNet"]) - (y["covered"] + y["writerNet"]) for x, y in zip(a, c)
        )
        result["autoMinusCurrentAtAuction"] = dict(
            writerMeanUSDC=mean(x["writerNet"] - y["writerNet"] for x, y in zip(a, c)),
            lpMeanUSDC=mean(x["covered"] - y["covered"] for x, y in zip(a, c)),
            lpTailUSDC=tail(x["covered"] for x in a) - tail(y["covered"] for y in c),
            aggregateMeanUSDC=incremental / n,
            aggregatePerTouchedTermBeforeNewGasUSDC=incremental / touched if touched else None,
            eligibleAddedGasUnitsBeforeAggregateGainVanishes=int(
                incremental // sum(r["triggerGasUnitUSDC"] for r in a)
            )
            if incremental > 0 and touched
            else None,
        )
        out[("low", "high")[side]] = result
    # Unchanged dates have exactly zero incremental P&L. On changed dates,
    # enclose unknown mixed fee paths by crossing the two policies' endpoints.
    bounds = {}
    for label, auto, cur in (("lower", 0, 1), ("upper", 1, 0)):
        a, c = block[auto]["automatic"], block[cur]["elective"]
        bounds[label] = {
            key: sum(x[key] - y[key] for x, y, d in zip(a, c, days) if d["touch"]) / n
            for key in ("writerNet", "covered")
        }
        bounds[label]["coveredTail"] = tail(x["covered"] for x in a) - tail(y["covered"] for y in c)
    out["autoMinusCurrentConservativeBoundsUSDC"] = bounds
    out["optimisticCrossedEndpoints"] = {
        name: analysis(block[1][name], block[0]["ordinary"]) for name in ("elective", "automatic")
    }
    return out


def run(data):
    sets = [(d["start"], d["digest"], d["rows"]) for d in data]
    days = sum((s[2] for s in sets), [])
    assert len(days) == 56 and days[0]["date"] == "2026-10-08" and days[-1]["date"] == "2026-12-02"
    # Reconcile the digest and original elective/expiry decisions to both published cohorts.
    october = json.loads(gzip.decompress((R / "v4-october/floor/observations.json.gz").read_bytes()))
    holdout = json.loads((R / "v4-holdout/results.json").read_text())
    original = json.loads((R / "v4-term-replay/results.json").read_text())
    assert [s[1] for s in sets] == [
        october["orderedEventDigest"],
        holdout["eventDigest"],
        original["event_digest"],
    ]
    assert len(october["days"]) == 28 and len(holdout["daily"]) == len(original["daily"]) == 14
    for s, old in zip(days[:28], october["days"]):
        assert s["date"] == old["date"] and s["escrowUSDC"] == old["escrowUSDC"]
        assert s["pre"] == old["preFeeBounds"][:2] and s["ordinary"]["post"] == old["postFeeBounds"][:2]
    for s, old in zip(days[28:], [r["floor"] for r in holdout["daily"]] + original["daily"]):
        assert s["date"] == old["day"] and s["funding"]["block"] == old["funded"] + 1
        assert (s["elective"] or s["ordinary"])["exit"]["block"] == old["exit"] and bool(
            s["elective"]
        ) == old["trigger"]
    rows = [
        {p: [value(o, p, i) for o in days] for p in ("ordinary", "elective", "automatic")} for i in (0, 1)
    ]
    daily = []
    for i, o in enumerate(days):
        r = {
            "date": o["date"],
            "touch": o["touch"],
            "share": o["share"],
            "dayEndUSDCperWETH": mark([0, 10**18], o["ordinary"]["mark"]),
        }
        if o["touch"]:
            r.update(
                touchUSDCperWETH=mark([0, 10**18], o["automatic"]["mark"]),
                floorUSDCperWETH=D(o["floorX96"]) * 10**12 / Q,
                triggerGasSensitivityAtLocalExerciseUnitsUSDC=gas(o["triggerGas"], local_exercise()),
                electiveSignedExerciseGasSensitivitySavedUSDC=gas(
                    o["electiveExerciseGas"], local_exercise()
                )
                if o["elective"]
                else D(0),
            )
        for s, v in enumerate(rows):
            r[("low", "high")[s]] = {
                p: {
                    k: x
                    for k, x in v[p][i].items()
                    if k
                    not in (
                        "date",
                        "split",
                        "cash",
                        "triggerGasUnitUSDC",
                        "exercise",
                        "aaveLow",
                        "aaveHigh",
                    )
                }
                for p in ("automatic", "elective")
            }
            r[("low", "high")[s]]["ordinaryHeldToClose"] = v["ordinary"][i]["plain"]
        daily.append(r)
    periods = {}
    for k, a, b in [
        ("octFirst14", 0, 14),
        ("octLast14", 14, 28),
        ("octAll28", 0, 28),
        ("novFirst14", 28, 42),
        ("novLast14", 42, 56),
        ("novAll28", 28, 56),
    ]:
        periods[k] = summaries([{p: v[a:b] for p, v in side.items()} for side in rows], days[a:b])
    return dict(
        assumedAdditionalTriggerGas=0,
        localSingleLPExerciseGasSensitivity=local_exercise(),
        windows=periods,
        days=daily,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("observations", nargs="?", type=Path, default=HERE / "observations.json.gz")
    path = p.parse_args().observations
    data = json.loads(gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes())
    print(json.dumps(run(data), indent=2, default=lambda x: format(x, ".9f")))
