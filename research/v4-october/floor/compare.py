"""Price both parties' original fixed October terms and exhaust the permitted fee shares offline."""

import argparse
import gzip
import json
import runpy
from decimal import Decimal as D
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
R = HERE.parents[1]
BASE = runpy.run_path(str(R / "floorrange-native-share/compare.py"))
A = runpy.run_path(str(R / "floorrange-native-share/aave/compare.py"))
Q, Q128, UNIT = 2**96, 2**128, 10**6
METER = BASE["METER"]


def term(o, endpoint):
    lot, close, opening = int(o["liquidity"]), int(o["exitSqrt"]), int(o["openSqrt"])

    def mark(pair, sqrt=close):
        return (pair[0] + D(pair[1]) * Q**2 / sqrt**2) / UNIT

    spare = 1000 - mark(o["openPaid"], opening)
    assert 0 <= spare < D("0.000002")
    funded, exit_at = o["fundingIndex"], o["exitIndex"]
    assert o["funding"]["hash"] == funded["hash"]
    if o["exercise"]:
        assert exit_at["hash"] == o["exit"]["hash"]
    else:
        assert exit_at["hash"] == o["closeGas"]["hash"]
    carry = A["carry"](dict(date=o["date"], escrowUSDC=o["escrowUSDC"], funding=funded, exit=exit_at))
    flat = D(o["escrowUSDC"]) / UNIT * D(".05") * o["contractualSeconds"] / (365 * 86400)
    principal = mark(o["exitPrincipal"]) + spare
    protection = mark([o["floorPaidUSDC"], -o["exitPrincipal"][1]]) if o["exercise"] else D(0)
    assert protection >= 0
    pre, post = (o[k][endpoint] for k in ("preFeeBounds", "postFeeBounds"))
    fee = lambda growth: [g * lot // Q128 for g in growth]
    plain = principal + mark(fee([a + b for a, b in zip(pre, post)]))
    pre, post = fee(pre), fee(post)

    def split(p):
        writer = [v * p // UNIT for v in post]
        retained = [
            (a * Q128 // lot + (b - w) * Q128 // lot) * lot // Q128 for a, b, w in zip(pre, post, writer)
        ]
        return mark(writer), principal + protection + mark(retained)

    def gas(rate, units):
        return mark([0, units * (rate["base"] + rate["tip"])], int(rate["sqrt"]))

    path = "full_exercise" if o["exercise"] else "no_exercise"
    costs = dict(
        funding=gas(o["fundGas"], METER["guarded_funding"]["gas_used"]),
        settlement=gas(o["closeGas"], METER["closes"][path]["combined"]["gas_used"]),
        approval=gas(o["approvalGas"], METER["approval"]["gas_used"]) if o["approvalGas"] else D(0),
    )
    return dict(
        date=o["date"],
        exercise=o["exercise"],
        share=o["sharePips"],
        openingDustUSDC=spare,
        preFees=pre,
        postFees=post,
        plain=plain,
        cash=1000 * BASE["CASH"] + (1 - BASE["CASH"]) * plain,
        split=split,
        protection=protection,
        flat5=flat,
        gasParts=costs,
        gas=sum(costs.values()),
        idle=D(0),
        aaveLow=D(carry["aaveLow"]) / UNIT,
        aaveHigh=D(carry["aaveHigh"]) / UNIT,
        aaveAPR=carry["indexSimpleAPRPercent"],
    )


def at_offers(rows, rate):
    writer, lp, fees = [], [], []
    for r in rows:
        w, covered = r["split"](r["share"] if rate is None else rate)
        fees.append(w)
        writer.append(w - r["protection"])
        lp.append(covered)
    k = 3 * len(rows) // 14
    tail = lambda a: mean(sorted(a)[:k])
    plain = [r["plain"] for r in rows]
    return dict(
        writerFeeMean=mean(fees),
        protectionMean=mean(r["protection"] for r in rows),
        writerGrossMean=mean(writer),
        writerNetMeans={
            kind: mean(w - r[kind] - r["gas"] for w, r in zip(writer, rows))
            for kind in ("idle", "flat5", "aaveLow", "aaveHigh")
        },
        plainMean=mean(plain),
        coveredMean=mean(lp),
        coveredMinusPlainMean=mean(lp) - mean(plain),
        coveredMinusPlainTail=tail(lp) - tail(plain),
        coveredMinusCashTail=tail(lp) - tail([r["cash"] for r in rows]),
        positiveWriterDatesAaveGas=sum(w > r["aaveHigh"] + r["gas"] for w, r in zip(writer, rows)),
        positiveLPVsPlainDates=sum(x > y for x, y in zip(lp, plain)),
    )


def constraints(rows, controls, carry, gas=True):
    terms = [dict(r, carry=r[carry], gas=r["gas"] if gas else D(0)) for r in rows]
    out = BASE["summary"](terms, controls)
    return {
        k: out[k]
        for k in (
            "writerMinimumPips",
            "writerSharePctBeforeTokenRounding",
            "lpPlainMaxPips",
            "lpCashMaxPips",
            "allowedPips",
            "againstPlainOnly",
            "allowedIfWriterCostsZero",
            "postFeeMean",
            "atCap",
            "atZero",
            "plainTail",
            "cashTail",
        )
    }


def result(data):
    obs = data["days"]
    assert len(obs) == 28 and obs[0]["date"] == "2026-10-08" and obs[-1]["date"] == "2026-11-04"
    by = [[term(x, side) for x in obs] for side in (0, 1)]
    periods = {}
    for name, clip in [("first14", slice(0, 14)), ("last14", slice(14, 28)), ("all28", slice(28))]:
        win = {}
        low, high = [x[clip] for x in by]
        for side, rows, ctrl in [
            ("lowFees", low, low),
            ("highFees", high, high),
            ("optimisticCrossedFees", high, low),
        ]:
            if side == "optimisticCrossedFees":
                win[side] = {
                    k: constraints(rows, ctrl, k)["allowedPips"] for k in ("flat5", "aaveLow", "aaveHigh")
                }
                optimistic = constraints(rows, ctrl, "idle", False)
                win[side]["jointIfAllCostsZero"] = optimistic["allowedPips"]
                win[side]["costFreeCoveredTailMinusCashAtZeroShare"] = optimistic["atZero"]["gapCash"]
                continue
            win[side] = dict(
                dates=len(rows),
                modeledExercises=sum(r["exercise"] for r in rows),
                actualBlockShare=at_offers(rows, None),
                nominal26_5=at_offers(rows, 265000),
                meanGasUSDC=mean(r["gas"] for r in rows),
                meanCarryUSDC={k: mean(r[k] for r in rows) for k in ("flat5", "aaveLow", "aaveHigh")},
                withGas={k: constraints(rows, ctrl, k) for k in ("flat5", "aaveLow", "aaveHigh", "idle")},
                zeroGas={
                    k: constraints(rows, ctrl, k)["allowedPips"]
                    for k in ("flat5", "aaveLow", "aaveHigh", "idle")
                },
            )
        periods[name] = win
    daily = []
    for i, o in enumerate(obs):
        a = by[0][i]
        d = {
            k: a[k]
            for k in (
                "date",
                "exercise",
                "share",
                "openingDustUSDC",
                "gasParts",
                "flat5",
                "aaveLow",
                "aaveHigh",
                "aaveAPR",
                "protection",
            )
        }
        for label, r in (("low", a), ("high", by[1][i])):
            writer, lp = r["split"](r["share"])
            d[label] = dict(
                preFeeAtoms=r["preFees"],
                postFeeAtoms=r["postFees"],
                writerFeeMarkedUSDC=writer,
                plain=r["plain"],
                cash=r["cash"],
                covered=lp,
                lpMinusPlain=lp - r["plain"],
                writerNetAaveGasUSDC=writer - r["protection"] - r["gas"] - r["aaveHigh"],
            )
        daily.append(d)
    intersection = BASE["S"]["intersect"]
    common = {}
    for carry in ("flat5", "aaveLow", "aaveHigh", "idle"):
        common[carry] = intersection(
            [
                periods[name][side]["withGas"][carry]["allowedPips"]
                for name in ("first14", "last14")
                for side in ("lowFees", "highFees")
            ]
        )
    return dict(
        eventDigest=data["orderedEventDigest"],
        cashSleeve=BASE["CASH"],
        daily=daily,
        windows=periods,
        rangeWorksBothFortnightsAndEndpoints=common,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("observations", nargs="?", type=Path, default=HERE / "observations.json.gz")
    p.add_argument(
        "--market", type=Path, help="check the independently captured October digest and UTC anchors"
    )
    args = p.parse_args()

    def read(path):
        return json.loads(gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes())

    data = read(args.observations)
    if args.market:
        market = read(args.market)
        assert data["orderedEventDigest"] == market["eventDigest"] and len(data["days"]) == len(
            market["days"]
        )
        for o, d in zip(data["days"], market["days"]):
            assert [
                o["date"],
                o["opening"]["block"],
                o["terminal"]["block"],
                o["funding"]["block"] - 1,
            ] == [d[k] for k in ("date", "opening", "terminal", "fundingPrevious")]
    print(json.dumps(result(data), indent=2, default=lambda x: format(x, ".9f")))
