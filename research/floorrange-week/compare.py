"""Compare fixed weekly underwriting, equally sized ordinary liquidity and a fixed cash sleeve."""

import argparse
from decimal import Decimal as D
import gzip
import json
from pathlib import Path
import runpy
from statistics import mean

HERE = Path(__file__).resolve().parent
R = HERE.parent
BASE = runpy.run_path(str(R / "v4-october/floor/compare.py"))
A, METER = BASE["A"], BASE["METER"]
CASH = BASE["BASE"]["CASH"]
S = BASE["BASE"]["S"]
Q, Q128, U = 2**96, 2**128, 10**6


def mark(qty, root):
    return (D(qty[0]) + D(qty[1]) * Q**2 / int(root) ** 2) / U


def add(*pairs):
    return [sum(p[i] for p in pairs) for i in (0, 1)]


def cost(rate, units):
    return mark([0, units * (rate["base"] + rate["tip"])], rate["sqrt"])


def term(w, side, held, dilute, delay=False, *, opening_capital=1000):
    lot = int(w["lot"])
    root = (w["close"] if held else w["exit"])["sqrt"]
    ordinary_exit = w["close"] if held is True else w["exit"]
    triggered = bool(w["signal"])
    if delay and triggered:
        release, gas_rate = w["nextIndex"], w["nextGas"]
    else:
        release, gas_rate = w["exitIndex"], w["closeGas"]
    carry = A["carry"](dict(date=w["date"], escrowUSDC=w["escrow"], funding=w["fundIndex"], exit=release))
    units = METER["closes"]["full_exercise" if triggered else "no_exercise"]["combined"]["gas_used"]
    fund = cost(w["fundGas"], METER["guarded_funding"]["gas_used"])
    settlement = cost(gas_rate, units)
    approval = cost(w["approvalGas"], METER["approval"]["gas_used"]) if w["approvalGas"] else D(0)
    flat = D(w["escrow"]) / U * (release["timestamp"] - w["funding"]["timestamp"]) * D(".05") / (365 * 86400)
    spare = opening_capital - mark(w["openPaid"], w["openSqrt"])
    assert 0 <= spare < D(".000002")

    def fee(growth):
        active = int(w["activationLiquidity"])
        return [g * lot * active // (Q128 * (active + lot)) if dilute else g * lot // Q128 for g in growth]

    pre_g, post_g, after_g = w["pre"][side], w["post"][side], w["after"][side] if held is True else (0, 0)
    pre, post = fee(pre_g), fee(post_g)
    plain = spare + mark(add(ordinary_exit["principal"], fee(add(pre_g, post_g, after_g))), root)
    principal = w["exit"]["principal"]
    floor = principal[1] * int(w["floorX96"]) // Q if triggered else 0
    delivery = [floor, -principal[1]] if triggered else [0, 0]
    cover_value = mark(delivery, w["exit"]["sqrt"])
    assert cover_value >= 0 and floor <= w["escrow"]

    def portfolio(pips):
        writer_fees = [x * pips // U for x in post]
        lp_fees = [
            (before * Q128 // lot + (gross - charge) * Q128 // lot) * lot // Q128
            for before, gross, charge in zip(pre, post, writer_fees)
        ]
        lp = spare + mark(add(principal, delivery, lp_fees), root)
        release_mark = w["exit"]["sqrt"] if delay == "gasOnly" else gas_rate["sqrt"]
        writer_at_release = mark(writer_fees, release_mark) - mark(delivery, release_mark)
        writer_at_mark = mark(writer_fees, root) - mark(delivery, root)
        return lp, writer_at_release, writer_at_mark

    costs = fund + settlement + approval
    return dict(
        date=w["date"],
        share=w["share"],
        exercise=triggered,
        plain=plain,
        cash=CASH * opening_capital + (1 - CASH) * plain,
        portfolio=portfolio,
        gas=costs,
        gasParts=[fund, settlement, approval],
        flat5=flat,
        aaveLow=D(carry["aaveLow"]) / U,
        aaveHigh=D(carry["aaveHigh"]) / U,
        floorPaid=D(floor) / U,
        coverValue=cover_value,
        feeValue=mark(post, w["exit"]["sqrt"]),
    )


def constraints(rows, controls, carry, with_gas=True):
    free = S["leftmost"](lambda p: mean(r["portfolio"](p)[1] for r in rows) >= 0)
    wmin = S["leftmost"](
        lambda p: mean(r["portfolio"](p)[1] - r[carry] - (r["gas"] if with_gas else 0) for r in rows) >= 0
    )
    limits = {}
    for key in ("plain", "cash"):
        for label, measure in (("Mean", mean), ("Worst", min)):
            target = measure(r[key] for r in controls)
            limits[key + label] = S["rightmost"](
                lambda p: measure(r["portfolio"](p)[0] for r in rows) >= target
            )

    def interval(keys):
        bounds = [limits[k] for k in keys]
        return (
            [wmin, min(bounds)]
            if wmin is not None and all(v is not None and v >= wmin for v in bounds)
            else None
        )

    return dict(
        writerMin=wmin,
        writerNoGasOrCarryMin=free,
        lpMax=limits,
        plainAlone=interval(("plainMean", "plainWorst")),
        cashAlone=interval(("cashMean", "cashWorst")),
        joint=interval(limits),
    )


def summarize(rows):
    posted = [r["portfolio"](r["share"]) for r in rows]

    def compare_metric(key, measure):
        return measure(p[0] for p in posted) - measure(r[key] for r in rows)

    avg = lambda k: mean(r[k] for r in rows)
    return dict(
        writerNetRelease=mean(p[1] - r["gas"] - r["aaveHigh"] for p, r in zip(posted, rows)),
        writerNetAtMark=mean(p[2] - r["gas"] - r["aaveHigh"] for p, r in zip(posted, rows)),
        writerFeeMean=mean(p[1] + r["coverValue"] for p, r in zip(posted, rows)),
        protectionMean=avg("coverValue"),
        plainMean=avg("plain"),
        cashMean=avg("cash"),
        coveredMean=mean(p[0] for p in posted),
        coveredWorst=min(p[0] for p in posted),
        plainWorst=min(r["plain"] for r in rows),
        cashWorst=min(r["cash"] for r in rows),
        aaveMean=avg("aaveHigh"),
        gasMean=avg("gas"),
        meanVsPlain=compare_metric("plain", mean),
        meanVsCash=compare_metric("cash", mean),
        worstVsPlain=compare_metric("plain", min),
        worstVsCash=compare_metric("cash", min),
    )


def daily_gas():
    captures = json.loads(gzip.decompress((R / "floorrange-first-touch/observations.json.gz").read_bytes()))
    costs = []
    for group in captures:
        for r in group["rows"]:
            close = r["elective"] or r["ordinary"]
            path = "full_exercise" if close["exercise"] else "no_exercise"
            costs.append(
                cost(r["fundGas"], METER["guarded_funding"]["gas_used"])
                + cost(close["claimGas"], METER["closes"][path]["combined"]["gas_used"])
                + (cost(r["approvalGas"], METER["approval"]["gas_used"]) if r["approvalGas"] else 0)
            )
    return [sum(costs[:28]), sum(costs[28:])]


def compare(obs):
    weeks = obs["weeks"]
    assert [w["date"] for w in weeks] == [
        "2026-10-08",
        "2026-10-15",
        "2026-10-22",
        "2026-10-29",
        "2026-11-05",
        "2026-11-12",
        "2026-11-19",
        "2026-11-26",
    ]
    out = {"weeks": [], "acceptance": {}, "cashShare": str(CASH), "resetDailyWriterGas28": daily_gas()}
    for w in weeks:
        later = term(w, 0, False, False, True)
        a = term(w, 0, False, False)
        record = dict(
            date=w["date"],
            exit=w["exit"]["block"],
            commonClose=w["close"]["block"],
            exercise=a["exercise"],
            dutchPips=a["share"],
            escrowUSDC=D(w["escrow"]) / U,
            paidUSDC=a["floorPaid"],
            markedProtection=a["coverValue"],
            writerGas=a["gasParts"],
            nextBlockGas=later["gasParts"][1],
            aaveUSDC=[a["aaveLow"], a["aaveHigh"]],
            flat5=a["flat5"],
        )
        for view, held in (("sameExit", False), ("commonDate", True), ("sameWithdrawalHeldTokens", "tokens")):
            prices = []
            for side in (0, 1):
                t = term(w, side, held, False)
                lp, writer, writer_mark = t["portfolio"](t["share"])
                prices.append(
                    dict(
                        plain=t["plain"],
                        cash=t["cash"],
                        covered=lp,
                        feePot=t["feeValue"],
                        writerNet=writer - t["gas"] - t["aaveHigh"],
                        writerNetAtMark=writer_mark - t["gas"] - t["aaveHigh"],
                    )
                )
            record[view] = prices
        out["weeks"].append(record)
    for view, held in (("sameExit", False), ("commonDate", True), ("sameWithdrawalHeldTokens", "tokens")):
        for style, dilution in (("marginal", False), ("fixedDepth", True)):
            sides = [[term(w, side, held, dilution) for w in weeks] for side in (0, 1)]
            windows = {}
            for window, indices in (("first4", slice(0, 4)), ("last4", slice(4, 8)), ("all8", slice(8))):
                lo, hi = (r[indices] for r in sides)
                points = {}
                for name, rows, ctrl, carry in (
                    ("low", lo, lo, "aaveHigh"),
                    ("high", hi, hi, "aaveLow"),
                    ("optimisticCrossed", hi, lo, "aaveLow"),
                    ("adverseCrossed", lo, hi, "aaveHigh"),
                ):
                    basis = constraints(rows, ctrl, carry)
                    if name in ("low", "high"):
                        basis.update(
                            atPosted=summarize(rows),
                            flat5WriterMin=constraints(rows, ctrl, "flat5")["writerMin"],
                        )
                    else:
                        free = [dict(r, zero=D(0)) for r in rows]
                        basis["noCostJoint"] = constraints(free, ctrl, "zero", False)["joint"]
                    if name in ("low", "high"):
                        lagged = [
                            term(w, 0 if name == "low" else 1, held, dilution, True) for w in weeks[indices]
                        ]
                        later = constraints(lagged, lagged, carry)
                        gas_only = [
                            term(w, 0 if name == "low" else 1, held, dilution, "gasOnly")
                            for w in weeks[indices]
                        ]
                        frozen = constraints(gas_only, gas_only, carry)
                        basis["nextBlockAfterExercise"] = dict(
                            writerMin=later["writerMin"],
                            joint=later["joint"],
                            gasOnlyWriterMin=frozen["writerMin"],
                            gasOnlyJoint=frozen["joint"],
                            writerNetAtPosted=summarize(lagged)["writerNetRelease"],
                            releaseGasMean=mean(r["gasParts"][1] for r in lagged),
                        )
                    if name in ("optimisticCrossed", "adverseCrossed"):
                        main_side, control_side = (1, 0) if name == "optimisticCrossed" else (0, 1)
                        lagged = [term(w, main_side, held, dilution, True) for w in weeks[indices]]
                        controls = [term(w, control_side, held, dilution, True) for w in weeks[indices]]
                        basis["nextBlockJoint"] = constraints(lagged, controls, carry)["joint"]
                    points[name] = basis
                windows[window] = points
            across = {}
            for side in windows["first4"]:
                a, b = (windows[k][side]["joint"] for k in ("first4", "last4"))
                across[side] = (
                    [max(a[0], b[0]), min(a[1], b[1])]
                    if a and b and max(a[0], b[0]) <= min(a[1], b[1])
                    else None
                )
            windows["bothHalves"] = across
            out["acceptance"][view + "_" + style] = windows
    return out


def encode(result):
    return json.dumps(result, default=lambda x: format(x.quantize(D(".000000001")), "f"), indent=2) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", nargs="?", type=Path, default=HERE / "observations.json.gz")
    args = parser.parse_args()
    raw = args.observations.read_bytes()
    print(encode(compare(json.loads(gzip.decompress(raw) if raw.startswith(b"\x1f\x8b") else raw))), end="")
