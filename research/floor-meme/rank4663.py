#!/usr/bin/env python3
"""Memecoin pool ranking on Robinhood Chain 4663 under PREREG.json ranking4663 (read-only archive reads).

  CHAINSTACK_RPC_4663=<archive endpoint> python3 research/floor-meme/rank4663.py

1. Pin the head (last block before 2026-12-03T00:00:00Z) and the 30-day start block.
2. Every v3 PoolCreated of the factory and every v4 Initialize of the PoolManager from deployment to the head.
3. Keep pools pairing USDG / WETH / native ETH with a non-stock token; read name/symbol/decimals of those tokens.
4. Liquidity screen (v3 liquidity(), v4 StateView.getLiquidity) at the 30-day start and at the head.
5. Swap volume per pool over the 30-day window (10,000-block windows, per-pool aggregates cached).
Writes results/universe-4663.json and results/volume-4663.json. Credibility and selection: select.py.
"""
import hashlib
import sys

sys.dont_write_bytecode = True
from rpc import *  # noqa: E402,F401,F403

CHAIN = 4663
PIN_TS = 1796256000  # 2026-12-03T00:00:00Z
START_TS = PIN_TS - 30 * 86400  # 2026-11-03T00:00:00Z
V3_FACTORY = "0x1f7d7550b1b028f7571e69a784071f0205fd2efa"
PM = "0x8366a39cc670b4001a1121b8f6a443a643e40951"
STATE_VIEW = "0xf3334192d15450cdd385c8b70e03f9a6bd9e673b"
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
WETH = "0x0bd7d308f8e1639fab988df18a8011f41eacad73"
ETH = "0x0000000000000000000000000000000000000000"
ETHUSDG_V3 = "0x52e65b17fb6e5ba00ed806f37afcd2daa50271ca"  # v3 WETH/USDG 0.01%: ETH/USD reference (stock-pools)
QUOTES = {USDG: ("USDG", 6), WETH: ("WETH", 18), ETH: ("ETH", 18)}
STOCK_UNIVERSE = HERE.parent / "stock-pools" / "results" / "01-universe.json"
BEACON_SLOT = "0xa3f0ad74e5423aebfd80d3ef4346578335a9a72aeaee59ff6cb3582b35133d50"
OFFICIAL_BEACON = "0xe10b6f6b275de231345c20d14ab812db62151b00"
WINDOW = 10_000


def pin(rpc):
    def find():
        head = int(rpc.call("eth_blockNumber", []), 16)
        assert block_ts(rpc, head) > PIN_TS + 3600
        b = last_before(rpc, PIN_TS, head - 30 * 86400, head)
        s = last_before(rpc, START_TS, max(1, b - 40 * 86400 * 12), b) + 1
        save_headers(CHAIN)
        return dict(chainId=CHAIN, head=b, headTs=block_ts(rpc, b), nextTs=block_ts(rpc, b + 1), start=s,
                    startTs=block_ts(rpc, s), prevStartTs=block_ts(rpc, s - 1),
                    v3FactoryDeployBlock=deploy_block(rpc, V3_FACTORY, b), poolManagerDeployBlock=deploy_block(rpc, PM, b))
    p = cached("pin-4663", find)
    assert p["headTs"] < PIN_TS <= p["nextTs"] and p["prevStartTs"] < START_TS <= p["startTs"]
    return p


def discover(rpc, p):
    lo = min(p["v3FactoryDeployBlock"], p["poolManagerDeployBlock"])
    parts = scan(rpc, "discover-4663", [PM, V3_FACTORY], [[T_V4_INIT, T_V3_POOLCREATED]], lo, p["head"], WINDOW,
                 workers=12, label="discover")
    v3, v4 = [], []
    for part in parts:
        for l in part:
            t = l["t"]
            if l["a"] == PM and t[0] == T_V4_INIT:
                w = words(l["d"])
                v4.append(dict(poolId=t[1], currency0=addr(t[2]), currency1=addr(t[3]), fee=int(w[0], 16),
                               tickSpacing=sint(w[1]), hooks=addr(w[2]), block=l["b"]))
            elif l["a"] == V3_FACTORY and t[0] == T_V3_POOLCREATED:
                w = words(l["d"])
                v3.append(dict(pool=addr(w[1]), currency0=addr(t[1]), currency1=addr(t[2]), fee=int(t[3], 16),
                               tickSpacing=sint(w[0]), block=l["b"]))
    return v3, v4


def token_meta(rpc, tokens, block):
    def fetch():
        out = {}
        tokens_ = sorted(tokens)
        for i in range(0, len(tokens_), 300):
            ch = tokens_[i:i + 300]
            calls = []
            for t in ch:
                calls += [(t, "0x06fdde03"), (t, "0x95d89b41"), (t, "0x313ce567")]
            res = try_aggregate(rpc, calls, block)
            for j, t in enumerate(ch):
                nm, sy, de = res[3 * j:3 * j + 3]
                out[t] = dict(name=dec_string(nm) if nm else None, symbol=dec_string(sy) if sy else None,
                              decimals=int(de, 16) if de and de != "0x" and len(de) <= 66 else None)
        return out
    key = hashlib.sha256(",".join(sorted(tokens)).encode()).hexdigest()[:10]
    return cached(f"tokens-4663-{key}-{block}", fetch)


def official_stock(rpc, meta, block):
    names = [t for t, m in meta.items() if m["name"] and m["name"].endswith("• Robinhood Token")]

    def fetch():
        res = rpc.batch([("eth_getStorageAt", [t, BEACON_SLOT, hex(block)]) for t in names]) if names else []
        return {t: (addr(b) if b else None) for t, b in zip(names, res)}
    key = hashlib.sha256(",".join(sorted(names)).encode()).hexdigest()[:10]
    beacons = cached(f"beacons-4663-{key}", fetch)
    return {t for t, b in beacons.items() if b == OFFICIAL_BEACON}


def screen(rpc, pools, blocks):
    calls = []
    for p in pools:
        if "pool" in p:
            calls.append((p["pool"], "0x1a686502"))  # liquidity()
        else:
            calls.append((STATE_VIEW, "0xfa6793d5" + p["poolId"][2:]))  # getLiquidity(bytes32)
    res = {}
    for b in blocks:
        key = hashlib.sha256(",".join(c[0] + c[1] for c in calls).encode()).hexdigest()[:10]
        r = cached(f"screen-4663-{key}-{b}", lambda: try_aggregate(rpc, calls, b))
        res[b] = [int(x, 16) if x and x != "0x" else None for x in r]
    keep = []
    for i, p in enumerate(pools):
        liq = [res[b][i] for b in blocks]
        p["liquidityAtScreen"] = [str(x) if x is not None else None for x in liq]
        if any(x for x in liq):
            keep.append(p)
    return keep


def v3_slim(logs):
    agg = {}
    for l in logs:
        k = l["address"].lower()
        g = agg.setdefault(k, {"n": 0, "tx": [], "a0": 0, "a1": 0})
        w = words(l["data"])
        g["n"] += 1
        g["a0"] += abs(sint(w[0]))
        g["a1"] += abs(sint(w[1]))
        if l["transactionHash"] not in g["tx"]:
            g["tx"].append(l["transactionHash"])
        g["sqrtP"], g["tick"], g["last"] = str(int(w[2], 16)), sint(w[4]), int(l["blockNumber"], 16)
    return _fin(agg)


def v4_slim(logs):
    agg = {}
    for l in logs:
        k = l["topics"][1]
        g = agg.setdefault(k, {"n": 0, "tx": [], "a0": 0, "a1": 0})
        w = words(l["data"])
        g["n"] += 1
        g["a0"] += abs(sint(w[0]))
        g["a1"] += abs(sint(w[1]))
        if l["transactionHash"] not in g["tx"]:
            g["tx"].append(l["transactionHash"])
        g["sqrtP"], g["tick"], g["last"] = str(int(w[2], 16)), sint(w[4]), int(l["blockNumber"], 16)
    return _fin(agg)


def _fin(agg, keep_tx=True):
    for g in agg.values():
        g["ntx"] = len(g["tx"])
        g["tx"] = g["tx"][:3] if keep_tx else []  # PREREG senders: the first 3 distinct transactions of every window
        g["a0"], g["a1"] = str(g["a0"]), str(g["a1"])
    return agg


def v3_lite(logs):
    return _lite(v3_slim(logs))


def v4_lite(logs):
    return _lite(v4_slim(logs))


def _lite(agg):
    """Whole-chain scan: per-pool aggregates without transaction hashes (they are re-read per candidate pool)."""
    for g in agg.values():
        g.pop("tx", None)
    return agg


def main():
    rpc = Rpc(CHAIN)
    p = pin(rpc)
    print("pin", p)
    v3, v4 = discover(rpc, p)
    print("pools created", len(v3), "v3", len(v4), "v4")
    stock_list = set(read_json(STOCK_UNIVERSE)["stockTokens"])
    cand3 = [x for x in v3 if (x["currency0"] in QUOTES) != (x["currency1"] in QUOTES)]
    cand4 = [x for x in v4 if (x["currency0"] in QUOTES) != (x["currency1"] in QUOTES)]
    for x in cand3 + cand4:
        x["quote"] = x["currency0"] if x["currency0"] in QUOTES else x["currency1"]
        x["token"] = x["currency1"] if x["quote"] == x["currency0"] else x["currency0"]
        x["quoteSymbol"] = QUOTES[x["quote"]][0]
    print("quote-paired pools: v3", len(cand3), "v4", len(cand4))

    # ---- 30-day Swap aggregates of EVERY pool (PREREG amendment 2: replaces the liquidity screen) ----------------
    agg = {}
    eth_px = {}
    lo, hi = p["start"], p["head"]
    for kind, address, topics, slim in (("v3", None, [T_V3_SWAP], v3_lite), ("v4", PM, [T_V4_SWAP], v4_lite)):
        parts = scan(rpc, f"allswaps-{kind}-{lo}-{hi}", address, topics, lo, hi, WINDOW, slim=slim, workers=12,
                     label=f"all {kind} swaps")
        for wi, part in enumerate(parts):
            for k, g in part.items():
                agg.setdefault(k, []).append((wi, g))
    by3 = {x["pool"]: x for x in cand3}
    by4 = {x["poolId"]: x for x in cand4}
    traded = [by3.get(k) or by4.get(k) for k in agg if k in by3 or k in by4]
    tokens = {x["token"] for x in traded}
    meta = token_meta(rpc, tokens, p["head"])
    official = official_stock(rpc, meta, p["head"])
    stock = stock_list | official
    keep3 = [x for x in traded if "pool" in x and x["token"] not in stock and x["quote"] != ETH]
    keep4 = [x for x in traded if "poolId" in x and x["token"] not in stock]
    print("pools with a 30-day swap:", len(agg), "quote-paired:", len(traded), "non-stock v3", len(keep3), "v4", len(keep4))
    write_json(RESULTS / "universe-4663.json", dict(
        pin=p, poolsCreated=dict(v3=len(v3), v4=len(v4)), quotePaired=dict(v3=len(cand3), v4=len(cand4)),
        poolsWithA30dSwap=len(agg), quotePairedWithA30dSwap=len(traded),
        stockTokensExcluded=len(stock & tokens), officialByBeaconAtHead=len(official),
        nonStock=dict(v3=len(keep3), v4=len(keep4)), nonStockTokens=len({x["token"] for x in keep3 + keep4}),
        tokenMetaFile="cache/tokens-4663-*.json (name, symbol, decimals of every token in a traded quote-paired pool)",
        rpcRequests=rpc.n))

    # ETH/USDG per window index from the reference pool (WETH token0 18 dec, USDG token1 6 dec)
    ref = dict(agg.get(ETHUSDG_V3, []))
    nwin = max([wi for v in agg.values() for wi, _ in v] + [0]) + 1
    last = None
    first = None
    for wi in range(nwin):
        g = ref.get(wi)
        if g:
            sp = int(g["sqrtP"]) / 2**96
            last = sp * sp * 10**12
            first = first or last
        eth_px[wi] = last
    for wi in eth_px:
        if eth_px[wi] is None:
            eth_px[wi] = first
    meta_by = {x["pool"]: x for x in keep3}
    meta_by.update({x["poolId"]: x for x in keep4})
    rows = []
    for k, lst in agg.items():
        if k not in meta_by:
            continue
        m = meta_by[k]
        qd = QUOTES[m["quote"]][1]
        usd = 0.0
        n = ntx = 0
        sample = []
        for wi, g in lst:
            qa = int(g["a0"]) if m["currency0"] == m["quote"] else int(g["a1"])
            usd += qa / 10**qd * (1.0 if m["quote"] == USDG else eth_px[wi])
            n += g["n"]
            ntx += g["ntx"]
        lastg = max(lst, key=lambda x: x[0])[1]
        tm = meta[m["token"]]
        rows.append(dict(venue="v3" if "pool" in m else "v4", id=k, token=m["token"], symbol=tm["symbol"], name=tm["name"],
                         decimals=tm["decimals"], quote=m["quoteSymbol"], quoteAddress=m["quote"], fee=m["fee"],
                         tickSpacing=m["tickSpacing"], hooks=m.get("hooks"), createdBlock=m["block"],
                         currency0=m["currency0"], currency1=m["currency1"],
                         volume30dUsd=round(usd, 2), swaps30d=n, txs30d=ntx, windowsWithSwaps=len(lst),
                         swapWindows=sorted(wi for wi, _ in lst), windowBase=lo - lo % WINDOW, windowSize=WINDOW,
                         lastSqrtPriceX96=lastg["sqrtP"], lastTick=lastg["tick"],
                         lastSwapBlock=lastg["last"]))
    rows.sort(key=lambda r: -r["volume30dUsd"])
    full = dict(pin=p, rule="PREREG ranking4663.volume", ethUsdAtStart=first, ethUsdAtHead=last,
                scanned="every v3 Swap log and every v4 PoolManager Swap log in the window (amendment 2)",
                poolsWithSwaps=len(rows), rows=rows, rpcRequests=rpc.n, rpcRetries=rpc.errors)
    write_json(CACHE / "volume-4663-full.json", full)  # every non-stock pool (about 90 MB): read by select.py
    import hashlib as _h
    top = [{k: v for k, v in r.items() if k != "swapWindows"} for r in rows[:300]]
    write_json(RESULTS / "volume-4663.json", dict(
        {k: v for k, v in full.items() if k != "rows"}, rowsShown="the top 300 pools by 30-day USD volume",
        fullFile="cache/volume-4663-full.json", fullFileSha256=_h.sha256((CACHE / "volume-4663-full.json").read_bytes()).hexdigest(),
        totalNonStockVolume30dUsd=round(sum(r["volume30dUsd"] for r in rows), 2), rows=top))
    save_headers(CHAIN)
    for r in rows[:40]:
        print(f"{r['volume30dUsd']:>16,.0f} {r['venue']} {r['quote']:>4} fee {r['fee']:>7} {str(r['symbol'])[:14]:>14} "
              f"swaps {r['swaps30d']:>8} tx {r['txs30d']:>8} hooks {r['hooks']} {r['id'][:14]}")
    print("requests", rpc.n, "retries", rpc.errors)


if __name__ == "__main__":
    main()
