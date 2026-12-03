#!/usr/bin/env python3
"""Instrumented rerun of ../run.py that records raw chain data while each fork branch still exists.

  UHI_ANT_ANVIL_PORT=<port> FOUNDRY_OUT=<dir> FOUNDRY_CACHE_PATH=<dir> \
      python3 -B research/stock-floor-ant/check/capture.py --out <new evidence dir> --raw <new raw dir>

../run.py drives the scenario unchanged (same transactions, same order). This wrapper only observes, over its own
HTTP client to the same Anvil (chain.py; reads at fixed block numbers, nothing is mined):
  * every JSON-RPC method the scenario sends, and every anvil_/evm_ state write with its parameters;
  * for every labelled transaction: the transaction, its raw receipt and its block header;
  * for value-moving and proof transactions: ANT/USDG balanceOf and PoolManager ERC-6909 claims of every touched
    address plus the actors, token totalSupply, hook phase and the Safe's rights, at the parent block and at the
    transaction's block, and a callTracer and prestateTracer(diffMode) trace;
  * per day after the scenario: every block and transaction from the fork pin to the head of the final branch,
    every ANT/USDG Transfer log, and balances of every address seen at the post-funding block and at the head;
  * the code of the official contracts on the fork.
Nothing here computes a result; verify.py does that from the raw files.
"""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parent))
import chain as C  # noqa: E402

import forklib as F  # noqa: E402  (scenario transport, observed below)
import run as R  # noqa: E402  (scenario driver, unchanged)

PM = "0x8366a39cc670b4001a1121b8f6a443a643e40951"
STATE = "0xf3334192d15450cdd385c8b70e03f9a6bd9e673b"
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
ANT = "0xbbb6c29bcc3a1028a2b54310df73f4f7a3bcb373"
POOL = "0x75ae79fd767a7cc410ab4eed13f8d3498e878d6a"
TOK = [ANT, USDG]
HEAVY = ("writerA.deposit", "writerB.deposit", "plain.deposit", "safe.bids", "fail.", "control.", "focal.",
         "focalBranch.", "rational.", "lapse.", "live.", "capSwap")
TRACE = ("fail.", "control.", "focal.", "live.", "rational.claim")
S_BAL = C.selector("balanceOf(address)")
S_BAL6909 = C.selector("balanceOf(address,uint256)")
S_SUPPLY = C.selector("totalSupply()")
S_PHASE = C.selector("phase(uint256)")
TRANSFER = C.keccak_text("Transfer(address,address,uint256)")

local = None
DAY = dict(name=None, rec=None)
RPC_METHODS = {}


def _new_day():
    return dict(hooks={}, safe=None, txs=[], writes=[], actors=None)


def _touched(tx, rc):
    out = {tx["from"].lower()}
    if tx.get("to"):
        out.add(tx["to"].lower())
    for lg in rc["logs"]:
        out.add(lg["address"].lower())
        for t in lg["topics"][1:]:
            if t[2:26] == "0" * 24:
                out.add("0x" + t[-40:])
    out.discard("0x" + "00" * 20)
    return out


def _state(addrs, block):
    rec = DAY["rec"]
    st = dict(block=block, erc20={}, pm6909={}, supply={}, hooks={})
    for a in addrs:
        st["erc20"][a] = [C.words(local.call(t, S_BAL + C.addr_word(a), block))[0] for t in TOK]
        st["pm6909"][a] = [C.words(local.call(PM, S_BAL6909 + C.addr_word(a) + C.addr_word(t), block))[0] for t in TOK]
    for t in TOK:
        st["supply"][t] = C.words(local.call(t, S_SUPPLY, block))[0]
    for tag, h in rec["hooks"].items():
        hs = {}
        try:
            hs["phase"] = C.words(local.call(h, S_PHASE + C.word(1), block))[0]
            if rec["safe"]:
                hs["safeRight"] = C.words(local.call(h, S_BAL6909 + C.addr_word(rec["safe"]) + C.word(1), block))[0]
        except C.RpcError as exc:
            hs["error"] = str(exc)[:160]
        st["hooks"][tag] = hs
    return st


def _trace(txid, tracer, config=None):
    try:
        opts = {"tracer": tracer}
        if config:
            opts["tracerConfig"] = config
        return local.rpc("debug_traceTransaction", txid, opts)
    except Exception as exc:
        return {"unsupported": str(exc)[:300]}


_orig_rpc = F.Fork.rpc


def _rpc(self, method, *params):
    RPC_METHODS[method] = RPC_METHODS.get(method, 0) + 1
    if DAY["rec"] is not None and method.startswith(("anvil_", "hardhat_", "evm_set")) \
            and method != "evm_setNextBlockTimestamp":
        DAY["rec"]["writes"].append(dict(method=method, params=list(params)))
    return _orig_rpc(self, method, *params)


_orig_tx = F.Fork.tx


def _tx(self, sender, data, to=None, expected_status=1, label=None, value=0, gas=30_000_000):
    rc = _orig_tx(self, sender, data, to, expected_status, label, value, gas)
    rec = DAY["rec"]
    txid = rc["transactionHash"]
    tx = local.rpc("eth_getTransactionByHash", txid)
    raw_rc = local.rpc("eth_getTransactionReceipt", txid)
    n = int(raw_rc["blockNumber"], 16)
    hdr = local.rpc("eth_getBlockByNumber", hex(n), False)
    entry = dict(label=label, hash=txid, tx=tx, receipt=raw_rc, block=n, blockHash=hdr["hash"],
                 parentHash=hdr["parentHash"], timestamp=int(hdr["timestamp"], 16), txCountInBlock=len(hdr["transactions"]))
    if label and any(k in label for k in HEAVY):
        addrs = _touched(tx, raw_rc) | set(rec["hooks"].values()) | {PM}
        if rec["safe"]:
            addrs.add(rec["safe"])
        if rec["actors"]:
            addrs |= set(rec["actors"])
        addrs = sorted(addrs)
        entry["before"] = _state(addrs, n - 1)
        entry["after"] = _state(addrs, n)
        if any(k in label for k in TRACE):
            entry["callTrace"] = _trace(txid, "callTracer")
            entry["prestateDiff"] = _trace(txid, "prestateTracer", {"diffMode": True})
    rec["txs"].append(entry)
    return rc


_orig_deploy_hook = R.deploy_hook


def _deploy_hook(n, admin, tag, args, floor_bps):
    res = _orig_deploy_hook(n, admin, tag, args, floor_bps)
    DAY["rec"]["hooks"][tag] = res["address"]
    code = local.rpc("eth_getCode", res["address"], "latest")
    DAY["rec"].setdefault("hookInfo", {})[tag] = dict(address=res["address"], runtimeKeccak=C.keccak_hex(code),
                                                      runtimeBytes=len(code) // 2 - 1,
                                                      floorBps=C.words(local.call(res["address"], C.selector("floorBps()")))[0])
    return res


_orig_safe_init = R.Safe.__init__


def _safe_init(self, n, owner, salt):
    _orig_safe_init(self, n, owner, salt)
    DAY["rec"]["safe"] = self.address.lower()


_orig_term = R.term


def _term(n, day_path, actors):
    day = day_path["day"]
    DAY["name"], DAY["rec"] = day, _new_day()
    rec = DAY["rec"]
    rec["actors"] = [a.lower() for a in actors]
    head0 = int(local.rpc("eth_blockNumber"), 16)
    rec["forkHead"] = head0
    rec["forkCode"] = {}
    for a in (PM, STATE, ANT, USDG, POOL):
        code = local.rpc("eth_getCode", a, "latest")
        rec["forkCode"][a] = dict(bytes=len(code) // 2 - 1, keccak=C.keccak_hex(code) if code != "0x" else None)
    out = _orig_term(n, day_path, actors)
    head = int(local.rpc("eth_blockNumber"), 16)
    blocks = []
    for b in range(head0 + 1, head + 1):
        blk = local.rpc("eth_getBlockByNumber", hex(b), True)
        blocks.append(dict(number=b, hash=blk["hash"], timestamp=int(blk["timestamp"], 16),
                           txs=[dict(hash=t["hash"], frm=t["from"].lower(), to=(t.get("to") or "").lower(),
                                     selector=t["input"][:10]) for t in blk["transactions"]]))
    logs = local.rpc("eth_getLogs", dict(fromBlock=hex(head0 + 1), toBlock=hex(head), address=TOK, topics=[TRANSFER]))
    approvals = [t["block"] for t in rec["txs"] if t["label"] == "approve"]
    start = min(approvals) - 1 if approvals else head0
    addrs = sorted({"0x" + lg["topics"][i][-40:] for lg in logs for i in (1, 2)} | set(rec["actors"])
                   | set(rec["hooks"].values()) | ({rec["safe"]} if rec["safe"] else set()) | {PM})
    rec["chainEnd"] = dict(forkHead=head0, head=head, startBlock=start, blocks=blocks, transferLogs=logs,
                           balances={a: dict(start=[C.words(local.call(t, S_BAL + C.addr_word(a), start))[0] for t in TOK],
                                             end=[C.words(local.call(t, S_BAL + C.addr_word(a), head))[0] for t in TOK])
                                     for a in addrs},
                           supply={t: [C.words(local.call(t, S_SUPPLY, start))[0], C.words(local.call(t, S_SUPPLY, head))[0]]
                                   for t in TOK})
    RAWDIR.mkdir(parents=True, exist_ok=True)
    (RAWDIR / f"{day}.json").write_text(json.dumps(rec))
    print(f"capture {day}: {len(rec['txs'])} txs, {len(logs)} final-branch Transfer logs, {local.calls} local reads",
          flush=True)
    DAY["rec"] = None
    return out


RAWDIR = None


def main():
    global local, RAWDIR
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--raw", required=True, type=Path)
    ap.add_argument("--days", default="")
    a = ap.parse_args()
    if a.raw.exists():
        raise SystemExit("--raw must be a new directory")
    RAWDIR = a.raw
    local = C.Local(F.ANVIL_PORT)
    F.Fork.rpc = _rpc
    F.Fork.tx = _tx
    R.deploy_hook = _deploy_hook
    R.Safe.__init__ = _safe_init
    R.term = _term
    sys.argv = ["run.py", "--out", str(a.out)] + (["--days", a.days] if a.days else [])
    R.main()
    RAWDIR.mkdir(parents=True, exist_ok=True)
    (RAWDIR / "meta.json").write_text(json.dumps(dict(anvilPort=F.ANVIL_PORT, rpcMethods=RPC_METHODS, localReads=local.calls)))
    print(f"raw capture done: rpc methods {RPC_METHODS}")


if __name__ == "__main__":
    main()
