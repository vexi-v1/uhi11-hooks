#!/usr/bin/env python3
"""Aggregate one evidence run into evidence/summary.json and print the README tables (no RPC, no fork).

  python3 research/stock-floor-everyday/report.py research/stock-floor-everyday/evidence/run1 \\
      research/stock-floor-everyday/evidence/summary.json
"""
from decimal import Decimal
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import stats as S  # noqa: E402

PREREG = json.loads((Path(__file__).resolve().parent / "PREREG.json").read_text())
LABEL = dict(lapse="lapse", void="void", unsold="unsold", liveExercise="live exercise", knockOut="knock-out",
             notForked="not forked")


def f2(x):
    return f"{Decimal(x):,.2f}"


def main(run, out):
    res = dict(window=PREREG["days"]["list"], tokens={})
    md = []
    for tok in ("NVDA", "SPCX"):
        p = Path(run) / tok / "summary.json"
        if not p.exists():
            res["tokens"][tok] = dict(ran=[], missing=PREREG["days"]["list"])
            continue
        rows = json.loads(p.read_text())["rows"]
        ran = sorted(r["day"] for r in rows)
        notforked = sorted(f.stem for f in (Path(run) / tok).glob("20*.json")
                           if json.loads(f.read_text()).get("outcome") == "notForked")
        checks = dict(boundaryCrossCheckDays=0, boundaryCrossCheckEqual=0, swapSourceMarksChecked=0,
                      swapSourceMarksEqual=0, swapMarks={}, boundarySources={}, localTickEqualsRealEveryStep=True,
                      swapsInTerms=0, swapSources=set())
        for f in sorted((Path(run) / tok).glob("20*.json")):
            j = json.loads(f.read_text())
            pp = j["pricePath"]
            cc = pp["boundaries"].get("stockReplayCrossCheck")
            if cc:
                checks["boundaryCrossCheckDays"] += 1
                checks["boundaryCrossCheckEqual"] += all(v["equal"] for v in cc.values())
            src = pp["boundaries"].get("source", "")
            checks["boundarySources"][src] = checks["boundarySources"].get(src, 0) + 1
            sc = pp["realSwapPath"]["swapSourceCheck"]
            checks["swapSourceMarksChecked"] += sc["marksChecked"]
            checks["swapSourceMarksEqual"] += sc["equal"]
            checks["swapsInTerms"] += pp["realSwapPath"]["swapsInTerm"]
            for x in pp["realSwapPath"]["swapSources"]:
                checks["swapSources"].add(x["source"])
            for m in pp["marks"]:
                if m["kind"].endswith("Swap"):
                    checks["swapMarks"].setdefault(m["kind"], []).append(f.stem)
            checks["localTickEqualsRealEveryStep"] &= j.get("pathReplay", {}).get("everyLocalTickEqualsReal", True)
        checks["swapSources"] = sorted(checks["swapSources"])
        res["tokens"][tok] = dict(ran=ran, notForked=notforked, checks=checks,
                                  missing=[x for x in PREREG["days"]["list"] if x not in ran and x not in notforked],
                                  summary=S.summarize(rows), rows=rows)
        md.append(f"\n### {tok}: every day (run1; USDG unless stated)\n")
        md.append("| Day (UTC) | Outcome | Open | Strike | Cap | 23:59 mark (vs open) | Premium A / B | Holder A / B | "
                  "Writer A / B vs plain LP | Lens = exec | Conservation |")
        md.append("|---|---|---|---|---|---|---|---|---|---|---|")
        for r in sorted(rows, key=lambda x: x["day"]):
            prem = "no sale" if not r["sold"] else f"{f2(r['premiumA_USDG'])} / {f2(r['premiumB_USDG'])}"
            lens = {None: "n/a", True: "yes", False: "NO"}[r["lensQuoteEqualsExecution"]]
            md.append(f"| {r['day']} | {LABEL[r['outcome']]} | {f2(r['openUSDG'])} | {f2(r['strikeUSDG'])} | "
                      f"{f2(r['capUSDG'])} | {f2(r['markUSDG'])} ({Decimal(r['markVsOpenPct']):+.2f}%) | {prem} | "
                      f"{f2(r['holderA_USDG'])} / {f2(r['holderB_USDG'])} | "
                      f"{f2(r['writerA_vsPlain_USDG'])} / {f2(r['writerB_vsPlain_USDG'])} | {lens} | "
                      f"{'holds' if r['lifecycleConservationHolds'] else 'FAILS'} |")
    Path(out).write_text(json.dumps(res, indent=2) + "\n")
    md.append("\n### Focal transactions on exercise and knock-out days (local fork, run1)\n")
    md.append("| Token | Day | Outcome | Transaction | Hash | Gas |")
    md.append("|---|---|---|---|---|---|")
    for tok, t in res["tokens"].items():
        for r in t.get("rows", []):
            for x in r["focalTransactions"]:
                md.append(f"| {tok} | {r['day']} | {LABEL[r['outcome']]} | {x['label']} | `{x['hash']}` | {x['gasUsed']:,} |")
    md.append("\n### Statistics over all days (USDG)\n")
    md.append("| Token | Series | n | Mean | Median | Largest day | Its value | Share of the mean | Mean without it |")
    md.append("|---|---|---|---|---|---|---|---|---|")
    for tok, t in res["tokens"].items():
        if "summary" not in t:
            continue
        for k in ("premiumA_USDG", "premiumB_USDG", "holderA_USDG", "holderB_USDG", "writerA_vsPlain_USDG",
                  "writerB_vsPlain_USDG", "holderAMinusB_USDG"):
            s = t["summary"]["allDays"][k]
            md.append(f"| {tok} | {k} | {s['n']} | {f2(s['mean'])} | {f2(s['median'])} | {s['largestDay']} | "
                      f"{f2(s['largestDayValue'])} | {Decimal(s['largestDayShareOfMean']) * 100:.1f}% | "
                      f"{f2(s['meanWithoutLargestDay'])} |" if s.get("largestDayShareOfMean") else
                      f"| {tok} | {k} | {s['n']} | {f2(s['mean'])} | {f2(s['median'])} | {s['largestDay']} | "
                      f"{f2(s['largestDayValue'])} | n/a (sum 0) | {f2(s['meanWithoutLargestDay'])} |")
    print("\n".join(md))
    print("\n" + json.dumps({tok: dict(ran=len(t["ran"]), missing=t["missing"],
                                       outcomes=t.get("summary", {}).get("outcomes")) for tok, t in res["tokens"].items()},
                            indent=2))


if __name__ == "__main__":
    main(*sys.argv[1:3])
