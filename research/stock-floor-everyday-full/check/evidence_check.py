#!/usr/bin/env python3
"""Checks on the evidence files that need no RPC: statements in README "Checks", "What ran" and the 07-24 day,
the run2 repeat, and each forked day's holder and writer numbers recomputed from the day's own receipt fields with
this file's own price arithmetic. Writes out/evidence_check.json.
"""
import json
from decimal import Decimal, getcontext
from pathlib import Path

getcontext().prec = 80
HERE = Path(__file__).resolve().parent
D = HERE.parent
REPO = D.parents[1]
RUN1, RUN2 = D / "evidence/run1", D / "evidence/run2"
PRE = json.loads((D / "PREREG.json").read_text())
res = {}


def price(sq, b0):
    p = (Decimal(sq) / Decimal(2**96)) ** 2
    return p * 10**12 if b0 else Decimal(10**12) / p


def r6(x):
    return f"{x:.6f}"


files = {(t, f.stem): json.loads(f.read_text()) for t in ("NVDA", "SPCX", "QQQ") for f in sorted((RUN1 / t).glob("20*.json"))}
forked = {k: v for k, v in files.items() if "summaryRow" in v}

# ---- boundaries vs stock-replay 01-days.json ----------------------------------------------------------------------
ref = json.loads((REPO / "research/stock-replay/results/01-days.json").read_text())
cal = {}
for (t, day), ev in files.items():
    b = ev["pricePath"]["boundaries"]
    cal.setdefault(day, set()).add((b["opening"], b["bid"], b["decision"]))
same_across_tokens = all(len(v) == 1 for v in cal.values())
eq = {day: all(ref.get(day, {}).get(k) == list(v)[0][i] for i, k in enumerate(("opening", "bid", "decision")))
      for day, v in cal.items()}
res["boundaries"] = dict(calendarDays=len(cal), sameAcrossTokens=same_across_tokens, equal01Days=sum(eq.values()),
                         notEqual=[d for d, ok in eq.items() if not ok],
                         headerChecksAllTrue=all(all(ev["pricePath"]["boundaries"]["headerChecks"].values()) for ev in files.values()))

# ---- swap source and swap counts -----------------------------------------------------------------------------------
cnt = {}
marks = eq_marks = 0
for (t, day), ev in forked.items():
    rs = ev["pricePath"]["realSwapPath"]
    cnt[t] = cnt.get(t, 0) + rs["swapsInTerm"]
    marks += rs["swapSourceCheck"]["marksChecked"]
    eq_marks += rs["swapSourceCheck"]["equal"]
res["swaps"] = dict(swapsInTermSum=cnt, marksChecked=marks, marksEqual=eq_marks,
                    sources=sorted({s["source"] for ev in forked.values() for s in ev["pricePath"]["realSwapPath"]["swapSources"]}))

# ---- tick mismatches ---------------------------------------------------------------------------------------------
mism = []
for (t, day), ev in forked.items():
    for s in ev["pathReplay"]["detail"]:
        if "localTick" in s and s["localTick"] != s["realTick"]:
            g = ev["pricePath"]["geometry"]
            b0 = ev["stockIsCurrency0"]
            edge = g["tickLower"] if b0 else g["tickUpper"]
            mism.append(dict(token=t, day=day, kind=s["kind"], real=s["realTick"], local=s["localTick"], strikeEdgeTick=edge,
                             distanceFromReal=abs(edge - s["realTick"]), distanceFromLocal=abs(edge - s["localTick"]),
                             sqrtPriceX96=s["sqrtPriceX96"]))
res["tickMismatches"] = mism

# ---- SPCX 07-24 ------------------------------------------------------------------------------------------------------
ev = files[("SPCX", "2026-07-24")]
mk = {m["kind"]: m for m in ev["pricePath"]["marks"]}
res["spcx0724"] = dict(outcome=ev["outcome"], reason=ev.get("reason"), opening=ev["pricePath"]["boundaries"]["opening"],
                       marks={k: dict(block=m["block"], tick=m["tick"], liquidity=m["liquidity"]) for k, m in mk.items()
                              if k in ("opening", "hour01", "bid", "decision")})

# ---- per-day holder and writer numbers from the day's own receipt fields ---------------------------------------------
bad = []
for (t, day), ev in forked.items():
    b0 = ev["stockIsCurrency0"]
    mark = price(ev["decision"]["markSqrtPriceX96"], b0)
    s = ev["summaryRow"]
    h = ev["rational"]["holder"]
    open_p = price(ev["pricePath"]["marks"][0]["sqrtPriceX96"], b0)
    lot = Decimal(ev["deposits"]["rangeBase"]) / 10**18 * open_p

    def val(v):
        return Decimal(v[0]) / 10**18 * mark + Decimal(v[1]) / 10**6

    ha = val([h["hookA"]["stock"], h["hookA"]["usdg"]]) - Decimal(s["premiumA"]) / 10**6
    hb = val([h["twinB"]["stock"], h["twinB"]["usdg"]]) - Decimal(s["premiumB"]) / 10**6
    ex = ev["rational"]["exits"]
    wa = val(ex["netA"]) - val(ex["netPlain"])
    wb = val(ex["netB"]) - val(ex["netPlain"])
    got = [r6(ha), r6(hb), r6(wa), r6(wb), r6(ha * 10000 / lot), r6(lot), r6(mark)]
    want = [s["holderA_USDG"], s["holderB_USDG"], s["writerA_vsPlain_USDG"], s["writerB_vsPlain_USDG"], s["holderA_bp"],
            s["lotValueAtOpenUSDG"], s["markUSDG"]]
    if got != want:
        bad.append(dict(token=t, day=day, got=got, want=want))
    # mirror: writer A - writer B == -(holder A - holder B) in token units on the rational branch
res["recomputedFromDayFields"] = dict(days=len(forked), differing=bad)

# ---- run2 vs run1 -------------------------------------------------------------------------------------------------------
def diff(a, b, path, out, ign):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in set(a) | set(b):
            if k in ("blockHash", "parentBlockHash", "runSeconds"):
                if a.get(k) != b.get(k):
                    ign.append(path + "." + k)
                continue
            diff(a.get(k), b.get(k), f"{path}.{k}", out, ign)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            diff(x, y, f"{path}[{i}]", out, ign)
    elif a != b:
        out.append(path)


rep = {}
for t in ("NVDA", "SPCX", "QQQ"):
    for f in sorted((RUN2 / t).glob("20*.json")):
        out, ign = [], []
        b = json.loads(f.read_text())
        diff(files[(t, f.stem)], b, "", out, ign)
        rep[f"{t} {f.stem}"] = dict(outcome=b["outcome"], otherDifferences=out,
                                    blockHashDiffs=sum(1 for p in ign if not p.endswith("runSeconds")))
res["repeat"] = dict(days=rep, subsetEqualsPrereg=sorted(rep) == sorted(PRE["repeatability"]["subset"]),
                     blockHashRange=[min(v["blockHashDiffs"] for v in rep.values()), max(v["blockHashDiffs"] for v in rep.values())],
                     allPass=all(not v["otherDifferences"] for v in rep.values()))
import random, csv  # noqa: E402
rng = random.Random(PRE["repeatability"]["seed"])
rows = [r for r in csv.DictReader(open(REPO / "research/floor-curator/results/terms.csv"))
        if r["asset"] in PRE["days"]["list"] and r["date"] in PRE["days"]["list"][r["asset"]]]
pool = [f"{r['asset']} {r['date']}" for r in rows if r["outcome"] == "knockOut"]
ko = sorted(rng.sample(pool, 2))
rest = [f"{r['asset']} {r['date']}" for r in rows if f"{r['asset']} {r['date']}" not in ko]
six = sorted(rng.sample(rest, 6))
res["repeat"]["redrawn"] = sorted(ko + six)
res["repeat"]["redrawEqualsPrereg"] = sorted(ko + six) == sorted(PRE["repeatability"]["subset"])

(HERE / "out/evidence_check.json").write_text(json.dumps(res, indent=1) + "\n")
print(json.dumps({k: v for k, v in res.items() if k != "repeat"}, indent=1)[:4000])
print(json.dumps({k: v for k, v in res["repeat"].items() if k != "days"}, indent=1))
