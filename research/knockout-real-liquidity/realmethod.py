"""Background and replay of the 'real' method (see PREREG.json methods.real), shared by run_stock.py and run_eth.py.

Pure functions; no RPC. The tick map comes from tickmap.py's cache.
"""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))
SPAN_MARGIN = 4000  # ticks, PREREG


def load_tickmap(token, day):
    return json.load(open(os.path.join(HERE, "cache", f"tickmap-{token}-{day}.json")))


def segments(tm, path_ticks, range_ticks, local_spacing):
    """Background positions [(lo, hi, L)] reproducing the real active-liquidity profile inside the span.

    The real profile is piecewise constant between consecutive initialized ticks: L(t) for t in [t_i, t_{i+1}) is the
    sum of liquidityNet over initialized ticks <= t_i. Returns the positions, the span and a description of the
    spacing map."""
    rs = tm["tickSpacing"]
    nets = sorted((int(t), int(n)) for t, n in tm["liquidityNet"].items())
    lo_raw = min(path_ticks + range_ticks) - SPAN_MARGIN
    hi_raw = max(path_ticks + range_ticks) + SPAN_MARGIN
    s_lo = (lo_raw // rs) * rs
    s_hi = -((-hi_raw) // rs) * rs
    exact = rs % local_spacing == 0
    if not exact:  # round outward to the local spacing
        s_lo = (s_lo // local_spacing) * local_spacing
        s_hi = -((-s_hi) // local_spacing) * local_spacing
    # liquidity entering the span at s_lo
    L = sum(n for t, n in nets if t <= s_lo)
    edges = [s_lo] + [t for t, _ in nets if s_lo < t < s_hi] + [s_hi]
    netmap = dict(nets)
    out = []
    for a, b in zip(edges, edges[1:]):
        if a != s_lo:
            L += netmap[a]
        assert L >= 0
        if L > 0:
            la, lb = a, b
            if not exact:
                la = (a // local_spacing) * local_spacing
                lb = -((-b) // local_spacing) * local_spacing
            out.append((la, lb, L))
    return out, {"spanLo": s_lo, "spanHi": s_hi, "realSpacing": rs, "localSpacing": local_spacing,
                 "localDividesReal": exact,
                 "map": "exact: every real initialized tick is a multiple of the local spacing" if exact else
                        "segment edges rounded outward to the local spacing (overlaps add liquidity at the edges)"}


def profile_at(segs, t):
    return sum(L for a, b, L in segs if a <= t < b)


def packed_swaps(path):
    """[(packed, block)] for every real swap with a positive input; and the number skipped."""
    out, skipped = [], 0
    for s in path["swaps"]:
        a0, a1 = int(s["amount0"]), int(s["amount1"])
        if a0 > 0:
            z, amt = 1, a0
        elif a1 > 0:
            z, amt = 0, a1
        else:
            skipped += 1
            continue
        assert amt < (1 << 128)
        out.append((amt | (z << 128) | ((s["tick"] + (1 << 23)) << 129), s["block"]))
    return out, skipped


def log_liquidity_check(path, segs):
    """Share of real swaps whose logged post-swap liquidity equals the seeded profile at the logged tick (differences
    come from real mints and burns during the day, which are not replayed)."""
    eq = n = 0
    first_diff = None
    for i, s in enumerate(path["swaps"]):
        n += 1
        if profile_at(segs, s["tick"]) == int(s["liquidity"]):
            eq += 1
        elif first_diff is None:
            first_diff = {"index": i, "block": s["block"]}
    return {"swaps": n, "equal": eq, "firstDifferent": first_diff}


def lp_grid(tm, lp, span, local_spacing):
    """realLp: elementary segments [(lo, hi, L_open)] on the grid of every opening initialized tick and every Mint/Burn
    edge of the day inside the span, and the Mint/Burn operations mapped onto them."""
    s_lo, s_hi = span["spanLo"], span["spanHi"]
    nets = sorted((int(t), int(n)) for t, n in tm["liquidityNet"].items())
    edges = {s_lo, s_hi}
    for t, _ in nets:
        if s_lo < t < s_hi:
            edges.add(t)
    for e in lp["events"]:
        for t in (e["tickLower"], e["tickUpper"]):
            if s_lo < t < s_hi:
                assert t % local_spacing == 0
                edges.add(t)
    edges = sorted(edges)
    netmap = dict(nets)
    L = sum(n for t, n in nets if t <= s_lo)
    segs = []
    for a, b in zip(edges, edges[1:]):
        if a != s_lo:
            L += netmap.get(a, 0)
        assert L >= 0
        segs.append([a, b, L])
    return segs, edges


def lp_ops(lp, segs):
    """[(packed, block, logIndex)] for every Mint/Burn segment operation; checks that no segment goes negative."""
    import bisect
    starts = [a for a, _, _ in segs]
    cur = [L for _, _, L in segs]
    out, skipped_zero, clipped_away = [], 0, 0
    for e in lp["events"]:
        amt = int(e["amount"])
        if amt == 0:
            skipped_zero += 1
            continue
        a, b = max(e["tickLower"], segs[0][0]), min(e["tickUpper"], segs[-1][1])
        if a >= b:
            clipped_away += 1
            continue
        i = bisect.bisect_left(starts, a)
        assert starts[i] == a
        neg = e["kind"] == "burn"
        while i < len(segs) and segs[i][1] <= b:
            cur[i] += -amt if neg else amt
            assert cur[i] >= 0, ("negative segment", e)
            lo, hi = segs[i][0], segs[i][1]
            out.append(((lo + (1 << 23)) | ((hi + (1 << 23)) << 24) | (amt << 48) | ((1 if neg else 0) << 176) | (1 << 255), e["block"], e["logIndex"]))
            i += 1
    return out, {"skippedZeroAmount": skipped_zero, "outsideSpan": clipped_away, "segmentOps": len(out)}


def merged_ops(path, lp, segs):
    """Swaps (by amount) and Mint/Burn segment ops in (block, logIndex) order: [(packed, block)]."""
    sw = []
    for s in path["swaps"]:
        a0, a1 = int(s["amount0"]), int(s["amount1"])
        if a0 > 0:
            z, amt = 1, a0
        elif a1 > 0:
            z, amt = 0, a1
        else:
            continue
        sw.append((amt | (z << 128) | ((s["tick"] + (1 << 23)) << 129), s["block"], s["logIndex"]))
    ops, info = lp_ops(lp, segs)
    allops = sorted(sw + ops, key=lambda x: (x[1], x[2]))
    return [(v, bk) for v, bk, _ in allops], info
