#!/usr/bin/env python3
"""Verifier: write an instrumented copy of ../run.py that, before stopping Anvil, dumps every local block's receipts
(token Transfer logs, hook logs, and every log of a transaction that carries a hook log), the replay batch map and
the end balances of every address seen in a Transfer log. No logic of the driver is changed.

usage: python3 make_instrumented.py OUT.py      then: python3 OUT.py TOKEN:DAY ... --port P --out DIR --build BUILD
"""
import os, sys
SD = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
s = open(os.path.join(SD, "run.py")).read()
def rep(a, b):
    global s
    assert s.count(a) == 1, a
    s = s.replace(a, b)
rep('HERE = os.path.dirname(os.path.abspath(__file__))', 'HERE = %r\nTXLOG = []' % SD)

rep("""                h = ch.send(dep, trader, data, 400_000 * 3 * len(chunk) + 2_000_000)""", """                h = ch.send(dep, trader, data, 400_000 * 3 * len(chunk) + 2_000_000)
                TXLOG.append({"kind": "replay", "tx": h, "phase": "pre" if cap_ts < b["bidTs"] else "post", "start": i, "n": len(chunk), "lastBlock": chunk[-1][1]})""")
rep("""        rec["finishedUtc"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    finally:""", """        rec["finishedUtc"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        # verifier dump: every block's receipts, logs trimmed (PoolManager Swap logs kept only in txs with a hook log)
        TF = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
        latest = int(ch.rpc("eth_blockNumber", []), 16)
        blocks = []
        hooks_l = {hooks["A"].lower(), hooks["B"].lower()}
        for bn in range(b["opening"] + 1, latest + 1):
            blk = ch.rpc("eth_getBlockByNumber", [hex(bn), False])
            txs = []
            for th in blk["transactions"]:
                r = ch.receipt(th)
                lg = r["logs"]
                has_hook = any(l["address"].lower() in hooks_l for l in lg)
                keep = [l for l in lg if has_hook or l["topics"][0] == TF or l["address"].lower() in hooks_l]
                txs.append({"tx": th, "from": r["from"], "to": r["to"], "status": r["status"], "gasUsed": r["gasUsed"],
                            "contractAddress": r.get("contractAddress"), "logs": [{"address": l["address"], "topics": l["topics"], "data": l["data"], "logIndex": l["logIndex"]} for l in keep]})
            blocks.append({"number": bn, "timestamp": int(blk["timestamp"], 16), "txs": txs})
        ends = {}
        addrs = set()
        for bk in blocks:
            for t in bk["txs"]:
                for l in t["logs"]:
                    if l["topics"][0] == TF and l["address"].lower() in (stock.lower(), USDG.lower()):
                        addrs.add("0x" + l["topics"][1][-40:]); addrs.add("0x" + l["topics"][2][-40:])
        for a in sorted(addrs):
            ends[a] = {"stock": bal(ch, stock, a), "usdg": bal(ch, USDG, a)}
        json.dump({"blocks": blocks, "txlog": TXLOG, "targetsPre": targets_pre, "targetsPost": targets_post,
                   "endBalancesOfLogAddresses": {a: {k: str(v) for k, v in d.items()} for a, d in ends.items()},
                   "poolIds": {"A": keccak("0x" + enc(*keyA)), "B": keccak("0x" + enc(*keyB)), "P": keccak("0x" + enc(*keyP))}},
                  open(os.path.join(outdir, f"{token}-{day}.receipts.json"), "w"))
    finally:""")
rep("    os.makedirs(outdir, exist_ok=True)\n    json.dump(rec", "    json.dump(rec")
rep('    rec = {"token": token, "day": day,', '    os.makedirs(outdir, exist_ok=True)\n    TXLOG.clear()\n    rec = {"token": token, "day": day,')
open(sys.argv[1], "w").write(s)
