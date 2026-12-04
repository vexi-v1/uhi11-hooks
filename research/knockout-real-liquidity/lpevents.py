#!/usr/bin/env python3
"""Every Mint and Burn event of the real v3 pool in blocks (opening, decision] of a day (read-only eth_getLogs).

Cached in ./cache/lp-<TOKEN>-<day>.json (gitignored). URL from the environment (see tickmap.py), never printed.

usage: python3 lpevents.py TOKEN:YYYY-MM-DD [...]
"""
import json, os, sys, time
from tickmap import Rpc, url_var, s256, CACHE

MINT = "0x7a53080ba414158be7ec69b987b5fb7d07dee101fe85488f0853ae16239d0bde"
BURN = "0x0c396cd989a39f4459b5fa1aed6a9a8dcdbc45908acfd67e028cd568da98982c"


def fetch(token, day):
    name = os.path.join(CACHE, f"lp-{token}-{day}.json")
    if os.path.exists(name):
        return json.load(open(name))
    path = json.load(open(os.path.join(CACHE, f"path-{token}-{day}.json")))
    pool = path["pool"]
    rpc = Rpc(url_var(token))
    win = 2000 if token == "ETH" else 10000
    frm, to = path["bounds"]["opening"] + 1, path["bounds"]["decision"]
    ev = []
    b = frm
    t0 = time.time()
    while b <= to:
        e = min(b + win - 1, to)
        (res,) = rpc.batch([("eth_getLogs", [{"address": pool, "topics": [[MINT, BURN]], "fromBlock": hex(b), "toBlock": hex(e)}])])
        for lg in res:
            if lg.get("removed"):
                continue
            assert lg["address"].lower() == pool.lower()
            d = lg["data"][2:]
            w = [d[i:i + 64] for i in range(0, len(d), 64)]
            mint = lg["topics"][0] == MINT
            amount = int(w[1] if mint else w[0], 16)  # Mint data: sender, amount, amount0, amount1; Burn: amount, amount0, amount1
            ev.append({"block": int(lg["blockNumber"], 16), "logIndex": int(lg["logIndex"], 16), "kind": "mint" if mint else "burn",
                       "tickLower": s256(lg["topics"][2]), "tickUpper": s256(lg["topics"][3]), "amount": str(amount)})
        b = e + 1
    ev.sort(key=lambda x: (x["block"], x["logIndex"]))
    out = {"token": token, "day": day, "pool": pool, "fromBlock": frm, "toBlock": to, "events": ev,
           "mints": sum(1 for x in ev if x["kind"] == "mint"), "burns": sum(1 for x in ev if x["kind"] == "burn"),
           "seconds": round(time.time() - t0, 1)}
    json.dump(out, open(name + ".tmp", "w"))
    os.replace(name + ".tmp", name)
    return out


if __name__ == "__main__":
    for a in sys.argv[1:]:
        tok, day = a.split(":")
        try:
            r = fetch(tok, day)
            print(f"{tok} {day}: {r['mints']} mints {r['burns']} burns {r['seconds']}s", flush=True)
        except Exception as e:
            print(f"{tok} {day}: FAILED {str(e)[:300]}", flush=True)
