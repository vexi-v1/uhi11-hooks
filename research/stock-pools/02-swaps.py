#!/usr/bin/env python3
"""Step 2: trailing 30-day and 7-day swap volume of every stock pool in results/01-universe.json.

Bars fixed before measuring:
  * volume of one swap (USD) = |quote-token amount of the Swap event| x quote USD price; USDG = $1.00,
    WETH / native ETH = ETH/USDG price from the last Swap of the v3 WETH/USDG 0.01 % pool 0x52e65b17... at or before
    that 10,000-block window (about 17 minutes); stock side is ignored (no double counting).
  * 30-day window = [pin.block30d, pin.head]; 7-day window = [pin.block7d, pin.head] (results/pin.json).
  * v4 pools are scanned only if StateView.getLiquidity(poolId) > 0 at block30d, block7d, the 11-17 head or the
    pinned head (a pool with no in-range liquidity at all four checkpoints is assumed to have no material volume;
    stated as a caveat). The RPC caps a topic OR-list at 1,000 entries, so pool ids are scanned in chunks of 1,000.
Logs come from CHAINSTACK_RPC_4663 eth_getLogs in 10,000-block windows (its range cap). To keep the cache small each
window is cached as a per-pool aggregate (swap count, distinct tx count, sum |amount0|, sum |amount1|, last
sqrtPriceX96 / tick / liquidity / block) under ./cache/agg-*, not as raw logs.
Writes results/02-volume.json (all pools with any swap) and results/02-v4-screen.json.
"""
import hashlib
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from common import *  # noqa: F401,F403

DEC = {USDG: 6, WETH: 18, ETH: 18}


def agg_window(rpc, name, address, topics, lo, hi, kind):
    d = CACHE / name
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{lo}-{hi}.json"
    if f.exists():
        return json.loads(f.read_text())
    try:
        logs = rpc.call("eth_getLogs", [{"address": address, "topics": topics, "fromBlock": hex(lo), "toBlock": hex(hi)}])
    except RpcError:
        if hi <= lo:
            raise
        mid = (lo + hi) // 2
        a = agg_window(rpc, name, address, topics, lo, mid, kind)
        b = agg_window(rpc, name, address, topics, mid + 1, hi, kind)
        return merge(a, b)
    logs.sort(key=lambda l: (int(l["blockNumber"], 16), int(l["logIndex"], 16)))
    agg = {}
    for l in logs:
        key = l["address"].lower() if kind == "v3" else l["topics"][1]
        w = words(l["data"])
        a0, a1 = abs(sint(w[0])), abs(sint(w[1]))
        g = agg.setdefault(key, {"n": 0, "tx": [], "a0": 0, "a1": 0})
        g["n"] += 1
        g["a0"] += a0
        g["a1"] += a1
        g["tx"].append(l["transactionHash"])
        g["sqrtP"] = str(int(w[2], 16))
        g["L"] = str(int(w[3], 16))
        g["tick"] = sint(w[4])
        g["last"] = int(l["blockNumber"], 16)
        if kind == "v4":
            g["fee"] = int(w[5], 16)
    for g in agg.values():
        g["tx"] = len(set(g["tx"]))
        g["a0"] = str(g["a0"])
        g["a1"] = str(g["a1"])
    out = {"lo": lo, "hi": hi, "pools": agg}
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, separators=(",", ":")))
    tmp.replace(f)
    return out


def merge(a, b):
    pools = {k: dict(v) for k, v in a["pools"].items()}
    for k, v in b["pools"].items():
        if k not in pools:
            pools[k] = dict(v)
            continue
        g = pools[k]
        g["n"] += v["n"]
        g["tx"] += v["tx"]
        g["a0"] = str(int(g["a0"]) + int(v["a0"]))
        g["a1"] = str(int(g["a1"]) + int(v["a1"]))
        for f in ("sqrtP", "L", "tick", "last", "fee"):
            if f in v:
                g[f] = v[f]
    return {"lo": a["lo"], "hi": b["hi"], "pools": pools}


def scan(rpc, name, address, topics, lo, hi, kind, workers=8):
    spans = [(x, min(hi, x + 9_999)) for x in range(lo, hi + 1, 10_000)]
    t0 = time.time()
    done = [0]

    def one(sp):
        r = agg_window(rpc, name, address, topics, sp[0], sp[1], kind)
        done[0] += 1
        if done[0] % 250 == 0:
            print(f"  {name}: {done[0]}/{len(spans)} windows {time.time() - t0:.0f}s req {rpc.n} retries {rpc.errors}", flush=True)
        return r

    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(one, spans))


def screen_v4(rpc, pools, blocks):
    f = RESULTS / "02-v4-screen.json"
    if f.exists():
        s = read_json(f)
        if s["blocks"] == blocks:
            return s
    liq = {p["poolId"]: [] for p in pools}
    ids = list(liq)
    for b in blocks:  # Multicall3 tryAggregate, 200 getLiquidity calls per eth_call (archive state at block b)
        res = try_aggregate(rpc, [(STATE_VIEW, "0xfa6793d5" + c[2:]) for c in ids], b)
        for c, r in zip(ids, res):
            liq[c].append(str(int(r, 16)) if r and r != "0x" else None)
    nulls = sum(1 for v in liq.values() for x in v if x is None)
    keep = [k for k, v in liq.items() if any(x not in (None, "0") for x in v)]
    s = {"blocks": blocks, "rule": "keep pool if StateView.getLiquidity > 0 at any of the blocks", "pools": len(ids),
         "kept": len(keep), "failedCalls": nulls, "keep": keep, "liquidity": liq}
    write_json(f, s)
    return s


def main():
    rpc = Rpc("CHAINSTACK_RPC_4663", chain_id=4663)
    U = read_json(RESULTS / "01-universe.json")
    pin = U["pin"]
    lo, mid, hi = pin["block30d"], pin["block7d"], pin["head"]
    # align: the 7-day window starts on a window boundary of its own scan, so scan [lo, mid-1] and [mid, hi] separately
    blocks = [lo, mid, HEAD0, hi]
    sc = screen_v4(rpc, U["v4"], blocks)
    print(f"v4 screen: {sc['kept']} of {sc['pools']} pools have liquidity > 0 at one of {blocks}")

    v3addr = sorted({p["pool"] for p in U["v3"]} | {ETHUSDG_V3})
    keep = sc["keep"]
    chunks = [keep[i:i + 1000] for i in range(0, len(keep), 1000)]
    windows = {"v3": [], "v4": []}
    for part, (a, b) in (("30d-pre7d", (lo, mid - 1)), ("7d", (mid, hi))):
        windows["v3"] += [(part, w) for w in scan(rpc, f"agg-v3-{a}-{b}", v3addr, [T_V3_SWAP], a, b, "v3")]
        for j, ch in enumerate(chunks):
            tag = hashlib.sha256(",".join(ch).encode()).hexdigest()[:10]
            windows["v4"] += [(part, w) for w in scan(rpc, f"agg-v4-{tag}-{a}-{b}", PM, [T_V4_SWAP, ch], a, b, "v4")]

    # ETH/USD per window from the ETH/USDG v3 pool (token0 = WETH 18 dec, token1 = USDG 6 dec)
    eth_by_lo = {}
    last = None
    for part, w in sorted(windows["v3"], key=lambda x: x[1]["lo"]):
        g = w["pools"].get(ETHUSDG_V3)
        if g:
            sp = int(g["sqrtP"]) / 2 ** 96
            last = sp * sp * 10 ** (18 - 6)
        eth_by_lo[w["lo"]] = last
    first_eth = next((v for v in eth_by_lo.values() if v), None)
    for k in eth_by_lo:
        if eth_by_lo[k] is None:
            eth_by_lo[k] = first_eth

    meta = {p["pool"]: p for p in U["v3"]}
    meta.update({p["poolId"]: p for p in U["v4"]})
    tot = {}
    span = (pin["headTs"] - pin["block30dTs"]) / (hi - lo)

    def day_of(block):  # linear interpolation block -> day index 0..29 counted back from head (approximate)
        return min(29, int((hi - block) * span // 86400))

    for kind in ("v3", "v4"):
        for part, w in windows[kind]:
            ethp = eth_by_lo.get(w["lo"]) or first_eth  # v3 and v4 scans share window starts (split windows keep lo)
            for key, g in w["pools"].items():
                if key not in meta:
                    continue
                m = meta[key]
                c0 = m.get("token0") or m.get("currency0")
                qa = int(g["a0"]) if c0 == m["quote"] else int(g["a1"])
                qusd = 1.0 if m["quote"] == USDG else ethp
                usd = qa / 10 ** DEC[m["quote"]] * qusd
                t = tot.setdefault(key, {"vol30": 0.0, "vol7": 0.0, "n30": 0, "n7": 0, "tx30": 0, "tx7": 0, "days": [0.0] * 30,
                                         "lastBlock": 0})
                t["vol30"] += usd
                t["n30"] += g["n"]
                t["tx30"] += g["tx"]
                if part == "7d":
                    t["vol7"] += usd
                    t["n7"] += g["n"]
                    t["tx7"] += g["tx"]
                t["days"][day_of((w["lo"] + w["hi"]) // 2)] += usd
                if g["last"] >= t["lastBlock"]:
                    t.update(lastBlock=g["last"], sqrtP=g["sqrtP"], tick=g["tick"], L=g["L"], lastFee=g.get("fee"))
    rows = []
    for key, t in tot.items():
        m = meta[key]
        rows.append({**{k: m[k] for k in m if k not in ("source",)}, "volume30dUsd": round(t["vol30"], 2),
                     "volume7dUsd": round(t["vol7"], 2), "swaps30d": t["n30"], "swaps7d": t["n7"], "txs30d": t["tx30"],
                     "txs7d": t["tx7"], "dailyUsdNewestFirst": [round(x, 2) for x in t["days"]],
                     "lastSwapBlock": t["lastBlock"], "lastSqrtPriceX96": t["sqrtP"], "lastTick": t["tick"],
                     "lastLiquidity": t["L"], "lastSwapFeePips": t.get("lastFee")})
    rows.sort(key=lambda r: -r["volume30dUsd"])
    out = {"pin": pin, "bars": __doc__.split("Bars fixed before measuring:")[1].split("Logs come from")[0].strip(),
           "ethUsdAtHead": last, "ethUsdAt30dStart": first_eth,
           "scanned": {"v3Addresses": len(v3addr), "v4PoolIds": len(keep), "v4Chunks": len(chunks)},
           "poolsWithSwaps": len(rows), "totalStockVolume30dUsd": round(sum(r["volume30dUsd"] for r in rows), 2),
           "rows": rows, "rpcRequests": rpc.n, "rpcRetries": rpc.errors}
    write_json(RESULTS / "02-volume.json", out)
    for r in rows[:15]:
        print(f"{r['symbol']:6} {r['quoteSymbol']:4} {r['venue']} fee {r['fee']} 30d ${r['volume30dUsd']:,.0f} 7d ${r['volume7dUsd']:,.0f} swaps {r['swaps30d']}")
    print("requests", rpc.n, "retries", rpc.errors)


if __name__ == "__main__":
    sys.exit(main())
