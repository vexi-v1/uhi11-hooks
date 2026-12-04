#!/usr/bin/env python3
"""Step 4 (offline): size-aware buyer / writer results per token x size, bars from PREREG.json.

Inputs: results/02-terms.json (term outcomes, unchanged rule), results/03-quotes.json (QuoterV2 at size).
Outputs: results/04-summary.json, results/04-term-sizes.csv.
A term x size is 'unfillable' when QuoterV2 reverts for an amount the comparison needs (the single pool cannot deliver
that much stock at that block); such term x sizes are counted and excluded from the means of that cell.
"""
import csv
from statistics import mean, median

import dr_common as D

BP = 1e4


def score(tr, q, pools):
    S = q["S"]
    dec = pools["stockDecimals"]
    need = [q["QA_E"], q["QAue_E"]]
    phys = tr["physicalBase"] if tr["outcome"] == "exercise" else 0.0
    delivery = tr["outcome"] == "exercise" and phys > 0
    if delivery:
        need.append(q["Qshort_E"])
    if any(x is None for x in need):
        return {"unfillable": True}
    prem, gross = tr["premium"] * S, tr["gross"] * S
    p = q["pEpath"]  # late marginal price (equals slot0 at the exercise block, checked)
    A_units = q["A"] / 10 ** dec
    short_units = q["short"] / 10 ** dec
    deliv_units = A_units - short_units if delivery else 0.0
    C_W = q["QA_E"]
    C_E = prem + q["QAue_E"]
    if delivery:
        C_RC = prem + phys * S * tr["strike"] - tr["cash"] * S + q["Qshort_E"]
        saved = q["QA_E"] - q["Qshort_E"] - deliv_units * p
    elif tr["outcome"] == "latch":
        C_RC = prem - gross + q["QA_E"]
        saved = 0.0
    else:
        C_RC = prem + q["QA_E"]
        saved = 0.0
    vs_wait, vs_early = C_W - C_RC, C_E - C_RC
    writer = prem - gross
    ident = gross + saved - prem
    excessE = q["QA_E"] - A_units * p
    excessB = (q["QA_B"] - A_units * q["pBpath"]) if q["QA_B"] is not None else None
    twapE = 10 * (q["QA10_E"] - A_units / 10 * p) if q["QA10_E"] is not None else None
    rec = {"unfillable": False, "delivery": delivery, "S": S, "premUsd": prem, "grossUsd": gross, "savedUsd": saved,
           "buyerVsWaitUsd": vs_wait, "buyerVsEarlyUsd": vs_early, "buyerVsBetterUsd": min(vs_wait, vs_early),
           "writerUsd": writer, "identityGapUsd": vs_wait - ident,
           "excessE_bp": excessE / S * BP, "excessE_fee_bp": q["QA_E"] * D.FEE / S * BP,
           "excessB_bp": excessB / S * BP if excessB is not None else None,
           "twapExcessE_bp": twapE / S * BP if twapE is not None else None}
    for k in ("prem", "gross", "saved", "buyerVsWait", "buyerVsEarly", "buyerVsBetter", "writer"):
        rec[k + "Bp"] = rec[k + "Usd"] / S * BP
    if delivery:
        rec["intervalBp"] = [rec["grossBp"], rec["grossBp"] + rec["savedBp"]]
        rec["premInInterval"] = rec["grossBp"] < rec["premBp"] < rec["grossBp"] + rec["savedBp"]
        # TWAP lower bound on the saving (10 slices, full recovery between slices, fee stays)
        if q["QA10_E"] is not None and q.get("Qshort10_E") is not None:
            tw_short = 10 * (q["Qshort10_E"] - short_units / 10 * p) if short_units > 0 else 0.0
            rec["savedTwapUsd"] = twapE - tw_short
            rec["savedTwapBp"] = rec["savedTwapUsd"] / S * BP
        # pure-impact part of the saving (fee leg removed): fee = 0.05% of the USDG quoted
        rec["savedFeeLegBp"] = (q["QA_E"] - q["Qshort_E"]) * D.FEE / S * BP
        # midpoint premium variant (NOT pre-registered): premium = gross + saved/2
        if saved > 0:
            prem_m = gross + saved / 2
            # early route: u_e scales with the premium; Q(A - u_e) moved along the local slope of the two quotes
            ue = q["ue"] / 10 ** dec
            slope = (q["QA_E"] - q["QAue_E"]) / ue if ue > 0 else p
            ue_m = ue * prem_m / prem if prem > 0 else 0.0
            C_E_m = prem_m + q["QA_E"] - ue_m * slope
            C_RC_m = C_RC - prem + prem_m
            rec["mid"] = {"premBp": prem_m / S * BP, "buyerVsWaitBp": (C_W - C_RC_m) / S * BP,
                          "buyerVsEarlyBp": (C_E_m - C_RC_m) / S * BP,
                          "buyerVsBetterBp": min(C_W - C_RC_m, C_E_m - C_RC_m) / S * BP,
                          "writerBp": (prem_m - gross) / S * BP, "sharedSurplusUsd": saved,
                          "eachSideUsd": saved / 2}
    return rec


def cell(rows):
    ok = [r for r in rows if not r["unfillable"]]
    n = len(ok)
    out = {"eligibleTerms": len(rows), "unfillableTerms": len(rows) - n, "scoredTerms": n}
    if not n:
        return out
    dl = [r for r in ok if r["delivery"]]
    buyer = [r for r in ok if r["buyerVsWaitUsd"] > 0 and r["buyerVsEarlyUsd"] > 0]
    writer = [r for r in ok if r["writerUsd"] > 0]
    both = [r for r in buyer if r["writerUsd"] > 0]
    mb, mw = mean(r["buyerVsBetterBp"] for r in ok), mean(r["writerBp"] for r in ok)
    out.update({
        "physicalDeliveries": len(dl),
        "meanPremiumBp": mean(r["premBp"] for r in ok),
        "meanGrossBp": mean(r["grossBp"] for r in ok),
        "meanSavedBpOnDeliveries": mean(r["savedBp"] for r in dl) if dl else None,
        "meanSavedUsdOnDeliveries": mean(r["savedUsd"] for r in dl) if dl else None,
        "meanSavedBpAllTerms": mean(r["savedBp"] for r in ok),
        "meanSavedPureImpactBpOnDeliveries": mean(r["savedBp"] - r["savedFeeLegBp"] for r in dl) if dl else None,
        "meanBuyerVsWaitBp": mean(r["buyerVsWaitBp"] for r in ok),
        "meanBuyerVsEarlyBp": mean(r["buyerVsEarlyBp"] for r in ok),
        "meanBuyerVsBetterBp": mb,
        "meanBuyerVsBetterUsd": mean(r["buyerVsBetterUsd"] for r in ok),
        "meanWriterVsPlainLpBp": mw,
        "meanWriterVsPlainLpUsd": mean(r["writerUsd"] for r in ok),
        "buyerAhead": len(buyer), "writerAhead": len(writer), "bothAhead": len(both), "bothAheadShare": len(both) / n,
        "bothAheadDates": [r["date"] for r in both],
        "barShare": len(both) / n >= 0.25, "barMeans": mw >= 0 and mb >= 0,
        "pass": len(both) / n >= 0.25 or (mw >= 0 and mb >= 0),
        "deliveries": [{k: r.get(k) for k in ("date", "premBp", "grossBp", "savedBp", "intervalBp", "premInInterval",
                                               "buyerVsBetterBp", "writerBp", "savedUsd", "savedTwapBp")} for r in dl],
        "deliveriesPremInInterval": sum(bool(r.get("premInInterval")) for r in dl),
        "descriptive": {
            "meanExcessAtExerciseBp": mean(r["excessE_bp"] for r in ok),
            "medianExcessAtExerciseBp": median(r["excessE_bp"] for r in ok),
            "meanExcessFeeLegAtExerciseBp": mean(r["excessE_fee_bp"] for r in ok),
            "meanExcessAtBidBp": mean(x for x in (r["excessB_bp"] for r in ok) if x is not None) if any(r["excessB_bp"] is not None for r in ok) else None,
            "bidQuotesUnfillable": sum(r["excessB_bp"] is None for r in ok),
            "meanTwap10ExcessAtExerciseBp": mean(x for x in (r["twapExcessE_bp"] for r in ok) if x is not None),
            "maxAbsIdentityGapUsd": max(abs(r["identityGapUsd"]) for r in ok),
        },
    })
    mids = [r["mid"] for r in dl if "mid" in r]
    if mids:
        out["midpointVariant_NOT_PREREGISTERED"] = {
            "deliveryTermsRepriced": len(mids),
            "meanSharedSurplusUsdPerDelivery": mean(m["sharedSurplusUsd"] for m in mids),
            "meanEachSideUsdPerDelivery": mean(m["eachSideUsd"] for m in mids),
            "meanSharedSurplusUsdPerEligibleTerm": sum(m["sharedSurplusUsd"] for m in mids) / n,
            "meanMidPremiumBp": mean(m["premBp"] for m in mids),
            "deliveriesBothAhead": sum(m["buyerVsWaitBp"] > 0 and m["buyerVsEarlyBp"] > 0 and m["writerBp"] > 0 for m in mids),
            "cellMeanBuyerVsBetterBp": mean([m["buyerVsBetterBp"] for m in mids] + [r["buyerVsBetterBp"] for r in ok if not ("mid" in r and r["delivery"])]),
            "cellMeanWriterBp": mean([m["writerBp"] for m in mids] + [r["writerBp"] for r in ok if not ("mid" in r and r["delivery"])]),
        }
    return out


def main():
    terms = D.read_json(D.RESULTS / "02-terms.json")
    quotes = D.read_json(D.RESULTS / "03-quotes.json")["tokens"]
    pools = D.read_json(D.RESULTS / "00-quoter.json")["pools"]
    summary = {"rule": "PREREG.json; premium = pre-registered 20 bp reserve late-bid rule unless labelled", "tokens": {}}
    flat = []
    for t in D.TOKENS:
        sym = t["symbol"]
        byd = {tr["date"]: tr for tr in terms[sym] if tr.get("eligible")}
        cells, per_size = {}, {}
        for S in D.SIZES:
            rows = []
            for q in quotes[sym]:
                if q["S"] != S:
                    continue
                tr = byd[q["date"]]
                r = score(tr, q, pools[sym])
                r.update(date=q["date"], outcome=tr["outcome"], symbol=sym, S=S)
                rows.append(r)
                flat.append(r)
            per_size[S] = rows
            cells[str(S)] = cell(rows)
            c = cells[str(S)]
            print(f"{sym:5} S={S:>6} elig {c['eligibleTerms']:3} unfill {c['unfillableTerms']:2} phys {c.get('physicalDeliveries')} "
                  f"prem {c.get('meanPremiumBp', 0):6.2f} savedDel {c.get('meanSavedBpOnDeliveries') or 0:7.2f} savedAll {c.get('meanSavedBpAllTerms', 0):6.2f} "
                  f"buyer {c.get('meanBuyerVsBetterBp', 0):+7.2f} writer {c.get('meanWriterVsPlainLpBp', 0):+7.2f} both {c.get('bothAhead')} "
                  f"({c.get('bothAheadShare', 0):.1%}) pass {c.get('pass')} excessE {c.get('descriptive', {}).get('meanExcessAtExerciseBp', 0):.1f}")
        # robustness (not in PREREG): the same term set at every size = terms fillable at all four sizes, so that
        # dropping unfillable terms cannot move the size-independent writer mean between sizes
        common = set.intersection(*[{r["date"] for r in per_size[S] if not r["unfillable"]} for S in D.SIZES])
        robust = {}
        for S in D.SIZES:
            c = cell([r for r in per_size[S] if r["date"] in common])
            robust[str(S)] = {k: c.get(k) for k in ("scoredTerms", "physicalDeliveries", "meanSavedBpAllTerms", "meanBuyerVsBetterBp",
                                                    "meanWriterVsPlainLpBp", "bothAhead", "bothAheadShare", "pass")}
            print(f"      common-set S={S:>6} n {c['scoredTerms']} phys {c['physicalDeliveries']} buyer {c['meanBuyerVsBetterBp']:+.2f} "
                  f"writer {c['meanWriterVsPlainLpBp']:+.2f} pass {c['pass']}")
        summary["tokens"][sym] = {"pool": t["pool"], "core": t["core"], "sizes": cells,
                                  "commonFillableSet_NOT_PREREGISTERED": {"terms": len(common), "sizes": robust}}
    summary["verdict"] = {str(S): {"passingPrimaryTokens": [t["symbol"] for t in D.TOKENS if t["core"] and summary["tokens"][t["symbol"]]["sizes"][str(S)].get("pass")],
                                   "QQQpass": summary["tokens"]["QQQ"]["sizes"][str(S)].get("pass")} for S in D.SIZES}
    summary["verdictCommonFillableSet_NOT_PREREGISTERED"] = {str(S): [t["symbol"] for t in D.TOKENS if t["core"] and summary["tokens"][t["symbol"]]["commonFillableSet_NOT_PREREGISTERED"]["sizes"][str(S)]["pass"]] for S in D.SIZES}
    D.write_json(D.RESULTS / "04-summary.json", summary, indent=1)
    cols = ["symbol", "S", "date", "outcome", "unfillable", "delivery", "premBp", "grossBp", "savedBp", "buyerVsWaitBp",
            "buyerVsEarlyBp", "buyerVsBetterBp", "writerBp", "excessE_bp", "excessB_bp", "twapExcessE_bp", "savedTwapBp", "savedUsd"]
    with open(D.RESULTS / "04-term-sizes.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in flat:
            w.writerow({k: (f"{r[k]:.4f}" if isinstance(r.get(k), float) else r.get(k, "")) for k in cols})
    print("verdict", summary["verdict"])


if __name__ == "__main__":
    main()
