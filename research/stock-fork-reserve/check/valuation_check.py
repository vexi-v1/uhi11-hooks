#!/usr/bin/env python3
"""Verifier: recompute the rough option value of README "Reserve grid" with independent code. Floor call by the
Black formula (zero rate); range right by a fine trapezoid in log-price; sigma from the archive-checked marks; range
ticks from the openSeries calldata captured in check/out/up-r20/raw.json. Output: check/out/valuation.json
"""
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUILDER = HERE.parent
POOLS = {"NVDA": ("0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3", False), "SPCX": ("0xc61284332117c3fb23a2a56cceffd07f7af60029", True)}
TERM_Y = (5 * 86400 - 1800) / (365 * 86400)


def ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def main():
    marks = json.loads((HERE / "out" / "marks.json").read_text())
    derived = json.loads((HERE / "out" / "derived.json").read_text())["up-r20"]
    out = {}
    for sym, (pool, c0) in POOLS.items():
        cache = sorted((BUILDER / "cache").glob(f"marks-{pool[:12]}-*.json"))[0]
        m = json.loads(cache.read_text())
        px = [(int(x["sqrtPriceX96"]) / 2**96) ** 2 for x in m]
        px = [p * 1e12 if c0 else 1e12 / p for p in px]
        rets = [math.log(b / a) for a, b in zip(px, px[1:])]
        sigma = math.sqrt(sum(r * r for r in rets) / len(rets) * 8760)
        sigma_demeaned = math.sqrt(sum((r - sum(rets) / len(rets)) ** 2 for r in rets) / (len(rets) - 1) * 8760)
        start = marks[sym]["windows"]["up"]["startHour"]
        s0 = px[start]
        lo, hi = derived[sym]["series"]["tickLower"], derived[sym]["series"]["tickUpper"]
        pr = (lambda t: 1.0001 ** t * 1e12) if c0 else (lambda t: 1e12 / 1.0001 ** t)
        k1, k2 = sorted((pr(lo), pr(hi)))
        st = sigma * math.sqrt(TERM_Y)
        d1 = (math.log(s0 / k1) + 0.5 * st * st) / st
        floor_call = 25 * (s0 * ncdf(d1) - k1 * ncdf(d1 - st))
        # range right on 100 tokens: inventory value of a 100-token range minus K1 * 100, capped at the value at K2
        L = 100 / (1 / math.sqrt(k1) - 1 / math.sqrt(k2))

        def rng(p):
            if p <= k1:
                return 0.0
            q = min(p, k2)
            x, y = L * (1 / math.sqrt(q) - 1 / math.sqrt(k2)), L * (math.sqrt(q) - math.sqrt(k1))
            return x * p + y - k1 * 100 if p < k2 else y - k1 * 100

        n = 200000
        lo_z, hi_z = -10.0, 10.0
        h = (hi_z - lo_z) / n
        acc = 0.0
        for i in range(n + 1):
            z = lo_z + i * h
            w = (0.5 if i in (0, n) else 1.0) * h * math.exp(-z * z / 2) / math.sqrt(2 * math.pi)
            acc += w * rng(s0 * math.exp(-0.5 * st * st + st * z))
        per_bp = int(derived[sym]["bid"]["premiumFromTransferLogs"]) / 1e6 / 20
        out[sym] = dict(sigma=round(sigma, 4), sigmaDemeaned=round(sigma_demeaned, 4), spot=round(s0, 4), K1=round(k1, 4),
                        K2=round(k2, 4), floorCall=round(floor_call, 2), rangeRight=round(acc, 2),
                        total=round(floor_call + acc, 2), reserveBpsMatchingTotal=round((floor_call + acc) / per_bp, 2))
        print(sym, out[sym])
    (HERE / "out" / "valuation.json").write_text(json.dumps(out, indent=1) + "\n")


if __name__ == "__main__":
    main()
