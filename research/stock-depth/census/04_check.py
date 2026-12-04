#!/usr/bin/env python3
"""Step 4 (offline): independent recomputation of one pool's total impact cost (default QQQ).

Independent of step 3 in inputs and code path:
- amounts from the receipts' ERC-20 Transfer logs to/from the pool between the pool's previous event (any kind) in
  the tx and the candidate Swap (not the Swap event's amount0/amount1);
- pre-swap price from archive eth_call slot0() at block-1 when the block's getLogs answer has no earlier Swap of the
  pool, else from the preceding Swap event of the same block (not the cached path used in steps 1 and 3);
- Decimal arithmetic (60 digits).
Output: results/04-check-<SYM>.json. Fails (exit 1) if any swap differs by >= 0.01 USD.
"""
import json
import sys
from decimal import Decimal, getcontext

import cc

getcontext().prec = 60
SYM = sys.argv[1] if len(sys.argv) > 1 else "QQQ"
p = next(x for x in cc.POOLS if x["symbol"] == SYM)
pool = p["pool"]
logs = cc.read_json(cc.CACHE / f"logs-{SYM}.json.gz")
rcpt = cc.read_json(cc.CACHE / "receipts.json.gz")
slot0 = cc.read_json(cc.CACHE / f"slot0-{SYM}.json.gz")
cands = cc.read_json(cc.RESULTS / "01-candidates.json")["pools"][SYM]["candidates"]
primary = {(b["block"], b["logIndex"]): b for b in
           [r for r in __import__("csv").DictReader(open(cc.RESULTS / "03-buys.csv")) if r["symbol"] == SYM]}
primary = {(int(k[0]), int(k[1])): float(v["impactUsd"]) for k, v in primary.items()}
Q96 = Decimal(2) ** 96
FEE = Decimal("0.0005")


def price(sqrt):
    x = (Decimal(sqrt) / Q96) ** 2  # token1 per token0 raw
    scale = Decimal(10) ** (p["dec"] - p["qdec"])
    return x * scale if p["base0"] else scale / x


def topic_addr(t):
    return "0x" + t[-40:]


tot_new = Decimal(0)
tot_primary = 0.0
rows, maxdiff, srcs = [], 0.0, {"slot0": 0, "prevSwapSameBlock": 0}
for c in cands:
    blk, li = c["block"], c["logIndex"]
    blogs = sorted(logs[str(blk)], key=lambda x: int(x["logIndex"], 16))
    me = next(x for x in blogs if int(x["logIndex"], 16) == li)
    earlier = [x for x in blogs if int(x["logIndex"], 16) < li]
    if earlier:
        pre_sqrt = int(cc.words(earlier[-1]["data"])[2], 16)
        srcs["prevSwapSameBlock"] += 1
    else:
        pre_sqrt = int(cc.words(slot0[str(blk - 1)])[0], 16)
        srcs["slot0"] += 1
    r = rcpt[me["transactionHash"]]
    tx_logs = sorted(r["logs"], key=lambda x: int(x["logIndex"], 16))
    # boundary = the pool's previous event of any kind in the tx (Swap, Burn, Collect, Mint), so that Collect/Burn
    # payouts of LP-management txs are not attributed to this swap
    prev_swap = max([int(x["logIndex"], 16) for x in tx_logs if x["address"].lower() == pool
                     and int(x["logIndex"], 16) < li] or [-1])
    usdg_in = stock_out = 0
    for x in tx_logs:
        k = int(x["logIndex"], 16)
        if not (prev_swap < k < li) or not x["topics"] or x["topics"][0] != cc.T_TRANSFER or len(x["topics"]) != 3:
            continue
        a, src, dst, v = x["address"].lower(), topic_addr(x["topics"][1]), topic_addr(x["topics"][2]), int(x["data"], 16)
        if a == cc.USDG and dst == pool:
            usdg_in += v
        if a == p["token"] and src == pool:
            stock_out += v
    Q = Decimal(usdg_in) / Decimal(10) ** p["qdec"]
    S = Decimal(stock_out) / Decimal(10) ** p["dec"]
    imp = Q * (1 - FEE) - S * price(pre_sqrt)
    prim = primary[(blk, li)]
    d = abs(float(imp) - prim)
    maxdiff = max(maxdiff, d)
    tot_new += imp
    tot_primary += prim
    rows.append({"block": blk, "logIndex": li, "impactUsdCheck": float(imp), "impactUsdPrimary": prim, "absDiff": d})

out = {"pool": SYM, "swaps": len(rows), "preSwapPriceSource": srcs,
       "totalImpactUsdCheck": float(round(tot_new, 6)), "totalImpactUsdPrimary": round(tot_primary, 6),
       "totalAbsDiffUsd": abs(float(tot_new) - tot_primary), "maxPerSwapAbsDiffUsd": maxdiff,
       "pass": maxdiff < 0.01, "rows": rows}
cc.write_json(cc.RESULTS / f"04-check-{SYM}.json", out, indent=1)
print(json.dumps({k: v for k, v in out.items() if k != "rows"}))
sys.exit(0 if out["pass"] else 1)
