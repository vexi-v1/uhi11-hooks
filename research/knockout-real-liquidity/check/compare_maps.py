#!/usr/bin/env python3
"""Verifier: compare (1) my independent archive read (cache/verifier-archive-*.json), (2) the builder's cached tick map
(cache/tickmap-*.json) and (3) the local PoolManager tick map read on my own Anvil right after the background was
seeded (rerun day file, field verifierLocalMap) - profile at the opening tick and 3 other ticks, and every
liquidityNet inside the span. Writes check/maps.json.

usage: python3 check/compare_maps.py <rerun dir with realLp/ day files> TOKEN:day [...]
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
F = os.path.dirname(HERE)


def prof_from_nets(nets, t, base_tick=None, base_L=None):
    return sum(n for x, n in nets.items() if x <= t)


out = {}
rr = sys.argv[1]
for a in sys.argv[2:]:
    tok, day = a.split(":")
    mine = json.load(open(os.path.join(F, "cache", f"verifier-archive-{tok}-{day}.json")))
    tm = json.load(open(os.path.join(F, "cache", f"tickmap-{tok}-{day}.json")))
    bnets = {int(k): int(v) for k, v in tm["liquidityNet"].items()}
    mnets = {int(k): int(v) for k, v in mine["liquidityNet"].items()}
    lo, hi = mine["spanLo"], mine["spanHi"]
    L0, t0 = int(mine["liquidity"]), mine["tick"]

    def walk(t):  # real profile by walking from liquidity() at the opening tick over my own liquidityNet reads
        if t >= t0:
            return L0 + sum(n for x, n in mnets.items() if t0 < x <= t)
        return L0 - sum(n for x, n in mnets.items() if t < x <= t0)
    r = {"queryTicks": mine["queryTicks"], "realProfile_mine": mine["realProfile"],
         "realProfile_builderMap": {str(t): str(prof_from_nets(bnets, t)) for t in mine["queryTicks"]},
         "netsInSpanEqual_mine_vs_builder": {k: v for k, v in mnets.items() if lo <= k <= hi} == {k: v for k, v in bnets.items() if lo <= k <= hi},
         "fee": mine["fee"], "spacing": mine["tickSpacing"]}
    p = os.path.join(rr, "realLp", f"{tok}-{day}.json")
    if os.path.exists(p):
        ev = json.load(open(p))
        loc = {}
        for n, m in ev["verifierLocalMap"].items():
            lnets = {int(k): int(v) for k, v in m["liquidityNet"].items()}
            # the scan covers the span; liquidity entering below the scan is 0 (nothing is seeded below the span)
            loc[n] = {"profile": {str(t): str(prof_from_nets(lnets, t)) for t in mine["queryTicks"]},
                      "liquidityRead": m["liquidity"], "tick": m["tick"],
                      "everyTickInSpan": all(prof_from_nets(lnets, t) == walk(t) for t in sorted(set(list(mnets) + list(lnets)) | {lo, hi - 1}) if lo <= t < hi),
                      "ticksCompared": len([t for t in set(list(mnets) + list(lnets)) if lo <= t < hi])}
        r["local"] = loc
        r["allEqual"] = all(r["realProfile_mine"][q] == r["realProfile_builderMap"][q] == loc[n]["profile"][q]
                            for q in r["realProfile_mine"] for n in loc)
    out[a] = r
    print(a, json.dumps({k: v for k, v in r.items() if k != "local"}), {n: (v["profile"], v["everyTickInSpan"]) for n, v in r.get("local", {}).items()})
json.dump(out, open(os.path.join(HERE, "maps.json"), "w"), indent=1)
