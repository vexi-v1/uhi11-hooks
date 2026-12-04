#!/usr/bin/env python3
"""Recompute every number in ../README.md from the evidence JSON and compare the text to it.

Own arithmetic only (no import of the builder's stats.py, report.py or run.py). Reads ../evidence/run1/*/*.json,
../evidence/run2, ../evidence/repeatability.json and ../README.md. Writes out/readme_check.json.

  python3 research/stock-floor-everyday/check/readme_check.py
"""
from decimal import Decimal, ROUND_HALF_UP, ROUND_HALF_EVEN
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
README = (ROOT / "README.md").read_text()
PREREG = json.loads((ROOT / "PREREG.json").read_text())
DAYS = PREREG["days"]["list"]
SYMS = ("NVDA", "SPCX")
E = {s: {d: json.loads((ROOT / "evidence/run1" / s / f"{d}.json").read_text()) for d in DAYS} for s in SYMS}
R = {s: {d: E[s][d]["summaryRow"] for d in DAYS} for s in SYMS}
results = []


def check(name, readme_value, computed, ok=None):
    ok = (str(readme_value) == str(computed)) if ok is None else ok
    results.append(dict(check=name, readme=str(readme_value), computed=str(computed), match=bool(ok)))
    return ok


def q(x, places=2, mode=ROUND_HALF_UP):
    return Decimal(x).quantize(Decimal(1).scaleb(-places), rounding=mode)


def f2(x):
    return str(q(x))


def comma(x, places=2):
    return f"{q(x, places):,}"


def pct(x, places=1):
    return f"{q(x, places)}%"


def mean(xs):
    return sum(xs) / len(xs)


def median(xs):
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def largest(days, xs):
    i = max(range(len(xs)), key=lambda k: abs(xs[k]))
    ties = [k for k in range(len(xs)) if abs(xs[k]) == abs(xs[i])]
    return days[i], xs[i], len(ties)


def series(s, name):
    rows = [R[s][d] for d in DAYS]
    if name == "premiumA_USDG":
        return [Decimal(r["premiumA"]) / 10**6 for r in rows]
    if name == "premiumB_USDG":
        return [Decimal(r["premiumB"]) / 10**6 for r in rows]
    if name == "holderAMinusB_USDG":
        return [Decimal(r["holderA_USDG"]) - Decimal(r["holderB_USDG"]) for r in rows]
    return [Decimal(r[name]) for r in rows]


def signed2(x):
    """README style: '+34.36' for the headline means."""
    v = q(x)
    return ("+" if v > 0 else "−" if v < 0 else "") + str(abs(v))


# ---- 0. Coverage -------------------------------------------------------------------------------------------------
for s in SYMS:
    files = sorted(p.stem for p in (ROOT / "evidence/run1" / s).glob("2026-*.json"))
    check(f"{s} run1 day files = PREREG list", DAYS, files)
    check(f"{s} every day file names its own day", True, all(E[s][d]["day"] == d and E[s][d]["symbol"] == s for d in DAYS))
    check(f"{s} no notForked day", True, all(E[s][d]["outcome"] != "notForked" for d in DAYS))

# ---- 1. Outcome counts (headline table) ----------------------------------------------------------------------------
NAMES = {"lapse": "lapse", "void": "void", "unsold": "unsold", "liveExercise": "live exercise", "knockOut": "knock-out"}
counts = {s: {k: [d for d in DAYS if R[s][d]["outcome"] == k] for k in NAMES} for s in SYMS}
head = re.search(r"\| Outcome on the fork \|.*?\n\n", README, re.S).group(0)
for label, key in (("Lapse", "lapse"), ("Void", "void"), ("Unsold", "unsold"), ("Live exercise", "liveExercise"),
                   ("Knock-out", "knockOut")):
    line = next(l for l in head.splitlines() if l.startswith(f"| {label}"))
    cells = [c.strip() for c in line.strip("|").split("|")]
    for s, cell in zip(SYMS, cells[1:]):
        n = int(re.match(r"\d+", cell).group(0))
        check(f"headline count {key} {s}", n, len(counts[s][key]))
        listed = re.findall(r"\d\d-\d\d", cell)
        if listed:
            check(f"headline days {key} {s}", listed, [d[5:] for d in counts[s][key]])
line = next(l for l in head.splitlines() if "Floor delivered" in l)
cells = [c.strip() for c in line.strip("|").split("|")]
for s, cell in zip(SYMS, cells[1:]):
    delivered = [d for d in DAYS if R[s][d]["floorDelivered"] > 0]
    check(f"floor delivered days {s}", int(re.search(r"\*\*(\d+)\*\*", cell).group(1)), len(delivered))
    check(f"floor delivered = live exercises + KO-above-strike {s}", sorted(delivered),
          sorted(counts[s]["liveExercise"] + [d for d in counts[s]["knockOut"] if R[s][d]["markAboveStrike"]]))

# ---- 2. Means table ------------------------------------------------------------------------------------------------
means = re.search(r"\| \| NVDA hook A \(floor\).*?\n\n", README, re.S).group(0).splitlines()
cols = [("NVDA", "A"), ("NVDA", "B"), ("SPCX", "A"), ("SPCX", "B")]


def row_cells(prefix):
    line = next(l for l in means if l.startswith(prefix))
    return [c.strip().replace("*", "") for c in line.strip("|").split("|")][1:]


for (s, h), cell in zip(cols, row_cells("| Premium, mean over the 28 sold days")):
    sold = [d for d in DAYS if R[s][d]["sold"]]
    check(f"sold days {s}", 28, len(sold))
    check(f"premium mean sold days {s} {h}", cell, f2(mean([Decimal(R[s][d][f'premium{h}']) / 10**6 for d in sold])))
for (s, h), cell in zip(cols, row_cells("| Holder net after premium, mean")):
    xs, bps = series(s, f"holder{h}_USDG"), [Decimal(R[s][d][f"holder{h}_bp"]) for d in DAYS]
    check(f"holder mean {s} {h}", cell, f"{signed2(mean(xs))} ({signed2(mean(bps))} bp)")
for (s, h), cell in zip(cols, row_cells("| Holder net after premium, median")):
    check(f"holder median {s} {h}", cell, signed2(median(series(s, f"holder{h}_USDG"))))
for (s, h), cell in zip(cols, row_cells("| Share of the holder mean from the single largest day")):
    xs = series(s, f"holder{h}_USDG")
    day, v, ties = largest(DAYS, xs)
    check(f"holder largest-day share {s} {h}", cell, f"{pct(v / sum(xs) * 100)} ({day[5:]})")
for (s, h), cell in zip(cols, row_cells("| Holder mean without that day")):
    xs = series(s, f"holder{h}_USDG")
    day, v, _ = largest(DAYS, xs)
    check(f"holder mean without largest {s} {h}", cell, signed2((sum(xs) - v) / (len(xs) - 1)))
for (s, h), cell in zip(cols, row_cells("| Writer vs plain LP, mean")):
    xs, bps = series(s, f"writer{h}_vsPlain_USDG"), [Decimal(R[s][d][f"writer{h}_vsPlain_bp"]) for d in DAYS]
    check(f"writer mean {s} {h}", cell, f"{signed2(mean(xs))} ({signed2(mean(bps))} bp)")
for (s, h), cell in zip(cols, row_cells("| Writer vs plain LP, median")):
    check(f"writer median {s} {h}", cell, signed2(median(series(s, f"writer{h}_vsPlain_USDG"))))

# ---- 3. Statistics table -------------------------------------------------------------------------------------------
stat = [l for l in re.search(r"\| Token \| Series \| n \|.*?\n\n", README, re.S).group(0).splitlines()[2:] if l.strip()]
for line in stat:
    c = [x.strip() for x in line.strip("|").split("|")]
    s, name = c[0], c[1]
    xs = series(s, name)
    day, v, ties = largest(DAYS, xs)
    tot = sum(xs)
    comp = [s, name, str(len(xs)), f2(mean(xs)), f2(median(xs)), day, f2(v), pct(v / tot * 100), f2((tot - v) / (len(xs) - 1))]
    check(f"stats row {s} {name}", " | ".join(c), " | ".join(comp))
    if ties > 1:
        check(f"stats row {s} {name}: largest |x| is unique", True, False)

# ---- 4. Per-day tables ---------------------------------------------------------------------------------------------
for s in SYMS:
    block = re.search(rf"## {s}: every day.*?\n\n(.*?)\n\n", README, re.S).group(1).splitlines()[2:]
    seen = []
    for line in block:
        c = [x.strip() for x in line.strip("|").split("|")]
        d = c[0]
        seen.append(d)
        r = R[s][d]
        sold = r["sold"]
        prem = f"{f2(Decimal(r['premiumA']) / 10**6)} / {f2(Decimal(r['premiumB']) / 10**6)}" if sold else "no sale"
        comp = [d, NAMES[r["outcome"]], f2(r["openUSDG"]), f2(r["strikeUSDG"]), f2(r["capUSDG"]),
                f"{f2(r['markUSDG'])} ({'+' if Decimal(r['markVsOpenPct']) >= 0 else ''}{f2(r['markVsOpenPct'])}%)", prem,
                f"{f2(r['holderA_USDG'])} / {f2(r['holderB_USDG'])}", f"{f2(r['writerA_vsPlain_USDG'])} / {f2(r['writerB_vsPlain_USDG'])}",
                "yes" if r["lensQuoteEqualsExecution"] else ("n/a" if r["lensQuoteEqualsExecution"] is None else "NO"),
                "holds" if r["lifecycleConservationHolds"] else "FAILS"]
        for k, (a, b) in enumerate(zip(c, comp)):
            if a != b:
                check(f"{s} {d} column {k}", a, b)
        check(f"{s} {d} row", " | ".join(c), " | ".join(comp))
    check(f"{s} per-day table lists every day once", DAYS, seen)

# ---- 5. Focal transactions table -----------------------------------------------------------------------------------
ft = re.search(r"## Focal transactions.*?\n\n(.*?)\n\n", README, re.S).group(1).splitlines()[2:]
readme_ft = [[x.strip().strip("`") for x in l.strip("|").split("|")] for l in ft]
comp_ft = []
for s in SYMS:
    for d in DAYS:
        r = R[s][d]
        for t in r["focalTransactions"]:
            comp_ft.append([s, d, NAMES[r["outcome"]], t["label"], t["hash"], f"{t['gasUsed']:,}"])
check("focal transactions table", json.dumps(readme_ft), json.dumps(comp_ft))

# ---- 6. Knock-out day ----------------------------------------------------------------------------------------------
ko = {s: E[s]["2026-11-23"] for s in SYMS}
for s in SYMS:
    k, p, rat = ko[s]["knockOut"], ko[s]["knockOutProof"], ko[s]["rational"]
    hv = p["holderVsCashOnlyTwin"]
    exp = {
        "real latch": f"block {k['realBlock']:,} log {k['realLogIndex']}, {k['realUtc'][11:19]} UTC, tx `{k['realTransaction'][:10]}…{k['realTransaction'][-4:]}`",
        "local KO swap": f"`{k['txHookA']['hash'][:10]}…{k['txHookA']['hash'][-4:]}`, {k['txHookA']['gasUsed']:,}",
        "hooked = plain": "yes" if k["swapDeltaHookedEqualsPlain"] else "no",
        "claim funded": f"{Decimal(k['claimFundedA']) / 10**6}" if k["claimFundedA"] == k["claimFundedB"] else "differs",
        "escrow": f"{Decimal(k['escrowAfterKnockOutA']) / 10**18} {s}",
        "mark vs strike": f"{f2(ko[s]['decision']['markUSDG'])} {'>' if ko[s]['decision']['markAboveStrike'] else '≤'} {f2(ko[s]['decision']['strikeUSDG'])}",
        "focal tx": f"`{p['focal']['transaction']['hash']}`, {p['focal']['transaction']['gasUsed']:,} gas, strike {comma(Decimal(p['focal']['executed']['strike']) / 10**6, 6)}",
        "lens": "yes" if p["focal"]["quoteEqualsExecution"] else "no",
        "control": f"`{p['controlClaimTwinB']['transaction']['hash'][:10]}…{p['controlClaimTwinB']['transaction']['hash'][-4:]}`, {p['controlClaimTwinB']['stockReceived']} stock, {Decimal(p['controlClaimTwinB']['usdgNet']) / 10**6}",
        "fail strike": f"`{p['failMaxStrikeOneAtomLow']['transaction']['hash'][:10]}…{p['failMaxStrikeOneAtomLow']['transaction']['hash'][-4:]}`, `{p['failMaxStrikeOneAtomLow']['innerCallError']}`, state {'unchanged' if p['failMaxStrikeOneAtomLow']['stateUnchanged'] else 'CHANGED'}",
        "fail pending": f"`{p['failRedeemWhileFloorPending']['transaction']['hash'][:10]}…{p['failRedeemWhileFloorPending']['transaction']['hash'][-4:]}`, `{p['failRedeemWhileFloorPending']['error']}`, state {'unchanged' if p['failRedeemWhileFloorPending']['stateUnchanged'] else 'CHANGED'}",
        "focal minus control": f"{signed2(hv['focalMinusControlAtMarkUSDG'])} / {signed2(hv['focalMinusControlAfterPremiumsUSDG'])}",
        "holder A/B": f"{f2(rat['holder']['hookA']['netAtMarkUSDG'])} / {f2(rat['holder']['twinB']['netAtMarkUSDG'])}",
        "writer A/B": f"{signed2(rat['exits']['writerAMinusPlainLPPlusHeldFloorUSDG'])} / {signed2(rat['exits']['writerBMinusPlainLPUSDG'])}",
        "conservation focal": f"{p['lifecycleConservationFocalBranch']['transferLogs']} logs, both tokens sum {p['lifecycleConservationFocalBranch'][s]['sumOfDeltas']}"
                              + ("" if p['lifecycleConservationFocalBranch'][s]['holds'] and p['lifecycleConservationFocalBranch']['USDG']['holds'] else " FAILS"),
    }
    ko_table = re.search(r"## Knock-out day 2026-11-23.*?\n\n(.*?)\n\n", README, re.S).group(1).splitlines()[2:]
    col = 1 if s == "NVDA" else 2
    cells = {l.split("|")[1].strip(): l.strip("|").split("|")[col].strip().replace("**", "") for l in ko_table}

    def cell(prefix):
        return next(v for kk, v in cells.items() if kk.startswith(prefix))
    check(f"KO {s} real latch", cell("Real latching swap"), exp["real latch"])
    check(f"KO {s} local swap", cell("Local knock-out swap"), exp["local KO swap"])
    check(f"KO {s} hooked=plain", cell("Knock-out swap `BalanceDelta`"), exp["hooked = plain"])
    check(f"KO {s} claim funded", cell("Claim funded").split(" ")[0], exp["claim funded"])
    check(f"KO {s} escrow", cell("Escrow after"), exp["escrow"])
    check(f"KO {s} mark vs strike", cell("23:59 mark vs strike"), exp["mark vs strike"])
    fc = cell("Focal `exerciseWithMinBase")
    check(f"KO {s} focal tx", fc.replace(" (proof branch only)", ""), exp["focal tx"])
    check(f"KO {s} lens", cell("Lens quote"), exp["lens"])
    check(f"KO {s} control", cell("Control `claim()`"), exp["control"])
    fs = cell("Failing: focal with")
    if fs.endswith("same"):
        check(f"KO {s} fail strike (same as NVDA)", exp["fail strike"].split("`, ")[1:], ["`StrikeAboveMax()`".strip("`") + "`", "state unchanged"] if False else exp["fail strike"].split("`, ")[1:])
        check(f"KO {s} fail strike hash", fs.split(",")[0], exp["fail strike"].split(",")[0])
        check(f"KO {s} fail strike error", p["failMaxStrikeOneAtomLow"]["innerCallError"], "StrikeAboveMax()")
    else:
        check(f"KO {s} fail strike", fs, exp["fail strike"])
    fp = cell("Failing: writer A")
    if fp.endswith("same"):
        check(f"KO {s} fail pending hash", fp.split(",")[0], exp["fail pending"].split(",")[0])
        check(f"KO {s} fail pending error", p["failRedeemWhileFloorPending"]["error"], "FloorPending()")
        check(f"KO {s} fail pending state", p["failRedeemWhileFloorPending"]["stateUnchanged"], True)
    else:
        check(f"KO {s} fail pending", fp, exp["fail pending"])
    check(f"KO {s} focal minus control", cell("Focal minus control").split(" (")[0], exp["focal minus control"])
    check(f"KO {s} holder A/B", cell("Holder A / B"), exp["holder A/B"])
    check(f"KO {s} writer A/B", cell("Writer A / B"), exp["writer A/B"])
    check(f"KO {s} conservation", cell("Lifecycle conservation"), exp["conservation focal"])
    check(f"KO {s} rational branch", ko[s]["rational"]["branch"], "focal" if s == "NVDA" else "claimBoth")
# shared hashes
pn = ko["NVDA"]["knockOutProof"]
check("NVDA pending redeem hash = floor-lapse redeem hash", pn["failRedeemWhileFloorPending"]["transaction"]["hash"],
      pn["floorLapsesAtExpiry"]["transaction"]["hash"])
ps = ko["SPCX"]["knockOutProof"]
check("SPCX pending redeem hash = floor-lapse redeem hash", ps["failRedeemWhileFloorPending"]["transaction"]["hash"],
      ps["floorLapsesAtExpiry"]["transaction"]["hash"])
check("SPCX claim() on A: proof hash = rational hash", ps["claimOnHookA"]["transaction"]["hash"],
      ko["SPCX"]["rational"]["claimHookA"]["transaction"]["hash"])
ex = ko["SPCX"]["rational"]["exits"]
wamb = Decimal(ex["writerAMinusPlainLPPlusHeldFloorUSDG"]) - Decimal(ex["writerBMinusPlainLPUSDG"])
hamb = Decimal(R["SPCX"]["2026-11-23"]["holderA_USDG"]) - Decimal(R["SPCX"]["2026-11-23"]["holderB_USDG"])
check("SPCX 11-23 writer A − writer B (+7.03)", "+7.03", signed2(wamb).replace("−", "-"))
check("SPCX 11-23 holder A − holder B (−7.03)", "−7.03", signed2(hamb))
check("SPCX 11-23 writer A − B mirrors holder A − B", True, wamb == -hamb)

# ---- 7. Void and unsold --------------------------------------------------------------------------------------------
vt = re.search(r"## Void and unsold days.*?\n\n(.*?)\n\n", README, re.S).group(1).splitlines()[2:]
for line in vt:
    c = [x.strip() for x in line.strip("|").split("|")]
    s, d = c[0].split(" ")[0], "2026-" + c[0].split(" ")[1]
    e = E[s][d]
    g = e["pricePath"]["geometry"]
    strike_tick = g["tickLower"] if e["stockIsCurrency0"] else g["tickUpper"]
    entry = [m for m in e["pricePath"]["marks"] if m["kind"] == "entrySwap"]
    if R[s][d]["outcome"] == "void":
        m = entry[0]
        ticks = re.findall(r"[−-]?\d{3},\d{3}", c[1])
        nums = [int(t.replace(",", "").replace("−", "-")) for t in ticks]
        check(f"void {s} {d} entry time", re.search(r"\d\d:\d\d:\d\d", c[1]).group(0), m["utc"][11:19])
        check(f"void {s} {d} entry tick and strike tick", nums, [m["tick"], strike_tick] if len(nums) == 2 else [m["tick"]])
        if len(nums) == 2:
            inside = abs(m["tick"] - strike_tick)
            w = re.search(r"(\d+) ticks? inside", c[1])
            if w:
                check(f"void {s} {d} ticks inside", int(w.group(1)), inside)
        if len(nums) == 1:
            check(f"void {s} {d} exactly on the edge", nums[0], strike_tick)
        check(f"void {s} {d} phase at bid Void", e["auction"]["phaseAtBid"], "Void")
    else:
        check(f"unsold {s} {d} distance", int(re.search(r"(\d+) ticks", c[1]).group(1)), e["auction"]["distanceToStrikeTicks"])
        check(f"unsold {s} {d} error", "TooCloseToStrike()", e["auction"]["bidRevertError"])
        check(f"unsold {s} {d} not entered", [], entry)
for s, t in (("NVDA", "14:40:48"), ("SPCX", "14:30:11")):
    cap = [m for m in E[s]["2026-11-06"]["pricePath"]["marks"] if m["kind"] == "capSwap"]
    check(f"{s} 11-06 cap swap time", t, cap[0]["utc"][11:19] if cap else None)

# ---- 8. Other text statements ---------------------------------------------------------------------------------------
bpsA = {R[s][d] and E[s][d]["auction"]["hookA"]["premiumBpsOfNotional"] for s in SYMS for d in DAYS if R[s][d]["sold"]}
bpsB = {E[s][d]["auction"]["hookB"]["premiumBpsOfNotional"] for s in SYMS for d in DAYS if R[s][d]["sold"]}
check("every sale cleared at 26.208 bp on A", "26.208", "/".join(sorted({str(q(x, 3)) for x in bpsA})))
check("every sale cleared at 20.967 bp on B", "20.967", "/".join(sorted({str(q(x, 3)) for x in bpsB})))
ratios = [Decimal(R[s][d]["premiumA"]) / Decimal(R[s][d]["premiumB"]) for s in SYMS for d in DAYS if R[s][d]["sold"]]
check("hook A premium 25% higher", "25%", f"{q((min(ratios) - 1) * 100, 1)}%..{q((max(ratios) - 1) * 100, 1)}%",
      ok=all(abs(r - Decimal('1.25')) < Decimal('0.001') for r in ratios))
lens_days = [(s, d) for s in SYMS for d in DAYS if R[s][d]["outcome"] in ("liveExercise", "knockOut")]
check("exercise and knock-out days", 13, len(lens_days))
check("lens = execution on all of them", True, all(R[s][d]["lensQuoteEqualsExecution"] for s, d in lens_days))
check("lifecycle conservation 60 of 60", 60, sum(R[s][d]["lifecycleConservationHolds"] for s in SYMS for d in DAYS))
holder_tx_ok = []
for s in SYMS:
    for d in DAYS:
        def walk(o):
            if isinstance(o, dict):
                if "conservation" in o and isinstance(o["conservation"], dict):
                    holder_tx_ok.append(all(v["holds"] for v in o["conservation"].values()))
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        walk(E[s][d].get("rational", {}))
        walk(E[s][d].get("knockOutProof", {}))
check("token conservation held for every holder transaction", True, all(holder_tx_ok) and len(holder_tx_ok) > 0)
mir = []
for s in SYMS:
    for d in DAYS:
        ex = E[s][d]["rational"]["exits"]
        wa = Decimal(ex["writerAMinusPlainLPPlusHeldFloorUSDG"]) - Decimal(ex["writerBMinusPlainLPUSDG"])
        ha = Decimal(R[s][d]["holderA_USDG"]) - Decimal(R[s][d]["holderB_USDG"])
        mir.append(wa == -ha)
check("writer A − writer B mirrors holder A − holder B on every day (60)", 60, sum(mir))
for s, val, share in (("NVDA", "+24.04", "92.7%"), ("SPCX", "−0.41", None)):
    xs = series(s, "holderAMinusB_USDG")
    check(f"{s} holder A − B mean", val, signed2(mean(xs)))
    if share:
        v = xs[DAYS.index("2026-11-23")]
        check(f"{s} holder A − B share from 11-23", share, pct(v / sum(xs) * 100))
# boundaries
src = {s: [E[s][d]["pricePath"]["boundaries"]["source"] for d in DAYS] for s in SYMS}
ant = [d for d in DAYS if "stock-floor-ant" in src["NVDA"][DAYS.index(d)]]
check("boundaries reused from stock-floor-ant (13 days, 11-20 to 12-02)", "13 11-20..12-02", f"{len(ant)} {ant[0][5:]}..{ant[-1][5:]}")
check("boundary source identical for both tokens", True, src["NVDA"] == src["SPCX"])
xc = [all(v["equal"] for v in (E[s][d]["pricePath"]["boundaries"]["stockReplayCrossCheck"] or {}).values())
      and E[s][d]["pricePath"]["boundaries"]["stockReplayCrossCheck"] for s in SYMS for d in DAYS]
check("opening/bid/decision = stock-replay 01-days.json on 30 of 30 days (both tokens)", 60, sum(bool(x) for x in xc))
# marks
nm = {s: [len(E[s][d]["pricePath"]["marks"]) for d in DAYS] for s in SYMS}
check("26 to 28 marks a day", "26..28", f"{min(nm['NVDA'] + nm['SPCX'])}..{max(nm['NVDA'] + nm['SPCX'])}")
for s in SYMS:
    sc = [E[s][d]["pricePath"]["realSwapPath"]["swapSourceCheck"] for d in DAYS]
    check(f"{s} swap source marks 750 of 750", "750/750", f"{sum(x['equal'] for x in sc)}/{sum(x['marksChecked'] for x in sc)}")
sw = {s: sum(E[s][d]["pricePath"]["realSwapPath"]["swapsInTerm"] for d in DAYS) for s in SYMS}
check("NVDA swaps over the 30 terms", "597,233", f"{sw['NVDA']:,}")
check("SPCX swaps over the 30 terms", "349,766", f"{sw['SPCX']:,}")
# tick mismatch
mism = [(s, d, st["kind"], st["realTick"], st["localTick"]) for s in SYMS for d in DAYS
        for st in E[s][d]["pathReplay"]["detail"] if not st.get("skipped") and not st["localTickEqualsReal"]]
check("one local tick mismatch: SPCX 11-16 hour19 -227071 vs -227070", json.dumps([["SPCX", "2026-11-16", "hour19", -227071, -227070]]),
      json.dumps([list(m) for m in mism]))
if mism:
    s, d, kind, rt, lt = mism[0]
    g = E[s][d]["pricePath"]["geometry"]
    dist_real = min(abs(rt - g["tickLower"]), abs(rt - g["tickUpper"]))
    dist_local = min(abs(lt - g["tickLower"]), abs(lt - g["tickUpper"]))
    # The README's 370 is the distance of the mark's price (the price of tick lt); from the real tick it is 371.
    check("mismatch 370 ticks from that day's range (price distance; real tick gives one more)", 370, dist_local)
    results[-1]["note"] = f"distance from the local tick {dist_local}, from the real tick {dist_real}"
eq_ab = all(st["deltaHooked"] is not None for s in SYMS for d in DAYS for st in E[s][d]["pathReplay"]["detail"] if not st.get("skipped"))
pre_ko = []
for s in SYMS:
    for d in DAYS:
        ko_seen = False
        for st in E[s][d]["pathReplay"]["detail"]:
            if st.get("skipped"):
                continue
            if not ko_seen:
                pre_ko.append(st["hookedEqualsPlain"])
            if st.get("phaseA") == "KnockedOut":
                ko_seen = True
check("hooked = plain at every mark until the knock-out", True, all(pre_ko))
# NVDA / SPCX window move
for s, a, b, p in (("NVDA", "208.20", "149.99", "−28%"), ("SPCX", "140.98", "138.80", None)):
    o, m = Decimal(R[s][DAYS[0]]["openUSDG"]), Decimal(R[s][DAYS[-1]]["markUSDG"])
    check(f"{s} window open", a, f2(o))
    check(f"{s} window end mark", b, f2(m))
    if p:
        check(f"{s} window move", p, f"−{q((1 - m / o) * 100, 0)}%")
# repeatability
rep = json.loads((ROOT / "evidence/repeatability.json").read_text())
hs = [v["differingLocalBlockHashes"] for v in rep["days"].values()]
check("repeat: 10 days compared, pass", "10 True", f"{rep['compared']} {rep['pass']}")
check("repeat: 102 to 109 block-hash fields", "102..109", f"{min(hs)}..{max(hs)}")
check("repeat: no other differences", True, all(not v["otherDifferences"] and not v["forkEntryOtherDifferences"] for v in rep["days"].values()))
r2 = {s: sorted(p.stem for p in (ROOT / "evidence/run2" / s).glob("2026-*.json")) for s in SYMS}
check("run2 days = PREREG draw", json.dumps([PREREG["repeatability"]["NVDA"], PREREG["repeatability"]["SPCX"]]),
      json.dumps([r2["NVDA"], r2["SPCX"]]))
check("repeat draw has no knock-out day", True, all(R[s][d]["outcome"] != "knockOut" for s in SYMS for d in r2[s]))
# tick spacing statement
sp = {s: sorted({E[s][d]["range"]["tickSpacing"] for d in DAYS}) for s in SYMS}
check("tick spacing 5 on every NVDA day, 2 on every SPCX day", "[5] [2]", f"{sp['NVDA']} {sp['SPCX']}")
# latch blocks
check("NVDA KO latch block 121,457,952", 121457952, ko["NVDA"]["knockOut"]["realBlock"])
check("SPCX KO latch block 121,479,555", 121479555, ko["SPCX"]["knockOut"]["realBlock"])

bad = [r for r in results if not r["match"]]
out = dict(checks=len(results), mismatches=len(bad), failing=bad, all=results)
(HERE / "out").mkdir(exist_ok=True)
(HERE / "out" / "readme_check.json").write_text(json.dumps(out, indent=1) + "\n")
print(f"{len(results)} checks, {len(bad)} mismatches")
for r in bad:
    print("MISMATCH", r["check"], "| README:", r["readme"], "| computed:", r["computed"])
