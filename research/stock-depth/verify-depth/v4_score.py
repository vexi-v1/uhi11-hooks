#!/usr/bin/env python3
"""V4: my own size-aware scoring from v2 terms + v3 quotes (cost model text of replay/PREREG.json, re-derived).
Buyer routes (USD): wait = Q(A) at E; early = prem + Q(A-ue) at E; RangeCall: delivery = prem + phys*D*K - cash*S + Q(short),
latch = prem - capcash*S + Q(A), lapse = prem + Q(A). Writer vs plain LP = prem - gross (USD). Output results/v4-score.json"""
import json
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
TERMS = {s: {x["date"]: x for x in v} for s, v in json.loads((HERE / "results/v2-terms.json").read_text())["terms"].items()}
Q = json.loads((HERE / "results/v3-quotes.json").read_text())
SIZES = [10000, 50000, 100000, 250000]


def main():
    cells = {}
    for q in Q:
        x = TERMS[q["sym"]][q["date"]]
        S = q["S"]
        key = f'{q["sym"]}:{S}'
        c = cells.setdefault(key, {"rows": [], "unfill": 0})
        dlv = x["outcome"] == "exercise" and x["phys"] > 0
        if q["QA"] is None or q["QAue"] is None or (dlv and q["short"] > 0 and q["Qshort"] is None):
            c["unfill"] += 1
            continue
        qa, qau, qs = q["QA"] / 1e6, q["QAue"] / 1e6, q["Qshort"] / 1e6
        prem, gross = x["prem"] * S, x["gross"] * S
        D = q["Dr"] / 1e18
        A, sh = q["A"] / 1e18, q["short"] / 1e18
        pE = x["PE"]  # marginal USD/stock at E (end-of-block state; slot0 == path checked in v1)
        if dlv:
            Kusd = x["Kr"] * x["P0"]
            rc = prem + (A - sh) * Kusd - x["cash"] * S + qs   # (A - sh) = delivered units = floor(phys*D)
            saved = qa - qs - (A - sh) * pE
        elif x["outcome"] == "latch":
            rc, saved = prem - x["capcash"] * S + qa, 0.0
        else:
            rc, saved = prem + qa, 0.0
        vw, ve = qa - rc, prem + qau - rc
        c["rows"].append({"date": q["date"], "dlv": dlv, "vw": vw / S * 1e4, "ve": ve / S * 1e4, "vb": min(vw, ve) / S * 1e4,
                          "wr": (prem - gross) / S * 1e4, "saved": saved / S * 1e4, "gross": gross / S * 1e4,
                          "prem": prem / S * 1e4, "excess": (qa - A * pE) / S * 1e4})
    out = {}
    for key, c in cells.items():
        rs = c["rows"]
        dl = [r for r in rs if r["dlv"]]
        both = [r["date"] for r in rs if r["vw"] > 0 and r["ve"] > 0 and r["wr"] > 0]
        mb, mw = mean(r["vb"] for r in rs), mean(r["wr"] for r in rs)
        out[key] = {"scored": len(rs), "unfillable": c["unfill"], "deliveries": len(dl),
                    "excessE": round(mean(r["excess"] for r in rs), 2),
                    "savedDlv": round(mean(r["saved"] for r in dl), 2) if dl else None,
                    "savedAll": round(mean(r["saved"] for r in rs), 2),
                    "buyerBetter": round(mb, 2), "writer": round(mw, 2), "both": len(both), "bothDates": both,
                    "bothShare": round(len(both) / len(rs), 4),
                    "interval": [round(mean(r["gross"] for r in dl), 1), round(mean(r["gross"] + r["saved"] for r in dl), 1)] if dl else None,
                    "premInInterval": sum(r["gross"] < r["prem"] < r["gross"] + r["saved"] for r in dl),
                    "pass": len(both) / len(rs) >= 0.25 or (mw >= 0 and mb >= 0)}
        print(key, {k: v for k, v in out[key].items() if k != "bothDates"}, both)
    (HERE / "results/v4-score.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
