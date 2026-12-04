#!/usr/bin/env python3
"""Verifier: compare the verifier's own re-run (own archive path files, own Anvil) with evidence/run1 field by field,
and check conservation and lens quote = execution from the raw local receipts (ERC-20 Transfer logs).

usage: python3 check/rerun_compare.py RUNDIR RCPTDIR      writes check/rerun_compare.json
RUNDIR holds ETH-DAY.json written by a copy of run.py; RCPTDIR holds rcpt-DAY.json (every local block, tx, receipt).
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
RUN, RC = sys.argv[1], sys.argv[2]
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
SKIP = {"startedUtc", "finishedUtc", "anvilPid", "archiveChecks", "replaySecondsPreBid", "replaySecondsPostBid"}
SALT = {"hookA", "hookB", "tx", "replayGas"}


def flat(o, pre=""):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from flat(v, f"{pre}.{k}" if pre else k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from flat(v, f"{pre}[{i}]")
    else:
        yield pre, o


report = {}
for f in sorted(os.listdir(RUN)):
    if not f.startswith("ETH-"):
        continue
    mine = json.load(open(os.path.join(RUN, f)))
    ref = json.load(open(os.path.join(BASE, "evidence", "run1", f)))
    day = mine["day"]
    a, b = dict(flat(mine)), dict(flat(ref))
    diffs, saltdiffs, nfields = [], [], 0
    for k in sorted(set(a) | set(b)):
        top = k.split(".")[0].split("[")[0]
        if top in SKIP:
            continue
        nfields += 1
        if a.get(k) != b.get(k):
            leaf = k.split(".")[-1]
            if leaf in SALT or k.startswith("addresses.hook"):
                saltdiffs.append(k)
            else:
                diffs.append({"field": k, "rerun": a.get(k), "run1": b.get(k)})
    # --- receipts ---
    rc = json.load(open(os.path.join(RC, f"rcpt-{day}.json")))
    net = {USDC: {}, WETH: {}}
    other_events = {}
    failed = []
    txlogs = {}
    for blk in rc["blocks"]:
        for r in blk["receipts"]:
            if int(r["status"], 16) != 1:
                failed.append(r["hash"])
            txlogs[r["hash"]] = r["logs"]
            for l in r["logs"]:
                addr = l["address"].lower()
                if addr in net:
                    if l["topics"][0] == TRANSFER:
                        fr = "0x" + l["topics"][1][-40:]
                        to = "0x" + l["topics"][2][-40:]
                        v = int(l["data"], 16)
                        net[addr][fr] = net[addr].get(fr, 0) - v
                        net[addr][to] = net[addr].get(to, 0) + v
                    else:
                        other_events[l["topics"][0]] = other_events.get(l["topics"][0], 0) + 1
    tracked = {}
    for n, x in mine["addresses"].items():
        tracked[x.lower()] = n
    tracked["0x000000000004444c5dc75cb358380d2e3de08a90"] = "PoolManager"
    deployer_bal = mine["conservation"]["balancesStart"].get("deployer")
    cons = {}
    for tok, name in ((WETH, "weth"), (USDC, "usdc")):
        untracked = {k: v for k, v in net[tok].items() if k not in tracked and v != 0}
        per = {}
        for addr, n in tracked.items():
            if n not in mine["conservation"]["balancesStart"]:
                continue
            d_bal = int(mine["conservation"]["balancesEnd"][n][name]) - int(mine["conservation"]["balancesStart"][n][name])
            per[n] = {"transferNet": net[tok].get(addr, 0), "balanceDelta": d_bal, "equal": net[tok].get(addr, 0) == d_bal}
        cons[name] = {"untrackedNonzero": untracked, "sumTrackedTransferNet": sum(v["transferNet"] for v in per.values()),
                      "allEqual": all(v["equal"] for v in per.values()), "nonEqual": {k: v for k, v in per.items() if not v["equal"]}}
    # lens vs execution from the holder transaction's own Transfer logs
    lens = {}
    for n, q in (mine.get("lensQuote") or {}).items():
        h = mine["holderTx"][n]["tx"]
        holder = mine["addresses"]["holder" + n].lower()
        w = u = 0
        for l in txlogs[h]:
            if l["topics"][0] != TRANSFER:
                continue
            fr = "0x" + l["topics"][1][-40:]
            to = "0x" + l["topics"][2][-40:]
            v = int(l["data"], 16)
            s = (v if to == holder else 0) - (v if fr == holder else 0)
            if l["address"].lower() == WETH:
                w += s
            elif l["address"].lower() == USDC:
                u += s
        lens[n] = {"quoteBaseBought": q["baseBought"], "txWethToHolder": str(w),
                   "quoteNetQuote": str(int(q["quoteReceived"]) - int(q["quoteDue"])), "txUsdcNetToHolder": str(u),
                   "equal": int(q["baseBought"]) == w and int(q["quoteReceived"]) - int(q["quoteDue"]) == u}
    report[day] = {"outcome": mine["outcome"], "fieldsCompared": nfields, "nonSaltDiffs": diffs, "saltDiffFields": saltdiffs,
                   "failedTxs": failed, "nonTransferTokenEvents": other_events, "conservationFromReceipts": cons,
                   "lensVsExecutionFromReceipts": lens, "blocks": len(rc["blocks"])}
    print(day, mine["outcome"], "fields", nfields, "nonSaltDiffs", len(diffs), "saltDiffs", len(saltdiffs),
          "failedTx", len(failed), "otherEv", other_events,
          "cons", {k: (v["allEqual"], v["sumTrackedTransferNet"], len(v["untrackedNonzero"])) for k, v in cons.items()},
          "lens", {k: v["equal"] for k, v in lens.items()})
    for d in diffs[:12]:
        print("   ", d)
json.dump(report, open(os.path.join(HERE, "rerun_compare.json"), "w"), indent=1)
