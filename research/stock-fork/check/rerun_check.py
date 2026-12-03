#!/usr/bin/env python3
"""Independent checker for research/stock-fork/run.py.

Runs the unchanged run.py lifecycle on a DIFFERENT Anvil port (18471) and, while the fork is alive, records every
branch the script later reverts (failing cases, cash route, plain-LP withdrawal) from raw receipts, Transfer logs,
balanceOf reads at the parent and branch head, and prestate diffs. After both lifecycles finish (before Anvil stops)
it re-derives the focal transaction flows, holder saving, writer vs plain LP, and lifecycle conservation from raw
chain data only (receipts, logs, eth_call at historical local blocks). Only the tx hashes / labels are taken from
run.py's own bookkeeping, to know which transaction is which.

  UHI_4663_RPC_ENV=/path/to/env python3 research/stock-fork/check/rerun_check.py --out research/stock-fork/check/run3

Writes <out>/ (run.py evidence) and <out>/raw-check.json (this checker's raw observations). Never prints the RPC URL.
"""
from contextlib import contextmanager
from decimal import Decimal, getcontext
import argparse
import importlib.util
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
SF = HERE.parent
sys.path.insert(0, str(SF))
import forklib as F  # noqa: E402

getcontext().prec = 60
F.ANVIL_PORT = 18471  # different from run.py's 18463

spec = importlib.util.spec_from_file_location("stockrun", SF / "run.py")
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)

TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
SWAP = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"
INIT = "0xdd466e674ea557f56295e2d0218a125ea4b4f0f6f3307b95f85e6110838d6438"
EXERCISED = "0xc603b0c02638e2a42c87318c53b18aec328aa5a527dd36dc5b55d3f5c650a64e"
PM = "0x8366a39cc670b4001a1121b8f6a443a643e40951"
STATE = "0xf3334192d15450cdd385c8b70e03f9a6bd9e673b"
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
Q96 = 2**96

CUR = {}
BRANCHES = []
RESULTS = {}
RCPTS = {}
FINAL = {}


def h(x):
    return int(x, 16)


def word_addr(a):
    return "0x" + a[2:].lower().rjust(64, "0")


def call(n, to, data, block):
    return n.rpc("eth_call", {"to": to, "data": data}, hex(block) if isinstance(block, int) else block)


def bal(n, token, who, block):
    return h(call(n, token, "0x70a08231" + word_addr(who)[2:], block))


def supply(n, token, block):
    return h(call(n, token, "0x18160ddd", block))


def signed(x, bits=256):
    return x - 2**bits if x >= 2**(bits - 1) else x


def words(data):
    b = bytes.fromhex(data[2:])
    return [int.from_bytes(b[i:i + 32], "big") for i in range(0, len(b), 32)]


def transfers(logs, tokens):
    out = []
    for l in logs:
        if l["address"].lower() in tokens and l["topics"][0] == TRANSFER and len(l["topics"]) == 3:
            out.append((l["address"].lower(), "0x" + l["topics"][1][-40:], "0x" + l["topics"][2][-40:], h(l["data"])))
    return out


def net_flows(moves):
    net = {}
    for tok, f, t, v in moves:
        net.setdefault(tok, {})
        net[tok][f] = net[tok].get(f, 0) - v
        net[tok][t] = net[tok].get(t, 0) + v
    return {tok: {a: v for a, v in m.items() if v} for tok, m in net.items()}


def snapshot_state(n, tokens, addrs, block):
    return {tok: {a: bal(n, tok, a, block) for a in sorted(addrs)} for tok in tokens}


def capture_branch(n, snap):
    _, _, parent_hash = snap
    parent = h(n.rpc("eth_getBlockByHash", parent_hash, False)["number"])
    head = h(n.rpc("eth_blockNumber"))
    if head == parent:
        return
    sym = CUR.get("symbol")
    stock = R.TOKENS[sym]["token"]
    tokens = (stock, USDG)
    labels = {v["hash"]: k for k, v in n.receipts.items()}
    txs = []
    addrs = {PM}
    for b in range(parent + 1, head + 1):
        blk = n.rpc("eth_getBlockByNumber", hex(b), False)
        for txh in blk["transactions"]:
            rc = n.rpc("eth_getTransactionReceipt", txh)
            tx = n.rpc("eth_getTransactionByHash", txh)
            moves = transfers(rc["logs"], tokens)
            for _, f, t, _ in moves:
                addrs.update((f, t))
            addrs.add(tx["from"].lower())
            if tx.get("to"):
                addrs.add(tx["to"].lower())
            entry = dict(hash=txh, label=labels.get(txh), block=b, status=h(rc["status"]), gasUsed=h(rc["gasUsed"]),
                         nLogs=len(rc["logs"]), sender=tx["from"].lower(), to=(tx.get("to") or "").lower(),
                         parentHash=blk["parentHash"], netTransfers=net_flows(moves),
                         logs=[dict(address=l["address"].lower(), topics=l["topics"], data=l["data"]) for l in rc["logs"]])
            if entry["status"] == 0:
                try:
                    diff = n.rpc("debug_traceTransaction", txh, {"tracer": "prestateTracer",
                                                                 "tracerConfig": {"diffMode": True}})
                    changed = {}
                    for a in set(diff.get("pre", {})) | set(diff.get("post", {})):
                        pre, post = diff.get("pre", {}).get(a, {}), diff.get("post", {}).get(a, {})
                        fields = sorted(k for k in set(pre) | set(post) if pre.get(k) != post.get(k))
                        if fields:
                            changed[a.lower()] = dict(fields=fields,
                                                      storageSlotsChanged=len(set(pre.get("storage", {})) |
                                                                              set(post.get("storage", {}))))
                    entry["prestateDiff"] = changed
                except Exception as exc:  # report, do not hide
                    entry["prestateDiff"] = f"unavailable: {F.redact(exc)[:200]}"
            txs.append(entry)
    before = snapshot_state(n, tokens, addrs, parent)
    after = snapshot_state(n, tokens, addrs, head)
    deltas = {tok: {a: after[tok][a] - before[tok][a] for a in addrs if after[tok][a] != before[tok][a]} for tok in tokens}
    eth = {a: h(n.rpc("eth_getBalance", a, hex(head))) - h(n.rpc("eth_getBalance", a, hex(parent))) for a in addrs}
    nonce = {a: h(n.rpc("eth_getTransactionCount", a, hex(head))) - h(n.rpc("eth_getTransactionCount", a, hex(parent)))
             for a in addrs}
    BRANCHES.append(dict(symbol=sym, parentBlock=parent, parentHash=parent_hash, headBlock=head, txs=txs,
                         balanceDeltas=deltas, ethDeltas={a: v for a, v in eth.items() if v},
                         nonceDeltas={a: v for a, v in nonce.items() if v},
                         supplyUnchanged={tok: supply(n, tok, parent) == supply(n, tok, head) for tok in tokens}))


_orig_revert = F.Fork.revert


def revert(self, snap):
    capture_branch(self, snap)
    return _orig_revert(self, snap)


F.Fork.revert = revert

_orig_lifecycle = R.lifecycle


def lifecycle(n, archive, symbol, actors):
    CUR["symbol"] = symbol
    CUR["startBlock"] = h(n.rpc("eth_blockNumber"))
    res = _orig_lifecycle(n, archive, symbol, actors)
    RCPTS[symbol] = dict(n.receipts)
    RESULTS[symbol] = res
    return res


R.lifecycle = lifecycle


def price(sqrt_p, stock_c0):
    p = (Decimal(sqrt_p) / Q96) ** 2
    return p * Decimal(10) ** 12 if stock_c0 else Decimal(10) ** 12 / p


def final_checks(n):
    for sym, res in RESULTS.items():
        rcpts = RCPTS[sym]
        stock = R.TOKENS[sym]["token"]
        tokens = (stock, USDG)
        stock_c0 = int(stock, 16) < int(USDG, 16)
        out = FINAL.setdefault(sym, {})
        # ---- focal transaction: raw receipt
        fh = rcpts[f"{sym}.safe.exerciseAndTopUp"]["hash"]
        rc = n.rpc("eth_getTransactionReceipt", fh)
        tx = n.rpc("eth_getTransactionByHash", fh)
        B = h(rc["blockNumber"])
        safe, owner = tx["to"].lower(), tx["from"].lower()
        moves = transfers(rc["logs"], tokens)
        ex = [l for l in rc["logs"] if l["topics"][0] == EXERCISED]
        sw = [l for l in rc["logs"] if l["address"].lower() == PM and l["topics"][0] == SWAP]
        hook = ex[0]["address"].lower()
        exw = words(ex[0]["data"])
        twin_id = sw[0]["topics"][1]
        swd = words(sw[0]["data"])
        addrs = {safe, PM, hook, owner} | {f for _, f, _, _ in moves} | {t for _, _, t, _ in moves}
        pre, post = snapshot_state(n, tokens, addrs, B - 1), snapshot_state(n, tokens, addrs, B)
        deltas = {tok: {a: post[tok][a] - pre[tok][a] for a in addrs if post[tok][a] != pre[tok][a]} for tok in tokens}
        flows = net_flows(moves)
        slot_parent = words(call(n, STATE, "0xc815641c" + twin_id[2:], B - 1))
        out["focal"] = dict(hash=fh, status=h(rc["status"]), gasUsed=h(rc["gasUsed"]), block=B, safe=safe, owner=owner,
                            hook=hook, to=tx["to"].lower(), transferCount=len(moves),
                            transfers=[dict(token="stock" if t == stock else "USDG", frm=f, to=to_, raw=v)
                                       for t, f, to_, v in moves],
                            netTransfers=flows, balanceDeltasFromBalanceOf=deltas,
                            deltasEqualNetTransfers=all(deltas[t] == flows.get(t, {}) for t in tokens),
                            sumDeltas={t: sum(deltas[t].values()) for t in tokens},
                            exercisedEvent=dict(words=exw), twinPoolId=twin_id,
                            swapAmount0=signed(swd[0]), swapAmount1=signed(swd[1]),
                            safeStockBefore=pre[stock][safe], safeStockAfter=post[stock][safe],
                            safeUSDGBefore=pre[USDG][safe], safeUSDGAfter=post[USDG][safe],
                            hookERC20Delta={t: post[t][hook] - pre[t][hook] for t in tokens},
                            twinSqrtPriceAtParent=slot_parent[0], twinTickAtParent=signed(slot_parent[1]),
                            markAtParentUSDG=str(price(slot_parent[0], stock_c0)))
        focal_net_usdg = pre[USDG][safe] - post[USDG][safe]
        # ---- branches captured before revert (same parent B-1)
        br = [b for b in BRANCHES if b["symbol"] == sym and b["parentBlock"] == B - 1]
        by_label = {b["txs"][0]["label"]: b for b in br if b["txs"]}
        cash = by_label[f"{sym}.safe.cashThenSpot"]
        plain = by_label[f"{sym}.plain.withdraw"]
        cash_net_usdg = -cash["balanceDeltas"][USDG][safe]
        out["cash"] = dict(hash=cash["txs"][0]["hash"], gasUsed=cash["txs"][0]["gasUsed"], status=cash["txs"][0]["status"],
                           safeStockDelta=cash["balanceDeltas"][stock].get(safe, 0), safeUSDGNetPaid=cash_net_usdg,
                           netTransfers=cash["txs"][0]["netTransfers"], balanceDeltas=cash["balanceDeltas"])
        focal_parent_hash = n.rpc("eth_getBlockByNumber", hex(B), False)["parentHash"]
        out["cash"]["sameParentHashAsFocal"] = cash["txs"][0]["parentHash"] == focal_parent_hash
        out["holder"] = dict(focalNetUSDGPaid=focal_net_usdg, cashNetUSDGPaid=cash_net_usdg,
                             savingUSDG=str(Decimal(cash_net_usdg - focal_net_usdg) / 10**6),
                             gasExtra=out["focal"]["gasUsed"] - out["cash"]["gasUsed"],
                             sameStockReceived=out["cash"]["safeStockDelta"] == deltas[stock].get(safe))
        # ---- failing cases
        out["failing"] = {}
        for b in br:
            t = b["txs"][0]
            if not (t["label"] or "").startswith(f"{sym}.fail."):
                continue
            out["failing"][t["label"]] = dict(hash=t["hash"], status=t["status"], gasUsed=t["gasUsed"], nLogs=t["nLogs"],
                                              tokenBalanceDeltas=b["balanceDeltas"], ethDeltas=b["ethDeltas"],
                                              nonceDeltas=b["nonceDeltas"], prestateDiff=t.get("prestateDiff"),
                                              sameParentHashAsFocal=t["parentHash"] == focal_parent_hash)
        # ---- writer vs plain LP
        rh = rcpts[f"{sym}.writer.redeem"]["hash"]
        rr = n.rpc("eth_getTransactionReceipt", rh)
        writer = n.rpc("eth_getTransactionByHash", rh)["from"].lower()
        wflow = net_flows(transfers(rr["logs"], tokens))
        w_stock, w_usdg = wflow.get(stock, {}).get(writer, 0), wflow.get(USDG, {}).get(writer, 0)
        w_bal = [bal(n, t, writer, h(rr["blockNumber"])) - bal(n, t, writer, h(rr["blockNumber"]) - 1) for t in tokens]
        plain_lp = plain["txs"][0]["sender"]
        p_stock = plain["balanceDeltas"][stock].get(plain_lp, 0)
        p_usdg = plain["balanceDeltas"][USDG].get(plain_lp, 0)
        mark = price(slot_parent[0], stock_c0)
        out["writerVsPlain"] = dict(redeemHash=rh, writer=writer, writerStock=w_stock, writerUSDG=w_usdg,
                                    writerLogsEqualBalanceOf=[w_stock, w_usdg] == w_bal,
                                    plainLP=plain_lp, plainHash=plain["txs"][0]["hash"], plainStock=p_stock, plainUSDG=p_usdg,
                                    plainSameParentAsFocal=plain["txs"][0]["parentHash"] == focal_parent_hash,
                                    markUSDG=str(mark),
                                    writerMinusPlainAtMarkUSDG=str(Decimal(w_stock - p_stock) / 10**18 * mark +
                                                                   Decimal(w_usdg - p_usdg) / 10**6))
        # ---- lifecycle conservation (independent block range: first block after this token's lifecycle began)
        # anvil_dealERC20 writes balances without a Transfer log and without touching totalSupply, so the window starts
        # at the first block mined after funding (the block after safe.create, which holds only approvals).
        start = rcpts["safe.create"]["block"] + 1
        out["lifecycleFromLifecycleEntry"] = dict(entryBlock=CUR_START[sym], note="balances here exclude the deal")
        end = h(rr["blockNumber"])
        logs = n.rpc("eth_getLogs", dict(fromBlock=hex(start + 1), toBlock=hex(end), address=list(tokens), topics=[TRANSFER]))
        lm = transfers(logs, tokens)
        la = {f for _, f, _, _ in lm} | {t for _, _, t, _ in lm}
        s0, s1 = snapshot_state(n, tokens, la, start), snapshot_state(n, tokens, la, end)
        ld = {t: {a: s1[t][a] - s0[t][a] for a in la if s1[t][a] != s0[t][a]} for t in tokens}
        lf = net_flows(lm)
        out["lifecycle"] = dict(blocks=[start + 1, end], transferLogs=len(logs), addressesInLogs=len(la),
                                deltasEqualNetTransfers=all(ld[t] == lf.get(t, {}) for t in tokens),
                                sumDeltas={t: sum(ld[t].values()) for t in tokens},
                                supplyUnchanged={t: supply(n, t, start) == supply(n, t, end) for t in tokens},
                                zeroAddressInLogs="0x" + "0" * 40 in la, deltas=ld)
        # ---- pools initialised in the official PM during this lifecycle
        ilogs = n.rpc("eth_getLogs", dict(fromBlock=hex(start + 1), toBlock=hex(end), address=PM, topics=[INIT]))
        out["initialize"] = [dict(id=l["topics"][1], c0="0x" + l["topics"][2][-40:], c1="0x" + l["topics"][3][-40:],
                                  fee=words(l["data"])[0], spacing=signed(words(l["data"])[1]),
                                  hooks="0x" + l["data"][2 + 64 * 2 + 24:2 + 64 * 3], sqrtPriceX96=words(l["data"])[3])
                             for l in ilogs]


CUR_START = {}
_orig_lc2 = R.lifecycle


def lifecycle2(n, archive, symbol, actors):
    CUR_START[symbol] = h(n.rpc("eth_blockNumber"))
    return _orig_lc2(n, archive, symbol, actors)


R.lifecycle = lifecycle2

_orig_fork = F.fork


@contextmanager
def fork(block, seed=4663011):
    with _orig_fork(block, seed) as n:
        yield n
        final_checks(n)


F.fork = fork


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--tokens", default="NVDA,SPCX")
    a = ap.parse_args()
    sys.argv = [str(SF / "run.py"), "--out", str(a.out), "--tokens", a.tokens]
    R.main()
    (a.out / "raw-check.json").write_text(json.dumps(dict(anvilPort=F.ANVIL_PORT, final=FINAL, branches=BRANCHES),
                                                     indent=2, default=str) + "\n")
    print(json.dumps({s: dict(holder=v["holder"], writer=v["writerVsPlain"]["writerMinusPlainAtMarkUSDG"],
                              focalOK=v["focal"]["deltasEqualNetTransfers"], life=v["lifecycle"]["deltasEqualNetTransfers"],
                              lifeSums=v["lifecycle"]["sumDeltas"], supply=v["lifecycle"]["supplyUnchanged"])
                      for s, v in FINAL.items()}, indent=2))


if __name__ == "__main__":
    main()
