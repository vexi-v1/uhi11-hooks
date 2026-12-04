#!/usr/bin/env python3
"""Step 1: pin the head, find the 30-day / 7-day start blocks, and build the stock-pool universe on Robinhood Chain 4663.

Universe = (a) the 2026-11-17 evidence: v3 WETH/USDG stock pools (corrpairs/out/02-candidates.json, 558 pools,
203 official stock tokens) and v4 PoolManager stock pools quoted in USDG / WETH / native ETH (hooked4663/out/01-pools.json,
12,821 pools, hooked or not); plus (b) pools created after that head (block 116,875,114): every v4 Initialize and v3
PoolCreated (factory = NVDA/USDG pool's factory()) up to the pinned head, scanned on CHAINSTACK_RPC_4663 in 10,000-block
windows. A new counterpart token is official when name() ends with '• Robinhood Token' and its EIP-1967 beacon is
0xe10b6f6b275de231345c20d14ab812db62151b00 (the same rule as the 11-17 evidence).
Writes results/01-universe.json.
"""
import sys
import time

from common import *  # noqa: F401,F403

BEACON_SLOT = "0xa3f0ad74e5423aebfd80d3ef4346578335a9a72aeaee59ff6cb3582b35133d50"
OFFICIAL_BEACON = "0xe10b6f6b275de231345c20d14ab812db62151b00"
QUOTES = {USDG: "USDG", WETH: "WETH", ETH: "ETH"}


def block_ts(rpc, n):
    return int(rpc.call("eth_getBlockByNumber", [hex(n), False])["timestamp"], 16)


def block_at_or_after(rpc, ts, lo, hi):
    while lo < hi:
        mid = (lo + hi) // 2
        if block_ts(rpc, mid) < ts:
            lo = mid + 1
        else:
            hi = mid
    return lo


def main():
    rpc = Rpc("CHAINSTACK_RPC_4663", chain_id=4663)
    pin_file = RESULTS / "pin.json"
    if pin_file.exists():
        pin = read_json(pin_file)
    else:
        head = int(rpc.call("eth_blockNumber", []), 16) - 100
        hts = block_ts(rpc, head)
        b30 = block_at_or_after(rpc, hts - 30 * 86400, head - 30 * 86400 * 12, head)
        b7 = block_at_or_after(rpc, hts - 7 * 86400, head - 7 * 86400 * 12, head)
        pin = {"chainId": 4663, "head": head, "headTs": hts, "headUtc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(hts)),
               "block30d": b30, "block30dTs": block_ts(rpc, b30), "block7d": b7, "block7dTs": block_ts(rpc, b7),
               "note": "block30d / block7d = first block with timestamp >= headTs - 30 d / 7 d (binary search on headers)"}
        write_json(pin_file, pin)
    head = pin["head"]
    print("pin", {k: pin[k] for k in ("head", "headUtc", "block30d", "block7d")})

    cand = read_json(EVIDENCE / "corrpairs/out/02-candidates.json")
    stock = {}
    for p in cand["wethStockPools"] + cand["usdgStockPools"]:
        if p["official"]:
            stock.setdefault(p["stock"], p["symbol"])
    v3 = {}
    for p in cand["wethStockPools"] + cand["usdgStockPools"]:
        if not p["official"]:
            continue
        v3[p["pool"]] = {"venue": "uniswap-v3", "pool": p["pool"], "token0": p["token0"], "token1": p["token1"],
                         "stock": p["stock"], "symbol": p["symbol"], "quote": p["quote"],
                         "quoteSymbol": QUOTES[p["quote"]], "fee": p["fee"], "tickSpacing": p["tickSpacing"],
                         "source": "corrpairs/out/02-candidates.json"}
    v4p = read_json(EVIDENCE / "hooked4663/out/01-pools.json")["pools"]
    v4 = {}
    for p in v4p:
        q = {"USDG": USDG, "WETH": WETH, "ETH": ETH}[p["quote"]]
        v4[p["id"]] = {"venue": "uniswap-v4", "poolId": p["id"], "currency0": p["currency0"], "currency1": p["currency1"],
                       "stock": p["stock"], "symbol": p["symbol"], "quote": q, "quoteSymbol": p["quote"],
                       "fee": p["fee"], "tickSpacing": p["tickSpacing"], "hooks": p["hooks"], "hookFlags": p["flags"],
                       "initBlock": p["block"], "source": "hooked4663/out/01-pools.json"}

    factory = addr(rpc.call("eth_call", [{"to": REF_POOL_V3, "data": "0xc45a0155"}, hex(head)]))
    print("v3 factory", factory)
    logs = get_logs(rpc, f"discover-{HEAD0 + 1}-{head}", [PM, factory], [[T_V4_INIT, T_V3_POOLCREATED]],
                    HEAD0 + 1, head, window=10_000, workers=8)
    print("new Initialize/PoolCreated logs", len(logs))
    newv3, newv4, unknown = [], [], set()
    for l in logs:
        t = l["t"]
        if l["a"] == PM and t[0] == T_V4_INIT:
            c0, c1 = addr(t[2]), addr(t[3])
            w = words(l["d"])
            rec = {"poolId": t[1], "currency0": c0, "currency1": c1, "fee": int(w[0], 16), "tickSpacing": sint(w[1]),
                   "hooks": addr(w[2]), "initBlock": l["b"]}
            newv4.append(rec)
        elif l["a"] == factory and t[0] == T_V3_POOLCREATED:
            w = words(l["d"])
            rec = {"pool": addr(w[1]), "token0": addr(t[1]), "token1": addr(t[2]), "fee": int(t[3], 16),
                   "tickSpacing": sint(w[0]), "block": l["b"]}
            newv3.append(rec)
        else:
            continue
        a, b = (rec.get("currency0") or rec["token0"]), (rec.get("currency1") or rec["token1"])
        for q, o in ((a, b), (b, a)):
            if q in QUOTES and o not in stock and o not in QUOTES:
                unknown.add(o)
    print("new v4 inits", len(newv4), "new v3 pools", len(newv3), "unknown counterparts of USDG/WETH/ETH", len(unknown))

    # official check for unknown counterparts: name() first, beacon only for name matches
    unknown = sorted(unknown)
    names = {}
    for i in range(0, len(unknown), 100):
        chunk = unknown[i:i + 100]
        res = rpc.batch([("eth_call", [{"to": t, "data": "0x06fdde03"}, hex(head)]) for t in chunk])
        for t, r in zip(chunk, res):
            names[t] = dec_string(r) if r else None
    matches = [t for t, n in names.items() if n and n.endswith("• Robinhood Token")]
    new_official = {}
    if matches:
        bres = rpc.batch([("eth_getStorageAt", [t, BEACON_SLOT, hex(head)]) for t in matches])
        sres = rpc.batch([("eth_call", [{"to": t, "data": "0x95d89b41"}, hex(head)]) for t in matches])
        for t, b, s in zip(matches, bres, sres):
            if b and addr(b) == OFFICIAL_BEACON:
                new_official[t] = dec_string(s)
    print("name matches", len(matches), "new official tokens", new_official)
    stock.update(new_official)

    for r in newv3:
        for q, o in ((r["token0"], r["token1"]), (r["token1"], r["token0"])):
            if q in (USDG, WETH) and o in stock:
                v3[r["pool"]] = {"venue": "uniswap-v3", "pool": r["pool"], "token0": r["token0"], "token1": r["token1"],
                                 "stock": o, "symbol": stock[o], "quote": q, "quoteSymbol": QUOTES[q], "fee": r["fee"],
                                 "tickSpacing": r["tickSpacing"], "source": f"PoolCreated at block {r['block']}"}
    for r in newv4:
        for q, o in ((r["currency0"], r["currency1"]), (r["currency1"], r["currency0"])):
            if q in QUOTES and o in stock:
                v4[r["poolId"]] = {"venue": "uniswap-v4", "poolId": r["poolId"], "currency0": r["currency0"],
                                   "currency1": r["currency1"], "stock": o, "symbol": stock[o], "quote": q,
                                   "quoteSymbol": QUOTES[q], "fee": r["fee"], "tickSpacing": r["tickSpacing"],
                                   "hooks": r["hooks"], "hookFlags": None, "initBlock": r["initBlock"],
                                   "source": f"Initialize at block {r['initBlock']}"}
    out = {"pin": pin, "v3Factory": factory, "poolManager": PM,
           "counts": {"officialStockTokens": len(stock), "newOfficialSince11_17": len(new_official),
                      "v3Pools": len(v3), "v4Pools": len(v4), "newV3Since11_17": sum(1 for p in v3.values() if p["source"].startswith("PoolCreated")),
                      "newV4Since11_17": sum(1 for p in v4.values() if p["source"].startswith("Initialize")),
                      "unknownCounterpartsChecked": len(unknown), "nameMatches": len(matches)},
           "stockTokens": stock, "newOfficial": new_official, "v3": list(v3.values()), "v4": list(v4.values()),
           "rpcRequests": rpc.n, "rpcRetries": rpc.errors}
    write_json(RESULTS / "01-universe.json", out)
    print(json.dumps(out["counts"]), "requests", rpc.n)


if __name__ == "__main__":
    sys.exit(main())
