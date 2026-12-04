#!/usr/bin/env python3
"""Recompute every count, mean, median and concentration share in ../README.md from the evidence JSON, and compare.

Reads only evidence files (this folder's run1, research/stock-floor-everyday/evidence/run1) and
research/floor-curator/results/terms.csv. No code of the builder is imported. Writes out/readme_check.json and
out/days.json (one row per token-day with the values used).
"""
import csv
import json
import re
import statistics
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
D = HERE.parent
REPO = D.parents[1]
RUN1 = D / "evidence/run1"
COMMITTED = REPO / "research/stock-floor-everyday/evidence/run1"
README = (D / "README.md").read_text()
TOKENS = ("NVDA", "SPCX", "QQQ")
SERIES = ("holderA", "holderB", "holderAMinusB", "writerA_vsPlain", "writerB_vsPlain")

terms = {(r["asset"], r["date"]): r for r in csv.DictReader(open(REPO / "research/floor-curator/results/terms.csv"))}

# ---- Per-day rows -------------------------------------------------------------------------------------------------
days = []
for tok in TOKENS:
    for src, base in (("here", RUN1), ("committed", COMMITTED)):
        if not (base / tok).exists():
            continue
        for f in sorted((base / tok).glob("20*.json")):
            ev = json.loads(f.read_text())
            row = dict(token=tok, day=f.stem, source=src, outcome=ev["outcome"], runSeconds=ev.get("runSeconds"))
            s = ev.get("summaryRow")
            if s:
                g = lambda k: Decimal(s[k])
                row.update(sold=s["sold"], bidRevertError=s.get("bidRevertError"), floorDelivered=int(s["floorDelivered"]),
                           holderA=g("holderA_USDG"), holderB=g("holderB_USDG"),
                           holderAMinusB=g("holderA_USDG") - g("holderB_USDG"),
                           writerA_vsPlain=g("writerA_vsPlain_USDG"), writerB_vsPlain=g("writerB_vsPlain_USDG"),
                           holderA_bp=g("holderA_bp"), holderB_bp=g("holderB_bp"),
                           holderAMinusB_bp=g("holderA_bp") - g("holderB_bp"),
                           writerA_vsPlain_bp=g("writerA_vsPlain_bp"), writerB_vsPlain_bp=g("writerB_vsPlain_bp"),
                           premiumA=int(s["premiumA"]), premiumB=int(s["premiumB"]), markUSDG=s["markUSDG"],
                           strikeUSDG=s["strikeUSDG"], markAboveStrike=s["markAboveStrike"],
                           lens=s.get("lensQuoteEqualsExecution"), lifecycle=s.get("lifecycleConservationHolds"),
                           ticksEqual=s.get("everyLocalTickEqualsReal"), knockOutRealBlock=s.get("knockOutRealBlock"),
                           knockOutMark=s.get("knockOutMark"),
                           marks=len(ev["pricePath"]["marks"]),
                           premBpsA=ev["auction"]["hookA"]["premiumBpsOfNotional"] if ev["auction"].get("sold") else None,
                           premBpsB=ev["auction"]["hookB"]["premiumBpsOfNotional"] if ev["auction"].get("sold") else None)
            m = terms.get((tok, f.stem))
            if m:
                row.update(model=m["outcome"], modelAMinusB_bp=Decimal(m["holderBp_f2500"]) - Decimal(m["holderBp_f0"])
                           if m["holderBp_f2500"] not in ("", None) else Decimal(0))
            days.append(row)

forked = [r for r in days if "holderA" in r]


def scope_rows(tok, scope):
    rs = [r for r in forked if r["token"] == tok]
    if scope == "thisFolder":
        rs = [r for r in rs if r["source"] == "here"]
    elif scope == "committed":
        rs = [r for r in rs if r["source"] == "committed"]
    return rs


def stats(rs, key):
    v = [r[key] for r in rs]
    tot = sum(v, Decimal(0))
    order = sorted(rs, key=lambda r: abs(r[key]), reverse=True)
    top1 = order[0][key]
    top3 = sum((r[key] for r in order[:3]), Decimal(0))
    return dict(n=len(v), sum=tot, mean=tot / len(v), median=Decimal(statistics.median(v)),
                bpMean=sum((r[key + "_bp"] for r in rs), Decimal(0)) / len(v),
                largestDay=order[0]["day"], largest=top1, top3Days=[r["day"] for r in order[:3]],
                share1=top1 / tot * 100 if tot else None, share3=top3 / tot * 100 if tot else None,
                meanWithoutLargest=(tot - top1) / (len(v) - 1))


def f2(x):
    s = f"{x:.2f}"
    return "0.00" if s == "-0.00" else s


def pct(x):
    return f"{x:.1f}%"


checks = []


def check(name, readme, computed, source):
    checks.append(dict(check=name, readme=readme, computed=computed, equal=str(readme) == str(computed), source=source))


def table(header_start):
    lines = README.splitlines()
    i = next(k for k, l in enumerate(lines) if l.startswith(header_start))
    rows = []
    for l in lines[i + 2:]:
        if not l.startswith("|"):
            break
        rows.append([c.strip() for c in l.strip().strip("|").split("|")])
    return rows


# ---- Outcomes table ---------------------------------------------------------------------------------------------
cls = ("lapse", "void", "unsold", "liveExercise", "knockOut")
for row in table("| Token | Scope | Days | Lapse"):
    tok, scope = row[0], row[1]
    rs = scope_rows(tok, scope)
    c = [len(rs)] + [sum(1 for r in rs if r["outcome"] == k) for k in cls]
    ko_dates = len({r["day"] for r in rs if r["outcome"] == "knockOut"})
    fd = len({r["day"] for r in rs if r["floorDelivered"] > 0})
    check(f"outcomes {tok} {scope}", " | ".join(row[2:]), " | ".join(str(x) for x in c + [ko_dates, fd]), "evidence outcome, floorDelivered")

# ---- Means and concentration, combined --------------------------------------------------------------------------
for row in table("| Token | Series | n | Mean"):
    tok, ser = row[0], row[1]
    s = stats(scope_rows(tok, "combined"), ser)
    comp = [str(s["n"]), f2(s["mean"]), f2(s["median"]), f2(s["bpMean"]), f"{s['largestDay']} ({f2(s['largest'])})",
            pct(s["share1"]), pct(s["share3"]), f2(s["meanWithoutLargest"])]
    check(f"combined {tok} {ser}", " | ".join(row[2:]), " | ".join(comp), "evidence summaryRow")

# ---- Same series by scope ---------------------------------------------------------------------------------------
for row in table("| Token | Scope | n | Holder A |"):
    tok, scope = row[0], row[1]
    rs = scope_rows(tok, scope)
    comp = [str(len(rs))]
    for ser in SERIES:
        s = stats(rs, ser)
        comp.append(f"{f2(s['mean'])} / {f2(s['median'])}")
    s = stats(rs, "holderA")
    comp.append(f"{pct(s['share1'])} / {pct(s['share3'])}")
    check(f"scope {tok} {scope}", " | ".join(row[2:]), " | ".join(comp), "evidence summaryRow")

# ---- Knock-out table ----------------------------------------------------------------------------------------------
for row in table("| Day | Source | Latching real swap"):
    day = row[0]
    tok = "NVDA" if "NVDA" in row[1] else "SPCX"
    (r,) = [x for x in forked if x["token"] == tok and x["day"] == day]
    rel = ">" if r["markAboveStrike"] else "≤"
    comp = [f"{r['knockOutRealBlock']:,} ({r['knockOutMark']})", f"{Decimal(r['markUSDG']):.2f} {rel} {Decimal(r['strikeUSDG']):.2f}",
            "A exercises the floor" if r["markAboveStrike"] else "claim on both",
            f"{f2(r['holderA'])} / {f2(r['holderB'])}", ("+" if r["holderAMinusB"] > 0 else "") + f2(r["holderAMinusB"]),
            ("+" if r["holderAMinusB_bp"] > 0 else "") + f2(r["holderAMinusB_bp"]) + " / " +
            ("+" if r["modelAMinusB_bp"] > 0 else "") + f2(r["modelAMinusB_bp"]),
            f"{f2(r['writerA_vsPlain'])} / {f2(r['writerB_vsPlain'])}", "yes" if r["lens"] else "no",
            "holds" if r["lifecycle"] else "fails"]
    check(f"knock-out table {tok} {day}", " | ".join(row[2:]), " | ".join(comp), "evidence summaryRow, terms.csv")

# ---- Model comparison -------------------------------------------------------------------------------------------
MAP = dict(lapse="lapse", liveExercise="exercise", knockOut="knockOut", void="void")
cmp_rows = {}
maxdiff = (Decimal(0), None)
for tok in TOKENS:
    rs = [r for r in days if r["token"] == tok and "model" in r]
    agree_cls = agree_both = 0
    dis = []
    for r in rs:
        fork_cls = MAP.get(r["outcome"]) if r["outcome"] != "unsold" else (
            "too close" if r.get("bidRevertError") == "TooCloseToStrike()" else "unsold:" + str(r.get("bidRevertError")))
        ok_cls = fork_cls == r["model"]
        ok_val = False
        if "holderAMinusB_bp" in r:
            diff = abs(r["modelAMinusB_bp"] - r["holderAMinusB_bp"])
            ok_val = diff <= max(Decimal("0.10"), Decimal("0.002") * abs(r["holderAMinusB_bp"]))
            if diff > maxdiff[0]:
                maxdiff = (diff, f"{tok} {r['day']}")
        agree_cls += ok_cls
        agree_both += ok_cls and ok_val
        if not (ok_cls and ok_val):
            dis.append(dict(day=r["day"], fork=r["outcome"], model=r["model"]))
    no_model = sorted(r["day"] for r in days if r["token"] == tok and "model" not in r)
    cmp_rows[tok] = dict(compared=len(rs), agreeClass=agree_cls, agreeBoth=agree_both, disagreements=dis, noModelRow=no_model)
for row in table("| Token | Days compared"):
    c = cmp_rows[row[0]]
    comp = [str(c["compared"]), str(c["agreeClass"]), str(c["agreeBoth"]), str(len(c["disagreements"])),
            ", ".join(c["noModelRow"]) or "none"]
    check(f"model table {row[0]}", " | ".join(row[1:]), " | ".join(comp), "evidence, terms.csv")
check("largest |model - fork| A-B bp", "0.0085 bp (NVDA 2026-10-15)", f"{maxdiff[0]:.4f} bp ({maxdiff[1]})", "evidence, terms.csv")
n_ran_agree = sum(c["agreeBoth"] for c in cmp_rows.values())
n_ran = sum(1 for r in days if "model" in r and "holderA" in r)
check("headline 'N of N compared days' (fork days with a model row)", "333 of 333", f"{n_ran_agree} of {n_ran}", "evidence, terms.csv")

# ---- Statements in the text ---------------------------------------------------------------------------------------
def rs_(tok, scope="combined"):
    return scope_rows(tok, scope)


nv_here = rs_("NVDA", "thisFolder")
check("NVDA 105 earlier days: lapses / live exercises", "94 / 11",
      f"{sum(r['outcome']=='lapse' for r in nv_here)} / {sum(r['outcome']=='liveExercise' for r in nv_here)}", "evidence")
nv = rs_("NVDA")
check("NVDA knock-out dates over 135 days", "2026-11-23", ", ".join(sorted({r['day'] for r in nv if r['outcome']=='knockOut'})), "evidence")
without = [r for r in nv if r["day"] != "2026-11-23"]
check("NVDA A-B mean without 11-23", "-5.25", f2(sum(r["holderAMinusB"] for r in without) / len(without)), "evidence")
nvc = stats(rs_("NVDA", "committed"), "holderAMinusB")
nvc_wo = [r for r in rs_("NVDA", "committed") if r["day"] != "2026-11-23"]
check("NVDA committed A-B mean (README: 'The committed window's +24.04 was that one day')", "+24.04",
      "+" + f2(nvc["mean"]) + f"; 11-23 alone contributes {f2(nvc['largest'] / nvc['n'])} of it; the other 29 days average "
      + f2(sum(r['holderAMinusB'] for r in nvc_wo) / len(nvc_wo)), "evidence")
q = rs_("QQQ")
check("QQQ lapses / live exercises / knock-outs; floor-delivery dates", "67 / 1 / 0; 2026-09-21",
      f"{sum(r['outcome']=='lapse' for r in q)} / {sum(r['outcome']=='liveExercise' for r in q)} / "
      f"{sum(r['outcome']=='knockOut' for r in q)}; " + ", ".join(sorted({r['day'] for r in q if r['floorDelivered'] > 0})), "evidence")
sp = rs_("SPCX")
check("SPCX knock-out dates", "08-04, 08-07, 08-12, 09-03, 10-02, 10-05, 10-20, 11-23",
      ", ".join(sorted(r["day"][5:] for r in sp if r["outcome"] == "knockOut")), "evidence")
ko_sp = [r for r in sp if r["outcome"] == "knockOut"]
check("SPCX knock-outs closing above strike at 23:59; below-strike dates", "6; 08-04, 11-23",
      f"{sum(r['markAboveStrike'] for r in ko_sp)}; " + ", ".join(r["day"][5:] for r in ko_sp if not r["markAboveStrike"]), "evidence")
neg_med = all(stats(rs_(t), k)["median"] < 0 for t in TOKENS for k in ("holderA", "holderB"))
check("medians negative for every token and hook (combined)", True, neg_med, "evidence")
here = [r for r in days if r["source"] == "here"]
exko = [r for r in here if r["outcome"] in ("liveExercise", "knockOut")]
check("lens = exec on all exercise and knock-out days here (count NVDA/SPCX/QQQ)", "28 (11/16/1), all true",
      f"{len(exko)} ({'/'.join(str(sum(r['token']==t for r in exko)) for t in TOKENS)}), "
      + ("all true" if all(r["lens"] for r in exko) else "NOT all true"), "evidence summaryRow.lensQuoteEqualsExecution")
fk_here = [r for r in here if "holderA" in r]
check("forked days here; lifecycle conservation holds on all", "275, all",
      f"{len(fk_here)}, " + ("all" if all(r["lifecycle"] for r in fk_here) else "NOT all"), "evidence summaryRow")
secs = [r["runSeconds"] for r in here]
check("run seconds per day here: min / max / median", "36 / 343 / 144",
      f"{min(secs):.0f} / {max(secs):.0f} / {statistics.median(secs):.0f}", "evidence runSeconds")
check("run1 files / size", "276 files, 19 MB",
      f"{len(list(RUN1.rglob('*.json')))} files, {sum(p.stat().st_size for p in RUN1.rglob('*.json'))/1e6:.1f} MB", "file system")
sold = [r for r in forked if r["sold"]]
check("premium bp of notional on every sold day: A / B (distinct values, rounded to 1 decimal)", "26.2 / 21.0",
      "/".join(sorted({f"{Decimal(r['premBpsA']):.1f}" for r in sold})) + " / " +
      "/".join(sorted({f"{Decimal(r['premBpsB']):.1f}" for r in sold})), "evidence auction")
check("premium bp distinct exact values A / B (claims: 26.208 / 20.967)", "26.208 / 20.967",
      "/".join(sorted({f"{Decimal(r['premBpsA']):.3f}" for r in sold})) + " / " +
      "/".join(sorted({f"{Decimal(r['premBpsB']):.3f}" for r in sold})), "evidence auction")
mk_here = sorted({r["marks"] for r in here if "marks" in r})
mk_com = sorted({r["marks"] for r in forked if r["source"] == "committed"})
check("marks a day: here / committed", "26 to 27 / 26 to 28", f"{mk_here[0]} to {mk_here[-1]} / {mk_com[0]} to {mk_com[-1]}",
      "evidence pricePath.marks")
not_eq = [f"{r['token']} {r['day']}" for r in fk_here if not r["ticksEqual"]]
check("days where a local tick differs from the real tick (here)", "SPCX 2026-10-18", ", ".join(not_eq), "evidence")
ko_here_proof = []
for r in here:
    if r["outcome"] == "knockOut":
        ev = json.loads((RUN1 / r["token"] / f"{r['day']}.json").read_text())
        p = ev["knockOutProof"]
        ko_here_proof.append(p["failMaxStrikeOneAtomLow"]["innerCallError"] == "StrikeAboveMax()"
                             and p["failRedeemWhileFloorPending"]["error"] == "FloorPending()"
                             and p["focal"]["quoteEqualsExecution"] and p["floorLapsesAtExpiry"]["floorSettled"] != []
                             and all(p["lifecycleConservationFocalBranch"][k]["holds"] for k in ("SPCX", "USDG")))
check("knock-out floor proof recorded on all new knock-out days", "7 of 7", f"{sum(ko_here_proof)} of {len(ko_here_proof)}",
      "evidence knockOutProof")

res = dict(checks=checks, failed=[c for c in checks if not c["equal"]], modelComparison=cmp_rows)
(HERE / "out").mkdir(exist_ok=True)
(HERE / "out/readme_check.json").write_text(json.dumps(res, indent=1, default=str) + "\n")
(HERE / "out/days.json").write_text(json.dumps(days, indent=0, default=str) + "\n")
print(f"{len(checks)} checks, {len(res['failed'])} differ")
for c in res["failed"]:
    print(json.dumps(c, default=str, ensure_ascii=False))
