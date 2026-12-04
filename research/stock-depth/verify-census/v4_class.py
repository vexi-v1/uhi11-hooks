#!/usr/bin/env python3
"""Chain-based re-derivation of the buyer classes (own implementation of census RULES.json as written) plus
sandwich and fee checks. Read-only RPC from env UHI_RPC_4663, cached in ./cache.

Fetches: receipts of every candidate tx; eth_getLogs(pool, Swap) for each reverting swap's block; tx objects of the
reverting swap and of the swap immediately before the candidate in the same block (sandwich front leg test).
"""
import statistics
import sys
from collections import defaultdict
from decimal import Decimal

import vc

pl, pin = vc.pools()
P = {p["sym"]: p for p in pl}
cand = {(s, c["block"], c["logIndex"]): c for s, d in vc.load(vc.OUT / "v1-candidates.json")["pools"].items()
        for c in d["candidates"]}
rows = vc.load(vc.OUT / "v2-swaps.json")["rows"]
_r = [None]


def rpc():
    if _r[0] is None:
        _r[0] = vc.Rpc()
    return _r[0]


UR = {"0x8876789976decbfcbbbe364623c63652db8c0904", "0x204faca1764b154221e35c0d20abb3c525710498"}
PM = "0x8366a39cc670b4001a1121b8f6a443a643e40951"
SWAP_V4 = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"

rc = vc.cached(rpc, "receipts", sorted({r["tx"] for r in rows}), lambda h: ("eth_getTransactionReceipt", [h]), chunk=10)
# reverting swap logs
revlogs = {}
for sym, p in P.items():
    blocks = sorted({str(c["revBlock"]) for (s, _, _), c in cand.items() if s == sym and c["revBlock"] is not None})
    revlogs[sym] = vc.cached(rpc, f"swaplogs-{sym}", blocks, lambda b, p=p: ("eth_getLogs", [{
        "address": p["pool"], "topics": [vc.SWAP_V3], "fromBlock": hex(int(b)), "toBlock": hex(int(b))}]))
need_tx = set()
for r in rows:
    c = cand[(r["sym"], r["block"], r["logIndex"])]
    if c["revBlock"] is not None:
        rl = next(x for x in revlogs[r["sym"]][str(c["revBlock"])] if int(x["logIndex"], 16) == c["revLogIndex"])
        r["revTx"] = rl["transactionHash"]
        r["revLog"] = rl
        need_tx.add(rl["transactionHash"])
    if r["posInBlock"] > 0:
        L = sorted(revlogs[r["sym"]][str(r["block"])], key=lambda x: int(x["logIndex"], 16))
        prev = L[r["posInBlock"] - 1]
        r["prevTx"] = prev["transactionHash"]
        r["prevLog"] = prev
        need_tx.add(prev["transactionHash"])
txo = vc.cached(rpc, "txs", sorted(need_tx), lambda h: ("eth_getTransactionByHash", [h]))
print("requests", _r[0].n if _r[0] else 0, file=sys.stderr)


def a(t):
    return "0x" + t[-40:]


for r in rows:
    p = P[r["sym"]]
    R = rc[r["tx"]]
    r["from"], r["to"] = R["from"].lower(), (R["to"] or "").lower()
    emit = {x["address"].lower() for x in R["logs"] if x["topics"] and x["topics"][0] == vc.SWAP_V3}
    net_from, sold, usdg_in, stock_out = 0, 0, 0, 0
    for x in R["logs"]:
        t = x["topics"]
        if not t or t[0] != vc.TRANSFER or len(t) != 3:
            continue
        src, dst, v = a(t[1]), a(t[2]), int(x["data"], 16)
        if x["address"].lower() == p["token"]:
            net_from += (v if dst == r["from"] else 0) - (v if src == r["from"] else 0)
            if dst in emit or dst == PM:
                sold += v
            if src == p["pool"]:
                stock_out += v
            if dst == p["pool"]:
                stock_out -= v
        if x["address"].lower() == p["quote"]:
            usdg_in += (v if dst == p["pool"] else 0) - (v if src == p["pool"] else 0)
    n_pool_swaps = sum(1 for x in R["logs"] if x["address"].lower() == p["pool"] and x["topics"][0] == vc.SWAP_V3)
    n_lp = sum(1 for x in R["logs"] if x["address"].lower() == p["pool"] and x["topics"][0] != vc.SWAP_V3)
    S_raw = -int(r["a0"] if p["stock0"] else r["a1"])
    Q_raw = int(r["a1"] if p["stock0"] else r["a0"])
    r["transferMatches"] = (n_pool_swaps == 1 and n_lp == 0 and usdg_in == Q_raw and stock_out == S_raw) if n_pool_swaps == 1 and n_lp == 0 else None
    r["stockToFrom"] = net_from / S_raw
    r["soldInTx"] = sold > 0
    # self round trip, as defined in the census addendum
    srt = False
    if "revTx" in r:
        rt = txo[r["revTx"]]
        mine = {r["swapSender"], r["recipient"], r["to"]} - UR
        rl = r["revLog"]
        theirs = {a(rl["topics"][1]), a(rl["topics"][2]), (rt["to"] or "").lower()} - UR
        srt = r["revTx"] == r["tx"] or rt["from"].lower() == r["from"] or bool(mine & theirs)
        r["revFrom"] = rt["from"].lower()
    r["selfRT"] = srt
    # sandwich victim test: the swap right before the candidate in the same block is a stock buy by X != candidate
    # signer, and the first reverting swap is signed by X.
    r["sandwichVictim"] = False
    if "prevTx" in r and "revFrom" in r:
        pv = txo[r["prevTx"]]
        w0 = vc.s256(r["prevLog"]["data"][2:66]), vc.s256(r["prevLog"]["data"][66:130])
        prev_buy = (w0[1] > 0) if p["stock0"] else (w0[0] > 0)
        r["sandwichVictim"] = prev_buy and pv["from"].lower() == r["revFrom"] and pv["from"].lower() != r["from"]
    # fee check: if no tick crossed (post liquidity == pre liquidity unknown) use the post-liquidity, compare the
    # theoretical net input for a single-range move with Q*(1-fee)
    L = int(r["liqPost"])
    s0, s1 = int(r["preSqrt"]), int(r["postSqrt"])
    if p["stock0"]:  # pay token1
        net_th = Decimal(L) * Decimal(s1 - s0) / Decimal(2 ** 96)
    else:  # pay token0
        net_th = Decimal(L) * Decimal(s0 - s1) * Decimal(2 ** 96) / (Decimal(s0) * Decimal(s1))
    r["netVsLiqMath"] = float(Decimal(Q_raw) * (1 - p["fee"]) / net_th - 1) if net_th > 0 else None

by_to = defaultdict(set)
for r in rows:
    by_to[r["to"]].add(r["from"])
for r in rows:
    r["real"] = len(by_to[r["to"]]) >= 5 and r["stockToFrom"] >= 0.9


def summ(rs):
    if not rs:
        return {"count": 0}
    return {"count": len(rs), "notional": round(float(sum(Decimal(x["Q"]) for x in rs)), 2),
            "impact": round(float(sum(Decimal(x["impact"]) for x in rs)), 2),
            "medBp": round(statistics.median(x["impactBp"] for x in rs), 2)}


rev = [r for r in rows if r["reverted"]]
liq = [r["netVsLiqMath"] for r in rows if r["netVsLiqMath"] is not None]
out = {
    "realBuyer": summ([r for r in rows if r["real"]]),
    "realBuyerReverted": sum(r["real"] and r["reverted"] for r in rows),
    "realBuyerGE10k": summ([r for r in rows if r["real"] and Decimal(r["Q"]) >= 10000]),
    "clearArb": summ([r for r in rows if r["soldInTx"]]),
    "undetermined": summ([r for r in rows if not r["real"] and not r["soldInTx"]]),
    "holdersUpper": summ([r for r in rows if not r["selfRT"] and not r["soldInTx"]]),
    "selfRoundTripReverted": sum(r["selfRT"] for r in rev),
    "revertedByOthers": sum(not r["selfRT"] for r in rev),
    "revertedWithin2s": sum(r["revDt"] <= 2 for r in rev),
    "sandwichVictims": summ([r for r in rows if r["sandwichVictim"]]),
    "transferCheck": {"checked": sum(r["transferMatches"] is not None for r in rows),
                      "mismatch": sum(r["transferMatches"] is False for r in rows)},
    "impactOverMoveMedian": statistics.median(
        float(Decimal(r["impact"]) / Decimal(r["Q"]) * 10000) / r["moveBp"] for r in rows),
    "feeLiqCheck": {"n": len(liq), "absDevLt1e-6": sum(abs(x) < 1e-6 for x in liq),
                    "median": statistics.median(liq), "min": min(liq), "max": max(liq)},
}
vc.save(vc.OUT / "v4-class.json", out, indent=1)
vc.save(vc.OUT / "v4-rows.json.gz", [{k: v for k, v in r.items() if k not in ("revLog", "prevLog")} for r in rows])
import json
print(json.dumps(out, indent=1))
