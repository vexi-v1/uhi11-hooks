#!/usr/bin/env python3
"""V6: (a) my own Uniswap v3 exact-output swap simulation from raw pool state (slot0, liquidity, tickBitmap, ticks) at the
exercise block, for sampled term-sizes, vs my QuoterV2 numbers (and for 'unfillable' cases: stock left in the pool);
(b) TWAP 10-slice lower bound on delivery terms (own quotes); (c) recovery after >=20-tick single stock-buy swaps, with
same-block reversals (sandwich / back-run shaped) separated. Output results/v6-sim.json"""
import gzip
import json
import math
from bisect import bisect_right
from pathlib import Path
from statistics import mean, median

from vd_rpc import Rpc

HERE = Path(__file__).resolve().parent
RS = HERE.parent.parent
V1 = json.loads((HERE / "results/v1-chain.json").read_text())
TERMS = {s: {x["date"]: x for x in v} for s, v in json.loads((HERE / "results/v2-terms.json").read_text())["terms"].items()}
Q = json.loads((HERE / "results/v3-quotes.json").read_text())
POOLS = {"NVDA": "0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3", "ANT": "0x75ae79fd767a7cc410ab4eed13f8d3498e878d6a",
         "SPCX": "0xc61284332117c3fb23a2a56cceffd07f7af60029", "QQQ": "0xd60a5d14db690b7afad71f76b108071d7175597d"}
QUOTER = "0x33e885ed0ec9bf04ecfb19341582aadcb4c8a9e7"
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
r = Rpc()


def i256(h):
    v = int(h, 16)
    return v - (1 << 256) if v >= 1 << 255 else v


def w(x):
    return hex(x % (1 << 256))[2:].rjust(64, "0")


def state(pool, blk, s0, nwords=4):
    s = r.call(*r.eth_call(pool, "0x3850c7bd", blk))
    sq, tick = int(s[2:66], 16), i256(s[66:130])
    L = int(r.call(*r.eth_call(pool, "0x1a686502", blk)), 16)
    comp = tick // 10
    wp = comp >> 8
    rng = range(wp - nwords, wp + 1) if not s0 else range(wp, wp + nwords + 1)
    words = r.many([r.eth_call(pool, "0x5339c296" + w(x), blk) for x in rng])
    ticks = []
    for x, v in zip(rng, words):
        bm = int(v, 16)
        for bit in range(256):
            if bm >> bit & 1:
                ticks.append((x * 256 + bit) * 10)
    ticks = sorted(t for t in ticks if (t <= tick if not s0 else t > tick))
    nets = r.many([r.eth_call(pool, "0xf30dba93" + w(t), blk) for t in ticks])
    net = {t: i256(v[66:130]) for t, v in zip(ticks, nets)}
    return sq / 2 ** 96, tick, L, net


def sim_out(sym, blk, amount):
    """USDG in (raw) to receive `amount` raw stock; None if the pool runs out."""
    s0 = V1["pools"][sym]["stockIsToken0"]
    sp, tick, L, net = state(POOLS[sym], blk, s0)
    rem, tin = float(amount), 0.0
    if not s0:  # stock = token1 out, USDG token0 in, price (token1/token0) down, ticks down
        for t in sorted(net, reverse=True):
            st = math.sqrt(1.0001 ** t)
            cap = L * (sp - st)
            if rem <= cap:
                sn = sp - rem / L
                tin += L * (1 / sn - 1 / sp); rem = 0; break
            tin += L * (1 / st - 1 / sp); rem -= cap; sp = st; L -= net[t]
    else:  # stock = token0 out, USDG token1 in, price up, ticks up
        for t in sorted(net):
            st = math.sqrt(1.0001 ** t)
            cap = L * (1 / sp - 1 / st)
            if rem <= cap:
                sn = 1 / (1 / sp - rem / L)
                tin += L * (sn - sp); rem = 0; break
            tin += L * (st - sp); rem -= cap; sp = st; L += net[t]
    if rem > 0:
        return None
    return tin / (1 - 0.0005)


def qout(sym, blk, amt):
    d = "0xbd21704a" + w(int(USDG, 16)) + w(int(V1["pools"][sym]["stock"], 16)) + w(amt) + w(500) + w(0)
    v = r.call(*r.eth_call(QUOTER, d, blk))
    return None if isinstance(v, dict) else int(v[2:66], 16)


def main():
    out = {"sim": [], "twap": {}, "recovery": {}}
    # (a) simulation vs quoter
    picks = []
    for sym, S in (("NVDA", 100000), ("NVDA", 250000), ("SPCX", 100000), ("SPCX", 250000), ("ANT", 250000), ("QQQ", 250000)):
        dl = [q for q in Q if q["sym"] == sym and q["S"] == S and TERMS[sym][q["date"]]["outcome"] == "exercise" and q["QA"]]
        picks.append(dl[len(dl) // 2])
    for sym, S in (("SPCX", 250000), ("NVDA", 250000)):
        picks.append(next(q for q in Q if q["sym"] == sym and q["S"] == S and q["QA"] is None))
    for q in picks:
        x = TERMS[q["sym"]][q["date"]]
        sim = sim_out(q["sym"], x["E"], q["A"])
        stock = V1["pools"][q["sym"]]["stock"]
        bal = int(r.call(*r.eth_call(stock, "0x70a08231" + w(int(POOLS[q["sym"]], 16)), x["E"])), 16)
        rec = {"sym": q["sym"], "date": q["date"], "S": q["S"], "block": x["E"], "A_stock": q["A"] / 1e18,
               "poolStockBalance": bal / 1e18, "quoterUSDG": q["QA"] / 1e6 if q["QA"] else None,
               "simUSDG": sim / 1e6 if sim else None,
               "relDiff": (sim / q["QA"] - 1) if (sim and q["QA"]) else None}
        out["sim"].append(rec)
        print(rec, flush=True)
    # (b) TWAP lower bound on deliveries
    for sym in ("NVDA", "SPCX"):
        for S in (100000, 250000):
            vals = []
            for q in Q:
                if q["sym"] != sym or q["S"] != S:
                    continue
                x = TERMS[sym][q["date"]]
                if not (x["outcome"] == "exercise" and x["phys"] > 0) or q["QA"] is None:
                    continue
                if q["short"] > 0 and q["Qshort"] is None:
                    continue
                p = x["PE"]
                a10 = qout(sym, x["E"], q["A"] // 10)
                tw = 10 * (a10 / 1e6 - q["A"] / 10 / 1e18 * p)
                if q["short"] > 0:
                    s10 = qout(sym, x["E"], q["short"] // 10)
                    tw -= 10 * (s10 / 1e6 - q["short"] / 10 / 1e18 * p)
                vals.append(tw / S * 1e4)
            out["twap"][f"{sym}:{S}"] = {"n": len(vals), "meanSavedTwapBp": mean(vals)}
            print(sym, S, out["twap"][f"{sym}:{S}"], flush=True)
    # (c) recovery with same-block reversals separated
    B30 = 105259238
    for sym in POOLS:
        s0 = V1["pools"][sym]["stockIsToken0"]
        rows = json.load(gzip.open(RS / f"stock-replay/cache/swaps-{sym}.json.gz", "rt"))
        b = [x[0] for x in rows]; u = [x[2] if s0 else -x[2] for x in rows]; ts = [x[4] for x in rows]
        i0 = bisect_right(b, B30)
        ev = []
        for i in range(max(1, i0), len(rows)):
            j = u[i] - u[i - 1]
            if j < 20 or ts[i] + 600 > ts[-1]:
                continue
            k = i
            while k + 1 < len(rows) and b[k + 1] == b[i]:
                k += 1
            same = (u[i] - u[k]) / j  # reverted by the end of the same block
            prev_same_block = b[i - 1] == b[i]
            f = {lag: (u[i] - u[bisect_right(ts, ts[i] + lag) - 1]) / j for lag in (60, 600)}
            ev.append({"same": same, "prevSame": prev_same_block, **f})
        sb = [e for e in ev if e["same"] >= 0.5]
        rest = [e for e in ev if e["same"] < 0.5]
        out["recovery"][sym] = {"events": len(ev), "sameBlockReverted>=50%": len(sb),
                                "median60_all": median(e[60] for e in ev), "median600_all": median(e[600] for e in ev),
                                "median60_excl": median(e[60] for e in rest) if rest else None,
                                "median600_excl": median(e[600] for e in rest) if rest else None}
        print(sym, out["recovery"][sym], flush=True)
        del rows
    out["rpc"] = r.n
    (HERE / "results/v6-sim.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
