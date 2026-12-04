#!/usr/bin/env python3
"""Verifier: independent read of the real v3 pool's tick map at the opening block, near the day's span only.

Different from tickmap.py on purpose: it reads the bitmap only over [spanLo - 256*spacing, spanHi + 256*spacing], then
builds the active-liquidity profile by walking outward from liquidity() at the opening tick (not by summing from the
bottom of the whole tick range), and reads fee() and slot0() itself. Output: check/archive-<TOKEN>-<day>.json with the
real profile at the opening tick and at 3 other ticks of the span, plus every liquidityNet in the scanned window.
The endpoint URL comes from CHAINSTACK_RPC_1 / CHAINSTACK_RPC_4663 and is never printed; cached reads go to cache/.

usage: python3 check/tickmap_independent.py TOKEN:YYYY-MM-DD [...]
"""
import json, os, sys, time, urllib.request, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
F = os.path.dirname(HERE)
CACHE = os.path.join(F, "cache")


def rpc_batch(url, calls, tries=10):
    body = json.dumps([{"jsonrpc": "2.0", "id": i, "method": m, "params": p} for i, (m, p) in enumerate(calls)]).encode()
    d = 1.0
    for k in range(tries):
        try:
            req = urllib.request.Request(url, body, {"Content-Type": "application/json", "User-Agent": "verifier"})
            with urllib.request.urlopen(req, timeout=120) as r:
                out = json.loads(r.read())
            if isinstance(out, dict):
                raise RuntimeError("batch error")
            by = {o["id"]: o for o in out}
            res = []
            for i in range(len(calls)):
                o = by.get(i)
                if o is None:
                    raise RuntimeError("missing id")
                res.append(o.get("result") if "error" not in o else {"error": str(o["error"])[:120]})
            return res
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, ConnectionError, RuntimeError):
            if k == tries - 1:
                raise RuntimeError("archive batch failed (URL withheld)") from None
            time.sleep(d)
            d = min(2 * d, 20)


def s(h, bits=256):
    v = int(h, 16)
    return v - (1 << bits) if v >> (bits - 1) else v


def e(v):
    return format(v & ((1 << 256) - 1), "064x")


def main(tok, day):
    name = os.path.join(CACHE, f"verifier-archive-{tok}-{day}.json")
    if os.path.exists(name):
        return json.load(open(name))
    path = json.load(open(os.path.join(CACHE, f"path-{tok}-{day}.json")))
    ev = json.load(open(os.path.join(F, "evidence", "realLp", f"{tok}-{day}.json")))
    url = os.environ["CHAINSTACK_RPC_1" if tok == "ETH" else "CHAINSTACK_RPC_4663"]
    pool, blk = path["pool"], hex(path["bounds"]["opening"])
    c = lambda data: ("eth_call", [{"to": pool, "data": data}, blk])
    sp, liq, s0, fee = rpc_batch(url, [c("0xd0c93a7c"), c("0x1a686502"), c("0x3850c7bd"), c("0xddca3f43")])
    sp = s(sp)
    liq = int(liq, 16)
    tick0 = s(s0[2 + 64:2 + 128])
    fee_v = int(fee, 16) if isinstance(fee, str) and fee not in ("0x",) else ("reverted" if isinstance(fee, dict) else fee)
    lo, hi = ev["background"]["spanLo"], ev["background"]["spanHi"]
    w0, w1 = ((lo // sp) >> 8) - 1, ((hi // sp) >> 8) + 1
    words = list(range(w0, w1 + 1))
    inited = []
    nb = 50 if tok == "ETH" else 8
    for i in range(0, len(words), nb):
        ch = words[i:i + nb]
        for wd, r in zip(ch, rpc_batch(url, [c("0x5339c296" + e(x)) for x in ch])):
            v = int(r, 16)
            for bit in range(256):
                if v >> bit & 1:
                    inited.append((wd * 256 + bit) * sp)
        if tok != "ETH":
            time.sleep(0.3)
    nets = {}
    for i in range(0, len(inited), nb):
        ch = inited[i:i + nb]
        for t, r in zip(ch, rpc_batch(url, [c("0xf30dba93" + e(x)) for x in ch])):
            nets[t] = s(r[66:130])
        if tok != "ETH":
            time.sleep(0.3)
    # profile by walking from liquidity() at tick0
    def profile(t):
        L = liq
        if t >= tick0:
            for x in sorted(nets):
                if tick0 < x <= t:
                    L += nets[x]
        else:
            for x in sorted(nets, reverse=True):
                if t < x <= tick0:
                    L -= nets[x]
        return L
    rng = ev["range"]
    q = [tick0, rng["tickLower"] + 1, (lo + tick0) // 2, (hi + rng["tickUpper"]) // 2]
    out = {"token": tok, "day": day, "block": path["bounds"]["opening"], "tickSpacing": sp, "fee": fee_v,
           "liquidity": str(liq), "tick": tick0, "spanLo": lo, "spanHi": hi, "initializedInWindow": len(nets),
           "queryTicks": q, "realProfile": {str(t): str(profile(t)) for t in q},
           "liquidityNet": {str(t): str(n) for t, n in sorted(nets.items())}}
    json.dump(out, open(name, "w"))
    return out


if __name__ == "__main__":
    for a in sys.argv[1:]:
        t, d = a.split(":")
        try:
            r = main(t, d)
            print(t, d, "spacing", r["tickSpacing"], "fee", r["fee"], "inited", r["initializedInWindow"], "profile", r["realProfile"], flush=True)
        except Exception as ex:
            print(t, d, "FAILED", str(ex)[:200], flush=True)
