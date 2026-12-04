#!/usr/bin/env python3
"""V5: robustness of the passing cells (my numbers): common fillable set, bootstrap of the two means, sign of writer
margin on delivery vs non-delivery days, how much of the buyer mean is the marginal (zero-sum) part. Output results/v5-stats.json"""
import json
import random
from pathlib import Path
from statistics import mean, pstdev

HERE = Path(__file__).resolve().parent
TERMS = {s: {x["date"]: x for x in v} for s, v in json.loads((HERE / "results/v2-terms.json").read_text())["terms"].items()}
Q = json.loads((HERE / "results/v3-quotes.json").read_text())
SIZES = [10000, 50000, 100000, 250000]


def rows_for(sym, S):
    out = []
    for q in Q:
        if q["sym"] != sym or q["S"] != S:
            continue
        x = TERMS[sym][q["date"]]
        dlv = x["outcome"] == "exercise" and x["phys"] > 0
        if q["QA"] is None or q["QAue"] is None or (dlv and q["short"] > 0 and q["Qshort"] is None):
            continue
        qa, qau, qs = q["QA"] / 1e6, q["QAue"] / 1e6, q["Qshort"] / 1e6
        prem, gross = x["prem"] * S, x["gross"] * S
        A, sh = q["A"] / 1e18, q["short"] / 1e18
        if dlv:
            rc = prem + (A - sh) * x["Kr"] * x["P0"] - x["cash"] * S + qs
            saved = qa - qs - (A - sh) * x["PE"]
        elif x["outcome"] == "latch":
            rc, saved = prem - x["capcash"] * S + qa, 0.0
        else:
            rc, saved = prem + qa, 0.0
        vw, ve = qa - rc, prem + qau - rc
        out.append({"date": q["date"], "dlv": dlv, "vb": min(vw, ve) / S * 1e4, "wr": (prem - gross) / S * 1e4,
                    "saved": saved / S * 1e4})
    return out


def boot(rs, n=4000, seed=7):
    rnd = random.Random(seed)
    k = len(rs)
    pb = pw = pboth = 0
    for _ in range(n):
        smp = [rs[rnd.randrange(k)] for _ in range(k)]
        b, w = mean(r["vb"] for r in smp), mean(r["wr"] for r in smp)
        pb += b >= 0; pw += w >= 0; pboth += (b >= 0 and w >= 0)
    return {"P(buyer>=0)": pb / n, "P(writer>=0)": pw / n, "P(pass)": pboth / n}


def main():
    res = {}
    for sym in ("NVDA", "SPCX", "ANT", "QQQ"):
        per = {S: rows_for(sym, S) for S in SIZES}
        common = set.intersection(*[{r["date"] for r in per[S]} for S in SIZES])
        for S in SIZES:
            rs = per[S]
            cs = [r for r in rs if r["date"] in common]
            nd = [r for r in rs if not r["dlv"]]
            d = {"n": len(rs), "buyer": mean(r["vb"] for r in rs), "writer": mean(r["wr"] for r in rs),
                 "seBuyer": pstdev([r["vb"] for r in rs]) / len(rs) ** .5, "seWriter": pstdev([r["wr"] for r in rs]) / len(rs) ** .5,
                 "writerOnDeliveries": mean(r["wr"] for r in rs if r["dlv"]) if any(r["dlv"] for r in rs) else None,
                 "writerOnNonDeliveries": mean(r["wr"] for r in nd),
                 "commonN": len(cs), "commonBuyer": mean(r["vb"] for r in cs), "commonWriter": mean(r["wr"] for r in cs),
                 "commonPass": mean(r["vb"] for r in cs) >= 0 and mean(r["wr"] for r in cs) >= 0,
                 "buyerMinusSaved_zeroSumPart": mean(r["vb"] - r["saved"] for r in rs)}
            d.update(boot(rs))
            res[f"{sym}:{S}"] = {k: (round(v, 3) if isinstance(v, float) else v) for k, v in d.items()}
            print(f"{sym}:{S}", res[f"{sym}:{S}"])
    (HERE / "results/v5-stats.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()


def alt_writer_all_terms():
    """Sensitivity (mine): writer margin is depth-independent, so take its mean over ALL eligible terms; buyer over
    fillable terms. Also the writer mean of the excluded (unfillable) terms."""
    res = {}
    for sym in ("NVDA", "SPCX", "ANT", "QQQ"):
        el = [x for x in TERMS[sym].values() if x.get("eligible")]
        w_all = mean((x["prem"] - x["gross"]) * 1e4 for x in el)
        for S in SIZES:
            rs = rows_for(sym, S)
            kept = {r["date"] for r in rs}
            exc = [x for x in el if x["date"] not in kept]
            b = mean(r["vb"] for r in rs)
            res[f"{sym}:{S}"] = {"writerAllTerms": round(w_all, 2), "buyerFillable": round(b, 2), "pass": b >= 0 and w_all >= 0,
                                 "excluded": len(exc), "excludedDeliveries": sum(x["outcome"] == "exercise" for x in exc),
                                 "writerOnExcluded": round(mean((x["prem"] - x["gross"]) * 1e4 for x in exc), 2) if exc else None}
            print(f"{sym}:{S}", res[f"{sym}:{S}"])
    p = HERE / "results/v5-stats.json"
    d = json.loads(p.read_text()); d["altWriterAllTerms"] = res; p.write_text(json.dumps(d, indent=1))


if __name__ == "__main__":
    alt_writer_all_terms()
