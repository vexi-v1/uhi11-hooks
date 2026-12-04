#!/usr/bin/env python3
"""Verifier driver: execute one cell with the builder's lifecycle on a local Anvil fork, and capture every raw
transaction receipt (including those on side branches that the runner reverts later), the transaction input, and
eth_call balance reads around each transaction. No builder arithmetic is used afterwards: derive.py recomputes the
numbers from the raw capture only.

  python3 research/stock-fork-reserve/check/drive.py --path up --reserve-bps 20 --tag up-r20

Writes check/out/<tag>/raw.json (receipts, inputs, balance reads) and the builder runner's own output to
check/out/<tag>/runner/ (for comparison only). Port from UHI_FLOOR_ANVIL_PORT. The archive endpoint comes from the
environment and is never written.
"""
import json
import sys
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUILDER = HERE.parent
sys.path.insert(0, str(BUILDER))
sys.dont_write_bytecode = True

import forklib as F  # noqa: E402  (execution engine only)

TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
CAPTURE = dict(txs=[], post={})


def _rpc(n, method, *params):
    return F.demo.Node.rpc(n, method, *params)


def _bal(n, token, who, tag):
    data = "0x70a08231" + who[2:].lower().rjust(64, "0")
    return int(_rpc(n, "eth_call", {"to": token, "data": data}, tag), 16)


_orig_tx = F.Fork.tx


def tx(self, sender, data, to=None, expected_status=1, label=None, value=0, gas=30_000_000):
    rc = _orig_tx(self, sender, data, to, expected_status, label, value, gas)
    t = _rpc(self, "eth_getTransactionByHash", rc["transactionHash"])
    blk = int(rc["blockNumber"], 16)
    # balance reads (eth_call) before and after, for every (token, address) that appears in a Transfer log
    pairs = set()
    for l in rc["logs"]:
        if l["topics"] and l["topics"][0] == TRANSFER and len(l["topics"]) == 3:
            tok = l["address"].lower()
            pairs.add((tok, "0x" + l["topics"][1][-40:]))
            pairs.add((tok, "0x" + l["topics"][2][-40:]))
    reads = []
    for tok, who in sorted(pairs):
        if int(who, 16) == 0:
            continue
        reads.append(dict(token=tok, who=who, before=_bal(self, tok, who, hex(blk - 1)), after=_bal(self, tok, who, hex(blk))))
    block = _rpc(self, "eth_getBlockByNumber", hex(blk), False)
    CAPTURE["txs"].append(dict(label=label, sender=sender.lower(), to=(to or "").lower(), input=t["input"],
                               nonce=t["nonce"], blockTimestamp=int(block["timestamp"], 16), receipt=rc,
                               balanceReads=reads))
    return rc


F.Fork.tx = tx
_orig_fork = F.fork


@contextmanager
def fork(block, seed):
    with _orig_fork(block, seed) as n:
        yield n
        latest = int(_rpc(n, "eth_blockNumber"), 16)
        CAPTURE["post"]["latestBlock"] = latest
        CAPTURE["post"]["forkBlock"] = block
        CAPTURE["post"]["accounts"] = [a.lower() for a in _rpc(n, "eth_accounts")]
        # Transfer logs on the final chain, per token, over the whole run
        toks = sorted({l["address"].lower() for t in CAPTURE["txs"] for l in t["receipt"]["logs"]
                       if l["topics"] and l["topics"][0] == TRANSFER})
        CAPTURE["post"]["finalChainTransferLogs"] = _rpc(n, "eth_getLogs", dict(
            fromBlock=hex(block + 1), toBlock=hex(latest), address=toks, topics=[TRANSFER]))
        # which captured receipts are still on the final chain
        on_chain = []
        for t in CAPTURE["txs"]:
            r = _rpc(n, "eth_getTransactionReceipt", t["receipt"]["transactionHash"])
            on_chain.append(bool(r) and r["blockHash"] == t["receipt"]["blockHash"])
        CAPTURE["post"]["onFinalChain"] = on_chain


F.fork = fork

import run as R  # noqa: E402


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", required=True)
    ap.add_argument("--reserve-bps", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--two-bids", action="store_true")
    ap.add_argument("--tokens", default="NVDA,SPCX")
    a = ap.parse_args()
    out = HERE / "out" / a.tag
    out.mkdir(parents=True, exist_ok=False)
    sys.argv = ["run.py", "--path", a.path, "--reserve-bps", a.reserve_bps, "--out", str(out / "runner"),
                "--tokens", a.tokens] + (["--two-bids"] if a.two_bids else [])
    R.main()
    CAPTURE["cell"] = dict(path=a.path, reserveBps=int(a.reserve_bps), twoBids=a.two_bids, tokens=a.tokens)
    (out / "raw.json").write_text(json.dumps(CAPTURE, indent=1) + "\n")
    print("raw receipts captured:", len(CAPTURE["txs"]))


if __name__ == "__main__":
    main()
