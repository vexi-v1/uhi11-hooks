#!/usr/bin/env python3
"""Per-day table of this driver's evidence (no RPC). usage: python3 report.py evidence/run1 > evidence/table-run1.md"""
import json, os, sys, glob

d = sys.argv[1]
rows = []
for f in sorted(glob.glob(os.path.join(d, "*.json"))):
    r = json.load(open(f))
    if "results" not in r:
        continue
    x = r["results"]
    c = r["replayCounters"]
    lv = r.get("lensVsExecution", {})
    lens_ok = all(v["baseBoughtEqual"] and v["netQuoteEqual"] for v in lv.values()) if lv else None
    rows.append((r["token"], r["day"], r["outcome"], r["realSwaps"], c["swapsReplayed"],
                 f"{x['premiumA_USDG']:.4f}", f"{x['premiumB_USDG']:.4f}",
                 f"{x['holderA']['net_USDG']:.4f}", f"{x['holderB']['net_USDG']:.4f}",
                 f"{x['holderAminusB_USDG']:.4f}", f"{x['holderAminusB_bp']:.3f}",
                 f"{x['writerA']['vsPlain_USDG']:.4f}", f"{x['writerB']['vsPlain_USDG']:.4f}",
                 "/".join(r["holderActions"].values()),
                 {None: "-", True: "equal", False: "DIFF"}[lens_ok],
                 "0" if r["conservation"]["zero"] else "NONZERO",
                 f"{c['mismatchAB']}", "yes" if r["decisionMark"]["equal"] else "NO"))
hdr = ["token", "day", "outcome", "real swaps", "replayed moves", "premium A", "premium B", "holder A", "holder B",
       "A-B", "A-B bp", "writer A vs plain", "writer B vs plain", "holder actions A/B", "lens vs exec",
       "sum of deltas", "A/B delta mismatches", "decision price = real"]
print("| " + " | ".join(hdr) + " |")
print("|" + "---|" * len(hdr))
for r in rows:
    print("| " + " | ".join(str(v) for v in r) + " |")
