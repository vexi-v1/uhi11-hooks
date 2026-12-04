#!/usr/bin/env python3
"""Rough option value used to place the reserve grid in PREREG.json (run before any fork run; no fork outcome used).

  python3 research/stock-fork-reserve/valuation.py   # reads cache/ (the 7-day hourly marks), no network

European approximation at the bid: lognormal, zero drift and rate, sigma = realized volatility of the 168 hourly
log-returns of the 7-day marks annualized with 8,760 h, term = 5 d - 1,800 s, spot = the UP window's first mark,
range = the UP run's range (strike edge 120 ticks above that mark, width 960 ticks). Range right payoff on base0 = 100
tokens: min(cap, max(0, rangeValue(P) - K1 * base0)); floor payoff: 25 * max(P - K1, 0). The knock-out latch and
early exercise are ignored. It is a scale for the grid, not a price.
"""
import json
import math
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import path as P  # noqa: E402

POOLS = {"NVDA": ("0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3", False),
         "SPCX": ("0xc61284332117c3fb23a2a56cceffd07f7af60029", True)}
UP_RANGE = {"NVDA": (225410, 226370), "SPCX": (-227500, -226540)}  # research/stock-fork-floorhook evidence, UP path
PREMIUM_AT_20_BP = {"NVDA": 92.309705, "SPCX": 82.446940}  # stock-fork-floorhook floorBps 2500, bid at T0+1860
TERM_S = 5 * 86400 - 1800


def value(s0, ticks, b0, sigma, base0=100.0, floor=25.0):
    price = (lambda t: 1.0001 ** t * 1e12) if b0 else (lambda t: 1e12 / 1.0001 ** t)
    k1, k2 = sorted(price(t) for t in ticks)
    cap = base0 * (math.sqrt(k1 * k2) - k1)
    liq = base0 / (1 / math.sqrt(k1) - 1 / math.sqrt(k2))

    def payoff(p):
        f = floor * max(p - k1, 0)
        if p <= k1:
            return 0.0, f
        if p >= k2:
            return cap, f
        x, y = liq * (1 / math.sqrt(p) - 1 / math.sqrt(k2)), liq * (math.sqrt(p) - math.sqrt(k1))
        return min(cap, max(0.0, x * p + y - k1 * base0)), f

    st = sigma * math.sqrt(TERM_S / (365 * 86400))
    n, rr, ff = 4000, 0.0, 0.0
    for i in range(n):
        z = -8 + 16 * (i + 0.5) / n
        w = math.exp(-z * z / 2) / math.sqrt(2 * math.pi) * 16 / n
        r, f = payoff(s0 * math.exp(-0.5 * st * st + st * z))
        rr, ff = rr + r * w, ff + f * w
    return k1, k2, cap, rr, ff


def main():
    pin = P.pin()
    out = {}
    for sym, (pool, b0) in POOLS.items():
        marks = json.loads((P.F.CACHE / f"marks-{pool[:12]}-{pin['block7d']}-{pin['block']}.json").read_text())
        s = 1 if b0 else -1
        rets = [s * (b["tick"] - a["tick"]) * math.log(1.0001) for a, b in zip(marks, marks[1:])]
        sigma = math.sqrt(sum(r * r for r in rets) / len(rets) * 8760)
        start = P.select(marks, b0, "up")["marks"][0]
        s0 = float((start["sqrtPriceX96"] / 2**96) ** 2 * 1e12) if b0 else float(1e12 / (start["sqrtPriceX96"] / 2**96) ** 2)
        k1, k2, cap, rng, flo = value(s0, UP_RANGE[sym], b0, sigma)
        per_bp = PREMIUM_AT_20_BP[sym] / 20
        out[sym] = dict(sigma=round(sigma, 3), spot=round(s0, 4), K1=round(k1, 3), K2=round(k2, 3), capOn100=round(cap, 2),
                        rangeRight=round(rng, 1), floorCall=round(flo, 1), total=round(rng + flo, 1),
                        reserveBpsWhosePremiumMatchesTotal=round((rng + flo) / per_bp, 1))
        print(sym, out[sym])
    return out


if __name__ == "__main__":
    main()
