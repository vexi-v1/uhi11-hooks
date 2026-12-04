#!/usr/bin/env python3
"""Lot-size table (PREREG addendum2): realLp at 100 tokens (evidence/realLp) against 10 and 1 (evidence/lot10, lot1).
Usage: python3 lot_report.py  ->  evidence/lot-tables.md, evidence/lot-summary.json"""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))
DAYS = ["SPCX-2026-08-12", "SPCX-2026-09-03", "SPCX-2026-10-02", "SPCX-2026-10-05", "SPCX-2026-11-23", "NVDA-2026-11-23"]
LOTS = [("100", "realLp"), ("10", "lot10"), ("1", "lot1")]


def load(folder, day):
    p = os.path.join(HERE, "evidence", folder, day + ".json")
    return json.load(open(p)) if os.path.exists(p) else None


rows, out = [], []
for day in DAYS:
    for lot, folder in LOTS:
        d = load(folder, day)
        if d is None:
            rows.append({"day": day, "lot": lot, "missing": True})
            continue
        r, dr = d["results"], d["drift"]["plain"]
        cons = d.get("conservation", {})
        lens = d.get("lensVsExecution")
        rows.append({
            "day": day, "lot": lot, "outcome": d["outcome"],
            "knockOutMove": d.get("knockOutMove"),
            "driftAtDecisionTicks": dr["last"], "maxAbsDriftTicks": dr["maxAbs"], "atPriceLimit": dr["atPriceLimit"],
            "lotValueOpen_USDG": r["lotValueOpen_USDG"],
            "writerA_vsPlain_bp": r["writerA"]["vsPlain_bp"], "writerB_vsPlain_bp": r["writerB"]["vsPlain_bp"],
            "writerA_vsPlain_USDG": r["writerA"]["vsPlain_USDG"], "writerB_vsPlain_USDG": r["writerB"]["vsPlain_USDG"],
            "holderAminusB_bp": r["holderAminusB_bp"],
            "premiumA_bp": r["premiumA_USDG"] / r["lotValueOpen_USDG"] * 10000,
            "conservation": cons, "lensVsExecution": lens,
        })

out.append("| day | lot (tokens) | outcome | drift at decision (ticks) | max drift | writer A vs plain (bp) | writer B vs plain (bp) | holder A - B (bp) |")
out.append("|---|---|---|---|---|---|---|---|")
for x in rows:
    if x.get("missing"):
        out.append(f"| {x['day']} | {x['lot']} | not run | | | | | |")
        continue
    out.append(f"| {x['day']} | {x['lot']} | {x['outcome']} | {x['driftAtDecisionTicks']:+d} | {x['maxAbsDriftTicks']} | "
               f"{x['writerA_vsPlain_bp']:+.2f} | {x['writerB_vsPlain_bp']:+.2f} | {x['holderAminusB_bp']:+.2f} |")
open(os.path.join(HERE, "evidence", "lot-tables.md"), "w").write("\n".join(out) + "\n")
json.dump(rows, open(os.path.join(HERE, "evidence", "lot-summary.json"), "w"), indent=1)
print("\n".join(out))
