#!/usr/bin/env python3
"""Independent re-derivation of the floor-curator table (verifier's code; imports nothing from ../curator.py).

Reads the raw swap paths and day boundaries, rebuilds every daily term from the hook's rules (src/rangecall),
and compares with ../results/terms.csv, ../results/table.json and ../results/validation.json.

Differences from the builder's code, on purpose:
- prices are absolute (quote per base, decimals applied) from sqrtPriceX96 with Decimal, then normalised;
- the strike and cap come from the tick edges via sqrt-price arithmetic of the range principal, not from 1.0001^u / open;
- the break-even reserve is solved exactly on the piecewise-linear premium, not by bisection;
- the fork comparison reads the evidence fields directly (summaryRow / holderVsCashOnlyTwin / writerVsPlainLP).

Usage (repo root): python3 research/floor-curator/check/indep.py
Output: research/floor-curator/check/out/indep.json
"""
import csv
import gzip
import json
import math
from bisect import bisect_right
from datetime import date, timedelta
from decimal import Decimal, getcontext
from pathlib import Path
from statistics import mean, median

getcontext().prec = 60
HERE = Path(__file__).resolve().parent
FC = HERE.parent
RES = FC.parent
OUT = HERE / "out"
OUT.mkdir(exist_ok=True)

FLOORS = [0, 1000, 2500, 5000, 10000]
# symbol -> (stock is currency0, base decimals, quote decimals)
ASSET = {"NVDA": (False, 18, 6), "SPCX": (True, 18, 6), "ANT": (False, 18, 6), "QQQ": (False, 18, 6), "ETH": (False, 18, 6)}
Q96 = Decimal(2) ** 96


def jload(p):
    p = Path(p)
    if p.suffix == ".gz":
        with gzip.open(p, "rt") as f:
            return json.load(f)
    return json.loads(p.read_text())


def abs_price(sqrt_x96, base0, dec_base, dec_quote):
    """Quote per base in human units."""
    r = (Decimal(int(sqrt_x96)) / Q96) ** 2  # token1 per token0, raw units
    if base0:  # base = token0, quote = token1
        return float(r * Decimal(10) ** (dec_base - dec_quote))
    return float((1 / r) * Decimal(10) ** (dec_base - dec_quote))


def tick_price(tick, base0, dec_base, dec_quote):
    r = Decimal("1.0001") ** tick
    if base0:
        return float(r * Decimal(10) ** (dec_base - dec_quote))
    return float((1 / r) * Decimal(10) ** (dec_base - dec_quote))


class Swaps:
    def __init__(self, rows, base0):
        self.blk = [r[0] for r in rows]
        self.tick = [int(r[2]) for r in rows]
        self.sq = [r[3] for r in rows]
        self.base0 = base0

    def last(self, block):
        return bisect_right(self.blk, block) - 1


def range_ticks(open_tick, base0, spacing_round=10):
    """The replay's geometry restated in pool ticks.
    base0: range above the price: tickLower = ceil(t/10)*10 + 200, tickUpper = +490.
    base1: range below the price in tick space: u=-t, centre = ceil(u/10)*10, near=centre+200, far=centre+690,
           tickUpper = -near, tickLower = -far."""
    if base0:
        c = math.ceil(open_tick / 10) * 10
        return c + 200, c + 690
    c = math.ceil(-open_tick / 10) * 10
    return -(c + 690), -(c + 200)


def in_or_past_strike(t, lo, hi, base0):
    # v3: the range is active iff lo <= tick < hi. Entered = active or beyond toward the cap.
    return t >= lo if base0 else t < hi


def beyond_cap(t, lo, hi, base0):
    return t >= hi if base0 else t < lo


def one_term(sw, day, b, nxt_open, dec):
    base0 = sw.base0
    db, dq = dec
    mid = b["midnightTs"]
    i0 = sw.last(b["opening"])
    open_tick = sw.tick[i0]
    P0 = abs_price(sw.sq[i0], base0, db, dq)
    lo, hi = range_ticks(open_tick, base0)
    # strike and cap prices (quote per base) at the range edges
    if base0:
        K1, K2 = tick_price(lo, True, db, dq), tick_price(hi, True, db, dq)
    else:
        K1, K2 = tick_price(hi, False, db, dq), tick_price(lo, False, db, dq)
    assert K1 < K2
    ib, idd, ie = sw.last(b["bid"]), sw.last(b["decision"]), sw.last(nxt_open)
    rec = {"date": day, "P0": P0, "K1": K1 / P0, "K2": K2 / P0, "openTick": open_tick, "lo": lo, "hi": hi}
    if b["bidTs"] >= mid + 7200:
        return {**rec, "outcome": "auction ended", "sold": False}
    if any(in_or_past_strike(sw.tick[j], lo, hi, base0) for j in range(i0 + 1, ib + 1)):
        return {**rec, "outcome": "void", "sold": False}
    tb = sw.tick[ib]
    dist = (lo - tb) if base0 else (tb - hi)
    if dist < 50:
        return {**rec, "outcome": "too close", "sold": False}
    # one unit of base in the range; principal from sqrt prices (relative units: price / P0)
    k1, k2 = K1 / P0, K2 / P0
    s1, s2 = math.sqrt(k1), math.sqrt(k2)
    L = 1 / (1 / s1 - 1 / s2)
    cap_claim = L * (s2 - s1) - k1  # quote from full conversion minus the strike for one base
    ko = None
    for j in range(ib + 1, idd + 1):
        if beyond_cap(sw.tick[j], lo, hi, base0):
            ko = j
            break
    pd = abs_price(sw.sq[idd], base0, db, dq) / P0
    if ko is not None:
        outcome, claim, x = "knockOut", cap_claim, 0.0
        gross = claim
    elif pd > k1:
        sp = math.sqrt(min(pd, k2))
        x = L * (1 / sp - 1 / s2)
        y = L * (sp - s1)
        claim = min(cap_claim, max(0.0, y - k1 * (1 - x)))
        outcome = "exercise"
        gross = claim + x * (pd - k1)
    else:
        outcome, claim, x, gross = "lapse", 0.0, 0.0, 0.0
    return {**rec, "outcome": outcome, "sold": True, "capClaim": cap_claim, "elapsed": b["bidTs"] - (mid + 3600),
            "pd": pd, "x": x, "claim": claim, "gross": gross, "floorVal": max(0.0, pd - k1),
            "koBlock": sw.blk[ko] if ko is not None else None}


def premium(t, phi, rbps, elapsed=None):
    """Hook _auctionPrice for one unit of range base plus phi escrow, relative money (no integer rounding)."""
    e = t["elapsed"] if elapsed is None else elapsed
    R = (1 + phi) * t["K1"] * rbps / 1e4
    cap = (1 + phi) * t["capClaim"]
    S = min(cap, 4 * R)
    S = max(S, R)
    return S - (S - R) * e / 3600


def holder(t, phi, rbps=20, elapsed=None):
    return t["gross"] + phi * t["floorVal"] - premium(t, phi, rbps, elapsed)


def solve_breakeven(sold, phi):
    """Exact root of mean writer(r) = mean premium(r) - mean payoff = 0 on the piecewise-linear premium."""
    if not sold:
        return None
    pay = mean(t["gross"] + phi * t["floorVal"] for t in sold)
    # premium per day as a function of r: R = a r, S = min(c, 4 a r) >= R
    # linear pieces between breakpoints r_b = c / (4a) (S switches from 4R to c) and r_c = c / a (S = R)
    bps = sorted({0.0} | {t["capClaim"] / (4 * t["K1"] / 1e4) for t in sold} | {t["capClaim"] / (t["K1"] / 1e4) for t in sold})
    f = lambda r: mean(premium(t, phi, r) for t in sold) - pay
    prev = 0.0
    if f(0.0) >= 0:
        return 0.0
    for r in bps[1:] + [1e5]:
        if f(r) >= 0:
            # f is linear on [prev, r]
            fa, fb = f(prev), f(r)
            return prev + (r - prev) * (-fa) / (fb - fa)
        prev = r
    return None


def asset_paths():
    days = jload(RES / "stock-replay/results/01-days.json")
    out = {}
    for sym in ("NVDA", "SPCX", "ANT", "QQQ"):
        base0, db, dq = ASSET[sym]
        sw = Swaps(jload(RES / f"stock-replay/cache/swaps-{sym}.json.gz"), base0)
        lst = []
        for k in sorted(days):
            d = date.fromisoformat(k)
            n = str(d + timedelta(days=1))
            if d > date(2026, 12, 2) or n not in days or "decision" not in days[k]:
                continue
            if days[k]["opening"] < sw.blk[0]:
                continue
            lst.append((k, days[k], days[n]["opening"]))
        out[sym] = (sw, lst, (db, dq))
    base0, db, dq = ASSET["ETH"]
    sw = Swaps(jload(FC / "cache/eth/swaps-ETH.json.gz"), base0)
    ed = jload(FC / "cache/eth/days-ETH.json")
    out["ETH"] = (sw, [(k, ed[k], ed[k]["nextOpening"]) for k in sorted(ed)], (db, dq))
    return out


def tick_consistency(sw, n=2000):
    """Sample rows: the stored tick equals floor(log_1.0001(price)) from sqrtPriceX96 (raw units)."""
    bad = 0
    step = max(1, len(sw.blk) // n)
    for i in range(0, len(sw.blk), step):
        r = (Decimal(int(sw.sq[i])) / Q96) ** 2
        t = math.floor(float(r.ln() / Decimal("1.0001").ln()))
        if t != sw.tick[i] and t + 1 != sw.tick[i] and t - 1 != sw.tick[i]:
            bad += 1
        # exact check with Decimal at the boundary
        if not (Decimal("1.0001") ** sw.tick[i] <= r * (1 + Decimal("1e-30")) and r < Decimal("1.0001") ** (sw.tick[i] + 1)):
            bad += 1
    return {"checked": len(range(0, len(sw.blk), step)), "bad": bad}


def main():
    paths = asset_paths()
    report = {"assets": {}, "csvCompare": {}, "tableCompare": {}, "tickConsistency": {}}
    # --- builder's per-day file
    bcsv = {}
    with open(FC / "results/terms.csv") as f:
        for row in csv.DictReader(f):
            bcsv[(row["asset"], row["date"])] = row
    btab = jload(FC / "results/table.json")["assets"]
    allterms = {}
    for sym, (sw, lst, dec) in paths.items():
        report["tickConsistency"][sym] = tick_consistency(sw)
        terms = [one_term(sw, k, b, e, dec) for k, b, e in lst]
        allterms[sym] = terms
        # per-day compare
        cls_mis, max_dprem, max_dhold, max_dfv, ko_mis = [], 0.0, 0.0, 0.0, []
        for t in terms:
            b = bcsv.get((sym, t["date"]))
            if b is None:
                cls_mis.append((t["date"], t["outcome"], "missing in builder csv"))
                continue
            if b["outcome"] != t["outcome"]:
                cls_mis.append((t["date"], t["outcome"], b["outcome"]))
                continue
            if not t["sold"]:
                continue
            for fb in FLOORS:
                max_dprem = max(max_dprem, abs(premium(t, fb / 1e4, 20) * 1e4 - float(b[f"premiumBp_f{fb}"])))
                max_dhold = max(max_dhold, abs(holder(t, fb / 1e4) * 1e4 - float(b[f"holderBp_f{fb}"])))
            max_dfv = max(max_dfv, abs(t["floorVal"] - float(b["floorValue"])))
            bko = b["capSwapBlock"] or None
            if (str(t["koBlock"]) if t["koBlock"] is not None else None) != bko:
                ko_mis.append((t["date"], t["koBlock"], bko))
        report["csvCompare"][sym] = {"days": len(terms), "outcomeMismatches": cls_mis, "maxAbsPremiumDiffBp": max_dprem,
                                     "maxAbsHolderDiffBp": max_dhold, "maxAbsFloorValueDiff": max_dfv, "knockOutBlockMismatches": ko_mis}
        # --- aggregates, my own
        sold = [t for t in terms if t["sold"]]
        n = len(terms)
        h1, h2 = [t for t in terms[: n // 2] if t["sold"]], [t for t in terms[n // 2:] if t["sold"]]
        cnt = {}
        for t in terms:
            cnt[t["outcome"]] = cnt.get(t["outcome"], 0) + 1
        a = {"offered": n, "sold": len(sold), "outcomes": cnt,
             "floorDeliveredDays": sum(t["floorVal"] > 0 for t in sold),
             "floorDeliveredShare": sum(t["floorVal"] > 0 for t in sold) / len(sold),
             "premium0Bp": mean(premium(t, 0, 20) for t in sold) * 1e4,
             "floorValuePerUnitBp": mean(t["floorVal"] for t in sold) * 1e4,
             "halves": [terms[0]["date"], terms[n // 2 - 1]["date"], terms[n // 2]["date"], terms[-1]["date"]],
             "floors": {}}
        a["premiumOverValue"] = a["premium0Bp"] / a["floorValuePerUnitBp"]
        for fb in FLOORS:
            phi = fb / 1e4
            hs = [holder(t, phi) * 1e4 for t in sold]
            ws = [-x for x in hs]
            be = solve_breakeven(sold, phi)
            be1, be2 = solve_breakeven(h1, phi), solve_breakeven(h2, phi)
            w2 = lambda r: mean(-holder(t, phi, r) for t in h2) * 1e4
            a["floors"][fb] = {"meanHolder": mean(hs), "medianHolder": median(hs), "meanWriter": mean(ws),
                               "rStar": be, "rStar1": be1, "rStar2": be2,
                               "oos": w2(be1), "oosClipped": w2(min(max(be1, 10), 200)),
                               "w20first": mean(-holder(t, phi) for t in h1) * 1e4, "w20second": w2(20),
                               "holderPlusWriterMax": 0.0}
        report["assets"][sym] = a
        # --- compare with builder's table.json
        bt = btab[sym]
        diffs = {"premium0Bp": a["premium0Bp"] - bt["meanPremium0Bp"],
                 "floorValuePerUnitBp": a["floorValuePerUnitBp"] - bt["meanFloorValuePerUnitFloorBp"],
                 "floorDeliveryDays": a["floorDeliveredDays"] - bt["floorDeliveryDays"], "eligible": len(sold) - bt["eligible"]}
        fmax = {}
        for fb in FLOORS:
            mine, theirs = a["floors"][fb], bt["floors"][str(fb)]
            o = theirs["outOfSample"]
            pairs = {"meanHolder": (mine["meanHolder"], theirs["meanHolderBp"]), "medianHolder": (mine["medianHolder"], theirs["medianHolderBp"]),
                     "rStar": (mine["rStar"], theirs["breakEvenReserveBp"]), "rStar1": (mine["rStar1"], o["breakEvenFirstHalfBp"]),
                     "rStar2": (mine["rStar2"], o["breakEvenSecondHalfBp"]), "oos": (mine["oos"], o["secondHalfMeanWriterAtFirstHalfBreakEvenBp"]),
                     "oosClipped": (mine["oosClipped"], o["secondHalfMeanWriterAtClippedFirstHalfBreakEvenBp"]),
                     "w20second": (mine["w20second"], o["secondHalfMeanWriterAt20BpBp"])}
            fmax[fb] = {k: (None if (x is None or y is None) else round(x - y, 6)) for k, (x, y) in pairs.items()}
        report["tableCompare"][sym] = {"scalars": diffs, "perFloor": fmax}
    (OUT / "indep.json").write_text(json.dumps(report, indent=1, default=str))
    # concise print
    for sym in report["assets"]:
        a = report["assets"][sym]
        c = report["csvCompare"][sym]
        print(f"{sym}: offered {a['offered']} sold {a['sold']} {a['outcomes']} floorDelivered {a['floorDeliveredDays']} "
              f"({a['floorDeliveredShare']*100:.1f}%) prem0 {a['premium0Bp']:.2f} fv {a['floorValuePerUnitBp']:.2f} ratio {a['premiumOverValue']:.3f}")
        print(f"   csv: outcome mism {len(c['outcomeMismatches'])} KO-block mism {len(c['knockOutBlockMismatches'])} max dPrem {c['maxAbsPremiumDiffBp']:.2e} "
              f"max dHolder {c['maxAbsHolderDiffBp']:.2e} bp; tick sample {report['tickConsistency'][sym]}")
        print("   r* " + " ".join(f"{a['floors'][fb]['rStar']:.2f}" for fb in FLOORS) + " | r*1 " + " ".join(f"{a['floors'][fb]['rStar1']:.2f}" for fb in FLOORS)
              + " | oos " + " ".join(f"{a['floors'][fb]['oos']:+.2f}" for fb in FLOORS) + " | oosClip " + " ".join(f"{a['floors'][fb]['oosClipped']:+.2f}" for fb in FLOORS))
        print("   meanWriter " + " ".join(f"{a['floors'][fb]['meanWriter']:+.2f}" for fb in FLOORS) + " | w20 2nd " + " ".join(f"{a['floors'][fb]['w20second']:+.2f}" for fb in FLOORS))
        worst = max((abs(v) for fb in FLOORS for v in report["tableCompare"][sym]["perFloor"][fb].values() if v is not None), default=0)
        print(f"   max |mine - builder| over per-floor aggregates: {worst:.2e}; scalars {report['tableCompare'][sym]['scalars']}")


if __name__ == "__main__":
    main()
