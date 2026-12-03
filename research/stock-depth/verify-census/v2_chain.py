#!/usr/bin/env python3
"""Chain check of every candidate (read-only RPC from env UHI_RPC_4663; cached in ./cache, rerun = 0 requests).

For each >= 20 bp candidate from v1: eth_getLogs(pool, Swap) for its block -> the Swap at its logIndex must exist and
carry the path's post sqrtPrice; the Swap amounts give Q (USDG in, gross of fee) and S (stock out).
Pre-swap state proven from chain, not from the path: if the previous path row is in an earlier block, the candidate must
be the first Swap of the pool in its block and slot0() at block-1 (eth_call) must equal the path's pre sqrtPrice; else
the preceding Swap log in the block must be at the path's previous logIndex with the same sqrtPrice.
Impact (Decimal) = Q * (1 - fee) - S * P_pre. Output results/v2-swaps.json.
"""
import sys
from decimal import Decimal

import vc

pl, pin = vc.pools()
cand = vc.load(vc.OUT / "v1-candidates.json")["pools"]
_r = [None]


def rpc():
    if _r[0] is None:
        _r[0] = vc.Rpc()
    return _r[0]


rows, problems = [], []
for p in pl:
    cs = cand[p["sym"]]["candidates"]
    blocks = sorted({str(c["block"]) for c in cs})
    logs = vc.cached(rpc, f"swaplogs-{p['sym']}", blocks, lambda b: ("eth_getLogs", [{
        "address": p["pool"], "topics": [vc.SWAP_V3], "fromBlock": hex(int(b)), "toBlock": hex(int(b))}]))
    pre_keys = sorted({str(c["block"] - 1) for c in cs if c["preBlock"] < c["block"]})
    s0 = vc.cached(rpc, f"slot0-{p['sym']}", pre_keys, lambda b: ("eth_call", [
        {"to": p["pool"], "data": "0x3850c7bd"}, hex(int(b))]))
    for c in cs:
        L = sorted(logs[str(c["block"])], key=lambda x: int(x["logIndex"], 16))
        idx = [int(x["logIndex"], 16) for x in L]
        if c["logIndex"] not in idx:
            problems.append((p["sym"], c["block"], c["logIndex"], "log missing"))
            continue
        k = idx.index(c["logIndex"])
        lg = L[k]
        a0, a1 = vc.s256(vc.word(lg["data"], 0)), vc.s256(vc.word(lg["data"], 1))
        sq, liq, tick = int(vc.word(lg["data"], 2), 16), int(vc.word(lg["data"], 3), 16), vc.s256(vc.word(lg["data"], 4))
        if str(sq) != c["post"]:
            problems.append((p["sym"], c["block"], c["logIndex"], "post sqrt mismatch"))
        if c["preBlock"] < c["block"]:
            if k != 0:
                problems.append((p["sym"], c["block"], c["logIndex"], "path skips an earlier swap in block"))
            chain_pre = int(vc.word(s0[str(c["block"] - 1)], 0), 16)
            pre_src = "slot0@block-1"
        else:
            prev = L[k - 1] if k > 0 else None
            if prev is None or int(prev["logIndex"], 16) != c["preLogIndex"]:
                problems.append((p["sym"], c["block"], c["logIndex"], "prev log index mismatch"))
            chain_pre = int(vc.word(prev["data"], 2), 16) if prev else None
            pre_src = "prevSwapLog"
        if str(chain_pre) != c["pre"]:
            problems.append((p["sym"], c["block"], c["logIndex"], f"pre sqrt mismatch ({pre_src})"))
        stock_raw, q_raw = (a0, a1) if p["stock0"] else (a1, a0)
        if not (q_raw > 0 and stock_raw < 0):
            problems.append((p["sym"], c["block"], c["logIndex"], "not a stock buy"))
            continue
        Q = Decimal(q_raw) / Decimal(10) ** p["qdec"]
        S = Decimal(-stock_raw) / Decimal(10) ** p["sdec"]
        P0 = vc.price(chain_pre, p["stock0"], p["sdec"], p["qdec"])
        imp = Q * (1 - p["fee"]) - S * P0
        rows.append({"sym": p["sym"], "block": c["block"], "logIndex": c["logIndex"], "ts": c["ts"],
                     "tx": lg["transactionHash"], "swapSender": "0x" + lg["topics"][1][-40:],
                     "recipient": "0x" + lg["topics"][2][-40:], "Q": str(Q), "S": str(S), "P0": str(P0),
                     "impact": str(imp), "impactBp": float(imp / Q * 10000), "moveBp": c["moveBp"],
                     "reverted": c["reverted"], "revDt": c["revDt"], "preSrc": pre_src,
                     "a0": str(a0), "a1": str(a1), "preSqrt": str(chain_pre), "postSqrt": str(sq), "liqPost": str(liq),
                     "tick": tick, "nSwapsInBlock": len(L), "posInBlock": k})
    print(p["sym"], len(cs), "requests so far", _r[0].n if _r[0] else 0, file=sys.stderr)
vc.save(vc.OUT / "v2-swaps.json", {"problems": problems, "rows": rows})
print("problems", len(problems), problems[:10], file=sys.stderr)
