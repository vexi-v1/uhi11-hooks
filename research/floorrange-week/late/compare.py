"""Price the two original Dutch shares at their own funding blocks and unchanged weekly exits."""

from decimal import Decimal as D
import gzip
import json
from pathlib import Path
import runpy
from statistics import mean

HERE = Path(__file__).resolve().parent
W = runpy.run_path(str(HERE.parent / "compare.py"))
Q = 2**128
U = 10**6


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def fees(w, side, dilute):
    lot = int(w["lot"])
    active = int(w["activationLiquidity"])
    num, den = (lot * active, Q * (active + lot)) if dilute else (lot, Q)
    pre, post = ([growth * num // den for growth in w[k][side]] for k in ("pre", "post"))
    writer = [x * w["share"] // U for x in post]
    lp = [(a * Q // lot + (b - c) * Q // lot) * lot // Q for a, b, c in zip(pre, post, writer)]
    return dict(preActivation=pre, postActivation=post, writer=writer, lp=lp)


def term(w, side, held, dilute, original=None):
    if not w:
        # An unfilled term leaves the LP in the ordinary counterfactual until the end of the week.
        old = W["term"](original, side, True, dilute)
        return dict(
            lp=old["plain"],
            plain=old["plain"],
            cash=old["cash"],
            writerGross=D(0),
            writerNet=D(0),
            writerAtMark=D(0),
            gas=D(0),
            aave=D(0),
            writerFees=D(0),
            protection=D(0),
        )
    t = W["term"](w, side, held, dilute)
    lp, gross, marked = t["portfolio"](w["share"])
    carry = t["aaveLow" if side else "aaveHigh"]
    credit = W["mark"](fees(w, side, dilute)["writer"], w["exit"]["sqrt"])
    assert abs(credit - t["coverValue"] - gross) < D("1e-40")
    return dict(
        lp=lp,
        plain=t["plain"],
        cash=t["cash"],
        writerGross=gross,
        writerNet=gross - t["gas"] - carry,
        writerAtMark=marked - t["gas"] - carry,
        gas=t["gas"],
        aave=carry,
        writerFees=credit,
        protection=t["coverValue"],
    )


def scores(rows, control):
    measure = lambda k: mean(r[k] for r in rows)
    out = {k: measure(k) for k in rows[0]}
    for key in ("plain", "cash"):
        out[key + "MeanDelta"] = out["lp"] - mean(r[key] for r in control)
        out[key + "WorstDelta"] = min(r["lp"] for r in rows) - min(r[key] for r in control)
        out[key + "BothParties"] = min(out["writerNet"], out[key + "MeanDelta"], out[key + "WorstDelta"]) >= 0
    return out


def study(original, late):
    old = original["weeks"]
    records = late["records"]
    assert len(old) == len(records) == 8 and late["digests"] == original["digests"]
    new = [r.get("week") for r in records]
    details = []
    for a, b, record in zip(old, new, records, strict=True):
        e = record["entry"]
        assert a["date"] == e["date"] and e["funded"] == (b is not None)
        if not b:
            details.append({"date": a["date"], "funded": False})
            continue
        assert a["opening"] == b["opening"] and all(
            a[k] == b[k] for k in ("lot", "escrow", "floorX96", "tickRange", "openPaid", "expire", "close")
        )
        pair = {}
        for label, w in (("01:33", a), ("01:59", b)):
            t = W["term"](w, 0, False, False)
            pair[label] = dict(
                funding=w["funding"],
                release=w["exit"],
                share=w["share"],
                escrow=w["escrow"],
                paidUSDC=t["floorPaid"],
                protectionUSDC=t["coverValue"],
                priceUSDCperWETH=D(10**12 * 2**192) / int(w["fundGas"]["sqrt"]) ** 2,
                lockedHours=D(w["exitIndex"]["timestamp"] - w["fundIndex"]["timestamp"]) / 3600,
                gasComponents=t["gasParts"],
                aave=[t["aaveLow"], t["aaveHigh"]],
                marginalFeeTokens=[fees(w, i, False) for i in (0, 1)],
                dilutedFeeTokens=[fees(w, i, True) for i in (0, 1)],
                signal=w["signal"],
                atRelease=[term(w, i, False, False) for i in (0, 1)],
                atWeekEnd=[term(w, i, True, False) for i in (0, 1)],
            )
        details.append(
            dict(
                date=a["date"],
                funded=True,
                passesFloor=e["passesOriginalFloor"],
                passesOpen=e["passesOpeningPrice"],
                policies=pair,
            )
        )
    windows = {}
    for label, sl in (("first4", slice(0, 4)), ("last4", slice(4, 8)), ("all8", slice(8))):
        groups = {}
        for style, dilute in (("marginal", False), ("fixedDepth", True)):
            for view, held in (("sameExit", False), ("commonDate", True)):
                group = {}
                for clock, ws in (("01:33", old), ("01:59", new)):
                    obs = [
                        [term(w, s, held, dilute, b) for w, b in zip(ws[sl], old[sl], strict=True)]
                        for s in (0, 1)
                    ]
                    group[clock] = {
                        k: scores(obs[i], obs[j])
                        for k, i, j in (("low", 0, 0), ("high", 1, 1), ("adverse", 0, 1), ("optimistic", 1, 0))
                    }
                groups[view + "_" + style] = group
        windows[label] = dict(scheduled=len(new[sl]), funded=sum(w is not None for w in new[sl]), views=groups)
    # Check early marginal and fixed-depth results against the published weekly study.
    published = read(HERE.parent / "results.json.gz")["acceptance"]
    for label, window in windows.items():
        for view, policy in window["views"].items():
            p = published[view][label]["low"]["atPosted"]
            for ours, original_key in (
                ("writerNet", "writerNetRelease"),
                ("plainMeanDelta", "meanVsPlain"),
                ("plainWorstDelta", "worstVsPlain"),
                ("cashMeanDelta", "meanVsCash"),
                ("cashWorstDelta", "worstVsCash"),
            ):
                assert abs(policy["01:33"]["low"][ours] - D(p[original_key])) <= D("0.00000000051")
    # This first-term receipt is measured once. Applying its units to every funded week is a sensitivity.
    signed = read(HERE / "receipt.json.gz")
    original_units = W["METER"]["guarded_funding"]["gas_used"]
    measured = signed["transaction"]["gasUsed"]
    assert measured == int(signed["transaction"]["receipt"]["gasUsed"], 16)
    for name, sl in (("first4", slice(0, 4)), ("last4", slice(4, 8)), ("all8", slice(8))):
        costs = [W["cost"](w["fundGas"], measured - original_units) if w else D(0) for w in new[sl]]
        change = mean(costs)
        v = windows[name]
        v["singleReceiptFundingSensitivity"] = dict(
            publishedUnits=original_units,
            localUnits=measured,
            additionalMeanUSDC=change,
            writerNetMarginal=v["views"]["commonDate_marginal"]["01:59"]["low"]["writerNet"] - change,
            writerNetFixedDepth=v["views"]["commonDate_fixedDepth"]["01:59"]["low"]["writerNet"] - change,
        )
    return dict(windows=windows, weeks=details)


if __name__ == "__main__":
    print(
        W["encode"](study(read(HERE.parent / "observations.json.gz"), read(HERE / "observations.json.gz"))),
        end="",
    )
