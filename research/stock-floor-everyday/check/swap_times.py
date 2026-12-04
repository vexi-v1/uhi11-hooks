#!/usr/bin/env python3
"""Timestamps (archive headers) of the entrySwap and capSwap blocks found by classify.py, and the README's
statements about them (void and unsold days, the 11-06 cap crossings, the 11-23 latching swaps).
Endpoint from $CHAINSTACK_RPC_4663, never printed. Writes out/swap_times.json.

  python3 research/stock-floor-everyday/check/swap_times.py
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import urllib.request

HERE = Path(__file__).resolve().parent
URL = os.environ["CHAINSTACK_RPC_4663"].strip().strip('"').strip("'")
C = {(c["symbol"], c["day"]): c for c in json.loads((HERE / "out/classify.json").read_text())["days"]}


def ts(block):
    body = json.dumps(dict(jsonrpc="2.0", id=1, method="eth_getBlockByNumber", params=[hex(block), False])).encode()
    req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return int(json.load(r)["result"]["timestamp"], 16)


def utc(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%H:%M:%S")


# README statements: (symbol, day, kind, README time, README tick, README strike edge tick or None)
stmts = [("NVDA", "2026-11-06", "entrySwap", "00:28:02", 224149, 224150),
         ("NVDA", "2026-11-24", "entrySwap", "01:08:22", 225036, 225040),
         ("SPCX", "2026-11-06", "entrySwap", "00:12:34", -228040, -228040),
         ("NVDA", "2026-11-06", "capSwap", "14:40:48", None, None),
         ("SPCX", "2026-11-06", "capSwap", "14:30:11", None, None),
         ("NVDA", "2026-11-23", "capSwap", "13:56:03", None, None),
         ("SPCX", "2026-11-23", "capSwap", "14:32:15", None, None)]
res = []
for s, d, kind, t, tick, edge in stmts:
    c = C[(s, d)]
    m = c[kind]
    row = dict(symbol=s, day=d, kind=kind, block=m["block"], logIndex=m["logIndex"], tick=m["tick"], tx=m["tx"],
               utc=utc(ts(m["block"])), readmeUtc=t, strikeTick=c["geometry"]["strikeTick"])
    row["timeMatches"] = row["utc"] == t
    if tick is not None:
        row["tickMatches"] = m["tick"] == tick and c["geometry"]["strikeTick"] == edge
    res.append(row)
spcx09 = C[("SPCX", "2026-11-09")]
res.append(dict(symbol="SPCX", day="2026-11-09", statement="bid mark 47 ticks from the strike, under 50",
                bidTick=spcx09["bidTick"], distance=spcx09["bidDistance"], entrySwap=spcx09["entrySwap"],
                matches=spcx09["bidDistance"] == 47 and spcx09["entrySwap"] is None))
(HERE / "out/swap_times.json").write_text(json.dumps(res, indent=1) + "\n")
for r in res:
    print(r)
