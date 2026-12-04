#!/usr/bin/env python3
"""Per-day table, comparison with the floor-curator model, and statistics (no RPC).

usage: python3 report.py evidence/run1
writes: DAYS.md, evidence/comparison-run1.json, evidence/stats-run1.json; prints README tables to stdout.
"""
import csv, glob, json, os, statistics, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
PREREG = json.load(open(os.path.join(HERE, "PREREG.json")))
OUTCOME_MAP = {"exercise": "liveExercise"}


def model_rows():
    rows = csv.DictReader(open(os.path.join(ROOT, "research", "floor-curator", "results", "terms.csv")))
    return {r["date"]: r for r in rows if r["asset"] == "ETH"}


def f(x):
    return float(x) if x not in ("", None) else None


def tol(fork):
    return max(0.10, 0.002 * abs(fork))


def load(d):
    out = {}
    for p in sorted(glob.glob(os.path.join(d, "ETH-*.json"))):
        r = json.load(open(p))
        if "results" in r:
            out[r["day"]] = r
    return out


def lens_ok(r):
    lv = r.get("lensVsExecution", {})
    return all(v["baseBoughtEqual"] and v["netQuoteEqual"] for v in lv.values()) if lv else None


def failed_summary(r):
    fp = r.get("failedPath", {})
    parts = []
    for k in ("bid", "atDecision", "afterFullExercise", "atExpiry"):
        if k in fp:
            v = fp[k]
            if k == "bid":
                parts.append("bid " + "/".join(f"{n}:{v[n]['revert']}" for n in sorted(v)) +
                             (", no token moved" if all(v[n][x] == "0" for n in v for x in v[n] if x.endswith("InBidBlock")) else ", TOKENS MOVED"))
            else:
                parts.append(k + " " + "/".join(f"{n}:{v[n]['reason'] or 'ok'}" for n in sorted(v)))
    return "; ".join(parts) or "-"


def summarize(xs, labels):
    n = len(xs)
    tot = sum(xs)
    order = sorted(range(n), key=lambda i: -abs(xs[i]))
    top1 = order[:1]
    top3 = order[:3]
    s1 = sum(xs[i] for i in top1)
    s3 = sum(xs[i] for i in top3)
    return {"n": n, "mean": tot / n if n else None, "median": statistics.median(xs) if n else None,
            "sum": tot,
            "largestDay": labels[top1[0]] if n else None, "largestDayValue": s1,
            "largestDayShareOfMean": (s1 / tot) if tot else None,
            "meanWithoutLargestDay": (tot - s1) / (n - 1) if n > 1 else None,
            "largestThreeDays": [labels[i] for i in top3], "largestThreeShareOfMean": (s3 / tot) if tot else None,
            "meanWithoutLargestThree": (tot - s3) / (n - 3) if n > 3 else None}


def main(d):
    runs = load(d)
    model = model_rows()
    days = PREREG["days"]["list"]
    comp, rows_md = [], []
    agree_cls = agree_ab = 0
    for day in days:
        m = model[day]
        r = runs.get(day)
        if r is None:
            comp.append({"day": day, "ran": False})
            continue
        x = r["results"]
        lot = x["lotValueOpen_USDC"]
        bp = lambda v: v / lot * 1e4
        m_out = OUTCOME_MAP.get(m["outcome"], m["outcome"])
        mA = f(m["holderBp_f2500"]) or 0.0
        mB = f(m["holderBp_f0"]) or 0.0
        fAB = x["holderAminusB_bp"]
        mAB = mA - mB
        c = {"day": day, "ran": True, "modelOutcome": m_out, "forkOutcome": r["outcome"],
             "outcomeEqual": m_out == r["outcome"],
             "holderAminusB_bp": {"fork": fAB, "model": mAB, "diff": fAB - mAB, "tol": tol(fAB), "ok": abs(fAB - mAB) <= tol(fAB)}}
        for name, fv, mv in (("holderA_bp", x["holderA"]["net_bp"], mA), ("holderB_bp", x["holderB"]["net_bp"], mB),
                             ("premiumA_bp", bp(x["premiumA_USDC"]), f(m["premiumBp_f2500"]) if r["bid"]["A"]["ok"] else 0.0),
                             ("premiumB_bp", bp(x["premiumB_USDC"]), f(m["premiumBp_f0"]) if r["bid"]["B"]["ok"] else 0.0)):
            if mv is None:
                mv = 0.0
            c[name] = {"fork": fv, "model": mv, "diff": fv - mv, "tol": tol(fv), "ok": abs(fv - mv) <= tol(fv)}
        # writer vs plain against the zero-sum mirror: fork writer vs plain + fork holder. The model's writer is
        # -holder with a plain LP removed at the same moment; on knock-out days the model also reports
        # heldPlainAdj (writer's cap-time quote minus a plain LP held to 23:59, fee-free, per unit base).
        held = f(m.get("heldPlainAdj"))
        for n in ("A", "B"):
            zs = x["writer" + n]["vsPlain_bp"] + x["holder" + n]["net_bp"]
            c["writer" + n + "_plusHolder_bp"] = zs
            if r["outcome"] == "knockOut" and held is not None:
                c["writer" + n + "_feeResidual_bp"] = zs - held * 1e4
        c["modelHeldPlainAdj_bp"] = held * 1e4 if held is not None else None
        agree_cls += c["outcomeEqual"]
        agree_ab += c["holderAminusB_bp"]["ok"]
        comp.append(c)
        hA, hB = x["holderA"], x["holderB"]
        pA, pB = x["premiumA_USDC"], x["premiumB_USDC"]
        recvA = int(hA["usdcDelta"]) / 1e6 + pA
        recvB = int(hB["usdcDelta"]) / 1e6 + pB
        rows_md.append([day, m_out, r["outcome"], r["realSwaps"], f"{pA:.4f}", f"{pB:.4f}",
                        f"{int(hA['wethDelta'])/1e18:.6f}", f"{recvA:.4f}", f"{int(hB['wethDelta'])/1e18:.6f}", f"{recvB:.4f}",
                        f"{hA['net_USDC']:.4f}", f"{hB['net_USDC']:.4f}", f"{x['holderAminusB_USDC']:.4f}",
                        f"{fAB:.3f}", f"{mAB:.3f}", "yes" if c["holderAminusB_bp"]["ok"] else "NO",
                        f"{x['writerA']['vsPlain_USDC']:.4f}", f"{x['writerB']['vsPlain_USDC']:.4f}",
                        {None: "-", True: "equal", False: "DIFF"}[lens_ok(r)],
                        "0" if r["conservation"]["zero"] else "NONZERO", failed_summary(r)])
    ran = [c for c in comp if c["ran"]]
    disagreements = [c for c in ran if not c["outcomeEqual"] or not c["holderAminusB_bp"]["ok"]]
    other_dis = [{"day": c["day"], "field": k, **c[k]} for c in ran for k in ("holderA_bp", "holderB_bp", "premiumA_bp", "premiumB_bp") if not c[k]["ok"]]
    summary = {"daysRan": len(ran), "daysListed": len(days), "notRan": [c["day"] for c in comp if not c["ran"]],
               "outcomeAgree": agree_cls, "holderAminusBAgree": agree_ab,
               "maxAbsDiff_bp": {k: max((abs(c[k]["diff"]) for c in ran), default=None) for k in ("holderAminusB_bp", "holderA_bp", "holderB_bp", "premiumA_bp", "premiumB_bp")},
               "disagreements": disagreements, "otherFieldDisagreements": other_dis,
               "tolerance": PREREG["comparisonWithModel"]["tolerance"]}
    os.makedirs(os.path.join(HERE, "evidence"), exist_ok=True)
    tag = os.path.basename(os.path.normpath(d))
    json.dump({"summary": summary, "days": comp}, open(os.path.join(HERE, "evidence", f"comparison-{tag}.json"), "w"), indent=1)

    # statistics
    series = {}
    labels = [day for day in days if day in runs]
    sold = [day for day in labels if runs[day]["bid"]["A"]["ok"] or runs[day]["bid"]["B"]["ok"]]
    def col(fn, ds):
        return [fn(runs[day]["results"]) for day in ds]
    defs = {
        "premiumA_USDC": lambda x: x["premiumA_USDC"], "premiumB_USDC": lambda x: x["premiumB_USDC"],
        "holderA_USDC": lambda x: x["holderA"]["net_USDC"], "holderB_USDC": lambda x: x["holderB"]["net_USDC"],
        "holderAminusB_USDC": lambda x: x["holderAminusB_USDC"],
        "writerA_vsPlain_USDC": lambda x: x["writerA"]["vsPlain_USDC"], "writerB_vsPlain_USDC": lambda x: x["writerB"]["vsPlain_USDC"],
        "premiumA_bp": lambda x: x["premiumA_USDC"] / x["lotValueOpen_USDC"] * 1e4,
        "premiumB_bp": lambda x: x["premiumB_USDC"] / x["lotValueOpen_USDC"] * 1e4,
        "holderA_bp": lambda x: x["holderA"]["net_bp"], "holderB_bp": lambda x: x["holderB"]["net_bp"],
        "holderAminusB_bp": lambda x: x["holderAminusB_bp"],
        "writerA_vsPlain_bp": lambda x: x["writerA"]["vsPlain_bp"], "writerB_vsPlain_bp": lambda x: x["writerB"]["vsPlain_bp"],
    }
    for k, fn in defs.items():
        series[k] = {"allDays": summarize(col(fn, labels), labels), "soldDays": summarize(col(fn, sold), sold)}
    classes = {}
    for day in labels:
        classes[runs[day]["outcome"]] = classes.get(runs[day]["outcome"], 0) + 1
    stats = {"classes": classes, "daysRan": len(labels), "soldDays": len(sold), "series": series}
    json.dump(stats, open(os.path.join(HERE, "evidence", f"stats-{tag}.json"), "w"), indent=1)

    hdr = ["day", "model", "fork", "real swaps", "premium A", "premium B", "WETH to holder A", "USDC to holder A excl. premium",
           "WETH to holder B", "USDC to holder B excl. premium", "holder A net", "holder B net", "A-B USDC", "A-B bp",
           "model A-B bp", "A-B agrees", "writer A vs plain", "writer B vs plain", "lens vs exec", "sum of deltas", "failed path"]
    L = ["# Every ETH day, one row each (`evidence/" + tag + "`)", "",
         "USDC unless stated; bp of the lot's value at the open (10 WETH range base x opening price). Holder net = WETH received x decision price + USDC received - premium - strike. "
         "Writer vs plain = writer's token deltas valued at the decision price minus the plain LP's (hook A's floor is netted in writer A's own deltas). "
         "WETH/USDC to holder = the holder's token deltas excluding the premium (USDC is claim minus strike paid). "
         "`failed path`: the reverting branch probed that day (see README).", "",
         "| " + " | ".join(hdr) + " |", "|" + "---|" * len(hdr)]
    for row in rows_md:
        L.append("| " + " | ".join(str(v) for v in row) + " |")
    if summary["notRan"]:
        L += ["", "Did not run: " + ", ".join(summary["notRan"])]
    open(os.path.join(HERE, "DAYS.md"), "w").write("\n".join(L) + "\n")

    print(json.dumps({k: v for k, v in summary.items() if k != "disagreements"}, indent=1)[:3000])
    print("disagreements:", json.dumps(disagreements, indent=1)[:4000])
    print(json.dumps(stats["classes"]))
    print("knock-out decomposition (bp): day, writerA+holderA, writerB+holderB, model heldPlainAdj, residual A, residual B")
    for c in ran:
        if c["forkOutcome"] == "knockOut":
            print(c["day"], round(c["writerA_plusHolder_bp"], 3), round(c["writerB_plusHolder_bp"], 3), round(c["modelHeldPlainAdj_bp"] or 0, 3),
                  round(c.get("writerA_feeResidual_bp", 0), 3), round(c.get("writerB_feeResidual_bp", 0), 3))
    nz = [(c["day"], round(c["writerA_plusHolder_bp"], 6), round(c["writerB_plusHolder_bp"], 6)) for c in ran if c["forkOutcome"] != "knockOut"]
    print("non-knock-out days: max |writer vs plain + holder| bp:", max((max(abs(a), abs(b)) for _, a, b in nz), default=None))
    for k in defs:
        a, s = series[k]["allDays"], series[k]["soldDays"]
        print(f"{k}: all n={a['n']} mean={a['mean']:.4f} median={a['median']:.4f} top1={a['largestDay']} share1={a['largestDayShareOfMean']} top3={a['largestThreeDays']} share3={a['largestThreeShareOfMean']} mean-1={a['meanWithoutLargestDay']} mean-3={a['meanWithoutLargestThree']} | sold n={s['n']} mean={s['mean']:.4f} median={s['median']:.4f}")


if __name__ == "__main__":
    main(sys.argv[1])
