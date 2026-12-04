#!/usr/bin/env python3
"""Curator table for the RangeCall escrowed floor (offline, no RPC). Rules: PREREG.json.

Step 1 validates the floor-extended term model against the committed fork evidence (research/stock-floor,
research/stock-floor-ant). Step 2 replays every eligible day per asset and floor share and writes the table a curator
would use: outcomes, floor deliveries, holder and writer results, the floor's premium uplift against its realised
value, the break-even reserve, and a first-half / second-half out-of-sample check.

The term model is research/stock-replay/02_replay.py term() (copied, not imported) with the floor added exactly as
src/rangecall/RangeCallHook.sol does it. Units: one unit of range base, prices relative to the opening price, money
in bp of the lot's opening value unless a field says USDG.

Usage (repo root): python3 research/floor-curator/curator.py
Inputs: research/stock-replay/cache/swaps-*.json.gz, research/stock-replay/results/01-days.json,
research/floor-curator/cache/eth/{swaps-ETH.json.gz,days-ETH.json} (fetch_eth.mjs), the fork evidence run1 folders.
Outputs: research/floor-curator/results/{validation.json,table.json,terms.csv,table.md}.
"""
import csv
import gzip
import json
import math
from bisect import bisect_right
from datetime import date, timedelta
from pathlib import Path
from statistics import mean, median

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parent
RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)

BPS = 1e4
TICK = 1.0001
Q96 = 2 ** 96
FLOORS = [0, 1000, 2500, 5000, 10000]
RESERVE = 20
HOOK_RESERVE = (10, 200)
LAST_DAY = "2026-12-02"
ASSETS = [  # symbol, stock is currency0, source
    ("NVDA", False, "stock"), ("SPCX", True, "stock"), ("ANT", False, "stock"), ("QQQ", False, "stock"), ("ETH", False, "eth"),
]


def read_json(p):
    p = Path(p)
    if p.suffix == ".gz":
        with gzip.open(p, "rt") as f:
            return json.load(f)
    return json.loads(p.read_text())


def stock_price(sqrt, base0):
    x = int(sqrt) / Q96
    return x * x if base0 else 1 / (x * x)


class Path_:
    def __init__(self, rows, base0):
        self.b = [r[0] for r in rows]
        self.u = [r[2] if base0 else -r[2] for r in rows]
        self.sq = [r[3] for r in rows]
        self.base0 = base0

    def idx(self, block):
        return bisect_right(self.b, block) - 1

    def price(self, block):
        i = self.idx(block)
        return stock_price(self.sq[i], self.base0), self.u[i]


def premium_at(reserve_bps, strike, cap_cash, elapsed):
    """The hook's Dutch price for one unit of base with no floor (RangeCallMath.auctionBounds / auctionPrice)."""
    reserve = reserve_bps / BPS * strike
    start = max(reserve, min(4 * reserve, cap_cash))
    return start - (start - reserve) * elapsed / 3600


def range_amounts(p, k1, k2):
    """(base, quote) of one unit of range base [k1, k2] at price p (relative prices)."""
    liq = 1 / (1 / math.sqrt(k1) - 1 / math.sqrt(k2))
    if p <= k1:
        return 1.0, 0.0
    if p >= k2:
        return 0.0, liq * (math.sqrt(k2) - math.sqrt(k1))
    return liq * (1 / math.sqrt(p) - 1 / math.sqrt(k2)), liq * (math.sqrt(p) - math.sqrt(k1))


def term(p, day, row, end):
    """One daily term, floor-free quantities. Floor and reserve enter through holder()/writer() below."""
    base0 = p.base0
    opening, bid, decision = row["opening"], row["bid"], row["decision"]
    mid = row["midnightTs"]
    start, u_open = p.price(opening)
    center = math.ceil(u_open / 10) * 10
    near, far = center + 200, center + 690
    k1 = TICK ** near / start
    k2 = TICK ** far / start
    entered = (lambda u: u >= near) if base0 else (lambda u: u > near)
    capped = (lambda u: u >= far) if base0 else (lambda u: u > far)
    i0, ib, idd, ie = p.idx(opening), p.idx(bid), p.idx(decision), p.idx(end)
    out = {"date": day, "openingBlock": opening, "bidBlock": bid, "decisionBlock": decision, "openPrice": start,
           "nearU": near, "farU": far, "strike": k1, "cap": k2, "swapsInTerm": ie - i0, "eligible": False}
    if row["bidTs"] >= mid + 7200:
        return {**out, "outcome": "auction ended"}
    if any(entered(p.u[j]) for j in range(i0 + 1, ib + 1)):
        return {**out, "outcome": "void"}
    _, u_bid = p.price(bid)
    if near - u_bid < 50:
        return {**out, "outcome": "too close"}
    cap_cash = math.sqrt(k1 * k2) - k1
    elapsed = row["bidTs"] - (mid + 3600)
    first_cap = next((j for j in range(ib + 1, idd + 1) if capped(p.u[j])), None)
    p_d = p.price(decision)[0] / start
    fv = max(0.0, p_d - k1)  # the floor's value per unit of floor, bought at the strike at the decision mark
    x_d, claim, gross0, outcome = 0.0, 0.0, 0.0, "lapse"
    held = None
    if first_cap is not None:
        outcome, claim, gross0 = "knockOut", cap_cash, cap_cash
        bq, qq = range_amounts(p_d, k1, k2)
        held = range_amounts(k2, k1, k2)[1] - (qq + bq * p_d)  # writer's cap-time quote minus a plain LP held to P_d
    elif p_d > k1:
        assert p_d <= k2 * (1 + 1e-12), (day, p_d, k2)
        x_d, y_d = range_amounts(p_d, k1, k2)
        claim = max(0.0, min(cap_cash, y_d - k1 * (1 - x_d)))
        outcome, gross0 = "exercise", claim + x_d * (p_d - k1)
    cap_after = first_cap is None and any(capped(p.u[j]) for j in range(idd + 1, ie + 1))
    return {**out, "outcome": outcome, "eligible": True, "capCash": cap_cash, "elapsed": elapsed, "decisionPrice": p_d,
            "remainderBase": x_d, "claim": claim, "gross0": gross0, "floorValue": fv, "heldPlainAdj": held,
            "capSwapBlock": p.b[first_cap] if first_cap is not None else None, "capAfterDecision": cap_after}


def prem(r, reserve, phi=0.0, elapsed=None):
    return (1 + phi) * premium_at(reserve, r["strike"], r["capCash"], r["elapsed"] if elapsed is None else elapsed)


def holder(r, phi, reserve=RESERVE, elapsed=None, forced=False):
    """Holder result per unit base (relative money). forced: take the floor after a knock-out even below the strike."""
    if not r["eligible"]:
        return 0.0
    fv = r["floorValue"]
    if forced and r["outcome"] == "knockOut":
        fv = r["decisionPrice"] - r["strike"]
    return r["gross0"] + phi * fv - prem(r, reserve, phi, elapsed)


def writer(r, phi, reserve=RESERVE, elapsed=None, forced=False):
    """Writer vs a plain LP removed at the same moment holding the floor amount: the mirror of the holder."""
    return -holder(r, phi, reserve, elapsed, forced)


# ------------------------------------------------------------------------------------------------ data

def load_asset(sym, base0, src):
    if src == "eth":
        rows = read_json(HERE / "cache/eth/swaps-ETH.json.gz")
        days = read_json(HERE / "cache/eth/days-ETH.json")
        p = Path_(rows, base0)
        out = []
        for key in sorted(days):
            d = days[key]
            out.append((key, d, d["nextOpening"]))
        return p, out
    rows = read_json(RESEARCH / f"stock-replay/cache/swaps-{sym}.json.gz")
    days = read_json(RESEARCH / "stock-replay/results/01-days.json")
    p = Path_(rows, base0)
    last = date.fromisoformat(LAST_DAY)
    out = []
    for key in sorted(days):
        d = date.fromisoformat(key)
        nxt = str(d + timedelta(days=1))
        if d > last or nxt not in days or "decision" not in days[key]:
            continue
        if days[key]["opening"] < p.b[0]:
            continue
        out.append((key, days[key], days[nxt]["opening"]))
    return p, out


# ------------------------------------------------------------------------------------------------ step 1

def tol(fork, lot_value):
    return max(0.10 / BPS * lot_value, 0.002 * abs(fork))


def cmp(name, model, fork, lot_value, rows, ctx):
    t = tol(fork, lot_value)
    ok = abs(model - fork) <= t
    rows.append({**ctx, "quantity": name, "model": round(model, 6), "fork": round(fork, 6),
                 "diff": round(model - fork, 6), "diffBp": round((model - fork) / lot_value * BPS, 4),
                 "tolerance": round(t, 6), "pass": ok})
    return ok


def validate(paths):
    rows, classes = [], []
    phi = 0.25
    # ANT, every day
    p, days = paths["ANT"]
    byday = {k: (d, e) for k, d, e in days}
    fork_dir = RESEARCH / "stock-floor-ant/evidence/run1"
    summary = read_json(fork_dir / "summary.json")["rows"]
    omap = {"lapse": "lapse", "void": "void", "liveExercise": "exercise", "knockOut": "knockOut"}
    for fr in summary:
        day = fr["day"]
        ev = read_json(fork_dir / f"{day}.json")
        d, end = byday[day]
        r = term(p, day, d, end)
        lot = int(ev["deposits"]["rangeBase"]) / 1e18
        open_usd = r["openPrice"] * 1e12
        lotv = lot * open_usd
        scale = lot * open_usd
        fork_cls = omap.get(fr["outcome"], fr["outcome"])
        model_cls = r["outcome"]
        cls_ok = model_cls == fork_cls or (fork_cls == "void" and model_cls in ("void", "too close"))
        classes.append({"asset": "ANT", "day": day, "fork": fr["outcome"], "model": model_cls, "match": cls_ok,
                        "forkOpenUSDG": float(fr["openUSDG"]), "modelOpenUSDG": round(open_usd, 6),
                        "forkMarkUSDG": float(fr["markUSDG"]), "modelMarkUSDG": round(r.get("decisionPrice", 0) * open_usd, 6) if r["eligible"] else None})
        ctx = {"asset": "ANT", "day": day, "outcome": model_cls}
        if not r["eligible"]:
            for q in ("holderA", "holderB", "writerA", "writerB"):
                key = {"holderA": "holderA_USDG", "holderB": "holderB_USDG", "writerA": "writerA_vsPlain_USDG", "writerB": "writerB_vsPlain_USDG"}[q]
                cmp(q, 0.0, float(fr[key]), lotv, rows, ctx)
            continue
        for elapsed, tag in ((None, "primary"), (ev["auction"]["bidLocalTimestamp"] - ev["auction"]["auctionStart"], "forkBidClock")):
            c = {**ctx, "inputs": tag}
            pa, pb = prem(r, RESERVE, phi, elapsed) * scale, prem(r, RESERVE, 0, elapsed) * scale
            ha, hb = holder(r, phi, elapsed=elapsed) * scale, holder(r, 0, elapsed=elapsed) * scale
            cmp("premiumA", pa, fr["premiumA"] / 1e6, lotv, rows, c)
            cmp("premiumB", pb, fr["premiumB"] / 1e6, lotv, rows, c)
            cmp("holderA", ha, float(fr["holderA_USDG"]), lotv, rows, c)
            cmp("holderB", hb, float(fr["holderB_USDG"]), lotv, rows, c)
            cmp("holderA-B", ha - hb, float(fr["holderA_USDG"]) - float(fr["holderB_USDG"]), lotv, rows, c)
            cmp("writerA-B", -(ha - hb), float(fr["writerA_vsPlain_USDG"]) - float(fr["writerB_vsPlain_USDG"]), lotv, rows, c)
            if r["outcome"] != "knockOut":
                cmp("writerA", -ha, float(fr["writerA_vsPlain_USDG"]), lotv, rows, c)
                cmp("writerB", -hb, float(fr["writerB_vsPlain_USDG"]), lotv, rows, c)
            elif tag == "primary":  # diagnostic: the fork's writer holds the plain LP to the 23:59 mark
                adj = r["heldPlainAdj"] * scale
                rows.append({**c, "quantity": "writerA (diagnostic, plain LP held to the mark)", "model": round(-ha + adj, 6),
                             "fork": float(fr["writerA_vsPlain_USDG"]), "diff": round(-ha + adj - float(fr["writerA_vsPlain_USDG"]), 6),
                             "diffBp": round((-ha + adj - float(fr["writerA_vsPlain_USDG"])) / lotv * BPS, 4), "tolerance": None, "pass": None})
                rows.append({**c, "quantity": "writerB (diagnostic, plain LP held to the mark)", "model": round(-hb + adj, 6),
                             "fork": float(fr["writerB_vsPlain_USDG"]), "diff": round(-hb + adj - float(fr["writerB_vsPlain_USDG"]), 6),
                             "diffBp": round((-hb + adj - float(fr["writerB_vsPlain_USDG"])) / lotv * BPS, 4), "tolerance": None, "pass": None})
    # NVDA and SPCX on 2026-11-23
    for sym in ("NVDA", "SPCX"):
        p, days = paths[sym]
        d, end = {k: (d, e) for k, d, e in days}["2026-11-23"]
        r = term(p, "2026-11-23", d, end)
        ev = read_json(RESEARCH / f"stock-floor/evidence/run1/{sym}.json")
        lot = int(ev["deposits"]["rangeBase"]) / 1e18
        open_usd = r["openPrice"] * 1e12
        lotv = scale = lot * open_usd
        hv = ev["holderVsCashOnlyTwin"]
        mark = float(hv["markUSDG"])
        classes.append({"asset": sym, "day": "2026-11-23", "fork": "knockOut", "model": r["outcome"], "match": r["outcome"] == "knockOut",
                        "forkMarkUSDG": mark, "modelMarkUSDG": round(r.get("decisionPrice", 0) * open_usd, 6),
                        "forkKnockOutMark": ev["knockOut"]["mark"], "modelCapSwapBlock": r.get("capSwapBlock")})
        prA, prB = hv["premiumA"] / 1e6, hv["premiumB"] / 1e6
        fHA = float(hv["focalHookA"]["valueAtMarkUSDG"]) - prA
        fHB = float(hv["controlTwinB"]["valueAtMarkUSDG"]) - prB
        w = ev["writerVsPlainLP"]
        wA = w["writerA"]["net"][1] / 1e6 + w["writerA"]["net"][0] / 1e18 * mark
        wB = w["writerB"]["net"][1] / 1e6 + w["writerB"]["net"][0] / 1e18 * mark
        for elapsed, tag in ((None, "primary"), (ev["auction"]["bidLocalTimestamp"] - ev["auction"]["auctionStart"], "forkBidClock")):
            c = {"asset": sym, "day": "2026-11-23", "outcome": r["outcome"], "inputs": tag, "branch": "focal (floor exercised at 23:59, as executed)"}
            ha = holder(r, phi, elapsed=elapsed, forced=True) * scale
            hb = holder(r, 0, elapsed=elapsed) * scale
            cmp("premiumA", prem(r, RESERVE, phi, elapsed) * scale, prA, lotv, rows, c)
            cmp("premiumB", prem(r, RESERVE, 0, elapsed) * scale, prB, lotv, rows, c)
            cmp("holderA", ha, fHA, lotv, rows, c)
            cmp("holderB", hb, fHB, lotv, rows, c)
            cmp("holderA-B", ha - hb, fHA - fHB, lotv, rows, c)
            cmp("writerA-B", -(ha - hb), wA - wB, lotv, rows, c)
            if sym == "SPCX":  # the rational branch: claim() on hook A (claimOnHookA), same cash as B
                c2 = {**c, "branch": "rational (claim() on hook A, mark below strike)"}
                ha2 = holder(r, phi, elapsed=elapsed) * scale
                fHA2 = ev["claimOnHookA"]["usdgReceived"] / 1e6 - prA
                cmp("holderA", ha2, fHA2, lotv, rows, c2)
                cmp("holderA-B", ha2 - hb, fHA2 - fHB, lotv, rows, c2)
    prim = [x for x in rows if x.get("inputs") == "primary" and x["pass"] is not None]
    allp = [x for x in rows if x["pass"] is not None]
    res = {
        "tolerance": "max(0.10 bp of the fork lot's opening value, 0.2% of |fork value|); outcome class identical",
        "outcomeClasses": classes,
        "outcomeMismatches": [c for c in classes if not c["match"]],
        "comparisons": rows,
        "primary": {"checked": len(prim), "passed": sum(x["pass"] for x in prim), "mismatches": [x for x in prim if not x["pass"]],
                    "maxAbsDiffBp": max(abs(x["diffBp"]) for x in prim)},
        "forkBidClock": {"checked": len([x for x in allp if x.get("inputs") == "forkBidClock"]),
                         "passed": sum(x["pass"] for x in allp if x.get("inputs") == "forkBidClock"),
                         "mismatches": [x for x in allp if x.get("inputs") == "forkBidClock" and not x["pass"]],
                         "maxAbsDiffBp": max(abs(x["diffBp"]) for x in allp if x.get("inputs") == "forkBidClock")},
        "diagnostics": [x for x in rows if x["pass"] is None],
    }
    return res


# ------------------------------------------------------------------------------------------------ step 2

def mean_writer(el, phi, reserve):
    return mean(writer(r, phi, reserve) for r in el)


def break_even(el, phi):
    """Reserve bp at which the mean writer over `el` is 0 (premium increases with the reserve)."""
    if not el:
        return None
    if mean_writer(el, phi, 10000) < 0:
        return None
    lo, hi = 0.0, 10000.0
    for _ in range(80):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if mean_writer(el, phi, m) < 0 else (lo, m)
    return (lo + hi) / 2


def floor_fair_reserve(el):
    """Reserve at which phi x premium0 equals the floor's mean realised value phi x E[max(0, P_d - K1)] (phi cancels)."""
    target = mean(r["floorValue"] for r in el)
    lo, hi = 0.0, 10000.0
    if mean(prem(r, hi) for r in el) < target:
        return None
    for _ in range(80):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if mean(prem(r, m) for r in el) < target else (lo, m)
    return (lo + hi) / 2


def clip(x):
    return None if x is None else min(max(x, HOOK_RESERVE[0]), HOOK_RESERVE[1])


def r6(x):
    return None if x is None else round(x, 6)


def asset_table(sym, terms):
    el = [r for r in terms if r["eligible"]]
    n = len(terms)
    half = n // 2
    first, second = [r for r in terms[:half] if r["eligible"]], [r for r in terms[half:] if r["eligible"]]
    counts = {k: sum(r["outcome"] == k for r in terms) for k in ("void", "too close", "auction ended", "lapse", "exercise", "knockOut")}
    deliver = [r for r in el if r["floorValue"] > 0]
    out = {
        "firstDay": terms[0]["date"], "lastDay": terms[-1]["date"], "offered": n, "eligible": len(el), "outcomes": counts,
        "capAfterDecisionDays": sum(r.get("capAfterDecision", False) for r in el),
        "knockOutBelowStrikeAtDecision": sum(r["outcome"] == "knockOut" and r["floorValue"] == 0 for r in el),
        "floorDeliveryDays": len(deliver), "floorDeliveryShare": len(deliver) / len(el) if el else None,
        "meanPremium0Bp": mean(prem(r, RESERVE) for r in el) * BPS if el else None,
        "meanFloorValuePerUnitFloorBp": mean(r["floorValue"] for r in el) * BPS if el else None,
        "floorFairReserveBp": r6(floor_fair_reserve(el)) if el else None,
        "split": {"rule": "first floor(N/2) offered days by date vs the rest", "firstHalf": [terms[0]["date"], terms[half - 1]["date"]] if half else None,
                  "secondHalf": [terms[half]["date"], terms[-1]["date"]], "eligibleFirst": len(first), "eligibleSecond": len(second)},
        "floors": {},
    }
    if el:
        out["premiumOverFloorValue"] = out["meanPremium0Bp"] / out["meanFloorValuePerUnitFloorBp"] if out["meanFloorValuePerUnitFloorBp"] else None
    for fb in FLOORS:
        phi = fb / BPS
        if not el:
            out["floors"][fb] = None
            continue
        h = [holder(r, phi) * BPS for r in el]
        w = [writer(r, phi) * BPS for r in el]
        ko = [r for r in el if r["outcome"] == "knockOut"]
        be = break_even(el, phi)
        be1 = break_even(first, phi) if first else None
        be2 = break_even(second, phi) if second else None
        oos = mean_writer(second, phi, be1) * BPS if (second and be1 is not None) else None
        oosc = mean_writer(second, phi, clip(be1)) * BPS if (second and be1 is not None) else None
        out["floors"][fb] = {
            "meanHolderBp": mean(h), "medianHolderBp": median(h), "meanWriterBp": mean(w), "medianWriterBp": median(w),
            "daysHolderAhead": sum(x > 0 for x in h), "daysWriterAhead": sum(x > 0 for x in w),
            "maxAbsHolderPlusWriter": max(abs(a + b) for a, b in zip(h, w)),
            "meanPremiumBp": mean(prem(r, RESERVE, phi) for r in el) * BPS,
            "premiumUpliftBp": mean(prem(r, RESERVE, phi) - prem(r, RESERVE) for r in el) * BPS,
            "floorRealisedValueBp": mean(phi * r["floorValue"] for r in el) * BPS,
            "breakEvenReserveBp": r6(be), "breakEvenInHookBounds": be is not None and HOOK_RESERVE[0] <= be <= HOOK_RESERVE[1],
            "meanWriterAtHookMaxReserveBp": mean_writer(el, phi, HOOK_RESERVE[1]) * BPS,
            "meanWriterHeldPlainOnKnockOutBp": mean(writer(r, phi) + (r["heldPlainAdj"] or 0) for r in el) * BPS,
            "knockOutDays": len(ko),
            "outOfSample": {"breakEvenFirstHalfBp": r6(be1), "breakEvenSecondHalfBp": r6(be2),
                            "secondHalfMeanWriterAtFirstHalfBreakEvenBp": r6(oos),
                            "secondHalfMeanWriterAtClippedFirstHalfBreakEvenBp": r6(oosc),
                            "clippedReserveBp": r6(clip(be1)),
                            "firstHalfMeanWriterAt20BpBp": r6(mean_writer(first, phi, RESERVE) * BPS) if first else None,
                            "secondHalfMeanWriterAt20BpBp": r6(mean_writer(second, phi, RESERVE) * BPS) if second else None,
                            "writerWholeOutOfSample": None if oos is None else oos >= 0,
                            "writerWholeOutOfSampleClipped": None if oosc is None else oosc >= 0},
        }
    return out


def fmt(x, d=2):
    if x is None:
        return "n/a"
    if isinstance(x, bool):
        return "yes" if x else "no"
    return f"{x:+.{d}f}" if isinstance(x, float) else str(x)


def markdown(table):
    L = []
    L.append("| Asset | Days | Eligible | Void / too close / ended | Lapse | Exercise | Knock-out | Floor delivered stock | Premium(0) bp | Floor value per unit floor bp | 20 bp rule: premium / floor value | Floor-only fair reserve bp |")
    L.append("|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for sym, t in table.items():
        o = t["outcomes"]
        if not t["eligible"]:
            L.append(f"| {sym} | {t['offered']} | 0 | {o['void']} / {o['too close']} / {o['auction ended']} | 0 | 0 | 0 | n/a | n/a | n/a | n/a | n/a |")
            continue
        L.append(f"| {sym} | {t['offered']} | {t['eligible']} | {o['void']} / {o['too close']} / {o['auction ended']} | {o['lapse']} | {o['exercise']} | {o['knockOut']} | "
                 f"{t['floorDeliveryDays']} ({t['floorDeliveryShare']*100:.1f}%) | {t['meanPremium0Bp']:.2f} | {t['meanFloorValuePerUnitFloorBp']:.2f} | "
                 f"{t['premiumOverFloorValue']:.3f} | {fmt(t['floorFairReserveBp'])} |")
    L.append("")
    L.append("| Asset | floorBps | Mean / median holder bp | Mean / median writer bp | Premium uplift bp | Floor realised value bp | Break-even reserve bp | In [10, 200] | Writer at 200 bp | 1st-half r* | 2nd half writer at 1st-half r* | at r* clipped to [10,200] | 2nd-half r* | Writer at 20 bp, 1st / 2nd half |")
    L.append("|---|---:|---|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---|")
    for sym, t in table.items():
        for fb, f in t["floors"].items():
            if f is None:
                continue
            o = f["outOfSample"]
            L.append(f"| {sym} | {fb} | {f['meanHolderBp']:+.2f} / {f['medianHolderBp']:+.2f} | {f['meanWriterBp']:+.2f} / {f['medianWriterBp']:+.2f} | "
                     f"{f['premiumUpliftBp']:.2f} | {f['floorRealisedValueBp']:.2f} | {fmt(f['breakEvenReserveBp'])} | {fmt(f['breakEvenInHookBounds'])} | "
                     f"{f['meanWriterAtHookMaxReserveBp']:+.2f} | {fmt(o['breakEvenFirstHalfBp'])} | {fmt(o['secondHalfMeanWriterAtFirstHalfBreakEvenBp'])} | "
                     f"{fmt(o['secondHalfMeanWriterAtClippedFirstHalfBreakEvenBp'])} | {fmt(o['breakEvenSecondHalfBp'])} | "
                     f"{fmt(o['firstHalfMeanWriterAt20BpBp'])} / {fmt(o['secondHalfMeanWriterAt20BpBp'])} |")
    return "\n".join(L) + "\n"


def main():
    paths = {sym: load_asset(sym, b0, src) for sym, b0, src in ASSETS if src == "stock" or (HERE / "cache/eth/swaps-ETH.json.gz").exists()}
    val = validate(paths)
    (RESULTS / "validation.json").write_text(json.dumps(val, indent=1))
    print(f"validation primary {val['primary']['passed']}/{val['primary']['checked']} max |diff| {val['primary']['maxAbsDiffBp']:.4f} bp; "
          f"fork bid clock {val['forkBidClock']['passed']}/{val['forkBidClock']['checked']} max {val['forkBidClock']['maxAbsDiffBp']:.4f} bp; "
          f"outcome mismatches {len(val['outcomeMismatches'])}")
    for m in val["primary"]["mismatches"]:
        print("  MISMATCH", m)
    table, allrows = {}, []
    for sym, (p, days) in paths.items():
        terms = [term(p, k, d, e) for k, d, e in days]
        table[sym] = asset_table(sym, terms)
        for r in terms:
            row = {"asset": sym, **{k: v for k, v in r.items()}}
            if r["eligible"]:
                for fb in FLOORS:
                    row[f"holderBp_f{fb}"] = holder(r, fb / BPS) * BPS
                    row[f"premiumBp_f{fb}"] = prem(r, RESERVE, fb / BPS) * BPS
            allrows.append(row)
    (RESULTS / "table.json").write_text(json.dumps({"reserveBp": RESERVE, "floors": FLOORS, "assets": table}, indent=1))
    (RESULTS / "table.md").write_text(markdown(table))
    cols = ["asset", "date", "outcome", "eligible", "openingBlock", "bidBlock", "decisionBlock", "capSwapBlock", "capAfterDecision",
            "swapsInTerm", "openPrice", "strike", "cap", "decisionPrice", "remainderBase", "claim", "gross0", "floorValue", "heldPlainAdj"] \
        + [f"premiumBp_f{fb}" for fb in FLOORS] + [f"holderBp_f{fb}" for fb in FLOORS]
    with open(RESULTS / "terms.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in allrows:
            w.writerow({k: (f"{r[k]:.9g}" if isinstance(r.get(k), float) else r.get(k, "")) for k in cols})
    print(markdown(table))


if __name__ == "__main__":
    main()
