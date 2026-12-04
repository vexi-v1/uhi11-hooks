#!/usr/bin/env python3
"""Read a real Uniswap v3 pool's tick map at one block from an archive endpoint (read-only eth_call).

Reads tickSpacing(), liquidity(), slot0(), every tickBitmap word of the whole tick range, and ticks(t).liquidityNet of
every initialized tick, with JSON-RPC batches. Check: the sum of liquidityNet over initialized ticks <= the slot0 tick
equals liquidity(). Cached in ./cache/tickmap-<TOKEN>-<day>.json (gitignored). The endpoint URL is read from the
environment variable named on the command line and is never printed or written.

usage: python3 tickmap.py TOKEN:YYYY-MM-DD [...]      (TOKEN ETH reads CHAINSTACK_RPC_1, others CHAINSTACK_RPC_4663)
"""
import json, os, sys, time, urllib.request, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "cache")
MIN_TICK, MAX_TICK = -887272, 887272
BATCH = 50
BATCH_4663 = int(os.environ.get("KR_BATCH_4663", "8"))


def url_var(token):
    return os.environ.get("KR_RPC_VAR_ETH", "CHAINSTACK_RPC_1") if token == "ETH" else os.environ.get("KR_RPC_VAR_4663", "CHAINSTACK_RPC_4663")


class Rpc:
    def __init__(self, var):
        self.url = os.environ.get(var, "")
        self.pause = 0.0 if var.endswith("_1") else 0.25
        if not self.url:
            raise SystemExit(f"{var} not set")

    def _red(self, s):
        return s.replace(self.url, "<rpc>")

    def batch(self, calls, tries=12):
        """calls: list of (method, params). Returns results in order; retries the whole batch on 429/transport errors."""
        body = json.dumps([{"jsonrpc": "2.0", "id": i, "method": m, "params": p} for i, (m, p) in enumerate(calls)]).encode()
        delay = 1.0
        nb_sleep = self.pause
        for k in range(tries):
            try:
                req = urllib.request.Request(self.url, body, {"Content-Type": "application/json", "User-Agent": "kr-tickmap"})
                with urllib.request.urlopen(req, timeout=120) as r:
                    out = json.loads(r.read())
                if isinstance(out, dict):
                    raise RuntimeError(self._red(str(out.get("error", out))[:300]))
                byid = {o["id"]: o for o in out}
                res = []
                bad = None
                for i in range(len(calls)):
                    o = byid.get(i)
                    if o is None or "error" in o:
                        bad = o
                        break
                    res.append(o["result"])
                if bad is not None:
                    raise RuntimeError(self._red(str(bad)[:300]))
                if nb_sleep:
                    time.sleep(nb_sleep)
                return res
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, ConnectionError, RuntimeError) as e:
                if k == tries - 1:
                    raise RuntimeError(self._red(f"batch failed: {e}")) from None
                time.sleep(delay)
                delay = min(delay * 2, 30)


def s256(h):
    v = int(h, 16)
    return v - (1 << 256) if v >> 255 else v


def enc_int(v):
    return format(v & ((1 << 256) - 1), "064x")


def read(token, day):
    name = os.path.join(CACHE, f"tickmap-{token}-{day}.json")
    if os.path.exists(name):
        return json.load(open(name))
    path = json.load(open(os.path.join(CACHE, f"path-{token}-{day}.json")))
    pool = path["pool"]
    blk = hex(path["bounds"]["opening"])
    rpc = Rpc(url_var(token))
    nb = BATCH if token == "ETH" else BATCH_4663
    call = lambda data: ("eth_call", [{"to": pool, "data": data}, blk])
    sp_hex, liq_hex, s0 = rpc.batch([call("0xd0c93a7c"), call("0x1a686502"), call("0x3850c7bd")])
    spacing = s256(sp_hex)
    liquidity = int(liq_hex, 16)
    tick0 = s256(s0[2 + 64:2 + 128])
    sqrt0 = int(s0[2:66], 16)
    assert sqrt0 == int(path["opening"]["sqrtPriceX96"]) and liquidity == int(path["opening"]["liquidity"])
    # every bitmap word of the whole tick range
    wmin = (MIN_TICK // spacing) >> 8
    wmax = (MAX_TICK // spacing) >> 8
    words = list(range(wmin, wmax + 1))
    inited = []
    t0 = time.time()
    for i in range(0, len(words), nb):
        chunk = words[i:i + nb]
        res = rpc.batch([call("0x5339c296" + enc_int(wd)) for wd in chunk])
        for wd, r in zip(chunk, res):
            v = int(r, 16)
            while v:
                b = (v & -v).bit_length() - 1
                inited.append((wd * 256 + b) * spacing)
                v &= v - 1
    inited.sort()
    nets = {}
    for i in range(0, len(inited), nb):
        chunk = inited[i:i + nb]
        res = rpc.batch([call("0xf30dba93" + enc_int(t)) for t in chunk])
        for t, r in zip(chunk, res):
            gross = int(r[2:66], 16)
            net = s256(r[66:130])
            assert gross > 0, f"tick {t} in bitmap with liquidityGross 0"
            nets[t] = net
    below = sum(n for t, n in nets.items() if t <= tick0)
    total = sum(nets.values())
    out = {"token": token, "day": day, "pool": pool, "block": path["bounds"]["opening"], "tickSpacing": spacing,
           "liquidity": str(liquidity), "tick": tick0, "sqrtPriceX96": str(sqrt0), "bitmapWords": len(words),
           "initializedTicks": len(nets), "liquidityNet": {str(t): str(n) for t, n in sorted(nets.items())},
           "check": {"sumNetAtOrBelowTick": str(below), "equalsLiquidity": below == liquidity, "sumNetAll": str(total),
                     "sumNetAllZero": total == 0},
           "seconds": round(time.time() - t0, 1)}
    os.makedirs(CACHE, exist_ok=True)
    json.dump(out, open(name + ".tmp", "w"))
    os.replace(name + ".tmp", name)
    return out


if __name__ == "__main__":
    for a in sys.argv[1:]:
        tok, day = a.split(":")
        try:
            r = read(tok, day)
            print(f"{tok} {day}: spacing {r['tickSpacing']} ticks {r['initializedTicks']} check {r['check']['equalsLiquidity']} "
                  f"sumZero {r['check']['sumNetAllZero']} {r['seconds']}s", flush=True)
        except Exception as e:
            print(f"{tok} {day}: FAILED {str(e)[:300]}", flush=True)
