#!/usr/bin/env python3
"""Archive reads for the second driver: day boundaries, every real Swap of the day, opening and decision state.

Read-only JSON-RPC (eth_blockNumber, eth_getBlockByNumber, eth_getLogs, eth_call) against the archive endpoint
named by the environment variable CHAINSTACK_RPC_4663 (or the variable named in SD_RPC_VAR). The URL is never
printed or written: errors are reported with the URL removed. Results are cached in ./cache (gitignored).

usage: python3 archive.py TOKEN:YYYY-MM-DD [TOKEN:YYYY-MM-DD ...]
"""
import json, os, sys, time, urllib.request, urllib.error, datetime, calendar

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "cache")
PREREG = json.load(open(os.path.join(HERE, "PREREG.json")))
SWAP_TOPIC = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"  # v3 Swap
WINDOW = 10_000

_URL = os.environ.get(os.environ.get("SD_RPC_VAR", "CHAINSTACK_RPC_4663"), "")


def _redact(s):
    return s.replace(_URL, "<rpc>") if _URL else s


def rpc(method, params, tries=8):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    delay = 1.0
    for i in range(tries):
        try:
            req = urllib.request.Request(_URL, body, {"Content-Type": "application/json", "User-Agent": "sd-driver"})
            with urllib.request.urlopen(req, timeout=60) as r:
                out = json.loads(r.read())
            if "error" in out:
                msg = str(out["error"])
                if "rate" in msg.lower() or "429" in msg:
                    raise urllib.error.HTTPError(None, 429, msg, None, None)
                raise RuntimeError(_redact(f"{method}: {msg}"))
            return out["result"]
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if i == tries - 1:
                raise RuntimeError(_redact(f"{method}: {e}")) from None
            time.sleep(delay)
            delay = min(delay * 2, 20)


def _load(name, default):
    p = os.path.join(CACHE, name)
    return json.load(open(p)) if os.path.exists(p) else default


def _save(name, obj):
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, name)
    tmp = p + f".tmp{os.getpid()}"
    json.dump(obj, open(tmp, "w"))
    os.replace(tmp, p)


class Ts:
    """Block timestamps, cached per process in cache/ts-<tag>.json."""

    def __init__(self, tag):
        self.name = f"ts-{tag}.json"
        self.m = {int(k): v for k, v in _load(self.name, {}).items()}

    def __call__(self, b):
        if b not in self.m:
            self.m[b] = int(rpc("eth_getBlockByNumber", [hex(b), False])["timestamp"], 16)
        return self.m[b]

    def save(self):
        _save(self.name, {str(k): v for k, v in self.m.items()})


def first_at_or_after(ts, t, lo, hi):
    """First block in [lo, hi] with timestamp >= t (ts(hi) >= t > ts(lo) required)."""
    assert ts(lo) < t <= ts(hi)
    while hi - lo > 1:
        # interpolation step, guarded into a bisection
        tl, th = ts(lo), ts(hi)
        g = lo + int((t - tl) * (hi - lo) / max(th - tl, 1))
        g = min(max(g, lo + 1), hi - 1)
        if hi - lo > 64:
            # keep interpolation from stalling on one side
            g = min(max(g, lo + (hi - lo) // 64), hi - (hi - lo) // 64)
        if ts(g) >= t:
            hi = g
        else:
            lo = g
    return hi


def day_bounds(ts, day, head):
    d0 = calendar.timegm(datetime.datetime.strptime(day, "%Y-%m-%d").timetuple())
    th = ts(head)
    rate = 9.89
    def bracket(t):
        g = head - int((th - t) * rate)
        lo, hi = g - 20000, g + 20000
        while ts(lo) >= t:
            lo -= 200000
        while ts(hi) < t:
            hi += 200000
        return first_at_or_after(ts, t, max(lo, 0), min(hi, head))
    first_day = bracket(d0)
    opening = first_day - 1
    bid = bracket(d0 + 3600 + 59 * 60)
    decision = bracket(d0 + 23 * 3600 + 59 * 60) - 1
    # neighbour checks
    assert ts(opening) < d0 <= ts(opening + 1)
    assert ts(bid - 1) < d0 + 7140 <= ts(bid)
    assert ts(decision) < d0 + 86340 <= ts(decision + 1)
    return {
        "dayStart": d0, "opening": opening, "openingTs": ts(opening), "bid": bid, "bidTs": ts(bid),
        "decision": decision, "decisionTs": ts(decision), "expiry": d0 + 86400,
        "checks": {"opening": [ts(opening), ts(opening + 1)], "bid": [ts(bid - 1), ts(bid)],
                   "decision": [ts(decision), ts(decision + 1)]},
    }


def call(to, data, block):
    return rpc("eth_call", [{"to": to, "data": data}, hex(block)])


def s256(h):
    v = int(h, 16)
    return v - (1 << 256) if v >> 255 else v


def logs(pool, frm, to):
    out = []
    b = frm
    while b <= to:
        e = min(b + WINDOW - 1, to)
        r = rpc("eth_getLogs", [{"address": pool, "topics": [SWAP_TOPIC], "fromBlock": hex(b), "toBlock": hex(e)}])
        for lg in r:
            if lg.get("removed"):
                continue
            bn = int(lg["blockNumber"], 16)
            assert b <= bn <= e and lg["address"].lower() == pool.lower() and lg["topics"][0] == SWAP_TOPIC
            d = lg["data"][2:]
            w = [d[i:i + 64] for i in range(0, len(d), 64)]
            out.append({"block": bn, "logIndex": int(lg["logIndex"], 16), "tx": lg["transactionHash"],
                        "amount0": str(s256(w[0])), "amount1": str(s256(w[1])), "sqrtPriceX96": str(int(w[2], 16)),
                        "liquidity": str(int(w[3], 16)), "tick": s256(w[4])})
        b = e + 1
    out.sort(key=lambda x: (x["block"], x["logIndex"]))
    seen = set()
    ded = []
    for x in out:
        k = (x["block"], x["logIndex"])
        if k not in seen:
            seen.add(k)
            ded.append(x)
    return ded


def slot0(pool, block):
    r = call(pool, "0x3850c7bd", block)[2:]
    return int(r[0:64], 16), s256(r[64:128])


def fetch(token, day):
    name = f"path-{token}-{day}.json"
    have = _load(name, None)
    if have:
        return have
    cfg = PREREG["pools"][token]
    pool = cfg["pool"]
    ts = Ts(f"{token}-{day}")
    head = int(rpc("eth_blockNumber", []), 16) - 20
    bounds = day_bounds(ts, day, head)
    ts.save()
    op, dec = bounds["opening"], bounds["decision"]
    token0 = "0x" + call(pool, "0x0dfe1681", op)[-40:]
    token1 = "0x" + call(pool, "0xd21220a7", op)[-40:]
    fee = None  # fee() reverts on these pools; PREREG states 500
    stock0 = token0.lower() == cfg["stock"].lower()
    assert stock0 == cfg["stockIsCurrency0"], "token order differs from PREREG"
    quote = token1 if stock0 else token0
    assert quote.lower() == PREREG["pools"]["quote"].split()[1].lower()
    sp_open, tick_open = slot0(pool, op)
    liq_open = int(call(pool, "0x1a686502", op), 16)
    sp_dec, tick_dec = slot0(pool, dec)
    sp_bid, tick_bid = slot0(pool, bounds["bid"])
    dec_stock = int(call(cfg["stock"], "0x313ce567", op), 16)
    dec_quote = int(call(quote, "0x313ce567", op), 16)
    t0 = time.time()
    sw = logs(pool, op + 1, dec)
    # checks: the last swap at or before the bid and decision blocks equals the archive slot0 there
    def last_at(b):
        c = [x for x in sw if x["block"] <= b]
        return int(c[-1]["sqrtPriceX96"]) if c else sp_open
    checks = {
        "bidSlot0Equal": last_at(bounds["bid"]) == sp_bid,
        "decisionSlot0Equal": last_at(dec) == sp_dec,
        "firstSwapAfterOpening": sw[0]["block"] if sw else None,
    }
    res = {"token": token, "day": day, "pool": pool, "fee": fee, "token0": token0, "token1": token1,
           "stockIsCurrency0": stock0, "decimalsStock": dec_stock, "decimalsQuote": dec_quote,
           "bounds": bounds, "opening": {"sqrtPriceX96": str(sp_open), "tick": tick_open, "liquidity": str(liq_open)},
           "bidSlot0": {"sqrtPriceX96": str(sp_bid), "tick": tick_bid},
           "decisionSlot0": {"sqrtPriceX96": str(sp_dec), "tick": tick_dec},
           "swaps": sw, "checks": checks, "logsSeconds": round(time.time() - t0, 1)}
    _save(name, res)
    return res


if __name__ == "__main__":
    if not _URL:
        sys.exit("set CHAINSTACK_RPC_4663 (or SD_RPC_VAR)")
    for arg in sys.argv[1:]:
        tok, day = arg.split(":")
        t = time.time()
        try:
            r = fetch(tok, day)
            print(f"{tok} {day}: {len(r['swaps'])} swaps, checks {r['checks']}, {time.time()-t:.0f}s", flush=True)
        except Exception as e:
            print(f"{tok} {day}: FAILED {_redact(str(e))}", flush=True)
