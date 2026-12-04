#!/usr/bin/env python3
"""Independent recomputation of every count, mean, median and concentration share in README.md and DAYS.md
from evidence/run1 (no RPC). Written by the adversarial verifier; does not import report.py.

usage: python3 check/recompute.py   (from research/eth-floor-everyday)
writes: check/recompute.json
"""
import csv, glob, json, os, re, statistics
from fractions import Fraction as F

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
ROOT = os.path.abspath(os.path.join(BASE, "..", ".."))

runs = {}
for p in sorted(glob.glob(os.path.join(BASE, "evidence", "run1", "ETH-*.json"))):
    r = json.load(open(p))
    runs[r["day"]] = r
model = {r["date"]: r for r in csv.DictReader(open(os.path.join(ROOT, "research", "floor-curator", "results", "terms.csv")))
         if r["asset"] == "ETH"}
days = sorted(runs)
out = {"nDays": len(days), "issues": []}


def issue(s):
    out["issues"].append(s)


# --- recompute holder/writer values from raw integer token deltas (not from the stored floats) ---
def val(weth, usdc, px):
    return int(weth) / 1e18 * px + int(usdc) / 1e6


ser = {k: [] for k in ["premiumA_USDC", "premiumB_USDC", "holderA_USDC", "holderB_USDC", "holderAminusB_USDC",
                       "writerA_vsPlain_USDC", "writerB_vsPlain_USDC"]}
serbp = {k: [] for k in ser}
cls = {}
lots = []
per_day = {}
for d in days:
    r = runs[d]
    res = r["results"]
    px = res["decisionPrice_USDC"]
    lot = res["lotValueOpen_USDC"]
    lots.append(lot)
    oc = r["outcome"]
    cls[oc] = cls.get(oc, 0) + 1
    # recompute decision price from the local sqrtPriceX96 (currency0 USDC 6 dp, currency1 WETH 18 dp)
    sp = int(r["decisionMark"]["realSqrtPriceX96"])
    p10 = (sp / 2 ** 96) ** 2  # WETH-wei per USDC-unit
    px_re = 1e12 / p10  # USDC per WETH
    if abs(px_re - px) / px > 1e-9:
        issue(f"{d}: decision price {px} vs sqrtPrice-derived {px_re}")
    hA = val(res["holderA"]["wethDelta"], res["holderA"]["usdcDelta"], px)
    hB = val(res["holderB"]["wethDelta"], res["holderB"]["usdcDelta"], px)
    pl = val(res["plainLP"]["wethDelta"], res["plainLP"]["usdcDelta"], px)
    wA = val(res["writerA"]["wethDelta"], res["writerA"]["usdcDelta"], px) - pl
    wB = val(res["writerB"]["wethDelta"], res["writerB"]["usdcDelta"], px) - pl
    pA = int(r.get("premium", {}).get("A", 0) or 0) / 1e6 if r.get("premium") else 0.0
    pB = int(r.get("premium", {}).get("B", 0) or 0) / 1e6 if r.get("premium") else 0.0
    for k, v in [("holderA_USDC", hA), ("holderB_USDC", hB), ("writerA_vsPlain_USDC", wA), ("writerB_vsPlain_USDC", wB)]:
        stored = {"holderA_USDC": res["holderA"]["net_USDC"], "holderB_USDC": res["holderB"]["net_USDC"],
                  "writerA_vsPlain_USDC": res["writerA"]["vsPlain_USDC"], "writerB_vsPlain_USDC": res["writerB"]["vsPlain_USDC"]}[k]
        if abs(stored - v) > 1e-6:
            issue(f"{d}: {k} stored {stored} vs recomputed {v}")
    if abs(res["premiumA_USDC"] - pA) > 1e-9 or abs(res["premiumB_USDC"] - pB) > 1e-9:
        issue(f"{d}: premium stored {res['premiumA_USDC']},{res['premiumB_USDC']} vs {pA},{pB}")
    vals = {"premiumA_USDC": pA, "premiumB_USDC": pB, "holderA_USDC": hA, "holderB_USDC": hB,
            "holderAminusB_USDC": hA - hB, "writerA_vsPlain_USDC": wA, "writerB_vsPlain_USDC": wB}
    # lot value at open: 10 WETH range base x opening price? recompute from the lot's base and open price
    for k, v in vals.items():
        ser[k].append(v)
        serbp[k].append(v / lot * 1e4)
    m = model[d]
    mo = {"exercise": "liveExercise"}.get(m["outcome"], m["outcome"])
    diffs = {}
    for fk, mk, fv in [("holderA", "holderBp_f2500", hA / lot * 1e4), ("holderB", "holderBp_f0", hB / lot * 1e4),
                       ("premiumA", "premiumBp_f2500", pA / lot * 1e4), ("premiumB", "premiumBp_f0", pB / lot * 1e4),
                       ("AminusB", None, (hA - hB) / lot * 1e4)]:
        if mk is None:
            mv = float(model[d]["holderBp_f2500"] or 0) - float(model[d]["holderBp_f0"] or 0)
        else:
            mv = float(m[mk] or 0)
        diffs[fk] = (fv - mv, max(0.10, 0.002 * abs(fv)))
    blocks_eq = (str(r["bounds"]["opening"]) == m["openingBlock"] and str(r["bounds"]["bid"]) == m["bidBlock"]
                 and str(r["bounds"]["decision"]) == m["decisionBlock"])
    # conservation recomputed from balances
    cons = {}
    for tok in ("weth", "usdc"):
        s0 = sum(int(v[tok]) for v in r["conservation"]["balancesStart"].values())
        s1 = sum(int(v[tok]) for v in r["conservation"]["balancesEnd"].values())
        cons[tok] = s1 - s0
    if cons["weth"] or cons["usdc"]:
        issue(f"{d}: conservation recomputed {cons}")
    per_day[d] = {"outcome": oc, "model": mo, "classAgree": oc == mo, "blocksEqual": blocks_eq,
                  "diffs": {k: v[0] for k, v in diffs.items()}, "withinTol": {k: abs(v[0]) <= v[1] for k, v in diffs.items()},
                  "realSwaps": r["realSwaps"], "lot": lot, "px": px, **{k: vals[k] for k in vals},
                  "consFromBalances": cons, "mismatchAB": r["replayCounters"]["mismatchAB"],
                  "mismatchAP": r["replayCounters"]["mismatchAP"], "offTarget": r["replayCounters"]["offTarget"],
                  "replayed": r["replayedMoves"]["preBid"] + r["replayedMoves"]["postBid"],
                  "swapsReplayed": r["replayCounters"]["swapsReplayed"]}

out["classes"] = cls
out["classAgree"] = sum(v["classAgree"] for v in per_day.values())
out["blocksEqual"] = sum(v["blocksEqual"] for v in per_day.values())
for k in ["holderA", "holderB", "premiumA", "premiumB", "AminusB"]:
    out[f"agree_{k}"] = sum(v["withinTol"][k] for v in per_day.values())
    out[f"maxAbsDiff_{k}"] = max(abs(v["diffs"][k]) for v in per_day.values())
out["realSwaps"] = sum(v["realSwaps"] for v in per_day.values())
out["swapsReplayedField"] = sum(v["swapsReplayed"] for v in per_day.values())
out["priceMovesReplayed"] = sum(v["replayed"] for v in per_day.values())
out["realSwapsMinMax"] = [min(v["realSwaps"] for v in per_day.values()), max(v["realSwaps"] for v in per_day.values())]
out["lotMinMax"] = [min(lots), max(lots)]
out["mismatchAB_total"] = sum(v["mismatchAB"] for v in per_day.values())
out["offTarget_total"] = sum(v["offTarget"] for v in per_day.values())
out["mismatchAP_nonKO_total"] = sum(v["mismatchAP"] for d, v in per_day.items() if v["outcome"] != "knockOut")


def summ(xs, labels):
    n = len(xs); tot = sum(xs)
    order = sorted(range(n), key=lambda i: -abs(xs[i]))
    s1 = xs[order[0]]; s3 = sum(xs[i] for i in order[:3])
    return {"mean": tot / n, "median": statistics.median(xs), "sum": tot, "largest": labels[order[0]], "largestValue": s1,
            "share1": s1 / tot, "meanWo1": (tot - s1) / (n - 1), "top3": [labels[i] for i in order[:3]],
            "share3": s3 / tot, "meanWo3": (tot - s3) / (n - 3)}


stats = {}
sold = [i for i, d in enumerate(days) if per_day[d]["outcome"] != "void"]
for k in ser:
    for unit, S in (("USDC", ser), ("bp", serbp)):
        xs = S[k]
        a = summ(xs, days)
        sx = [xs[i] for i in sold]
        a["soldMean"] = sum(sx) / len(sx); a["soldMedian"] = statistics.median(sx); a["soldN"] = len(sx)
        stats[f"{k}|{unit}"] = a
out["stats"] = stats

# class means
cm = {}
for c in cls:
    idx = [d for d in days if per_day[d]["outcome"] == c]
    cm[c] = {k: statistics.mean(per_day[d][k] for d in idx) for k in vals}
    cm[c]["AminusB_bp"] = statistics.mean(per_day[d]["holderAminusB_USDC"] / per_day[d]["lot"] * 1e4 for d in idx)
out["classMeans"] = cm

# writer + holder zero-sum on non-KO days; KO remainder vs heldPlainAdj
zs = []
ko = {}
for d in days:
    r = runs[d]; res = r["results"]; lot = res["lotValueOpen_USDC"]
    sA = (per_day[d]["writerA_vsPlain_USDC"] + per_day[d]["holderA_USDC"]) / lot * 1e4
    sB = (per_day[d]["writerB_vsPlain_USDC"] + per_day[d]["holderB_USDC"]) / lot * 1e4
    if per_day[d]["outcome"] != "knockOut":
        zs.append(max(abs(sA), abs(sB)))
    else:
        hp = float(model[d]["heldPlainAdj"])
        ko[d] = {"sumA_bp": sA, "sumB_bp": sB, "heldPlainAdj": hp, "remainderA": sA - hp, "remainderB": sB - hp,
                 "mismatchAP": r["replayCounters"]["mismatchAP"], "firstMismatchAP": r["replayCounters"].get("firstMismatchAP"),
                 "capSwapBlock": model[d]["capSwapBlock"]}
out["nonKO_writerPlusHolder_maxAbs_bp"] = max(zs)
out["nonKO_count"] = len(zs)
out["knockOut"] = ko
out["perDay"] = per_day

# --- DAYS.md row check ---
md = open(os.path.join(BASE, "DAYS.md")).read().splitlines()
hdr = None; nrows = 0
for line in md:
    if line.startswith("| day |"):
        hdr = [c.strip() for c in line.strip("|").split("|")]
    if line.startswith("| 2026-"):
        c = [x.strip() for x in line.strip("|").split("|")]
        row = dict(zip(hdr, c)); d = row["day"]; nrows += 1
        p = per_day[d]; r = runs[d]; res = r["results"]
        chk = {"model": p["model"], "fork": p["outcome"], "real swaps": str(p["realSwaps"]),
               "premium A": f"{p['premiumA_USDC']:.4f}", "premium B": f"{p['premiumB_USDC']:.4f}",
               "holder A net": f"{p['holderA_USDC']:.4f}", "holder B net": f"{p['holderB_USDC']:.4f}",
               "A-B USDC": f"{p['holderAminusB_USDC']:.4f}", "A-B bp": f"{p['holderAminusB_USDC'] / p['lot'] * 1e4:.3f}",
               "model A-B bp": f"{float(model[d]['holderBp_f2500'] or 0) - float(model[d]['holderBp_f0'] or 0):.3f}",
               "writer A vs plain": f"{p['writerA_vsPlain_USDC']:.4f}", "writer B vs plain": f"{p['writerB_vsPlain_USDC']:.4f}",
               "WETH to holder A": f"{int(res['holderA']['wethDelta']) / 1e18:.6f}",
               "WETH to holder B": f"{int(res['holderB']['wethDelta']) / 1e18:.6f}"}
        for k, v in chk.items():
            got = row[k]
            if got != v and not (got in ("-0.0000", "0.0000", "-0.000", "0.000") and v in ("-0.0000", "0.0000", "-0.000", "0.000")):
                issue(f"DAYS.md {d} {k}: file {got} vs recomputed {v}")
out["daysMdRows"] = nrows

json.dump(out, open(os.path.join(HERE, "recompute.json"), "w"), indent=1, default=str)
for k in ("nDays", "classes", "classAgree", "blocksEqual", "agree_holderA", "agree_holderB", "agree_premiumA", "agree_premiumB",
          "agree_AminusB", "maxAbsDiff_holderA", "maxAbsDiff_holderB", "maxAbsDiff_premiumA", "maxAbsDiff_premiumB",
          "maxAbsDiff_AminusB", "realSwaps", "swapsReplayedField", "priceMovesReplayed", "realSwapsMinMax", "lotMinMax",
          "mismatchAB_total", "offTarget_total", "mismatchAP_nonKO_total", "nonKO_writerPlusHolder_maxAbs_bp", "nonKO_count",
          "daysMdRows"):
    print(k, out[k])
for k, v in stats.items():
    print(k, {a: (round(b, 4) if isinstance(b, float) else b) for a, b in v.items()})
for c, v in cm.items():
    print(c, {a: round(b, 2) for a, b in v.items()})
for d, v in ko.items():
    print(d, {a: (round(b, 2) if isinstance(b, float) else b) for a, b in v.items()})
print("issues", len(out["issues"]))
for s in out["issues"][:40]:
    print(" ", s)
