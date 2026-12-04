#!/usr/bin/env python3
"""Verifier: how much of each headline rests on a few days. Floor-only fair reserve recomputed, the floor value
without the single largest day, the standard error of the mean writer at 20 bp, and a day-bootstrap 90% interval
of the break-even reserve (seeded). Uses the verifier's own model (indep.py).
Usage (repo root): python3 research/floor-curator/check/stats.py -> check/out/stats.json
"""
import json
import random
import sys
from pathlib import Path
from statistics import mean, stdev

sys.path.insert(0, str(Path(__file__).resolve().parent))
import indep as M

HERE = Path(__file__).resolve().parent


def fair_reserve(sold):
    target = mean(t["floorVal"] for t in sold)
    lo, hi = 0.0, 1e4
    for _ in range(100):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if mean(M.premium(t, 0, m) for t in sold) < target else (lo, m)
    return (lo + hi) / 2


def main():
    random.seed(20261204)
    out = {}
    for sym, (sw, lst, dec) in M.asset_paths().items():
        terms = [M.one_term(sw, k, b, e, dec) for k, b, e in lst]
        sold = [t for t in terms if t["sold"]]
        fv = sorted(((t["floorVal"], t["date"]) for t in sold), reverse=True)
        top = fv[0]
        fv_wo = mean(x for x, _ in fv[1:]) * 1e4
        rec = {"n": len(sold), "fairReserveBp": fair_reserve(sold), "floorValuePerUnitBp": mean(x for x, _ in fv) * 1e4,
               "largestFloorDay": [top[1], top[0] * 1e4], "floorValueWithoutLargestDayBp": fv_wo,
               "shareOfFloorValueFromLargestDay": top[0] / sum(x for x, _ in fv) if top[0] else None, "floors": {}}
        for fb in (0, 2500, 10000):
            phi = fb / 1e4
            w = [-M.holder(t, phi) * 1e4 for t in sold]
            boots = []
            for _ in range(400):
                s = [random.choice(sold) for _ in sold]
                r = M.solve_breakeven(s, phi)
                if r is not None:
                    boots.append(r)
            boots.sort()
            rec["floors"][fb] = {"meanWriter20": mean(w), "seMeanWriter20": stdev(w) / len(w) ** 0.5,
                                 "rStar": M.solve_breakeven(sold, phi),
                                 "rStarBoot90": [boots[int(0.05 * len(boots))], boots[int(0.95 * len(boots)) - 1]]}
        out[sym] = rec
        f = rec["floors"]
        print(f"{sym}: n {rec['n']} fair reserve {rec['fairReserveBp']:.2f} floor value {rec['floorValuePerUnitBp']:.2f} bp, "
              f"largest day {top[1]} {top[0]*1e4:.0f} bp ({(rec['shareOfFloorValueFromLargestDay'] or 0)*100:.0f}% of total), without it {fv_wo:.2f}; "
              + "; ".join(f"f{fb}: writer20 {f[fb]['meanWriter20']:+.2f} +/- {f[fb]['seMeanWriter20']:.2f} (SE), r* {f[fb]['rStar']:.2f} boot90 [{f[fb]['rStarBoot90'][0]:.1f}, {f[fb]['rStarBoot90'][1]:.1f}]" for fb in f))
    (HERE / "out/stats.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
