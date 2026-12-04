#!/usr/bin/env python3
"""Tables and summary for research/knockout-real-liquidity (no RPC).

usage: python3 report.py [evidence]     -> evidence/summary.json and evidence/tables.md
"""
import json, os, sys, glob

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.abspath(os.path.join(HERE, ".."))
EV = os.path.join(HERE, sys.argv[1] if len(sys.argv) > 1 else "evidence")
DAYS = [("SPCX", d) for d in ("2026-08-04", "2026-08-07", "2026-08-12", "2026-09-03", "2026-10-02", "2026-10-05", "2026-10-20", "2026-11-23")] + \
       [("NVDA", "2026-11-23")] + [("ETH", d) for d in ("2026-09-11", "2026-09-18", "2026-10-29", "2026-10-31", "2026-11-04")]


def g(d, prefix):
    for k, v in d.items():
        if k.startswith(prefix):
            return v
    raise KeyError(prefix)


def row(r):
    res = r["results"]
    fees = res["fees_valuedAtRealDecisionPrice"]
    lens = [all(v for k, v in x.items() if k.endswith("Equal")) for x in r["lensVsExecution"].values()]
    drift = r["drift"]
    return {
        "outcome": r["outcome"], "holderActions": r["holderActions"],
        "holderA": g(res["holderA"], "net_"), "holderB": g(res["holderB"], "net_"),
        "writerA_vsPlain": g(res["writerA"], "vsPlain_") , "writerB_vsPlain": g(res["writerB"], "vsPlain_"),
        "writerA_vsPlain_bp": res["writerA"]["vsPlain_bp"], "writerB_vsPlain_bp": res["writerB"]["vsPlain_bp"],
        "premiumA": g(res, "premiumA_"), "premiumB": g(res, "premiumB_"), "lotValueOpen": g(res, "lotValueOpen_"),
        "fee_writerA_pre": fees["A"]["preKnockOut"]["value"], "fee_writerA_post": fees["A"]["postKnockOut"]["value"] if fees["A"]["postKnockOut"] else None,
        "fee_writerB_pre": fees["B"]["preKnockOut"]["value"], "fee_writerB_post": fees["B"]["postKnockOut"]["value"] if fees["B"]["postKnockOut"] else None,
        "fee_plain_pre": fees["plain"]["preKnockOut"]["value"], "fee_plain_post": fees["plain"]["postKnockOut"]["value"] if fees["plain"]["postKnockOut"] else None,
        "writerFeeSource": fees["A"]["preKnockOut"].get("source"),
        "writerFeeDirectA": fees["A"]["preKnockOut_directRead"]["value"],
        "driftMaxAbs": {n: drift[n]["maxAbs"] for n in ("A", "B", "plain")},
        "driftMeanAbs": {n: (drift[n]["sumAbs"] / drift["amountSwaps"] if drift["amountSwaps"] else 0.0) for n in ("A", "B", "plain")},
        "driftAtBid": r["bidMark"]["tickDrift"], "driftAtDecision": r["decisionMark"]["tickDrift"],
        "atPriceLimit": {n: drift[n]["atPriceLimit"] for n in ("A", "B", "plain")},
        "knockOutMove": r["knockOutMove"], "replayedMoves": r["replayedMoves"], "realSwaps": r["realSwaps"],
        "mismatchAB": r["replayCounters"]["mismatchAB"], "firstMismatchAP": r["replayCounters"]["firstMismatchAP"],
        "writerPositionLiquidityAtDecision": r["writerPositionLiquidityAtDecision"],
        "conservation": r["conservation"]["zero"], "hookResidualZero": all(v == "0" for d in r["hookResidualClaims"].values() for v in d.values()),
        "lensEqualsExecution": (all(lens) if lens else None), "lensChecks": len(lens),
        "localPlainDecisionPrice": res["atLocalPlainPrice"]["decisionPrice"], "realDecisionPrice": g(res, "decisionPrice_"),
        "atLocalPlainPrice": res["atLocalPlainPrice"],
        "background": {k: v for k, v in r["background"].items() if k in ("kind", "positions", "spanLo", "spanHi", "realSpacing", "localSpacing", "localDividesReal", "logLiquidityCheck", "liquidity", "tickLower", "tickUpper")},
        "tickSpacingLocal": r["tickSpacing"],
    }


def load(method, tok, day):
    p = os.path.join(EV, method, f"{tok}-{day}.json")
    return json.load(open(p)) if os.path.exists(p) else None


def original(tok, day):
    if tok == "ETH":
        r = json.load(open(os.path.join(R, "eth-floor-everyday", "evidence", "run1", f"ETH-{day}.json")))
    else:
        r = json.load(open(os.path.join(R, "stock-floor-second-driver", "evidence", "run1", f"{tok}-{day}.json")))
    res = r["results"]
    return {"outcome": r["outcome"], "holderA": g(res["holderA"], "net_"), "holderB": g(res["holderB"], "net_"),
            "writerA_vsPlain": g(res["writerA"], "vsPlain_"), "writerB_vsPlain": g(res["writerB"], "vsPlain_"),
            "premiumA": g(res, "premiumA_"), "premiumB": g(res, "premiumB_")}


out = {"days": {}, "notRun": []}
for tok, day in DAYS:
    c, rl, rp = load("committed", tok, day), load("real", tok, day), load("realLp", tok, day)
    if not c or not rl or not rp:
        out["notRun"].append(f"{tok} {day}")
        continue
    rc, rr, rlp = row(c), row(rl), row(rp)
    rlp["lpEvents"] = rp["lpEvents"]
    o = original(tok, day)
    reproduce = {k: abs(rc[k] - o[k]) for k in ("holderA", "holderB", "writerA_vsPlain", "writerB_vsPlain", "premiumA", "premiumB")}
    reproduce["outcomeEqual"] = rc["outcome"] == o["outcome"]
    KEYS = ("holderA", "holderB", "writerA_vsPlain", "writerB_vsPlain", "writerA_vsPlain_bp", "writerB_vsPlain_bp",
            "fee_writerA_pre", "fee_writerB_pre", "fee_plain_pre", "fee_plain_post")
    out["days"][f"{tok} {day}"] = {"committed": rc, "real": rr, "realLp": rlp,
                                    "realMinusCommitted": {k: (None if rr[k] is None or rc[k] is None else rr[k] - rc[k]) for k in KEYS},
                                    "realLpMinusCommitted": {k: (None if rlp[k] is None or rc[k] is None else rlp[k] - rc[k]) for k in KEYS},
                                    "committedHereVsOriginalEvidence_absDiff": reproduce,
                                    "outcomeClassChanged": {"real": rc["outcome"] != rr["outcome"], "realLp": rc["outcome"] != rlp["outcome"]}}

# full-history writer means, substituted like research/stock-floor-everyday-full/README.md
summ = json.load(open(os.path.join(R, "stock-floor-everyday-full", "evidence", "summary.json")))
cmp2 = {(x["token"], x["day"]): x for x in json.load(open(os.path.join(R, "stock-floor-second-driver", "evidence", "comparison-run1.json")))}
eth_stats = json.load(open(os.path.join(R, "eth-floor-everyday", "evidence", "stats-run1.json")))
means = {}
for tok in ("NVDA", "SPCX", "ETH"):
    days = [(t, d) for t, d in DAYS if t == tok and f"{t} {d}" in out["days"]]
    m = {}
    for side in ("A", "B"):
        if tok == "ETH":
            ser = eth_stats["series"][f"writer{side}_vsPlain_USDC"]["allDays"]
            n, base = ser["n"], ser["mean"]
            old = {d: original(tok, d)[f"writer{side}_vsPlain"] for _, d in days}  # committed ETH evidence = full replay, uniform background
            second = None
        else:
            ser = summ["tokens"][tok]["combined"]["series"][f"writer{side}_vsPlain_USDG"]
            n, base = ser["n"], float(ser["mean"])
            old = {d: cmp2[(tok, d)][f"writer{side}VsPlain"]["old"] for _, d in days}  # committed sampled-path evidence
            second = base + sum(cmp2[(tok, d)][f"writer{side}VsPlain"]["mine"] - old[d] for _, d in days) / n
        here_c = base + sum(out["days"][f"{tok} {d}"]["committed"][f"writer{side}_vsPlain"] - old[d] for _, d in days) / n
        real = base + sum(out["days"][f"{tok} {d}"]["real"][f"writer{side}_vsPlain"] - old[d] for _, d in days) / n
        rlp = base + sum(out["days"][f"{tok} {d}"]["realLp"][f"writer{side}_vsPlain"] - old[d] for _, d in days) / n
        same = [d for _, d in days if out["days"][f"{tok} {d}"]["realLp"]["outcome"] == out["days"][f"{tok} {d}"]["committed"]["outcome"]]
        rlp_same = base + sum((out["days"][f"{tok} {d}"]["realLp" if d in same else "committed"][f"writer{side}_vsPlain"] - old[d]) for _, d in days) / n
        m[side] = {"n": n, "knockOutDaysSubstituted": len(days), "committedMean": base,
                   "substitutedRealLpSameClassOnly": rlp_same, "realLpSameClassDays": len(same),
                   "substitutedSecondDriver": second, "substitutedCommittedMethodHere": here_c, "substitutedRealMethod": real,
                   "substitutedRealLpMethod": rlp, "realMinusCommittedMethodHere": real - here_c, "realLpMinusCommittedMethodHere": rlp - here_c}
    means[tok] = m
out["fullHistoryWriterMeans"] = means
out["meansNote"] = ("Stock: committed mean = research/stock-floor-everyday-full/evidence/summary.json combined series (sampled-path "
                    "values on the knock-out days); each substitution replaces only the knock-out days' writer-vs-plain values. "
                    "ETH: committed mean = research/eth-floor-everyday/evidence/stats-run1.json (its knock-out days were already a "
                    "full replay on a uniform background, so the 'committed method here' substitution equals it up to the hook salt).")
json.dump(out, open(os.path.join(EV, "summary.json"), "w"), indent=1)

# markdown tables
L = []
f2 = lambda x: "-" if x is None else f"{x:.2f}"
fs = lambda x: "-" if x is None else f"{x:+.2f}"
L.append("| token-day | method | outcome | holder A | holder B | writer A vs plain | writer B vs plain | fee writer A pre / post | fee writer B pre / post | fee plain pre / post | max drift A / B / plain | drift at bid (A/B/plain) | drift at decision (A/B/plain) | conservation | lens = exec |")
L.append("|---|---|---|---:|---:|---:|---:|---|---|---|---|---|---|---|---|")
for k, v in out["days"].items():
    for mth in ("committed", "real", "realLp"):
        x = v[mth]
        dd = lambda d: "/".join(str(d[n]) for n in ("A", "B", "plain"))
        L.append(f"| {k} | {mth} | {x['outcome']} | {f2(x['holderA'])} | {f2(x['holderB'])} | {f2(x['writerA_vsPlain'])} | {f2(x['writerB_vsPlain'])} | "
                 f"{f2(x['fee_writerA_pre'])} / {f2(x['fee_writerA_post'])} | {f2(x['fee_writerB_pre'])} / {f2(x['fee_writerB_post'])} | "
                 f"{f2(x['fee_plain_pre'])} / {f2(x['fee_plain_post'])} | {dd(x['driftMaxAbs'])} | {dd(x['driftAtBid'])} | {dd(x['driftAtDecision'])} | "
                 f"{'0' if x['conservation'] else 'NOT 0'} | {'-' if x['lensEqualsExecution'] is None else ('equal' if x['lensEqualsExecution'] else 'DIFFERENT')} |")
L.append("")
L.append("| token-day | method | minus committed: writer A vs plain (USDG/USDC, bp) | writer B vs plain | plain fee before KO | plain fee after KO | writer fee before KO | knock-out move (committed / this) | mean abs drift A / plain (ticks) | log liquidity = opening profile | Mint / Burn events (segment ops) |")
L.append("|---|---|---|---|---:|---:|---:|---|---|---|---|")
for k, v in out["days"].items():
    for mth in ("real", "realLp"):
        d = v[mth + "MinusCommitted"]
        rr, rc = v[mth], v["committed"]
        lc = v["real"]["background"]["logLiquidityCheck"]
        lpe = v["realLp"]["lpEvents"]
        L.append(f"| {k} | {mth} | {d['writerA_vsPlain']:+.2f} ({d['writerA_vsPlain_bp']:+.2f} bp) | {d['writerB_vsPlain']:+.2f} ({d['writerB_vsPlain_bp']:+.2f} bp) | "
                 f"{fs(d['fee_plain_pre'])} | {fs(d['fee_plain_post'])} | {fs(d['fee_writerA_pre'])} | {rc['knockOutMove']['A']} / {rr['knockOutMove']['A'] or 'none'} | "
                 f"{rr['driftMeanAbs']['A']:.1f} / {rr['driftMeanAbs']['plain']:.1f} | {lc['equal']}/{lc['swaps'] if mth == 'real' else '-'} | "
                 f"{(str(lpe['mints']) + ' / ' + str(lpe['burns']) + ' (' + str(lpe['segmentOps']) + ')') if mth == 'realLp' else '-'} |")
L.append("")
L.append("| token | side | days | committed mean | 2nd driver substituted | committed method here, substituted | real substituted | realLp substituted | realLp only where the class is unchanged | real - committed method | realLp - committed method |")
L.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
for tok, m in means.items():
    for side, x in m.items():
        L.append(f"| {tok} | writer {side} | {x['n']} | {x['committedMean']:+.2f} | {f2(x['substitutedSecondDriver'])} | {x['substitutedCommittedMethodHere']:+.2f} | "
                 f"{x['substitutedRealMethod']:+.2f} | {x['substitutedRealLpMethod']:+.2f} | {x['substitutedRealLpSameClassOnly']:+.2f} ({x['realLpSameClassDays']} days) | {x['realMinusCommittedMethodHere']:+.2f} | {x['realLpMinusCommittedMethodHere']:+.2f} |")
open(os.path.join(EV, "tables.md"), "w").write("\n".join(L) + "\n")
print("\n".join(L))
print("notRun", out["notRun"])
print("reproduce max", {k: max(v["committedHereVsOriginalEvidence_absDiff"][k] for v in out["days"].values()) for k in ("holderA", "holderB", "writerA_vsPlain", "writerB_vsPlain", "premiumA", "premiumB")},
      all(v["committedHereVsOriginalEvidence_absDiff"]["outcomeEqual"] for v in out["days"].values()))
