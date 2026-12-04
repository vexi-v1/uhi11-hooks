#!/usr/bin/env python3
"""Verifier: recompute sample days and pool facts from raw chain data (read-only JSON-RPC, no transaction).

Endpoints come from the environment only (CHAINSTACK_RPC_1 Ethereum, CHAINSTACK_RPC_4663 Robinhood Chain);
URLs are never printed or written. Errors are reported without the URL.

Checks:
 A. Pools: code present, token0/token1/fee/factory, factory.getPool round trip (ETH candidates, stock pools).
 B. Day boundaries from headers (opening, bid, decision and neighbours) on sample days.
 C. slot0 at the opening, bid and decision blocks against the cached path.
 D. Knock-out days: raw eth_getLogs over (bid, knock-out block], the first Swap whose tick is beyond the cap edge,
    against the builder's capSwapBlock; the receipt of that transaction decoded independently.
 E. Volume recount of one full UTC day for the selected 0.05% pool and the 0.01% runner-up from raw logs.
Usage (repo root, env loaded): python3 research/floor-curator/check/chain.py -> check/out/chain.json
"""
import csv
import gzip
import json
import math
import os
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
FC = HERE.parent
RES = FC.parent
OUT = HERE / "out"
OUT.mkdir(exist_ok=True)
SWAP_V3 = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
V3F = "0x1f98431c8ad98523631ae4a59f267346ea31f984"
CALLS = {"rpc": 0}


class RpcError(Exception):
    pass


def rpc(chain, method, params):
    url = os.environ[f"CHAINSTACK_RPC_{chain}"]
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    for attempt in range(6):
        try:
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", "User-Agent": "rpc-check"})
            with urllib.request.urlopen(req, timeout=120) as r:
                j = json.loads(r.read())
            CALLS["rpc"] += 1
            if "error" in j:
                raise RpcError(f"{method}: {j['error'].get('message', '')[:200]}")
            return j["result"]
        except RpcError:
            raise
        except Exception as e:  # never echo the URL
            last = type(e).__name__ + (f" {getattr(e, 'code', '')}" if hasattr(e, "code") else "")
            time.sleep(1.5 * (attempt + 1))
    raise RpcError(f"{method}: transport failure ({last})")


def call(chain, to, data, block):
    return rpc(chain, "eth_call", [{"to": to, "data": data}, hex(block) if isinstance(block, int) else block])


def word(h, i):
    return int(h[2 + 64 * i: 2 + 64 * (i + 1)], 16)


def sword(h, i, bits=256):
    v = word(h, i) & ((1 << bits) - 1)
    return v - (1 << bits) if v >> (bits - 1) else v


def addr(h, i=0):
    return "0x" + h[2 + 64 * i + 24: 2 + 64 * (i + 1)]


def decode_swap(data):
    return {"amount0": sword(data, 0), "amount1": sword(data, 1), "sqrtPriceX96": word(data, 2), "liquidity": word(data, 3), "tick": sword(data, 4, 24)}


def ts(chain, b):
    return int(rpc(chain, "eth_getBlockByNumber", [hex(b), False])["timestamp"], 16)


def logs(chain, address, a, b, window):
    out = []
    x = a
    while x <= b:
        y = min(b, x + window - 1)
        try:
            r = rpc(chain, "eth_getLogs", [{"address": address, "topics": [SWAP_V3], "fromBlock": hex(x), "toBlock": hex(y)}])
        except RpcError as e:
            if window > 500 and ("range" in str(e).lower() or "limit" in str(e).lower() or "transport" in str(e).lower()):
                window //= 4
                continue
            raise
        out += r
        x = y + 1
    return out


def jload(p):
    p = Path(p)
    if p.suffix == ".gz":
        with gzip.open(p, "rt") as f:
            return json.load(f)
    return json.loads(p.read_text())


def last_row(rows, block):
    lo, hi = 0, len(rows) - 1
    while lo < hi:
        m = (lo + hi + 1) // 2
        if rows[m][0] <= block:
            lo = m
        else:
            hi = m - 1
    return rows[lo]


def range_edges(open_tick, base0):
    if base0:
        c = math.ceil(open_tick / 10) * 10
        return c + 200, c + 690
    c = math.ceil(-open_tick / 10) * 10
    return -(c + 690), -(c + 200)


def beyond_cap(t, lo, hi, base0):
    return t >= hi if base0 else t < lo


def main():
    rep = {"pools": {}, "boundaries": [], "slot0": [], "knockOuts": [], "volumeDay": {}}
    terms = {(r["asset"], r["date"]): r for r in csv.DictReader(open(FC / "results/terms.csv"))}
    pools = jload(RES / "stock-replay/results/01-pools.json")
    # ---------------- A. pools
    for name, a, fee in (("ETH v3 0.05%", "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640", 500), ("ETH v3 0.01%", "0xe0554a476a092703abdb3ef35c80e0d76d32939f", 100),
                         ("ETH v3 0.3%", "0x8ad599c3a0ff1de082011efddc58f1908eb6e6d8", 3000), ("ETH v3 1%", "0x7bea39867e4169dbe237d55c8242a8f2fcdcc387", 10000)):
        code = rpc(1, "eth_getCode", [a, "latest"])
        t0, t1 = addr(call(1, a, "0x0dfe1681", "latest")), addr(call(1, a, "0xd21220a7", "latest"))
        f = word(call(1, a, "0xddca3f43", "latest"), 0)
        fac = addr(call(1, a, "0xc45a0155", "latest"))
        gp = addr(call(1, V3F, "0x1698ee82" + USDC[2:].rjust(64, "0") + WETH[2:].rjust(64, "0") + hex(fee)[2:].rjust(64, "0"), "latest"))
        rep["pools"][name] = {"address": a, "codeBytes": (len(code) - 2) // 2, "token0IsUSDC": t0 == USDC, "token1IsWETH": t1 == WETH,
                              "fee": f, "factoryIsV3": fac == V3F, "factoryGetPoolRoundTrip": gp == a}
    for sym in ("NVDA", "SPCX", "ANT", "QQQ"):
        a = pools[sym]["pool"]
        code = rpc(4663, "eth_getCode", [a, "latest"])
        t0, t1 = addr(call(4663, a, "0x0dfe1681", "latest")), addr(call(4663, a, "0xd21220a7", "latest"))
        f = word(call(4663, a, "0xddca3f43", "latest"), 0)
        dec0 = word(call(4663, t0, "0x313ce567", "latest"), 0)
        dec1 = word(call(4663, t1, "0x313ce567", "latest"), 0)
        rep["pools"][sym] = {"address": a, "codeBytes": (len(code) - 2) // 2, "token0": t0, "token1": t1, "decimals": [dec0, dec1], "fee": f,
                             "builderBase0": pools[sym]["base0"], "stockIsToken0_byDecimals18": dec0 == 18 and dec1 == 6}
    print("A pools", json.dumps(rep["pools"], indent=0)[:3000])
    # ---------------- sample days
    samples = [("ETH", "2026-09-11"), ("ETH", "2026-10-29"), ("ETH", "2026-10-31"), ("ETH", "2026-11-15"), ("ETH", "2026-10-30"), ("ETH", "2026-11-26"),
               ("NVDA", "2026-11-23"), ("SPCX", "2026-08-04"), ("SPCX", "2026-10-20"), ("QQQ", "2026-11-09"), ("NVDA", "2026-10-15")]
    paths = {"ETH": (jload(FC / "cache/eth/swaps-ETH.json.gz"), jload(FC / "cache/eth/days-ETH.json"), 1, "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640", False)}
    sdays = jload(RES / "stock-replay/results/01-days.json")
    for sym in ("NVDA", "SPCX", "QQQ"):
        paths[sym] = (jload(RES / f"stock-replay/cache/swaps-{sym}.json.gz"), sdays, 4663, pools[sym]["pool"], pools[sym]["base0"])
    for sym, day in samples:
        rows, days, chain, pool, base0 = paths[sym]
        d = days[day]
        m = d["midnightTs"]
        # B. boundaries
        tb = {k: ts(chain, b) for k, b in (("open", d["opening"]), ("open+1", d["opening"] + 1), ("bid-1", d["bid"] - 1), ("bid", d["bid"]),
                                             ("dec", d["decision"]), ("dec+1", d["decision"] + 1))}
        ok = tb["open"] < m <= tb["open+1"] and tb["bid-1"] < m + 7140 <= tb["bid"] and tb["dec"] < m + 86340 <= tb["dec+1"] and tb["bid"] == d["bidTs"]
        rep["boundaries"].append({"asset": sym, "day": day, "ok": ok, "bidTs": tb["bid"], "bidMinusTarget": tb["bid"] - (m + 7140)})
        # C. slot0
        for k in ("opening", "bid", "decision"):
            s = call(chain, pool, "0x3850c7bd", d[k])
            sq, tk = word(s, 0), sword(s, 1, 24)
            r = last_row(rows, d[k])
            rep["slot0"].append({"asset": sym, "day": day, "at": k, "block": d[k], "sqrtEqual": str(sq) == str(r[3]), "tickEqual": tk == int(r[2])})
        # D. knock-out by raw logs
        t = terms[(sym, day)]
        sq_open = word(call(chain, pool, "0x3850c7bd", d["opening"]), 0)
        open_tick = sword(call(chain, pool, "0x3850c7bd", d["opening"]), 1, 24)
        lo, hi = range_edges(open_tick, base0)
        # price relative to open at the decision block, from slot0 (raw), stock price in quote
        sq_dec = word(call(chain, pool, "0x3850c7bd", d["decision"]), 0)
        rel = (sq_dec / sq_open) ** 2
        pd = rel if base0 else 1 / rel
        k1 = (1.0001 ** lo if base0 else 1 / 1.0001 ** hi) / ((sq_open / 2 ** 96) ** 2 if base0 else 1 / (sq_open / 2 ** 96) ** 2)
        entry = {"asset": sym, "day": day, "builderOutcome": t["outcome"], "builderCapSwapBlock": t["capSwapBlock"] or None,
                 "pdRawSlot0": pd, "pdBuilder": float(t["decisionPrice"]) if t["decisionPrice"] else None,
                 "strikeRaw": k1, "strikeBuilder": float(t["strike"]), "edges": [lo, hi]}
        if t["outcome"] in ("knockOut", "exercise", "lapse"):
            end = int(t["capSwapBlock"]) if t["capSwapBlock"] else d["decision"]
            win = 2000 if chain == 1 else 100000
            lg = logs(chain, pool, d["bid"] + 1, end, win)
            first = None
            for l in lg:
                sw = decode_swap(l["data"])
                if beyond_cap(sw["tick"], lo, hi, base0):
                    first = l
                    break
            entry["rawSwapsScanned"] = len(lg)
            entry["rawFirstCapBlock"] = int(first["blockNumber"], 16) if first else None
            if first:
                rc = rpc(chain, "eth_getTransactionReceipt", [first["transactionHash"]])
                lgr = [x for x in rc["logs"] if x["logIndex"] == first["logIndex"]][0]
                sw = decode_swap(lgr["data"])
                entry["receipt"] = {"status": int(rc["status"], 16), "tick": sw["tick"], "beyondCap": beyond_cap(sw["tick"], lo, hi, base0),
                                    "logAddressIsPool": lgr["address"].lower() == pool}
            entry["koMatches"] = (str(entry["rawFirstCapBlock"]) if entry["rawFirstCapBlock"] else None) == (t["capSwapBlock"] or None)
        rep["knockOuts"].append(entry)
        print("day", sym, day, rep["boundaries"][-1]["ok"], [x["sqrtEqual"] for x in rep["slot0"][-3:]], {k: entry.get(k) for k in ("builderOutcome", "builderCapSwapBlock", "rawFirstCapBlock", "koMatches", "rawSwapsScanned")},
              f"pd raw {pd:.6f} vs builder {entry['pdBuilder']}", f"K1 raw {k1:.6f} vs {entry['strikeBuilder']:.6f}", entry.get("receipt"))
        sys.stdout.flush()
    # ---------------- E. one-day volume recount from raw logs: 2026-11-15
    d = paths["ETH"][1]["2026-11-15"]
    a, b = d["opening"] + 1, d["nextOpening"]
    rows = paths["ETH"][0]
    for name, pool in (("v3 0.05%", "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"), ("v3 0.01%", "0xe0554a476a092703abdb3ef35c80e0d76d32939f")):
        lg = logs(1, pool, a, b, 1000)
        vol = sum(abs(decode_swap(l["data"])["amount0"]) for l in lg) / 1e6
        cached = sum(1 for r in rows if a <= r[0] <= b) if name == "v3 0.05%" else None
        rep["volumeDay"][name] = {"day": "2026-11-15", "blocks": [a, b], "rawSwaps": len(lg), "rawUSDC": vol, "cachedPathSwaps": cached}
        print("E", name, rep["volumeDay"][name])
    rep["rpcCalls"] = CALLS["rpc"]
    (OUT / "chain.json").write_text(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
