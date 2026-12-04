#!/usr/bin/env python3
"""Instrumented rerun of ../run.py that records raw chain data while each fork branch still exists.

  UHI_FLOOR_ANVIL_PORT=<port> python3 research/floor-btc/check/capture.py --out <new evidence dir> --raw <new file>

../run.py drives the scenario unchanged (same transactions, same order). This wrapper only observes, over its own
HTTP client on the Anvil port (chainio.Local), and never mines a block:
  * every JSON-RPC method the scenario sends (so any state edit such as anvil_setStorageAt would show up);
  * for every labelled transaction: the transaction, its raw receipt and its block header;
  * for transactions that move value: WBTC / USDC balanceOf and PoolManager ERC-6909 claims of every address the
    transaction touches (plus the hooks), at the parent block and at the transaction's block; a callTracer trace;
  * hook runtime code and floorBps, and the official contracts' code on the fork;
  * at the end: every block and transaction from the fork block to the head, all WBTC / USDC Transfer logs, and
    balances of every address that appears, at the post-funding block and at the head.
verify.py recomputes everything from this raw data; none of the scenario's own numbers are used for the checks.
"""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parent))
import chainio as C  # noqa: E402
import forklib as F  # noqa: E402  (scenario transport, patched below to observe)
import run as R  # noqa: E402  (scenario driver, unchanged)

PM = "0x000000000004444c5dc75cb358380d2e3de08a90"
WBTC = "0x2260fac5e5542a773aa44fbcfedf7c193bc2c599"
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
OFFICIAL = dict(PoolManager=PM, StateView="0x7ffe42c4a5deea5b0fec41c94c136cf115597227",
                SafeL2="0x29fcb43b46531bca003ddc8fcb67ffe91900c762",
                SafeProxyFactory="0x4e1dcf7ad4e460cfd30791ccc4f9c8a4f820ec67",
                MultiSendCallOnly="0x9641d764fc13c8b624c04430c7356c1c7c8102e2", USDC=USDC, WBTC=WBTC,
                Create2Deployer="0x4e59b44847b379578588920ca78fbf26c0b4956c")
LIGHT = (".approve", ".deploy.", ".series.open", ".background.", ".plain.initialize", ".safe.create", ".safe.approvals",
         ".path.")
SEL_BAL = C.selector("balanceOf(address)")
SEL_BAL6909 = C.selector("balanceOf(address,uint256)")
SEL_SUPPLY = C.selector("totalSupply()")
TRANSFER = C.keccak_text("Transfer(address,address,uint256)")

RAW = {"rpcMethods": {}, "anvilWrites": [], "txs": [], "hooks": {}}
local = None


def touched(tx, rc):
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


def state(addrs, block):
    st = dict(block=block, erc20={}, pm6909={}, supply={})
    for a in addrs:
        st["erc20"][a] = [C.words(local.call(t, SEL_BAL + C.addr_word(a), block))[0] for t in (WBTC, USDC)]
        st["pm6909"][a] = [C.words(local.call(PM, SEL_BAL6909 + C.addr_word(a) + C.addr_word(t), block))[0]
                           for t in (WBTC, USDC)]
    for t in (WBTC, USDC):
        st["supply"][t] = C.words(local.call(t, SEL_SUPPLY, block))[0]
    return st


_orig_rpc = F.Fork.rpc


def _rpc(self, method, *params):
    RAW["rpcMethods"][method] = RAW["rpcMethods"].get(method, 0) + 1
    if method.startswith(("anvil_", "hardhat_")) or method in ("evm_setAccountCode", "evm_setStorageAt"):
        RAW["anvilWrites"].append(dict(method=method, params=list(params)))
    return _orig_rpc(self, method, *params)


_orig_tx = F.Fork.tx


def _tx(self, sender, data, to=None, expected_status=1, label=None, value=0, gas=30_000_000):
    rc = _orig_tx(self, sender, data, to, expected_status, label, value, gas)
    txid = rc["transactionHash"]
    tx = local.rpc("eth_getTransactionByHash", txid)
    raw = local.rpc("eth_getTransactionReceipt", txid)
    n = int(raw["blockNumber"], 16)
    hdr = local.rpc("eth_getBlockByNumber", hex(n), False)
    e = dict(label=label, hash=txid, tx=tx, receipt=raw, block=n, blockHash=hdr["hash"], parentHash=hdr["parentHash"],
             timestamp=int(hdr["timestamp"], 16), txCountInBlock=len(hdr["transactions"]))
    if label and not any(k in label for k in LIGHT):
        addrs = touched(tx, raw)
        for h in RAW["hooks"].values():
            if h["address"] not in addrs:
                addrs.append(h["address"])
        e["before"] = state(addrs, n - 1)
        e["after"] = state(addrs, n)
        try:
            e["callTrace"] = local.rpc("debug_traceTransaction", txid, {"tracer": "callTracer"})
        except Exception as exc:
            e["callTrace"] = {"unsupported": str(exc)[:200]}
    RAW["txs"].append(e)
    return rc


_orig_deploy_hook = R.deploy_hook


def _deploy_hook(n, admin, symbol, tag, args, floor_bps):
    res = _orig_deploy_hook(n, admin, symbol, tag, args, floor_bps)
    h = res["address"]
    RAW["hooks"][tag] = dict(address=h, runtime=local.rpc("eth_getCode", h, "latest"),
                             floorBps=C.words(local.call(h, C.selector("floorBps()")))[0], ctorArgs=[str(x) for x in args])
    return res


_orig_lifecycle = R.lifecycle


def _lifecycle(n, actors):
    head0 = int(local.rpc("eth_blockNumber"), 16)
    RAW["forkHead"] = head0
    RAW["forkHeader"] = local.rpc("eth_getBlockByNumber", hex(head0), False)
    RAW["officialCode"] = {k: local.rpc("eth_getCode", a, "latest") for k, a in OFFICIAL.items()}
    out = _orig_lifecycle(n, actors)
    head = int(local.rpc("eth_blockNumber"), 16)
    blocks = []
    for b in range(head0 + 1, head + 1):
        blk = local.rpc("eth_getBlockByNumber", hex(b), True)
        blocks.append(dict(number=b, hash=blk["hash"], timestamp=int(blk["timestamp"], 16),
                           txs=[dict(hash=t["hash"], frm=t["from"].lower(), to=(t.get("to") or "").lower(),
                                     selector=t["input"][:10]) for t in blk["transactions"]]))
    logs = local.rpc("eth_getLogs", dict(fromBlock=hex(head0 + 1), toBlock=hex(head), address=[WBTC, USDC], topics=[TRANSFER]))
    approve = [t["block"] for t in RAW["txs"] if t["label"] and t["label"].endswith(".approve")]
    start = min(approve) - 1  # state after the anvil_dealERC20 funding, before the first approval
    addrs = sorted({"0x" + lg["topics"][i][-40:] for lg in logs for i in (1, 2)} | {x.lower() for x in actors})
    RAW["chainEnd"] = dict(head=head, blocks=blocks, transferLogs=logs, startBlock=start, actors=actors,
                           balances={a: dict(start=[C.words(local.call(t, SEL_BAL + C.addr_word(a), start))[0] for t in (WBTC, USDC)],
                                             end=[C.words(local.call(t, SEL_BAL + C.addr_word(a), head))[0] for t in (WBTC, USDC)])
                                     for a in addrs},
                           supply={t: [C.words(local.call(t, SEL_SUPPLY, start))[0], C.words(local.call(t, SEL_SUPPLY, head))[0]]
                                   for t in (WBTC, USDC)})
    return out


def main():
    global local
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--raw", required=True, type=Path)
    a = ap.parse_args()
    if a.raw.exists():
        raise SystemExit("--raw must be a new file")
    local = C.Local(F.ANVIL_PORT)
    F.Fork.rpc = _rpc
    F.Fork.tx = _tx
    R.deploy_hook = _deploy_hook
    R.lifecycle = _lifecycle
    sys.argv = ["run.py", "--out", str(a.out)]
    R.main()
    RAW["anvilPort"] = F.ANVIL_PORT
    RAW["localReads"] = local.calls
    a.raw.parent.mkdir(parents=True, exist_ok=True)
    a.raw.write_text(json.dumps(RAW))
    print(f"raw capture: {len(RAW['txs'])} txs, {local.calls} local reads, rpc methods {RAW['rpcMethods']}")


if __name__ == "__main__":
    main()
