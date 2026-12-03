#!/usr/bin/env python3
"""Step 5 (comparison only): trailing 30-day / 7-day USD volume of four BNB Chain tokenised-stock pools (bStocks,
PancakeSwap v3, quoted in USDT), via CHAINSTACK_RPC_56 eth_getLogs in 10,000-block windows (its range cap).

The four pools are the ones pre-selected in the 2026-11-18 evidence (venues/ and bnbrebuild/: NVDAB, TSLAB, GOOGLB,
QQQB against USDT); this is NOT a full ranking of every bStocks pool on BNB Chain.
Volume of one swap = |USDT amount| x $1.00 (USDT treated as $1). PancakeSwap v3 Swap event:
Swap(address,address,int256,int256,uint160,uint128,int24,uint128,uint128).
Writes results/05-bnb.json.
"""
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from common import *  # noqa: F401,F403

POOLS = ["0x8fb4243b553ac29ba088acf00b9b7da24bd6690c", "0xb0f5e5400e8f0f7c242f2b7740c004f020579c41",
         "0x89001d846f7ca36ee089f73eefc25657e1798144", "0x7c84f9943ec82cf2233c97a7ee417f18bd2ec295"]
USDT = "0x55d398326f99059ff775485246999027b3197955"
T_PCS_SWAP = "0x19b47279256b2a23a1665c810c8d55a1758940ee09377d4f8d26497a3577dc83"


def main():
    rpc = Rpc("CHAINSTACK_RPC_56", chain_id=56)
    pin_f = RESULTS / "05-bnb-pin.json"
    ts = lambda n: int(rpc.call("eth_getBlockByNumber", [hex(n), False])["timestamp"], 16)  # noqa: E731

    def at_or_after(t, lo, hi):
        while lo < hi:
            m = (lo + hi) // 2
            lo, hi = (m + 1, hi) if ts(m) < t else (lo, m)
        return lo

    if pin_f.exists():
        pin = read_json(pin_f)
    else:
        head = int(rpc.call("eth_blockNumber", []), 16) - 100
        hts = ts(head)
        pin = {"chainId": 56, "head": head, "headTs": hts, "headUtc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(hts)),
               "block30d": at_or_after(hts - 30 * 86400, head - 30 * 86400 * 4, head),
               "block7d": at_or_after(hts - 7 * 86400, head - 7 * 86400 * 4, head)}
        write_json(pin_f, pin)
    head, b30, b7 = pin["head"], pin["block30d"], pin["block7d"]
    meta = {}
    for p in POOLS:
        t0 = addr(rpc.call("eth_call", [{"to": p, "data": "0x0dfe1681"}, hex(head)]))
        t1 = addr(rpc.call("eth_call", [{"to": p, "data": "0xd21220a7"}, hex(head)]))
        fee = int(rpc.call("eth_call", [{"to": p, "data": "0xddca3f43"}, hex(head)]), 16)
        stock = t1 if t0 == USDT else t0
        meta[p] = {"pool": p, "token0": t0, "token1": t1, "stock": stock, "feePips": fee,
                   "symbol": dec_string(rpc.call("eth_call", [{"to": stock, "data": "0x95d89b41"}, hex(head)])),
                   "name": dec_string(rpc.call("eth_call", [{"to": stock, "data": "0x06fdde03"}, hex(head)])),
                   "stockDecimals": int(rpc.call("eth_call", [{"to": stock, "data": "0x313ce567"}, hex(head)]), 16),
                   "usdtDecimals": int(rpc.call("eth_call", [{"to": USDT, "data": "0x313ce567"}, hex(head)]), 16)}
    spans = [(a, min(head, a + 9_999)) for a in range(b30, head + 1, 10_000)]
    # the 7-day boundary is applied per log (exact), not per window
    with ThreadPoolExecutor(8) as ex:
        pages = list(ex.map(lambda sp: get_logs_window(rpc, f"bnb-swaps-{b30}-{head}", POOLS, [T_PCS_SWAP], sp[0], sp[1]), spans))
    tot = {p: {"volume30dUsd": 0.0, "volume7dUsd": 0.0, "swaps30d": 0, "swaps7d": 0} for p in POOLS}
    for page in pages:
        for l in page:
            m = meta[l["a"]]
            w = words(l["d"])
            usdt = abs(sint(w[0] if m["token0"] == USDT else w[1])) / 10 ** m["usdtDecimals"]
            t = tot[l["a"]]
            t["volume30dUsd"] += usdt
            t["swaps30d"] += 1
            if l["b"] >= b7:
                t["volume7dUsd"] += usdt
                t["swaps7d"] += 1
    rows = sorted(({**meta[p], **{k: (round(v, 2) if isinstance(v, float) else v) for k, v in tot[p].items()}} for p in POOLS),
                  key=lambda r: -r["volume30dUsd"])
    write_json(RESULTS / "05-bnb.json", {"pin": pin, "scope": __doc__.strip().split("\n\n")[1], "rows": rows,
                                         "rpcRequests": rpc.n, "rpcRetries": rpc.errors})
    for r in rows:
        print(f"{r['symbol']:8} fee {r['feePips']} 30d ${r['volume30dUsd']:,.0f} 7d ${r['volume7dUsd']:,.0f} swaps {r['swaps30d']}")
    print("requests", rpc.n)


if __name__ == "__main__":
    sys.exit(main())
