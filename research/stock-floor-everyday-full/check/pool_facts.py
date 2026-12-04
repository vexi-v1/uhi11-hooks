#!/usr/bin/env python3
"""Archive facts named in README Method and the SPCX 2026-07-24 paragraph: the QQQ pool's token0, token1 and fee,
and the block (and UTC day) at which each pool's code first exists. Writes out/pool_facts.json.
The endpoint is read from CHAINSTACK_RPC_4663 and never printed or written.
"""
import json
import os
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRE = json.loads((HERE.parent / "PREREG.json").read_text())
URL = os.environ["CHAINSTACK_RPC_4663"].strip().strip('"').strip("'")


def rpc(method, *params):
    body = json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=list(params))).encode()
    req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.load(r)["result"]


def first_code(a, hi):
    lo = 0
    while lo < hi:
        mid = (lo + hi) // 2
        if len(rpc("eth_getCode", a, hex(mid))) > 2:
            hi = mid
        else:
            lo = mid + 1
    return lo


res = {}
for tok in ("NVDA", "SPCX", "QQQ"):
    pool = PRE["pools"][tok]["pool"]
    t0 = "0x" + rpc("eth_call", dict(to=pool, data="0x0dfe1681"), "latest")[-40:]
    t1 = "0x" + rpc("eth_call", dict(to=pool, data="0xd21220a7"), "latest")[-40:]
    fee = int(rpc("eth_call", dict(to=pool, data="0xddca3f43"), "latest"), 16)
    head = int(rpc("eth_blockNumber"), 16)
    b = first_code(pool, head)
    ts = int(rpc("eth_getBlockByNumber", hex(b), False)["timestamp"], 16)
    res[tok] = dict(token0=t0, token1=t1, fee=fee, stockIsCurrency0=t0 == PRE["pools"][tok]["stock"],
                    codeFirstAtBlock=b, codeFirstUtc=datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
(HERE / "out/pool_facts.json").write_text(json.dumps(res, indent=1) + "\n")
print(json.dumps(res, indent=1))
