#!/usr/bin/env python3
"""Combine this folder's fork days with the 60 committed days of research/stock-floor-everyday and compare every day
with the floor-curator model (no RPC, no fork).

  python3 research/stock-floor-everyday-full/report_full.py research/stock-floor-everyday-full/evidence/run1 \\
      research/stock-floor-everyday-full/evidence/summary.json research/stock-floor-everyday-full/DAYS.md

Writes the summary JSON and the per-day table (third argument), and prints the README tables.
"""
import csv
from decimal import Decimal
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "research/stock-floor-everyday"))
import stats as S  # noqa: E402

PREREG = json.loads((HERE / "PREREG.json").read_text())
COMMITTED = ROOT / "research/stock-floor-everyday/evidence/run1"
TERMS = ROOT / "research/floor-curator/results/terms.csv"
TOKENS = ("NVDA", "SPCX", "QQQ")
LABEL = dict(lapse="lapse", void="void", unsold="unsold", liveExercise="live exercise", knockOut="knock-out",
             notForked="not forked", failed="failed", missing="not run")
OUTCOME_MAP = dict(lapse="lapse", liveExercise="exercise", knockOut="knockOut", void="void")
SERIES = [("premiumA_USDG", "premiumB_USDG"), ("holderA_USDG", "holderB_USDG"), ("holderA_bp", "holderB_bp"),
          ("writerA_vsPlain_USDG", "writerB_vsPlain_USDG"), ("writerA_vsPlain_bp", "writerB_vsPlain_bp")]


def f2(x):
    return f"{Decimal(x):,.2f}"


def pct(x):
    return "n/a" if x is None else f"{Decimal(x) * 100:.1f}%"


def describe(days, xs):
    res = S.describe(days, xs)
    if not xs:
        return res
    xs = [Decimal(x) for x in xs]
    total = sum(xs)
    top = sorted(range(len(xs)), key=lambda k: (-abs(xs[k]), k))[:3]
    res.update(largest3Days=[days[k] for k in top], largest3Sum=S.r6(sum(xs[k] for k in top)),
               largest3ShareOfMean=S.r6(sum(xs[k] for k in top) / total) if total else None)
    return res


def load_new(run, tok):
    rows, other = [], {}
    for day in PREREG["days"]["list"][tok]:
        f = Path(run) / tok / f"{day}.json"
        if not f.exists():
            other[day] = "missing"
            continue
        j = json.loads(f.read_text())
        if j.get("summaryRow"):
            r = dict(j["summaryRow"], source="this folder", runSeconds=j.get("runSeconds"),
                     detail=day_detail(j))
            rows.append(r)
        else:
            other[day] = j["outcome"] + (": " + j.get("error", j.get("reason", "")) if j["outcome"] != "missing" else "")
    return rows, other


def day_detail(j):
    """Fields used to explain a disagreement with the model."""
    pp, a = j["pricePath"], j.get("auction") or {}
    marks = {m["kind"]: m for m in pp["marks"]}
    return dict(entrySwap=marks.get("entrySwap", {}).get("block"), capSwap=marks.get("capSwap", {}).get("block"),
                bidDistanceTicks=a.get("distanceToStrikeTicks"), bidRevertError=a.get("bidRevertError"),
                knockOutMark=(j.get("knockOut") or {}).get("mark"), decisionTick=j.get("decision", {}).get("markTick"),
                strikeEdgeU=pp["geometry"]["nearU"], capU=pp["geometry"]["farU"], openTick=marks["opening"]["tick"],
                decisionBlock=pp["boundaries"]["decision"], bidBlock=pp["boundaries"]["bid"],
                boundaryCrossCheckEqual=all(v["equal"] for v in (pp["boundaries"].get("stockReplayCrossCheck") or {}).values())
                if pp["boundaries"].get("stockReplayCrossCheck") else None,
                headerChecksHold=all(pp["boundaries"]["headerChecks"].values()),
                swapSourceMarks=[pp["realSwapPath"]["swapSourceCheck"]["marksChecked"],
                                 pp["realSwapPath"]["swapSourceCheck"]["equal"]],
                swapsInTerm=pp["realSwapPath"]["swapsInTerm"])


def load_committed(tok):
    p = COMMITTED / tok / "summary.json"
    if not p.exists():
        return []
    rows = json.loads(p.read_text())["rows"]
    out = []
    for r in rows:
        j = json.loads((COMMITTED / tok / f"{r['day']}.json").read_text())
        out.append(dict(r, source="research/stock-floor-everyday run1", detail=day_detail(j)))
    return out


def stats(rows):
    rows = sorted(rows, key=lambda r: r["day"])
    days = [r["day"] for r in rows]
    counts = {}
    for r in rows:
        counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1
    res = dict(days=len(rows), firstDay=days[0] if days else None, lastDay=days[-1] if days else None, outcomes=counts,
               knockOutDates=sorted(r["day"] for r in rows if r["outcome"] == "knockOut"),
               floorDeliveryDates=sorted(r["day"] for r in rows if r["floorMattered"]),
               lensQuoteEqualsExecutionEveryCheckedDay=all(r["lensQuoteEqualsExecution"] is not False for r in rows),
               lensCheckedDays=sum(1 for r in rows if r["lensQuoteEqualsExecution"] is not None),
               lifecycleConservationHoldsEveryDay=all(r["lifecycleConservationHolds"] for r in rows),
               everyLocalTickEqualsRealEveryDay=all(r["everyLocalTickEqualsReal"] for r in rows),
               daysWithALocalTickDifferentFromReal=sorted(r["day"] for r in rows if not r["everyLocalTickEqualsReal"]))
    dets = [r["detail"] for r in rows]
    res["pathChecks"] = dict(
        boundaryCrossCheckDays=sum(1 for x in dets if x["boundaryCrossCheckEqual"] is not None),
        boundaryCrossCheckEqual=sum(1 for x in dets if x["boundaryCrossCheckEqual"]),
        headerChecksHoldDays=sum(1 for x in dets if x["headerChecksHold"]),
        swapSourceMarksChecked=sum(x["swapSourceMarks"][0] for x in dets),
        swapSourceMarksEqual=sum(x["swapSourceMarks"][1] for x in dets), swapsInTerms=sum(x["swapsInTerm"] for x in dets))
    res["distinctKnockOutDates"] = len(set(res["knockOutDates"]))
    res["distinctFloorDeliveryDates"] = len(set(res["floorDeliveryDates"]))
    for r in rows:
        r.setdefault("premiumA_USDG", S.r6(Decimal(r["premiumA"]) / 10**6))
        r.setdefault("premiumB_USDG", S.r6(Decimal(r["premiumB"]) / 10**6))
    ser = {}
    for a, b in SERIES:
        ser[a] = describe(days, [r[a] for r in rows])
        ser[b] = describe(days, [r[b] for r in rows])
    ser["holderAMinusB_USDG"] = describe(days, [Decimal(r["holderA_USDG"]) - Decimal(r["holderB_USDG"]) for r in rows])
    ser["holderAMinusB_bp"] = describe(days, [Decimal(r["holderA_bp"]) - Decimal(r["holderB_bp"]) for r in rows])
    res["series"] = ser
    sold = [r for r in rows if r["sold"]]
    res["soldDays"] = len(sold)
    res["premiumOnSoldDays"] = dict(A=describe([r["day"] for r in sold], [r["premiumA_USDG"] for r in sold]),
                                    B=describe([r["day"] for r in sold], [r["premiumB_USDG"] for r in sold]))
    return res


def model_amb(m):
    """Model holder A - B in bp (floor 2500 minus floor 0); no-sale rows have empty holder columns, i.e. 0."""
    return Decimal(m["holderBp_f2500"] or 0) - Decimal(m["holderBp_f0"] or 0)


def compare(rows, model, tok, other=None):
    agree, dis, nomodel = 0, [], []
    for r in sorted(rows, key=lambda x: x["day"]):
        m = model.get((tok, r["day"]))
        if m is None:
            nomodel.append(r["day"])
            continue
        fork_cls = OUTCOME_MAP.get(r["outcome"])
        if r["outcome"] == "unsold":
            fork_cls = "too close" if r.get("bidRevertError") == "TooCloseToStrike()" else "unsold:" + str(r.get("bidRevertError"))
        fork_ab = Decimal(r["holderA_bp"]) - Decimal(r["holderB_bp"])
        model_ab = model_amb(m)
        tol = max(Decimal("0.10"), abs(fork_ab) * Decimal("0.002"))
        cls_ok = fork_cls == m["outcome"]
        ab_ok = abs(model_ab - fork_ab) <= tol
        row = dict(day=r["day"], source=r["source"], forkOutcome=fork_cls, modelOutcome=m["outcome"], outcomeAgrees=cls_ok,
                   forkAMinusB_bp=S.r6(fork_ab), modelAMinusB_bp=S.r6(model_ab), diff_bp=S.r6(model_ab - fork_ab),
                   tolerance_bp=S.r6(tol), aMinusBAgrees=ab_ok)
        if cls_ok and ab_ok:
            agree += 1
        else:
            row.update(forkDetail=r["detail"], modelDetail={k: m[k] for k in (
                "capSwapBlock", "capAfterDecision", "decisionBlock", "bidBlock", "openingBlock", "strike", "cap",
                "decisionPrice", "openPrice", "swapsInTerm")})
            dis.append(row)
    for day, why in sorted((other or {}).items()):
        m = model.get((tok, day))
        if m is not None and why.startswith(("notForked", "failed")):
            dis.append(dict(day=day, source="this folder", forkOutcome=why.split(":")[0], modelOutcome=m["outcome"],
                            outcomeAgrees=False, forkAMinusB_bp=None, modelAMinusB_bp=S.r6(model_amb(m)), diff_bp=None,
                            tolerance_bp=None, aMinusBAgrees=False, forkDetail=dict(note=why),
                            modelDetail={k: m[k] for k in ("openingBlock", "swapsInTerm", "openPrice")}))
    return dict(compared=agree + len(dis), agree=agree,
                outcomeAgree=agree + len(dis) - sum(1 for d_ in dis if not d_["outcomeAgrees"]),
                disagreements=dis, noModelRow=nomodel)


def main(run, out, days_md):
    model = {(r["asset"], r["date"]): r for r in csv.DictReader(open(TERMS))}
    res = dict(prereg=dict(writtenUtc=PREREG["writtenUtc"], days=PREREG["days"]["count"]), tokens={})
    md, dm = [], ["# Every fork day, per token (USDG unless stated)", "",
                  "Generated by `report_full.py`. Model columns are research/floor-curator/results/terms.csv "
                  "(holder A − B = holderBp_f2500 − holderBp_f0). 'committed' rows come from "
                  "research/stock-floor-everyday/evidence/run1; the others ran in this folder.", ""]
    for tok in TOKENS:
        new, other = load_new(run, tok)
        old = load_committed(tok)
        comb = new + old
        t = dict(ran=sorted(r["day"] for r in new), notRunOrFailed=other,
                 thisFolder=stats(new) if new else None, committed=stats(old) if old else None,
                 combined=stats(comb) if comb else None,
                 modelComparison=compare(comb, model, tok, other))
        t["rows"] = sorted(comb, key=lambda r: r["day"])
        res["tokens"][tok] = t
        dm += [f"## {tok}", "", "| Day | Source | Outcome (fork / model) | Mark vs open | Premium A / B | Holder A / B | "
               "Writer A / B vs plain LP | Holder A − B bp (fork / model) |", "|---|---|---|---|---|---|---|---|"]
        for r in t["rows"]:
            m = model.get((tok, r["day"]))
            mab = f2(model_amb(m)) if m else "no row"
            prem = "no sale" if not r["sold"] else f"{f2(r['premiumA_USDG'])} / {f2(r['premiumB_USDG'])}"
            dm.append(f"| {r['day']} | {'committed' if r['source'] != 'this folder' else 'here'} | "
                      f"{LABEL[r['outcome']]} / {m['outcome'] if m else 'no row'} | {Decimal(r['markVsOpenPct']):+.2f}% | "
                      f"{prem} | {f2(r['holderA_USDG'])} / {f2(r['holderB_USDG'])} | "
                      f"{f2(r['writerA_vsPlain_USDG'])} / {f2(r['writerB_vsPlain_USDG'])} | "
                      f"{f2(Decimal(r['holderA_bp']) - Decimal(r['holderB_bp']))} / {mab} |")
        for day, why in sorted(other.items()):
            dm.append(f"| {day} | here | {why} | | | | | |")
        dm.append("")
    Path(out).write_text(json.dumps(res, indent=1) + "\n")
    Path(days_md).write_text("\n".join(dm) + "\n")

    md.append("### Outcomes\n")
    md.append("| Token | Scope | Days | Lapse | Void | Unsold | Live exercise | Knock-out | Distinct knock-out dates | "
              "Floor-delivery days (hook A) |")
    md.append("|---|---|---|---|---|---|---|---|---|---|")
    for tok, t in res["tokens"].items():
        for scope in ("thisFolder", "committed", "combined"):
            s = t[scope]
            if not s:
                continue
            o = s["outcomes"]
            md.append(f"| {tok} | {scope} | {s['days']} | {o.get('lapse', 0)} | {o.get('void', 0)} | {o.get('unsold', 0)} | "
                      f"{o.get('liveExercise', 0)} | {o.get('knockOut', 0)} | {s['distinctKnockOutDates']} | "
                      f"{s['distinctFloorDeliveryDates']} |")
    md.append("\n### Means and concentration, combined days (USDG; no-sale days count 0)\n")
    md.append("| Token | Series | n | Mean | Median | Mean, bp | Largest day | Its share of the mean | "
              "Largest 3 days' share | Mean without the largest day |")
    md.append("|---|---|---|---|---|---|---|---|---|---|")
    for tok, t in res["tokens"].items():
        s = t["combined"]
        if not s:
            continue
        for k, kbp in (("holderA_USDG", "holderA_bp"), ("holderB_USDG", "holderB_bp"),
                       ("holderAMinusB_USDG", "holderAMinusB_bp"), ("writerA_vsPlain_USDG", "writerA_vsPlain_bp"),
                       ("writerB_vsPlain_USDG", "writerB_vsPlain_bp")):
            x, xb = s["series"][k], s["series"][kbp]
            md.append(f"| {tok} | {k.replace('_USDG', '')} | {x['n']} | {f2(x['mean'])} | {f2(x['median'])} | "
                      f"{f2(xb['mean'])} | {x['largestDay']} ({f2(x['largestDayValue'])}) | {pct(x['largestDayShareOfMean'])} | "
                      f"{pct(x['largest3ShareOfMean'])} | {f2(x['meanWithoutLargestDay'])} |")
    md.append("\n### Same series by scope (mean / median, USDG)\n")
    md.append("| Token | Scope | n | Holder A | Holder B | Holder A − B | Writer A vs plain LP | Writer B vs plain LP | "
              "Holder A: largest day share / largest 3 share |")
    md.append("|---|---|---|---|---|---|---|---|---|")
    for tok, t in res["tokens"].items():
        for scope in ("thisFolder", "committed", "combined"):
            s = t[scope]
            if not s:
                continue
            g = s["series"]
            cell = lambda k: f"{f2(g[k]['mean'])} / {f2(g[k]['median'])}"
            md.append(f"| {tok} | {scope} | {s['days']} | {cell('holderA_USDG')} | {cell('holderB_USDG')} | "
                      f"{cell('holderAMinusB_USDG')} | {cell('writerA_vsPlain_USDG')} | {cell('writerB_vsPlain_USDG')} | "
                      f"{pct(g['holderA_USDG']['largestDayShareOfMean'])} / {pct(g['holderA_USDG']['largest3ShareOfMean'])} |")
    md.append("\n### Fork vs floor-curator model, every day\n")
    md.append("| Token | Days compared | Outcome class agrees | Outcome and holder A − B agree | Disagreements | No model row |")
    md.append("|---|---|---|---|---|---|")
    for tok, t in res["tokens"].items():
        c = t["modelComparison"]
        md.append(f"| {tok} | {c['compared']} | {c['outcomeAgree']} | {c['agree']} | {len(c['disagreements'])} | "
                  f"{', '.join(c['noModelRow']) or 'none'} |")
    for tok, t in res["tokens"].items():
        for d_ in t["modelComparison"]["disagreements"]:
            md.append(f"- {tok} {d_['day']}: fork {d_['forkOutcome']} / model {d_['modelOutcome']}; A − B fork "
                      f"{d_['forkAMinusB_bp']} bp, model {d_['modelAMinusB_bp']} bp; detail {json.dumps(d_['forkDetail'])}; "
                      f"model {json.dumps(d_['modelDetail'])}")
    print("\n".join(md))
    print(json.dumps({tok: dict(ran=len(t["ran"]), notRunOrFailed=t["notRunOrFailed"]) for tok, t in res["tokens"].items()},
                     indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:4])
