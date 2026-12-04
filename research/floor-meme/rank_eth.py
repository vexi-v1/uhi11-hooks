#!/usr/bin/env python3
"""Ethereum cross-check candidate under PREREG.json ethereumCrossCheck (read-only archive reads).

  CHAINSTACK_RPC_1=<archive endpoint> python3 research/floor-meme/rank_eth.py

PEPE and SHIB pools against USDC / WETH (v3 canonical factory, fees 100/500/3000/10000; v4 official PoolManager,
every Initialize) and, for reference, native ETH (v4). 30-day Swap volume in USD. Writes results/volume-1.json.
"""
import sys

sys.dont_write_bytecode = True
from rpc import *  # noqa: E402,F401,F403

CHAIN = 1
PIN_TS = 1796256000
START_TS = PIN_TS - 30 * 86400
V3_FACTORY = "0x1f98431c8ad98523631ae4a59f267346ea31f984"
PM = "0x000000000004444c5dc75cb358380d2e3de08a90"
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
ETH = "0x0000000000000000000000000000000000000000"
USDCWETH_V3 = "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"  # v3 USDC/WETH 0.05%: ETH/USD reference
TOKENS = {"PEPE": "0x6982508145454ce325ddbe47a25d4ec3d2311933", "SHIB": "0x95ad61b0a150d79219dcf64e1e6cc01f0b64c4ce"}
QUOTES = {USDC: ("USDC", 6), WETH: ("WETH", 18), ETH: ("ETH", 18)}


def pin(rpc):
    def find():
        head = int(rpc.call("eth_blockNumber", []), 16)
        b = last_before(rpc, PIN_TS, head - 10 * 7200, head)
        s = last_before(rpc, START_TS, b - 40 * 7200, b) + 1
        save_headers(CHAIN)
        return dict(chainId=CHAIN, head=b, headTs=block_ts(rpc, b), nextTs=block_ts(rpc, b + 1), start=s,
                    startTs=block_ts(rpc, s), prevStartTs=block_ts(rpc, s - 1),
                    poolManagerDeployBlock=deploy_block(rpc, PM, b))
    p = cached("pin-1", find)
    assert p["headTs"] < PIN_TS <= p["nextTs"] and p["prevStartTs"] < START_TS <= p["startTs"]
    return p


def main():
    rpc = Rpc(CHAIN)
    p = pin(rpc)
    print("pin", p)
    sym = {}
    for s, t in TOKENS.items():
        got = dec_string(rpc.call("eth_call", [{"to": t, "data": "0x95d89b41"}, hex(p["head"])]))
        dec = int(rpc.call("eth_call", [{"to": t, "data": "0x313ce567"}, hex(p["head"])]), 16)
        assert got == s, (s, got)
        sym[t] = (s, dec)
    pools = []
    for t in TOKENS.values():
        for q in (USDC, WETH):
            for fee in (100, 500, 3000, 10000):
                a, b = sorted([t, q])
                data = "0x1698ee82" + a[2:].rjust(64, "0") + b[2:].rjust(64, "0") + hex(fee)[2:].rjust(64, "0")
                pool = addr(rpc.call("eth_call", [{"to": V3_FACTORY, "data": data}, hex(p["head"])]))
                if int(pool, 16):
                    pools.append(dict(venue="v3", id=pool, token=t, quote=q, currency0=a, currency1=b, fee=fee, hooks=None))
    toks = list(TOKENS.values())
    inits = []
    for pos in (2, 3):
        topics = [T_V4_INIT, None, toks, None] if pos == 2 else [T_V4_INIT, None, None, toks]
        for part in scan(rpc, f"eth-v4-init-t{pos}", PM, topics, p["poolManagerDeployBlock"], p["head"], 500_000, workers=4):
            inits += part
    for l in inits:
        t = l["t"]
        c0, c1 = addr(t[2]), addr(t[3])
        w = words(l["d"])
        tok = c0 if c0 in toks else c1
        q = c1 if tok == c0 else c0
        if q not in QUOTES:
            continue
        pools.append(dict(venue="v4", id=t[1], token=tok, quote=q, currency0=c0, currency1=c1, fee=int(w[0], 16),
                          tickSpacing=sint(w[1]), hooks=addr(w[2]), createdBlock=l["b"]))
    lo, hi = p["start"], p["head"]
    v3a = [x["id"] for x in pools if x["venue"] == "v3"] + [USDCWETH_V3]
    v4i = [x["id"] for x in pools if x["venue"] == "v4"]
    from rank4663 import v3_slim, v4_slim
    agg = {}
    for wi, part in enumerate(scan(rpc, f"eth-swaps-v3-{lo}-{hi}", v3a, [T_V3_SWAP], lo, hi, 2_000, slim=v3_slim,
                                   workers=8, label="eth v3 swaps")):
        for k, g in part.items():
            agg.setdefault(k, []).append((wi, g))
    if v4i:
        for wi, part in enumerate(scan(rpc, f"eth-swaps-v4-{len(v4i)}-{lo}-{hi}", PM, [T_V4_SWAP, v4i], lo, hi, 2_000,
                                       slim=v4_slim, workers=8, label="eth v4 swaps")):
            for k, g in part.items():
                agg.setdefault(k, []).append((wi, g))
    ref = dict(agg.get(USDCWETH_V3, []))
    nwin = max([wi for v in agg.values() for wi, _ in v] + [0]) + 1
    px, last, first = {}, None, None
    for wi in range(nwin):
        g = ref.get(wi)
        if g:
            sp = int(g["sqrtP"]) / 2**96
            last = 10**12 / (sp * sp)  # USDC token0 (6), WETH token1 (18): USDC per WETH
            first = first or last
        px[wi] = last
    for wi in px:
        px[wi] = px[wi] or first
    rows = []
    for x in pools:
        lst = agg.get(x["id"], [])
        qd = QUOTES[x["quote"]][1]
        usd = sum((int(g["a0"]) if x["currency0"] == x["quote"] else int(g["a1"])) / 10**qd *
                  (1.0 if x["quote"] == USDC else px[wi]) for wi, g in lst)
        sample = [t for _, g in lst for t in g["tx"]]
        cached(f"sample-1/{x['id']}", lambda: sample)
        rows.append(dict(x, symbol=sym[x["token"]][0], decimals=sym[x["token"]][1], quoteSymbol=QUOTES[x["quote"]][0],
                         eligible=x["quote"] != ETH, volume30dUsd=round(usd, 2), swaps30d=sum(g["n"] for _, g in lst),
                         txs30d=sum(g["ntx"] for _, g in lst), windowsWithSwaps=len(lst), senderSampleTxs=len(sample),
                         lastSqrtPriceX96=max(lst, key=lambda z: z[0])[1]["sqrtP"] if lst else None))
    rows.sort(key=lambda r: -r["volume30dUsd"])
    write_json(RESULTS / "volume-1.json", dict(pin=p, rule="PREREG ethereumCrossCheck.volume", ethUsdAtStart=first,
                                               ethUsdAtHead=last, v4InitLogsScanned=len(inits), pools=len(rows),
                                               rows=rows, rpcRequests=rpc.n))
    save_headers(CHAIN)
    for r in rows[:20]:
        print(f"{r['volume30dUsd']:>16,.0f} {r['venue']} {r['symbol']}/{r['quoteSymbol']} fee {r['fee']} swaps {r['swaps30d']} "
              f"hooks {r['hooks']} {r['id'][:14]}")


if __name__ == "__main__":
    main()
