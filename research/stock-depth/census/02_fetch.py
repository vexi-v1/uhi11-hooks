#!/usr/bin/env python3
"""Step 2: fetch, for every candidate, the pool's Swap logs in its block (amounts, tx hash), the tx receipt
(from, to, all logs) and, for the independent check, slot0 at block-1. Read-only JSON-RPC via UHI_RPC_4663.
Cached under ./cache (cache/logs-<SYM>.json.gz, cache/receipts.json.gz, cache/slot0.json.gz); a rerun makes 0 requests.
"""
import sys

import cc

CHECK_POOL = sys.argv[1] if len(sys.argv) > 1 else "QQQ"
cands = cc.read_json(cc.RESULTS / "01-candidates.json")["pools"]
rpc = None


def get_rpc():
    global rpc
    if rpc is None:
        rpc = cc.Rpc()
    return rpc


class Lazy:
    def batch(self, calls):
        return get_rpc().batch(calls)


lazy = Lazy()
hashes = set()
for p in cc.POOLS:
    sym = p["symbol"]
    blocks = sorted({str(c["block"]) for c in cands[sym]["candidates"]})
    logs = cc.cached_batch(lazy, f"logs-{sym}", blocks, lambda b: ("eth_getLogs", [{
        "address": p["pool"], "topics": [cc.T_V3_SWAP], "fromBlock": hex(int(b)), "toBlock": hex(int(b))}]))
    for c in cands[sym]["candidates"]:
        for lg in logs[str(c["block"])]:
            if int(lg["logIndex"], 16) == c["logIndex"]:
                hashes.add(lg["transactionHash"])
    print(sym, len(blocks), "blocks", file=sys.stderr)
# blocks of the first reverting swap (post-hoc addition, see RULES.json addendum): who sold the move back
for p in cc.POOLS:
    sym = p["symbol"]
    rb = sorted({str(c["revBlock"]) for c in cands[sym]["candidates"] if c["revBlock"] is not None})
    cc.cached_batch(lazy, f"logs-{sym}", rb, lambda b: ("eth_getLogs", [{
        "address": p["pool"], "topics": [cc.T_V3_SWAP], "fromBlock": hex(int(b)), "toBlock": hex(int(b))}]))
revh = set()
for p in cc.POOLS:
    logs = cc.read_json(cc.CACHE / f"logs-{p['symbol']}.json.gz")
    for c in cands[p["symbol"]]["candidates"]:
        if c["revBlock"] is not None:
            for lg in logs[str(c["revBlock"])]:
                if int(lg["logIndex"], 16) == c["revLogIndex"]:
                    revh.add(lg["transactionHash"])
cc.cached_batch(lazy, "revtx", sorted(revh), lambda h: ("eth_getTransactionByHash", [h]))
print("reverting txs", len(revh), file=sys.stderr)
rc = cc.cached_batch(lazy, "receipts", sorted(hashes), lambda h: ("eth_getTransactionReceipt", [h]), chunk=10)
print("receipts", len(hashes), file=sys.stderr)

# independent check inputs: slot0() at block-1 for the check pool's first-in-block candidates
p = next(x for x in cc.POOLS if x["symbol"] == CHECK_POOL)
keys = sorted({str(c["block"] - 1) for c in cands[CHECK_POOL]["candidates"] if c["firstInBlock"]})
cc.cached_batch(lazy, f"slot0-{CHECK_POOL}", keys, lambda b: ("eth_call", [{"to": p["pool"], "data": "0x3850c7bd"}, hex(int(b))]))
print("slot0", len(keys), "requests this run:", rpc.n if rpc else 0, file=sys.stderr)
