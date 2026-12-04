#!/usr/bin/env python3
"""Step 1 (offline): candidates and price-path outcomes from the cached swap paths.

Input (read only): ../../stock-replay/cache/swaps-<SYM>.json.gz, rows = [block, logIndex, tick, sqrtPriceX96, ts]
(post-swap state, ordered). Output: cache/path-<SYM>.json.gz (window slice + one row before), results/01-candidates.json.
Rules: RULES.json (candidate, reversion).
"""
import bisect
import gc
import math
import sys

import cc

out = {"rules": "RULES.json", "pools": {}}
for p in cc.POOLS:
    sym = p["symbol"]
    sl = cc.CACHE / f"path-{sym}.json.gz"
    if sl.exists():
        rows = cc.read_json(sl)
    else:
        allrows = cc.read_json(cc.REPLAY / "cache" / f"swaps-{sym}.json.gz")
        i0 = next(i for i, r in enumerate(allrows) if r[0] >= cc.BLOCK30D)
        rows = [r for r in allrows[max(0, i0 - 1):] if r[0] <= cc.HEAD]
        if i0 == 0:
            rows = [None] + rows  # no swap before the window (pool created inside it)
        del allrows
        gc.collect()
        cc.write_json(sl, rows)
    # ordering check
    for a, b in zip(rows[1:], rows[2:]):
        assert (a[0], a[1]) < (b[0], b[1]) and a[4] <= b[4], (sym, a, b)
    lnp = [None if r is None else math.log(cc.stock_price(r[3], p["base0"], p["dec"], p["qdec"])) for r in rows]
    ts = [None if r is None else r[4] for r in rows]
    tsl = ts[1:]
    cands = []
    n10 = n20 = n50 = n100 = 0
    for i in range(1, len(rows)):
        if rows[i - 1] is None:
            continue
        mv = (math.exp(lnp[i] - lnp[i - 1]) - 1) * 1e4
        if mv >= 10: n10 += 1
        if mv >= 20: n20 += 1
        if mv >= 50: n50 += 1
        if mv >= 100: n100 += 1
        if mv < cc.THRESH_BP:
            continue
        L0, L1 = lnp[i - 1], lnp[i]
        M = L1 - L0
        t0 = ts[i]
        rev = None
        j = i + 1
        while j < len(rows) and ts[j] <= t0 + 60:
            if lnp[j] - L0 <= 0.25 * M:
                rev = j
                break
            j += 1

        def resid(dt):
            k = bisect.bisect_right(tsl, t0 + dt)  # index into tsl; rows index = k (last with ts <= t0+dt)
            k = max(k, i)
            return (lnp[k] - L0) / M

        # first-swap-in-block flag (pre-state of the block == previous block's last post-state)
        first_in_block = rows[i - 1][0] < rows[i][0]
        cands.append({
            "block": rows[i][0], "logIndex": rows[i][1], "ts": t0,
            "preSqrt": rows[i - 1][3], "postSqrt": rows[i][3], "preBlock": rows[i - 1][0],
            "firstInBlock": first_in_block,
            "moveBp": round(mv, 4),
            "reverted": rev is not None,
            "revKind": None if rev is None else ("same block" if rows[rev][0] == rows[i][0] else "within 60 s"),
            "revAfterS": None if rev is None else ts[rev] - t0,
            "revBlock": None if rev is None else rows[rev][0], "revLogIndex": None if rev is None else rows[rev][1],
            "resid60": round(resid(60), 4), "resid300": round(resid(300), 4),
        })
    nsw = len(rows) - 1
    out["pools"][sym] = {"pool": p["pool"], "swapsInWindow": nsw, "firstRow": rows[1][:2], "lastRow": rows[-1][:2],
                         "upMovesGE": {"10": n10, "20": n20, "50": n50, "100": n100}, "candidates": cands}
    print(sym, nsw, {"10": n10, "20": n20, "50": n50, "100": n100}, file=sys.stderr)
    del rows, lnp, ts, tsl
    gc.collect()
cc.write_json(cc.RESULTS / "01-candidates.json", out, indent=1)
