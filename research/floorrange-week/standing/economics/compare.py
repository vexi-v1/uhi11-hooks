"""Value each selected native LP and the underwriter at the historically posted share."""

import argparse
from decimal import Decimal as D
import gzip
import json
from pathlib import Path
import runpy
from statistics import mean

HERE = Path(__file__).resolve().parent
W = runpy.run_path(str(HERE.parents[1] / "compare.py"))
U = D(10**6)


def capital(w):
    return W["mark"](w["openPaid"], w["openSqrt"])


def metric(w, side, held, delay, initial):
    # Reuse the weekly term's signed gas, carry and exact contract rounding.
    t = W["term"](
        dict(w, approvalGas=w["approvalGas"] if initial else None),
        side,
        held,
        False,
        delay,
        opening_capital=capital(w),
    )
    lp, raw, common = t["portfolio"](w["share"])
    carry = t["aaveHigh" if not side else "aaveLow"]
    return dict(
        date=w["date"],
        protected=lp,
        ordinary=t["plain"],
        cash=t["cash"],
        writerBeforeCarryAndGas=raw,
        writerAfterCarry=raw - carry,
        writerNet=raw - carry - t["gas"],
        writerNetIfHeld=common - carry - t["gas"],
        aave=carry,
        gas=t["gas"],
        gasParts=t["gasParts"],
        floorPaid=t["floorPaid"],
        protection=t["coverValue"],
        feePot=t["feeValue"],
    )


def summary(rows):
    meanof = lambda k: mean(r[k] for r in rows)
    out = {
        k: meanof(k)
        for k in (
            "writerBeforeCarryAndGas",
            "writerAfterCarry",
            "writerNet",
            "writerNetIfHeld",
            "aave",
            "gas",
            "floorPaid",
            "protection",
            "feePot",
            "protected",
            "ordinary",
            "cash",
        )
    }
    out["writerWorst"] = min(r["writerNet"] for r in rows)
    out["ownWorstWealth"] = {k: min(r[k] for r in rows) for k in ("protected", "ordinary", "cash")}
    gaps = {
        key + label: fn(r["protected"] for r in rows) - fn(r[key] for r in rows)
        for key in ("ordinary", "cash")
        for label, fn in (("Mean", mean), ("Worst", min))
    }
    out["lpMargins"] = gaps
    out["lpPass"] = all(v >= 0 for v in gaps.values())
    out["joint"] = out["writerNet"] >= 0 and out["lpPass"]
    return out


def compare(obs):
    weeks = obs["weeks"]
    previous = json.loads((HERE.parent / "results.json").read_text())["weeks"]
    assert len(weeks) == len(previous) == 8
    assert [w["date"] for w in weeks] == [w["date"] for w in previous]
    details = []
    for index, w in enumerate(weeks):
        lower = w["shortfall"]
        removed = W["mark"](w["openingPrincipal"], w["openSqrt"])
        assert removed >= 1000 and 0 <= capital(w) - removed < D(".000002")
        retained = not lower or lower["block"] > w["exit"]["block"]
        # End-of-block exercise is modeled after that block's ordinary transactions.
        full = int(w["lot"])
        fees = lambda k, side: [g * full // 2**128 for g in w[k][side]]
        b = metric(w, 0, False, False, False)
        value = W["mark"]
        writerFees = [[x * w["share"] // 10**6 for x in fees("post", side)] for side in (0, 1)]
        feeMark = [value(row, w["exit"]["sqrt"]) for row in writerFees]
        details.append(
            dict(
                date=w["date"],
                position=w["position"],
                ticks=w["tickRange"],
                quantity=w["lot"],
                openingCapitalUSDC=capital(w),
                openingPoolPrincipal=removed,
                roundingTopUpTokens=[p - r for p, r in zip(w["openPaid"], w["openingPrincipal"])],
                escrowUSDC=D(w["escrow"]) / U,
                release=w["exit"]["block"],
                expiry=w["close"]["block"],
                originalWithdrawal=lower,
                retainedThroughExpiry=lower is None,
                retainedThroughRelease=retained,
                exercised=bool(w["signal"]),
                dutchPips=w["share"],
                principal=w["exit"]["principal"],
                preLPFees=[fees("pre", s) for s in (0, 1)],
                postFeePot=[fees("post", s) for s in (0, 1)],
                writerFeeTokens=writerFees,
                writerFeeUSDCMark=feeMark,
                floorPaid=b["floorPaid"],
                markedProtection=b["protection"],
                escrowHours=D(w["exitIndex"]["timestamp"] - w["fundIndex"]["timestamp"]) / 3600,
            )
        )
        # Charge one approval per four-opening half in the chronological schedule.
        details[-1]["outcomes"] = {}
        for view, held in (("sameExit", False), ("commonDate", True)):
            by_side = {}
            for side, label in enumerate(("low", "high")):
                r = metric(w, side, held, False, index in (0, 4))
                by_side[label] = {
                    k: r[k]
                    for k in (
                        "protected",
                        "ordinary",
                        "cash",
                        "writerBeforeCarryAndGas",
                        "writerNet",
                        "aave",
                        "gasParts",
                    )
                }
            details[-1]["outcomes"][view] = by_side
    by_group = {}
    for group, dates in (
        ("contractualAll8", weeks),
        ("retainedThroughExpiry", [w for w in weeks if w["shortfall"] is None]),
        (
            "retainedThroughRelease",
            [w for w in weeks if w["shortfall"] is None or w["shortfall"]["block"] > w["exit"]["block"]],
        ),
    ):
        by_group[group] = {}
        first = {
            next(w["date"] for w in dates if w["date"] < "2026-11"),
            next(w["date"] for w in dates if w["date"] >= "2026-11"),
        }
        for period, selected in (
            ("first4", [w for w in dates if w["date"] < "2026-11"]),
            ("last4", [w for w in dates if w["date"] >= "2026-11"]),
            ("pooled", dates),
        ):
            result = dict(
                dates=[w["date"] for w in selected],
                count=len(selected),
                exercises=sum(bool(w["signal"]) for w in selected),
                meanEscrowUSDC=mean(D(w["escrow"]) / U for w in selected),
            )
            for policy, held in (("sameExit", False), ("commonDate", True)):
                data = {}
                for name, delay in (
                    ("exerciseBlock", False),
                    ("nextBlock", True),
                    ("nextGasOnly", "gasOnly"),
                ):
                    data[name] = {}
                    for side, label in enumerate(("low", "high")):
                        rr = [metric(w, side, held, delay, w["date"] in first) for w in selected]
                        data[name][label] = summary(rr)
                result[policy] = data
            # Give the most favorable cross-endpoint LP margins: high covered fees versus low control fees.
            result["optimisticLPMargins"] = {}
            for policy, held in (("sameExit", False), ("commonDate", True)):
                buy = [metric(w, 1, held, False, w["date"] in first) for w in selected]
                ctrl = [metric(w, 0, held, False, w["date"] in first) for w in selected]
                result["optimisticLPMargins"][policy] = {
                    key + name: fn(r["protected"] for r in buy) - fn(r[key] for r in ctrl)
                    for key in ("ordinary", "cash")
                    for name, fn in (("Mean", mean), ("Worst", min))
                }
            by_group[group][period] = result
    return dict(
        offers=details,
        groups=by_group,
        distinctSelectedPositions=len({w["position"] for w in weeks}),
        keptThroughExpiry=sum(w["retainedThroughExpiry"] for w in details),
        keptThroughNativeRelease=sum(w["retainedThroughRelease"] for w in details),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("observations", type=Path, nargs="?", default=HERE / "observations.json.gz")
    a = p.parse_args()
    raw = a.observations.read_bytes()
    print(
        json.dumps(
            compare(json.loads(gzip.decompress(raw) if raw.startswith(b"\x1f\x8b") else raw)),
            default=lambda n: format(n.quantize(D(".000000001")), "f"),
            indent=2,
        )
    )
