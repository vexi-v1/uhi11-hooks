#!/usr/bin/env python3
"""Verifier: recompute every README number of research/knockout-real-liquidity from the 42 day files and the committed
evidence, independently of report.py (no RPC). Writes check/recompute.json.

usage: python3 check/recompute.py
"""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))
F = os.path.dirname(HERE)
R = os.path.dirname(F)
DAYS = [("SPCX", d) for d in ("2026-08-04", "2026-08-07", "2026-08-12", "2026-09-03", "2026-10-02", "2026-10-05",
                              "2026-10-20", "2026-11-23")] + [("NVDA", "2026-11-23")] + \
       [("ETH", d) for d in ("2026-09-11", "2026-09-18", "2026-10-29", "2026-10-31", "2026-11-04")]
M = ("committed", "real", "realLp")


def ld(m, t, d):
    return json.load(open(os.path.join(F, "evidence", m, f"{t}-{d}.json")))


def orig(t, d):
    if t == "ETH":
        return json.load(open(os.path.join(R, "eth-floor-everyday", "evidence", "run1", f"ETH-{d}.json")))
    return json.load(open(os.path.join(R, "stock-floor-second-driver", "evidence", "run1", f"{t}-{d}.json")))


def net(x):
    return [v for k, v in x.items() if k.startswith("net_")][0]


def vs(x):
    return [v for k, v in x.items() if k.startswith("vsPlain_") and not k.endswith("_bp")][0]


def fee(r, who, which):
    f = r["results"]["fees_valuedAtRealDecisionPrice"][who][which]
    return None if f is None else f["value"]


out = {"days": {}}
for t, d in DAYS:
    k = f"{t} {d}"
    row = {}
    for m in M:
        r = ld(m, t, d)
        res = r["results"]
        lens = r.get("lensVsExecution") or {}
        dr = r.get("drift") or {}
        row[m] = {
            "outcome": r["outcome"], "holderA": net(res["holderA"]), "holderB": net(res["holderB"]),
            "wA": vs(res["writerA"]), "wB": vs(res["writerB"]), "wA_bp": res["writerA"]["vsPlain_bp"],
            "wB_bp": res["writerB"]["vsPlain_bp"], "lot": [v for kk, v in res.items() if kk.startswith("lotValueOpen")][0],
            "plainPost": fee(r, "plain", "postKnockOut"), "plainPre": fee(r, "plain", "preKnockOut"),
            "wApre": fee(r, "A", "preKnockOut"), "wBpre": fee(r, "B", "preKnockOut"),
            "wApost": fee(r, "A", "postKnockOut"), "wBpost": fee(r, "B", "postKnockOut"),
            "feeSrc": r["results"]["fees_valuedAtRealDecisionPrice"]["A"]["preKnockOut"].get("source"),
            "maxDrift": max(dr[n]["maxAbs"] for n in ("A", "plain")) if dr else None,
            "maxDriftAll": {n: dr[n]["maxAbs"] for n in ("A", "B", "plain")} if dr else None,
            "decDrift": r["decisionMark"].get("tickDrift"), "bidDrift": r["bidMark"].get("tickDrift"),
            "atLimit": sum(dr[n]["atPriceLimit"] for n in ("A", "B", "plain")) if dr else None,
            "mismatchAB": r["replayCounters"]["mismatchAB"], "cons": r["conservation"]["zero"],
            "consStock": r["conservation"]["sumOfDeltasOverTrackedAccounts"].get("stock"),
            "hookRes0": all(v == "0" for x in r["hookResidualClaims"].values() for v in x.values()),
            "lensN": len(lens), "lensOk": all(all(v for kk, v in x.items() if kk.endswith("Equal")) for x in lens.values()),
            "holderActions": r["holderActions"],
            "localLiq": r.get("localLiquidityAtOpening"), "realLiq": (r.get("background") or {}).get("profileAtOpeningTick"),
            "tickMapOk": ((r.get("background") or {}).get("tickMapCheck") or {}).get("equalsLiquidity"),
            "localSpacing": r["tickSpacing"], "realSpacing": (r.get("background") or {}).get("realSpacing"),
            "inited": (r.get("background") or {}).get("realInitializedTicks"),
            "logLiq": (r.get("background") or {}).get("logLiquidityCheck"), "lpEvents": r.get("lpEvents"),
            "writerLiqAtDecision": r["writerPositionLiquidityAtDecision"],
            "lotLiquidity": r.get("lotLiquidity"), "decTick": r["decisionMark"].get("localTick"),
            "realDecTick": r["decisionMark"].get("realTick"), "range": r["range"], "anvilPid": r.get("anvilPid"),
            "started": r.get("startedUtc"), "finished": r.get("finishedUtc"),
        }
    o = orig(t, d)
    ores = o["results"]
    row["origEvidence"] = {"outcome": o["outcome"], "holderA": net(ores["holderA"]), "holderB": net(ores["holderB"]),
                           "wA": vs(ores["writerA"]), "wB": vs(ores["writerB"])}
    row["committedVsOrig_absDiff"] = {kk: abs(row["committed"][kk] - row["origEvidence"][kk]) for kk in ("holderA", "holderB", "wA", "wB")}
    row["realLpMinusC"] = {kk: row["realLp"][kk] - row["committed"][kk] for kk in ("wA", "wB", "wA_bp", "wB_bp")}
    row["realMinusC"] = {kk: row["real"][kk] - row["committed"][kk] for kk in ("wA", "wB", "wA_bp", "wB_bp")}
    out["days"][k] = row

# full-history means
summ = json.load(open(os.path.join(R, "stock-floor-everyday-full", "evidence", "summary.json")))
cmp2 = {(x["token"], x["day"]): x for x in json.load(open(os.path.join(R, "stock-floor-second-driver", "evidence", "comparison-run1.json")))}
eth = json.load(open(os.path.join(R, "eth-floor-everyday", "evidence", "stats-run1.json")))
means = {}
for tok in ("NVDA", "SPCX", "ETH"):
    days = [d for t, d in DAYS if t == tok]
    for side in ("A", "B"):
        w = "w" + side
        if tok == "ETH":
            s = eth["series"][f"writer{side}_vsPlain_USDC"]["allDays"]
            n, base = s["n"], s["mean"]
            old = {d: out["days"][f"ETH {d}"]["origEvidence"][w] for d in days}
            second = {d: old[d] for d in days}
        else:
            s = summ["tokens"][tok]["combined"]["series"][f"writer{side}_vsPlain_USDG"]
            n, base = s["n"], float(s["mean"])
            old = {d: cmp2[(tok, d)][f"writer{side}VsPlain"]["old"] for d in days}
            second = {d: cmp2[(tok, d)][f"writer{side}VsPlain"]["mine"] for d in days}
        sub = lambda vals: base + sum(vals[d] - old[d] for d in days) / n
        val = lambda m: {d: out["days"][f"{tok} {d}"][m][w] for d in days}
        same = {d: (out["days"][f"{tok} {d}"]["realLp"][w] if out["days"][f"{tok} {d}"]["realLp"]["outcome"] ==
                    out["days"][f"{tok} {d}"]["committed"]["outcome"] else second[d]) for d in days}
        means[f"{tok} {side}"] = {"n": n, "base": base, "second": sub(second), "committedHere": sub(val("committed")),
                                  "real": sub(val("real")), "realLp": sub(val("realLp")), "realLpSameClass": sub(same),
                                  "realLpMinusCommitted": sub(val("realLp")) - sub(val("committed"))}
out["means"] = means
json.dump(out, open(os.path.join(HERE, "recompute.json"), "w"), indent=1)

# print a compact view
for k, r in out["days"].items():
    c, rr, rl = r["committed"], r["real"], r["realLp"]
    print(f"{k:16s} {c['outcome'][:6]}/{rr['outcome'][:6]}/{rl['outcome'][:6]} wA {c['wA']:.2f}/{rr['wA']:.2f}/{rl['wA']:.2f} "
          f"wB {c['wB']:.2f}/{rr['wB']:.2f}/{rl['wB']:.2f} pPost {c['plainPost']}/{rr['plainPost']}/{rl['plainPost']} "
          f"wPre {c['wApre']:.2f}/{rr['wApre']:.2f}/{rl['wApre']:.2f} maxD {rr['maxDrift']}/{rl['maxDrift']} "
          f"decD {rr['decDrift']}/{rl['decDrift']} | RL-C wA {r['realLpMinusC']['wA']:+.3f} ({r['realLpMinusC']['wA_bp']:+.3f}bp) "
          f"wB {r['realLpMinusC']['wB']:+.3f} ({r['realLpMinusC']['wB_bp']:+.3f}bp) | R-C wA {r['realMinusC']['wA']:+.3f} "
          f"| C-orig {max(r['committedVsOrig_absDiff'].values())}")
for k, v in means.items():
    print(k, {kk: (round(vv, 4) if isinstance(vv, float) else vv) for kk, vv in v.items()})
