#!/usr/bin/env python3
"""Instrumented rerun of ../run.py that records raw chain data while each fork branch still exists.

  UHI_FLOOR_ANVIL_PORT=<port> python3 research/stock-floor/check/capture.py --out <new evidence dir> --raw <file>

../run.py drives the scenario unchanged (same transactions, same order). This wrapper only observes:
  * every JSON-RPC method the scenario sends to the fork (so any state edit such as anvil_setStorageAt shows up);
  * for every labelled transaction: the transaction, its receipt and its block header;
  * for the transactions that move value (deposits, bids, below-cap, decision branches, expiry): ERC-20 and
    PoolManager ERC-6909 balances of every address the transaction touches, token totalSupply, the hooks' phase,
    raw series slots and right balances, at the parent block and at the transaction's block; plus a callTracer
    and a prestateTracer (diffMode) trace;
  * at the end of each token's lifecycle: every block and transaction from the fork block to the head, and all
    stock / USDG Transfer logs, with balances at the post-funding block.
Reads go over the verifier's own HTTP client (chain.py) and never mine a block. None of the scenario's own
numbers are used here; verify.py recomputes everything from this raw data.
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

import forklib as F  # noqa: E402  (scenario transport, patched below to observe)
import run as R  # noqa: E402  (scenario driver, unchanged)

PM = "0x8366a39cc670b4001a1121b8f6a443a643e40951"
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
STATE = "0xf3334192d15450cdd385c8b70e03f9a6bd9e673b"
POOLS = {"NVDA": "0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3", "SPCX": "0xc61284332117c3fb23a2a56cceffd07f7af60029"}
STOCK = {"NVDA": "0xd0601ce157db5bdc3162bbac2a2c8af5320d9eec", "SPCX": "0x4a0e65a3eccec6dbe60ae065f2e7bb85fae35eea"}
HEAVY = (".writerA.deposit", ".writerB.deposit", ".plain.deposit", ".safe.bids", ".belowCap.", ".fail.", ".control.",
         ".lapse.", ".focal.", ".expiry.")
SEL_BAL = C.selector("balanceOf(address)")
SEL_BAL6909 = C.selector("balanceOf(address,uint256)")
SEL_SUPPLY = C.selector("totalSupply()")
SEL_PHASE = C.selector("phase(uint256)")
SEL_SLOTS = C.selector("seriesSlots(uint256)")
TRANSFER = C.keccak_text("Transfer(address,address,uint256)")

RAW = {"rpcMethods": {}, "anvilWrites": [], "tokens": {}}
local = None
current = {"symbol": None}


def _sym(label):
    return label.split(".")[0] if label else current["symbol"]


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
    return sorted(out)


def _state(sym, addrs, block):
    tok = [STOCK[sym], USDG]
    st = dict(block=block, erc20={}, pm6909={}, supply={}, hooks={})
    for a in addrs:
        st["erc20"][a] = [C.words(local.call(t, SEL_BAL + C.addr_word(a), block))[0] for t in tok]
        st["pm6909"][a] = [C.words(local.call(PM, SEL_BAL6909 + C.addr_word(a) + C.addr_word(t), block))[0] for t in tok]
    for t in tok:
        st["supply"][t] = C.words(local.call(t, SEL_SUPPLY, block))[0]
    rec = RAW["tokens"][sym]
    for tag, h in rec["hooks"].items():
        hs = dict(phase=None, slots=None, rights={})
        try:
            hs["phase"] = C.words(local.call(h, SEL_PHASE + C.word(1), block))[0]
            hs["slots"] = local.call(h, SEL_SLOTS + C.word(1), block)
            for a in addrs:
                hs["rights"][a] = C.words(local.call(h, SEL_BAL6909 + C.addr_word(a) + C.word(1), block))[0]
        except C.RpcError as exc:  # series not opened yet
            hs["error"] = str(exc)[:200]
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
    RAW["rpcMethods"][method] = RAW["rpcMethods"].get(method, 0) + 1
    if method.startswith(("anvil_", "hardhat_", "evm_setStorage", "evm_setAccount")) or method in (
            "anvil_setStorageAt", "anvil_setCode", "anvil_setBalance", "anvil_impersonateAccount"):
        RAW["anvilWrites"].append(dict(symbol=current["symbol"], method=method, params=list(params)))
    return _orig_rpc(self, method, *params)


_orig_tx = F.Fork.tx


def _tx(self, sender, data, to=None, expected_status=1, label=None, value=0, gas=30_000_000):
    rc = _orig_tx(self, sender, data, to, expected_status, label, value, gas)
    sym = _sym(label)
    rec = RAW["tokens"].setdefault(sym, dict(hooks={}, txs=[]))
    txid = rc["transactionHash"]
    tx = local.rpc("eth_getTransactionByHash", txid)
    raw_rc = local.rpc("eth_getTransactionReceipt", txid)
    n = int(raw_rc["blockNumber"], 16)
    hdr = local.rpc("eth_getBlockByNumber", hex(n), False)
    entry = dict(label=label, hash=txid, tx=tx, receipt=raw_rc, block=n, blockHash=hdr["hash"],
                 parentHash=hdr["parentHash"], timestamp=int(hdr["timestamp"], 16), txCountInBlock=len(hdr["transactions"]))
    if label and any(k in label for k in HEAVY):
        addrs = _touched(tx, raw_rc)
        for h in rec["hooks"].values():
            if h not in addrs:
                addrs.append(h)
        entry["before"] = _state(sym, addrs, n - 1)
        entry["after"] = _state(sym, addrs, n)
        entry["callTrace"] = _trace(txid, "callTracer")
        entry["prestateDiff"] = _trace(txid, "prestateTracer", {"diffMode": True})
    rec["txs"].append(entry)
    return rc


_orig_deploy_hook = R.deploy_hook


def _deploy_hook(n, admin, symbol, tag, args, floor_bps):
    res = _orig_deploy_hook(n, admin, symbol, tag, args, floor_bps)
    rec = RAW["tokens"].setdefault(symbol, dict(hooks={}, txs=[]))
    rec["hooks"][tag] = res["address"]
    code = local.rpc("eth_getCode", res["address"], "latest")
    rec.setdefault("hookInfo", {})[tag] = dict(
        address=res["address"], runtime=code, floorBps=C.words(local.call(res["address"], C.selector("floorBps()")))[0])
    return res


_orig_lifecycle = R.lifecycle


def _lifecycle(n, archive, symbol, actors):
    current["symbol"] = symbol
    RAW["tokens"].setdefault(symbol, dict(hooks={}, txs=[]))
    head0 = int(local.rpc("eth_blockNumber"), 16)
    codes = {}
    for a in (PM, STATE, STOCK[symbol], USDG, POOLS[symbol]):
        code = local.rpc("eth_getCode", a, "latest")
        codes[a] = dict(bytes=len(code) // 2 - 1, keccak=C.keccak_hex(code) if code != "0x" else None)
    RAW["tokens"][symbol]["forkCode"] = codes
    out = _orig_lifecycle(n, archive, symbol, actors)
    rec = RAW["tokens"][symbol]
    head = int(local.rpc("eth_blockNumber"), 16)
    blocks = []
    for b in range(head0, head + 1):
        blk = local.rpc("eth_getBlockByNumber", hex(b), True)
        blocks.append(dict(number=b, hash=blk["hash"], timestamp=int(blk["timestamp"], 16),
                           txs=[dict(hash=t["hash"], frm=t["from"].lower(), to=(t.get("to") or "").lower(),
                                     selector=t["input"][:10], nonce=int(t["nonce"], 16)) for t in blk["transactions"]]))
    rec["chainEnd"] = dict(forkHead=head0, head=head, blocks=blocks)
    logs = local.rpc("eth_getLogs", dict(fromBlock=hex(head0 + 1), toBlock=hex(head),
                                         address=[STOCK[symbol], USDG], topics=[TRANSFER]))
    rec["chainEnd"]["transferLogs"] = logs
    approve = [t["block"] for t in rec["txs"] if t["label"] == f"{symbol}.approve"]
    start = min(approve)  # first block after anvil_dealERC20: approvals move no tokens
    rec["chainEnd"]["startBlock"] = start
    addrs = sorted({"0x" + lg["topics"][i][-40:] for lg in logs for i in (1, 2)} | {a.lower() for a in actors})
    tok = [STOCK[symbol], USDG]
    rec["chainEnd"]["balances"] = {
        a: dict(start=[C.words(local.call(t, SEL_BAL + C.addr_word(a), start))[0] for t in tok],
                end=[C.words(local.call(t, SEL_BAL + C.addr_word(a), head))[0] for t in tok]) for a in addrs}
    rec["chainEnd"]["supply"] = {t: [C.words(local.call(t, SEL_SUPPLY, start))[0], C.words(local.call(t, SEL_SUPPLY, head))[0]]
                                 for t in tok}
    rec["actors"] = actors
    return out


def main():
    global local
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--raw", required=True, type=Path)
    ap.add_argument("--tokens", default="NVDA,SPCX")
    a = ap.parse_args()
    if a.raw.exists():
        raise SystemExit("--raw must be a new file")
    local = C.Local(F.ANVIL_PORT)
    F.Fork.rpc = _rpc
    F.Fork.tx = _tx
    R.deploy_hook = _deploy_hook
    R.lifecycle = _lifecycle
    sys.argv = ["run.py", "--out", str(a.out), "--tokens", a.tokens]
    R.main()
    RAW["anvilPort"] = F.ANVIL_PORT
    RAW["localReads"] = local.calls
    a.raw.parent.mkdir(parents=True, exist_ok=True)
    a.raw.write_text(json.dumps(RAW))
    print(f"raw capture: {len(RAW['tokens'])} tokens, {local.calls} local reads, rpc methods {RAW['rpcMethods']}")


if __name__ == "__main__":
    main()
