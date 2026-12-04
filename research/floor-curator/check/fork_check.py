#!/usr/bin/env python3
"""Verifier: the independent term model (indep.py) against the committed fork evidence, read field by field.

ANT: every day of research/stock-floor-ant/evidence/run1 (summaryRow, range, auction).
NVDA, SPCX: 2026-11-23 of research/stock-floor/evidence/run1 (holderVsCashOnlyTwin, writerVsPlainLP, claimOnHookA).
Also checks the range ticks and the strike against the evidence, and that hook A escrowed ceil(rangeBase x 2500 / 1e4).
Usage (repo root): python3 research/floor-curator/check/fork_check.py -> check/out/fork_check.json
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import indep as M  # verifier's own model (not the builder's)

HERE = Path(__file__).resolve().parent
RES = HERE.parent.parent
OUT = HERE / "out"


def ceil_div(a, b):
    return -(-a // b)


def main():
    paths = M.asset_paths()
    rows, cls = [], []
    worst = 0.0

    def cmp(asset, day, q, model, fork, lotv):
        nonlocal worst
        d = model - fork
        bp = d / lotv * 1e4
        worst = max(worst, abs(bp))
        rows.append({"asset": asset, "day": day, "q": q, "model": round(model, 6), "fork": round(fork, 6), "diffBp": round(bp, 5)})

    # ANT
    sw, lst, dec = paths["ANT"]
    byday = {k: (b, e) for k, b, e in lst}
    d = RES / "stock-floor-ant/evidence/run1"
    for fr in json.loads((d / "summary.json").read_text())["rows"]:
        day = fr["day"]
        ev = json.loads((d / f"{day}.json").read_text())
        b, e = byday[day]
        t = M.one_term(sw, day, b, e, dec)
        lot = int(ev["deposits"]["rangeBase"]) / 1e18
        esc = int(ev["deposits"]["floorEscrowed"])
        esc_ok = esc == ceil_div(int(ev["deposits"]["rangeBase"]) * 2500, 10000)
        rng_ok = (t["lo"], t["hi"]) == (ev["range"]["tickLower"], ev["range"]["tickUpper"])
        lotv = lot * t["P0"]
        fo = {"lapse": "lapse", "void": "void", "liveExercise": "exercise", "knockOut": "knockOut"}[fr["outcome"]]
        cls.append({"asset": "ANT", "day": day, "fork": fo, "model": t["outcome"], "match": fo == t["outcome"] or (fo == "void" and t["outcome"] == "too close"),
                    "escrowCeilOk": esc_ok, "rangeTicksOk": rng_ok,
                    "strikeModelUSDG": round(t["K1"] * t["P0"], 6), "strikeForkUSDG": float(fr["strikeUSDG"]),
                    "openModelUSDG": round(t["P0"], 6), "openForkUSDG": float(fr["openUSDG"]),
                    "koBlockModel": t.get("koBlock"), "koBlockFork": fr.get("knockOutRealBlock")})
        if not t["sold"]:
            for q in ("holderA_USDG", "holderB_USDG"):
                cmp("ANT", day, q, 0.0, float(fr[q]), lotv)
            continue
        hA = M.holder(t, 0.25) * lotv
        hB = M.holder(t, 0.0) * lotv
        cmp("ANT", day, "premiumA", M.premium(t, 0.25, 20) * lotv, fr["premiumA"] / 1e6, lotv)
        cmp("ANT", day, "premiumB", M.premium(t, 0.0, 20) * lotv, fr["premiumB"] / 1e6, lotv)
        cmp("ANT", day, "holderA", hA, float(fr["holderA_USDG"]), lotv)
        cmp("ANT", day, "holderB", hB, float(fr["holderB_USDG"]), lotv)
        cmp("ANT", day, "writerA-B", -(hA - hB), float(fr["writerA_vsPlain_USDG"]) - float(fr["writerB_vsPlain_USDG"]), lotv)
    # NVDA, SPCX
    for sym in ("NVDA", "SPCX"):
        sw, lst, dec = paths[sym]
        b, e = {k: (b, e) for k, b, e in lst}["2026-11-23"]
        t = M.one_term(sw, "2026-11-23", b, e, dec)
        ev = json.loads((RES / f"stock-floor/evidence/run1/{sym}.json").read_text())
        lot = int(ev["deposits"]["rangeBase"]) / 1e18
        lotv = lot * t["P0"]
        hv = ev["holderVsCashOnlyTwin"]
        mark = float(hv["markUSDG"])
        cls.append({"asset": sym, "day": "2026-11-23", "fork": "knockOut", "model": t["outcome"], "match": t["outcome"] == "knockOut",
                    "rangeTicksOk": (t["lo"], t["hi"]) == (ev["range"]["tickLower"], ev["range"]["tickUpper"]),
                    "escrowCeilOk": int(ev["deposits"]["floorEscrowed"]) == ceil_div(int(ev["deposits"]["rangeBase"]) * 2500, 10000),
                    "markModelUSDG": round(t["pd"] * t["P0"], 6), "markForkUSDG": mark, "koBlockModel": t["koBlock"]})
        pA, pB = hv["premiumA"] / 1e6, hv["premiumB"] / 1e6
        # focal branch: floor bought at the strike at the mark even when below the strike
        focalA = (t["gross"] + 0.25 * (t["pd"] - t["K1"]) - M.premium(t, 0.25, 20)) * lotv
        hB = M.holder(t, 0.0) * lotv
        cmp(sym, "2026-11-23", "premiumA", M.premium(t, 0.25, 20) * lotv, pA, lotv)
        cmp(sym, "2026-11-23", "premiumB", M.premium(t, 0.0, 20) * lotv, pB, lotv)
        cmp(sym, "2026-11-23", "holderA-B focal", focalA - hB, float(hv["focalMinusControlAfterPremiumsUSDG"]), lotv)
        w = ev["writerVsPlainLP"]
        wA = w["writerA"]["net"][1] / 1e6 + w["writerA"]["net"][0] / 1e18 * mark
        wB = w["writerB"]["net"][1] / 1e6 + w["writerB"]["net"][0] / 1e18 * mark
        cmp(sym, "2026-11-23", "writerA-B (raw redeem nets)", -(focalA - hB), wA - wB, lotv)
        if sym == "SPCX":
            ca = ev["claimOnHookA"]
            usdg = [x for x in ca["transfers"] if x["kind"] == "ERC20"][0]["amount"] / 1e6
            cmp(sym, "2026-11-23", "holderA-B rational (claim on A)", M.holder(t, 0.25) * lotv - hB, (usdg - pA) - (hv["controlTwinB"]["usdg"] / 1e6 - pB), lotv)
    res = {"worstAbsDiffBp": worst, "classes": cls, "classMismatches": [c for c in cls if not c["match"]], "rows": rows}
    (OUT / "fork_check.json").write_text(json.dumps(res, indent=1))
    print(f"fork check: {len(rows)} money comparisons, worst |diff| {worst:.4f} bp; classes {sum(c['match'] for c in cls)}/{len(cls)}; "
          f"escrow ceil ok {all(c['escrowCeilOk'] for c in cls)}; range ticks ok {all(c['rangeTicksOk'] for c in cls)}")
    for r in sorted(rows, key=lambda r: -abs(r["diffBp"]))[:6]:
        print("  ", r)
    for c in cls:
        if c["asset"] != "ANT" or c["fork"] == "knockOut":
            print("  ", c)


if __name__ == "__main__":
    main()
