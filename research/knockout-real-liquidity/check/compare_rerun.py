#!/usr/bin/env python3
"""Verifier: compare my re-run day files field by field with the builder's evidence, and check conservation and
lens quote = execution from the raw Transfer logs and receipts captured on my Anvil (fields verifier*).
Writes check/rerun-compare.json.

usage: python3 check/compare_rerun.py <rerun dir> method:TOKEN:day [...]
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
F = os.path.dirname(HERE)
TR = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
# fields that legitimately differ between two runs (process id, wall-clock times, my verifier dumps)
VOLATILE = {"anvilPid", "startedUtc", "finishedUtc", "replaySecondsPreBid", "replaySecondsPostBid", "driver"}


def flat(o, p=""):
    if isinstance(o, dict):
        for k, v in o.items():
            if k.startswith("verifier") or k in VOLATILE:
                continue
            yield from flat(v, p + "." + k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from flat(v, f"{p}[{i}]")
    else:
        yield p, o


out = {}
for a in sys.argv[2:]:
    m, tok, day = a.split(":")
    mine = json.load(open(os.path.join(sys.argv[1], m, f"{tok}-{day}.json")))
    theirs = json.load(open(os.path.join(F, "evidence", m, f"{tok}-{day}.json")))
    fm, ft = dict(flat(mine)), dict(flat(theirs))
    diffs = {k: (ft.get(k), fm.get(k)) for k in set(fm) | set(ft) if fm.get(k) != ft.get(k)}
    # raw-log conservation: every Transfer of the two tokens in local blocks after the start snapshot
    tracked = {v.lower(): n for n, v in mine["verifierTracked"].items()}
    toks = {v.lower(): k for k, v in mine["verifierTokens"].items()}
    net = {}
    untracked = []
    for x in mine["verifierTransfers"]:
        tk = toks[x["token"].lower()]
        v = int(x["value"])
        for addr, sgn in ((x["from"].lower(), -1), (x["to"].lower(), 1)):
            if addr == "0x" + "0" * 40:
                untracked.append(("mint/burn", x))
                continue
            if addr not in tracked:
                untracked.append((addr, x))
                continue
            net.setdefault(tracked[addr], {}).setdefault(tk, 0)
            net[tracked[addr]][tk] += sgn * v
    sums = {tk: sum(d.get(tk, 0) for d in net.values()) for tk in ("stock", "quote")}
    cons = mine["conservation"]
    qk = [k for k in cons["balancesStart"]["PoolManager"] if k not in ("stock", "weth")][0]
    sk = "stock" if "stock" in cons["balancesStart"]["PoolManager"] else "weth"
    bal_vs_logs = {}
    for n in cons["balancesStart"]:
        bd = {"stock": int(cons["balancesEnd"][n][sk]) - int(cons["balancesStart"][n][sk]),
              "quote": int(cons["balancesEnd"][n][qk]) - int(cons["balancesStart"][n][qk])}
        lg = {"stock": net.get(n, {}).get("stock", 0), "quote": net.get(n, {}).get("quote", 0)}
        bal_vs_logs[n] = bd == lg
    # lens quote = execution from the raw holder receipts
    lens = {}
    for n, rc in mine["verifierHolderReceipts"].items():
        if n not in mine.get("lensQuote", {}):
            continue
        holder = mine["verifierTracked"]["holder" + n].lower()
        d = {"stock": 0, "quote": 0}
        for lg in rc["logs"]:
            if lg["topics"][0] != TR or lg["address"].lower() not in toks:
                continue
            tk = toks[lg["address"].lower()]
            v = int(lg["data"], 16)
            if "0x" + lg["topics"][1][-40:] == holder:
                d[tk] -= v
            if "0x" + lg["topics"][2][-40:] == holder:
                d[tk] += v
        q = mine["lensQuote"][n]
        net_quote = int(q["quoteReceived"]) - int(q["quoteDue"])
        lens[n] = {"receiptStock": str(d["stock"]), "lensBaseBought": q["baseBought"], "receiptQuote": str(d["quote"]),
                   "lensNetQuote": str(net_quote), "equal": d["stock"] == int(q["baseBought"]) and d["quote"] == net_quote,
                   "status": rc["status"]}
    r = {"fieldsCompared": len(set(fm) | set(ft)), "fieldsDifferent": len(diffs), "diffs": {k: [str(x) for x in v] for k, v in sorted(diffs.items())},
         "rawLogs": {"transfers": len(mine["verifierTransfers"]), "untrackedParties": len(untracked), "sumOverTracked": {k: str(v) for k, v in sums.items()},
                     "balanceDeltaEqualsLogs_everyAccount": all(bal_vs_logs.values()), "perAccount": bal_vs_logs},
         "lensFromReceipts": lens}
    out[a] = r
    print(a, "fields", r["fieldsCompared"], "different", r["fieldsDifferent"], list(diffs)[:12], "| logs", r["rawLogs"]["transfers"],
          "untracked", len(untracked), "sum", sums, "bal==logs", r["rawLogs"]["balanceDeltaEqualsLogs_everyAccount"],
          "| lens", {n: x["equal"] for n, x in lens.items()})
prev = {}
p = os.path.join(HERE, "rerun-compare.json")
if os.path.exists(p):
    prev = json.load(open(p))
prev.update(out)
json.dump(prev, open(p, "w"), indent=1)
