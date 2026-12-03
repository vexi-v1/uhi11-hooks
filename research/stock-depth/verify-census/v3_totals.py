#!/usr/bin/env python3
"""Offline: totals from v2 (my own chain-derived numbers) and a per-swap diff against census/results/03-buys.csv
(the census output is read as data only, to compare)."""
import csv
import statistics
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal

import vc

pl, pin = vc.pools()
d = vc.load(vc.OUT / "v2-swaps.json")
rows = d["rows"]


def summ(rs):
    if not rs:
        return {"count": 0}
    n = sum(Decimal(r["Q"]) for r in rs)
    i = sum(Decimal(r["impact"]) for r in rs)
    return {"count": len(rs), "notionalUsd": round(float(n), 2), "impactUsd": round(float(i), 4),
            "impactBpOfNotional": round(float(i / n * 10000), 2),
            "medianImpactBp": round(statistics.median(r["impactBp"] for r in rs), 2)}


out = {"problems": d["problems"], "pools": {}}
vol = sum(p["vol30d"] for p in pl)
for sym in ["ANT", "NVDA", "SPCX", "QQQ", "ALL"]:
    rs = [r for r in rows if sym == "ALL" or r["sym"] == sym]
    day = Counter(datetime.fromtimestamp(r["ts"], timezone.utc).strftime("%Y-%m-%d") for r in rs)
    o = {"all": summ(rs), "reverted": summ([r for r in rs if r["reverted"]]),
         "persistent": summ([r for r in rs if not r["reverted"]]),
         "revDtMedian": statistics.median([r["revDt"] for r in rs if r["reverted"]]) if any(r["reverted"] for r in rs) else None,
         "ge10k": summ([r for r in rs if Decimal(r["Q"]) >= 10000]), "ge50k": summ([r for r in rs if Decimal(r["Q"]) >= 50000]),
         "ge100k": summ([r for r in rs if Decimal(r["Q"]) >= 100000]),
         "maxNotional": max(float(r["Q"]) for r in rs), "topDays": day.most_common(3),
         "preSrc": Counter(r["preSrc"] for r in rs)}
    if sym == "ANT":
        o["exclListingDay"] = summ([r for r in rs if datetime.fromtimestamp(r["ts"], timezone.utc).strftime("%Y-%m-%d") != "2026-11-19"])
    if sym == "ALL":
        o["shareOfVolume"] = float(sum(Decimal(r["Q"]) for r in rs)) / vol
        o["vol30dFourPools"] = vol
    out["pools"][sym] = o

# per-swap diff vs census CSV
cen = {(r["symbol"], int(r["block"]), int(r["logIndex"])): r for r in csv.DictReader(
    open(vc.HERE.parent / "census" / "results" / "03-buys.csv"))}
mine = {(r["sym"], r["block"], r["logIndex"]): r for r in rows}
diff = {"onlyCensus": sorted(set(cen) - set(mine)), "onlyMine": sorted(set(mine) - set(cen)), "maxAbsImpactDiff": 0,
        "maxAbsNotionalDiff": 0, "txMismatch": 0, "revertedMismatch": 0}
for k in set(cen) & set(mine):
    a, b = cen[k], mine[k]
    diff["maxAbsImpactDiff"] = max(diff["maxAbsImpactDiff"], abs(float(a["impactUsd"]) - float(b["impact"])))
    diff["maxAbsNotionalDiff"] = max(diff["maxAbsNotionalDiff"], abs(float(a["notionalUsd"]) - float(b["Q"])))
    diff["txMismatch"] += a["tx"] != b["tx"]
    diff["revertedMismatch"] += (a["reverted"] == "True") != b["reverted"]
out["diffVsCensus"] = diff
vc.save(vc.OUT / "v3-totals.json", out, indent=1)
import json
print(json.dumps(out, indent=1, default=str))
