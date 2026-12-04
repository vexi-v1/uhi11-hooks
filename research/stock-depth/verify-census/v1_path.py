#!/usr/bin/env python3
"""Offline: up-move counts and >= 20 bp candidates from the stock-replay swap paths (read only), written from scratch.

Price ratio per swap from sqrtPriceX96 with exact integers: stock as token1 -> P_stock ~ 1/sqrt^2, so P1/P0 = (s0/s1)^2;
stock as token0 -> P1/P0 = (s1/s0)^2. Window: blocks [pin.block30d, pin.head]; pre-state of the first in-window swap
is the last swap before the window (none for a pool created inside it).
Reversion: any later swap of the same pool with ts <= ts0 + 60 whose price ratio to the pre-state is <= (P1/P0)^0.25.
"""
import gc
import math
import sys
from fractions import Fraction

import vc

pl, pin = vc.pools()
B0, HEAD = pin["block30d"], pin["head"]
res = {"pin": pin, "pools": {}}
for p in pl:
    rows = vc.load(vc.RESEARCH / "stock-replay" / "cache" / f"swaps-{p['sym']}.json.gz")
    first = next(i for i, r in enumerate(rows) if r[0] >= B0)
    last = max(i for i in range(len(rows) - 1, -1, -1) if rows[i][0] <= HEAD) if rows[-1][0] > HEAD else len(rows) - 1
    seg = rows[max(0, first - 1): last + 1]
    has_pre = first > 0
    del rows
    gc.collect()
    sqs = [int(r[3]) for r in seg]

    def ratio(a, b):  # P_b / P_a as float, exact via Fraction then float
        fa, fb = sqs[a], sqs[b]
        return float(Fraction(fb * fb, fa * fa)) if p["stock0"] else float(Fraction(fa * fa, fb * fb))

    cnt = {10: 0, 20: 0, 50: 0, 100: 0}
    cands = []
    start = 1 if has_pre else 1  # when created inside window, seg[0] is the first swap and has no pre-state
    for i in range(start, len(seg)):
        r = ratio(i - 1, i)
        mv = (r - 1) * 1e4
        for k in cnt:
            if mv >= k:
                cnt[k] += 1
        if mv < 20:
            continue
        t0 = seg[i][4]
        thr = r ** 0.25
        rev = None
        j = i + 1
        while j < len(seg) and seg[j][4] <= t0 + 60:
            if ratio(i - 1, j) <= thr:
                rev = j
                break
            j += 1
        cands.append({"block": seg[i][0], "logIndex": seg[i][1], "ts": t0, "pre": str(sqs[i - 1]), "post": str(sqs[i]),
                      "preBlock": seg[i - 1][0], "preLogIndex": seg[i - 1][1], "moveBp": mv,
                      "reverted": rev is not None, "revDt": None if rev is None else seg[rev][4] - t0,
                      "revBlock": None if rev is None else seg[rev][0], "revLogIndex": None if rev is None else seg[rev][1]})
    res["pools"][p["sym"]] = {"swapsInWindow": len(seg) - (1 if has_pre else 0), "hasPreWindowRow": has_pre,
                              "upMovesGE": cnt, "candidates": cands}
    print(p["sym"], len(seg), cnt, len(cands), file=sys.stderr)
    del seg, sqs
    gc.collect()
vc.save(vc.OUT / "v1-candidates.json", res)
