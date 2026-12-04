#!/usr/bin/env python3
"""Step 4: details of the top pools of results/02-volume.json and the owner's named symbols.

For the top N pools by 30-day USD volume (default 10) plus the best pool of each named symbol (NVDA, ANT, SPCX, QQQ):
  * decimals() of both tokens and symbol() / name() of the stock token at the pinned head (CHAINSTACK_RPC_4663);
  * tokenSortsBeforeQuote = int(stock) < int(quote) (native ETH = address 0 never sorts after);
  * price at the head: v3 slot0(), v4 StateView.getSlot0(poolId); stock USD = quote per stock x quote USD
    (USDG $1, WETH/ETH = ETH/USDG v3 price at the head from 02-volume.json);
  * TVL estimate: v3 = balanceOf(pool) of both tokens at the head (includes uncollected fees);
    v4 = every ModifyLiquidity of the pool from its Initialize block to the head (keyless public RPC, PoolId topic,
    window split on the 10,000-log cap), net liquidity per (tickLower, tickUpper), token amounts at the head
    sqrtPrice (float math). Check: summed net liquidity of ranges containing the head tick must equal
    StateView.getLiquidity(poolId) at the head.
Writes results/04-top.json.
"""
import math
import sys

from common import *  # noqa: F401,F403

NAMED = ["NVDA", "ANT", "SPCX", "QQQ"]
N = int(sys.argv[1]) if len(sys.argv) > 1 else 10


def call(rpc, to, data, block):
    return rpc.call("eth_call", [{"to": to, "data": data}, hex(block)])


def v4_modliq(pub, pid, lo, hi):
    name = f"modliq-{pid[2:14]}"
    return get_logs(pub, name, PM, [T_V4_MODLIQ, pid], lo, hi, window=hi - lo + 1, workers=1, progress=False)


def amounts(L, tl, tu, s):
    sa, sb = 1.0001 ** (tl / 2), 1.0001 ** (tu / 2)
    if s <= sa:
        return L * (sb - sa) / (sa * sb), 0.0
    if s >= sb:
        return 0.0, L * (sb - sa)
    return L * (sb - s) / (s * sb), L * (s - sa)


def main():
    rpc = Rpc("CHAINSTACK_RPC_4663", chain_id=4663)
    pub = None
    V = read_json(RESULTS / "02-volume.json")
    head = V["pin"]["head"]
    eth = V["ethUsdAtHead"]
    rows = V["rows"]
    pick = rows[:N]
    named = {}
    for sym in NAMED:
        cand = [r for r in rows if r["symbol"] == sym]
        named[sym] = {"pools": len(cand), "volume30dUsdAllPools": round(sum(r["volume30dUsd"] for r in cand), 2),
                      "volume7dUsdAllPools": round(sum(r["volume7dUsd"] for r in cand), 2),
                      "best": (cand[0].get("pool") or cand[0].get("poolId")) if cand else None,
                      "rankOfBest": rows.index(cand[0]) + 1 if cand else None}
        if cand and cand[0] not in pick:
            pick.append(cand[0])
    out = []
    for r in pick:
        key = r.get("pool") or r["poolId"]
        stock, quote = r["stock"], r["quote"]
        sdec = int(call(rpc, stock, "0x313ce567", head), 16)
        qdec = 18 if quote == ETH else int(call(rpc, quote, "0x313ce567", head), 16)
        ssym = dec_string(call(rpc, stock, "0x95d89b41", head))
        sname = dec_string(call(rpc, stock, "0x06fdde03", head))
        c0 = r.get("token0") or r["currency0"]
        c1 = r.get("token1") or r["currency1"]
        d0, d1 = (sdec, qdec) if c0 == stock else (qdec, sdec)
        qusd = 1.0 if quote == USDG else eth
        rec = {"rankBy30dVolume": rows.index(r) + 1, "symbol": r["symbol"], "onchainSymbol": ssym, "name": sname,
               "venue": r["venue"], "pool": r.get("pool"), "poolId": r.get("poolId"), "token": stock,
               "quote": quote, "quoteSymbol": r["quoteSymbol"], "feePips": r["fee"],
               "feeBps": (r["fee"] / 100 if r["fee"] < 0x800000 else None),
               "dynamicFee": r["fee"] == 0x800000, "lastSwapFeePips": r.get("lastSwapFeePips"),
               "tickSpacing": r["tickSpacing"], "hooks": r.get("hooks"), "hookFlags": r.get("hookFlags"),
               "tokenDecimals": sdec, "quoteDecimals": qdec, "currency0": c0, "currency1": c1,
               "tokenSortsBeforeQuote": int(stock, 16) < int(quote, 16),
               "volume30dUsd": r["volume30dUsd"], "volume7dUsd": r["volume7dUsd"], "swaps30d": r["swaps30d"],
               "txs30d": r["txs30d"], "swaps7d": r["swaps7d"]}
        if r["venue"] == "uniswap-v3":
            s0 = words(call(rpc, key, "0x3850c7bd", head))
            sp, tick = int(s0[0], 16), sint(s0[1])
            b0 = int(call(rpc, c0, "0x70a08231" + "0" * 24 + key[2:], head), 16) / 10 ** d0
            b1 = int(call(rpc, c1, "0x70a08231" + "0" * 24 + key[2:], head), 16) / 10 ** d1
            amt0, amt1 = b0, b1
            rec["tvlMethod"] = "balanceOf(pool) of both tokens at the head"
        else:
            s0 = words(call(rpc, STATE_VIEW, "0xc815641c" + key[2:], head))
            sp, tick = int(s0[0], 16), sint(s0[1])
            Lhead = int(call(rpc, STATE_VIEW, "0xfa6793d5" + key[2:], head), 16)
            pub = pub or public_rpc_4663()
            logs = v4_modliq(pub, key, r["initBlock"], head)
            net = {}
            for l in logs:
                w = words(l["d"])
                tl, tu, dl = sint(w[0]), sint(w[1]), sint(w[2])
                net[(tl, tu)] = net.get((tl, tu), 0) + dl
            active = sum(L for (tl, tu), L in net.items() if tl <= tick < tu)
            s = sp / 2 ** 96
            a0 = a1 = 0.0
            for (tl, tu), L in net.items():
                if L > 0:
                    x, y = amounts(L, tl, tu, s)
                    a0 += x
                    a1 += y
            amt0, amt1 = a0 / 10 ** d0, a1 / 10 ** d1
            rec["tvlMethod"] = "ModifyLiquidity replay (net L per range) valued at the head sqrtPrice"
            rec["tvlCheck"] = {"modifyLiquidityLogs": len(logs), "ranges": sum(1 for v in net.values() if v > 0),
                               "activeLiquidityFromReplay": str(active), "stateViewLiquidityAtHead": str(Lhead),
                               "match": active == Lhead}
        p1per0 = (sp / 2 ** 96) ** 2 * 10 ** (d0 - d1)
        quote_per_stock = p1per0 if c0 == stock else 1 / p1per0
        stock_usd = quote_per_stock * qusd
        a_stock, a_quote = (amt0, amt1) if c0 == stock else (amt1, amt0)
        rec.update({"sqrtPriceX96AtHead": str(sp), "tickAtHead": tick, "stockPriceUsdAtHead": round(stock_usd, 4),
                    "stockAmount": a_stock, "quoteAmount": a_quote,
                    "tvlUsd": round(a_stock * stock_usd + a_quote * qusd, 2)})
        out.append(rec)
        print(f"#{rec['rankBy30dVolume']:<3} {rec['symbol']:6}/{rec['quoteSymbol']:4} {rec['venue']} {key[:12]} fee {rec['feePips']} ts {rec['tickSpacing']} "
              f"vol30 ${rec['volume30dUsd']:,.0f} vol7 ${rec['volume7dUsd']:,.0f} TVL ${rec['tvlUsd']:,.0f} px ${stock_usd:,.2f} "
              f"before={rec['tokenSortsBeforeQuote']} {rec.get('tvlCheck', {}).get('match', '')}")
    bysym = {}
    for r in rows:
        b = bysym.setdefault(r["symbol"], {"symbol": r["symbol"], "token": r["stock"], "pools": 0, "volume30dUsd": 0.0, "volume7dUsd": 0.0})
        b["pools"] += 1
        b["volume30dUsd"] += r["volume30dUsd"]
        b["volume7dUsd"] += r["volume7dUsd"]
    bysym = sorted(bysym.values(), key=lambda b: -b["volume30dUsd"])
    for b in bysym:
        b["volume30dUsd"] = round(b["volume30dUsd"], 2)
        b["volume7dUsd"] = round(b["volume7dUsd"], 2)
    res = {"pin": V["pin"], "ethUsdAtHead": eth, "top": out, "namedSymbols": named, "bySymbolTop30": bysym[:30],
           "rpcRequests": {"chainstack": rpc.n, "public": pub.n if pub else 0}}
    write_json(RESULTS / "04-top.json", res)
    print(json.dumps(named, indent=1))


if __name__ == "__main__":
    sys.exit(main())
