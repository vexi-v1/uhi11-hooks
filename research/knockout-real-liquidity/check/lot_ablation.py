#!/usr/bin/env python3
"""Verifier: does the writer's lot explain the realLp drift? An offline v3-style replay (float math, no RPC, no fork).

Background = the real tick map at the opening inside the builder's span (zero outside), every real Mint/Burn of the
day applied in (block, logIndex) order (amount-0 burns skipped, edges clipped to the span), every real swap replayed
by its real input amount and direction with a 0.05% fee. Run twice: with the lot (lotLiquidity on [tickLower,
tickUpper) all day, as in the plain pool) and without it. Reports the drift (local tick - real post-swap tick) at the
decision mark and its max |drift|, next to the builder's plain-pool values. Writes check/lot-ablation.json.

usage: python3 check/lot_ablation.py TOKEN:day [...]
"""
import json, math, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
F = os.path.dirname(HERE)
FEE = 0.0005
LN = math.log(1.0001)


def tick_of(sp):
    return math.floor(2 * math.log(sp) / LN)


def sqrt_at(t):
    return math.exp(t * LN / 2)


def run(tok, day, with_lot):
    path = json.load(open(os.path.join(F, "cache", f"path-{tok}-{day}.json")))
    tm = json.load(open(os.path.join(F, "cache", f"tickmap-{tok}-{day}.json")))
    lp = json.load(open(os.path.join(F, "cache", f"lp-{tok}-{day}.json")))
    ev = json.load(open(os.path.join(F, "evidence", "realLp", f"{tok}-{day}.json")))
    s_lo, s_hi = ev["background"]["spanLo"], ev["background"]["spanHi"]
    G = 2  # finest local spacing used; every edge is a multiple of it
    n = (s_hi - s_lo) // G + 1
    net = [0] * (n + 1)
    nets = {int(k): int(v) for k, v in tm["liquidityNet"].items()}
    enter = sum(v for k, v in nets.items() if k <= s_lo)
    net[0] += enter
    for k, v in nets.items():
        if s_lo < k < s_hi:
            net[(k - s_lo) // G] += v
    # close the span: everything entering is removed at s_hi
    tot = enter + sum(v for k, v in nets.items() if s_lo < k < s_hi)
    net[(s_hi - s_lo) // G] -= tot
    idx = lambda t: (t - s_lo) // G
    sp = int(path["opening"]["sqrtPriceX96"]) / 2 ** 96
    tick = path["opening"]["tick"]
    L = sum(net[: idx(tick) + 1])
    assert L == int(path["opening"]["liquidity"]), (L, path["opening"]["liquidity"])
    lo, hi = ev["range"]["tickLower"], ev["range"]["tickUpper"]

    def add(a, b, amt):
        nonlocal L
        a, b = max(a, s_lo), min(b, s_hi)
        if a >= b:
            return
        net[idx(a)] += amt
        net[idx(b)] -= amt
        if a <= tick < b:
            L += amt

    if with_lot:
        add(lo, hi, int(ev["lotLiquidity"]))
    ops = [(s["block"], s["logIndex"], "swap", s) for s in path["swaps"]] + \
          [(e["block"], e["logIndex"], e["kind"], e) for e in lp["events"] if int(e["amount"]) > 0]
    ops.sort(key=lambda x: (x[0], x[1]))
    maxabs = 0
    drift = None
    for _, _, kind, o in ops:
        if kind != "swap":
            add(o["tickLower"], o["tickUpper"], int(o["amount"]) * (1 if kind == "mint" else -1))
            continue
        a0, a1 = int(o["amount0"]), int(o["amount1"])
        if a0 > 0:
            rem, z = a0 * (1 - FEE), True
        elif a1 > 0:
            rem, z = a1 * (1 - FEE), False
        else:
            continue
        while rem > 0:
            if z:  # price down; boundary = start of the current G-cell
                b = (tick // G) * G
                sb = sqrt_at(b)
                need = L * (1 / sb - 1 / sp) if L > 0 else math.inf
                if L > 0 and rem < need:
                    sp = 1 / (1 / sp + rem / L)
                    tick = tick_of(sp)
                    rem = 0
                else:
                    rem -= need if L > 0 else 0
                    sp = sb
                    L -= net[idx(b)]
                    tick = b - 1
            else:
                b = (tick // G) * G + G
                sb = sqrt_at(b)
                need = L * (sb - sp) if L > 0 else math.inf
                if L > 0 and rem < need:
                    sp = sp + rem / L
                    tick = tick_of(sp)
                    rem = 0
                else:
                    rem -= need if L > 0 else 0
                    sp = sb
                    L += net[idx(b)]
                    tick = b
        drift = tick - o["tick"]
        maxabs = max(maxabs, abs(drift))
    return {"driftAtDecision": drift, "maxAbsDrift": maxabs}


out = {}
for a in sys.argv[1:]:
    tok, day = a.split(":")
    ev = json.load(open(os.path.join(F, "evidence", "realLp", f"{tok}-{day}.json")))
    r = {"withLot": run(tok, day, True), "withoutLot": run(tok, day, False),
         "builderPlainPool": {"driftAtDecision": ev["decisionMark"]["tickDrift"]["plain"], "maxAbsDrift": ev["drift"]["plain"]["maxAbs"]},
         "outcomeRealLp": ev["outcome"]}
    out[a] = r
    print(a, json.dumps(r), flush=True)
json.dump(out, open(os.path.join(HERE, "lot-ablation.json"), "w"), indent=1)
