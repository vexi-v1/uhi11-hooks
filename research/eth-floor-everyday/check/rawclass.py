#!/usr/bin/env python3
"""Verifier: re-classify days from raw archive data of the real v3 USDC/WETH 0.05% pool, independent of
archive.py / run.py / the builder's cache. Day boundaries by bisection on block headers; every Swap log of the
pool in blocks (opening, expiry] by eth_getLogs; slot0 at the opening block by eth_call.

The endpoint URL is read from the environment variable named in EF_RPC_VAR (default CHAINSTACK_RPC_1) and is never
printed or written. Reads are cached in check/cache/ (gitignored by the folder's `cache/` rule).

usage: python3 check/rawclass.py DAY [DAY ...]      writes check/cache/raw-DAY.json and check/rawclass-DAY.json
"""
import calendar, json, math, os, sys, time, urllib.request, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "cache")
os.makedirs(CACHE, exist_ok=True)
URL = os.environ[os.environ.get("EF_RPC_VAR", "CHAINSTACK_RPC_1")]
POOL = "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"
SWAP_TOPIC = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
_id = 0


def rpc(method, params, tries=8):
    global _id
    for k in range(tries):
        _id += 1
        body = json.dumps({"jsonrpc": "2.0", "id": _id, "method": method, "params": params}).encode()
        req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json", "User-Agent": "verifier"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                j = json.loads(r.read())
            if "error" in j:
                raise RuntimeError(f"rpc error {method}: {j['error'].get('code')} {str(j['error'].get('message'))[:120]}")
            return j["result"]
        except urllib.error.HTTPError as e:
            code = e.code
            time.sleep(2 + 2 * k)
            last = f"HTTP {code}"
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            time.sleep(2 + 2 * k)
            last = type(e).__name__
    raise RuntimeError(f"{method} failed after retries: {last}")


_hcache = {}


def ts(b):
    if b not in _hcache:
        _hcache[b] = int(rpc("eth_getBlockByNumber", [hex(b), False])["timestamp"], 16)
    return _hcache[b]


def last_before(t, lo, hi):
    """last block with timestamp < t, with ts(lo) < t <= ts(hi)."""
    while hi - lo > 1:
        # interpolate, clamp
        tl, th = ts(lo), ts(hi)
        g = lo + int((t - tl) * (hi - lo) / max(1, th - tl))
        g = min(max(g, lo + 1), hi - 1)
        if ts(g) < t:
            lo = g
        else:
            hi = g
    assert ts(lo) < t <= ts(hi)
    return lo


def bounds(day, head):
    D = calendar.timegm(time.strptime(day, "%Y-%m-%d"))
    # bracket using 12 s slots, widened until it holds
    def bracket(t):
        g = head - (ts(head) - t) // 12
        lo, hi = g - 300, g + 300
        while ts(lo) >= t:
            lo -= 2000
        while ts(hi) < t:
            hi += 2000
        return lo, hi
    out = {}
    for name, t in (("opening", D), ("bidPrev", D + 7140), ("decision", D + 86340), ("expiryPrev", D + 86400)):
        lo, hi = bracket(t)
        out[name] = last_before(t, lo, hi)
    out["bid"] = out.pop("bidPrev") + 1
    out["expiryLast"] = out.pop("expiryPrev")
    for k in ("opening", "bid", "decision", "expiryLast"):
        out[k + "Ts"] = ts(out[k])
    out["bidPrevTs"] = ts(out["bid"] - 1)
    out["decisionNextTs"] = ts(out["decision"] + 1)
    out["openingNextTs"] = ts(out["opening"] + 1)
    out["D"] = D
    return out


def s32(h):
    v = int(h, 16)
    return v - (1 << 256) if v >> 255 else v


def logs(a, b):
    res = []
    w = 2000
    s = a
    while s <= b:
        e = min(b, s + w - 1)
        try:
            r = rpc("eth_getLogs", [{"address": POOL, "topics": [SWAP_TOPIC], "fromBlock": hex(s), "toBlock": hex(e)}])
        except RuntimeError as ex:
            if w > 250:
                w //= 2
                continue
            raise
        for l in r:
            d = l["data"][2:]
            words = [d[i:i + 64] for i in range(0, len(d), 64)]
            res.append([int(l["blockNumber"], 16), int(l["logIndex"], 16), str(int(words[2], 16)), s32(words[4]),
                        str(s32(words[0])), str(s32(words[1])), l["transactionHash"]])
        s = e + 1
    res.sort(key=lambda x: (x[0], x[1]))
    return res


def fetch(day):
    p = os.path.join(CACHE, f"raw-{day}.json")
    if os.path.exists(p):
        return json.load(open(p))
    head = int(rpc("eth_blockNumber", []), 16)
    bd = bounds(day, head)
    sw = logs(bd["opening"] + 1, bd["expiryLast"])
    # slot0 of the real pool at opening, bid, decision
    s0 = {}
    for k in ("opening", "bid", "decision"):
        r = rpc("eth_call", [{"to": POOL, "data": "0x3850c7bd"}, hex(bd[k])])[2:]
        s0[k] = {"sqrtPriceX96": str(int(r[0:64], 16)), "tick": s32(r[64:128])}
    tok = {}
    for k, sel in (("token0", "0x0dfe1681"), ("token1", "0xd21220a7"), ("fee", "0xddca3f43"), ("liquidity", "0x1a686502")):
        tok[k] = rpc("eth_call", [{"to": POOL, "data": sel}, hex(bd["opening"])])
    raw = {"day": day, "bounds": bd, "swaps": sw, "slot0": s0, "pool": tok}
    json.dump(raw, open(p, "w"))
    return raw


def sqrt_at_tick(t):
    return math.sqrt(1.0001 ** t) * 2 ** 96


def classify(raw):
    bd, sw = raw["bounds"], raw["swaps"]
    op, bid, dec = bd["opening"], bd["bid"], bd["decision"]
    t0 = raw["slot0"]["opening"]["tick"]
    u_open = -t0
    center = math.ceil(u_open / 10) * 10
    tU, tL = -(center + 200), -(center + 690)
    term = [s for s in sw if op < s[0] <= dec]
    pre = [s for s in term if s[0] <= bid]
    post = [s for s in term if s[0] > bid]
    # price moves (post-swap sqrtPrice differs from the previous one; previous of the first = slot0 at opening)
    prev = raw["slot0"]["opening"]["sqrtPriceX96"]
    moves = 0
    for s in term:
        if s[2] != prev:
            moves += 1
        prev = s[2]
    entered = next((s for s in pre if s[3] < tU), None)
    tick_bid = pre[-1][3] if pre else t0
    sqrt_bid = pre[-1][2] if pre else raw["slot0"]["opening"]["sqrtPriceX96"]
    sqrt_dec = term[-1][2] if term else raw["slot0"]["opening"]["sqrtPriceX96"]
    tick_dec = term[-1][3] if term else t0
    first_cap = next((s for s in post if s[3] < tL), None)
    if entered:
        oc = "void"
    elif tick_bid - tU < 50:
        oc = "unsold(TooCloseToStrike)"
    elif first_cap:
        oc = "knockOut"
    elif int(sqrt_dec) < sqrt_at_tick(tU):  # WETH price above strike
        oc = "liveExercise"
    else:
        oc = "lapse"
    minpost = min((s[3] for s in post), default=None)
    sqrtU = sqrt_at_tick(tU)
    return {"day": raw["day"], "outcome": oc, "opening": op, "bid": bid, "decision": dec,
            "openingTs": bd["openingTs"], "openingNextTs": bd["openingNextTs"], "bidTs": bd["bidTs"],
            "bidPrevTs": bd["bidPrevTs"], "decisionTs": bd["decisionTs"], "decisionNextTs": bd["decisionNextTs"], "D": bd["D"],
            "tickOpen": t0, "center": center, "tickUpper": tU, "tickLower": tL,
            "swapsTerm": len(term), "swapsPreBid": len(pre), "swapsPostBid": len(post), "priceMoves": moves,
            "swapsOpeningToExpiry": len(sw), "enteredBlock": entered[0] if entered else None,
            "tickAtBid": tick_bid, "distAtBid": tick_bid - tU, "capSwapBlock": first_cap[0] if first_cap else None,
            "capSwapLogIndex": first_cap[1] if first_cap else None,
            "minTickPostBid": minpost, "tickAtDecision": tick_dec, "sqrtAtDecision": sqrt_dec, "sqrtAtBid": sqrt_bid,
            "decisionAboveStrike": int(sqrt_dec) < sqrtU,
            "slot0BidEqualsLastSwap": raw["slot0"]["bid"]["sqrtPriceX96"] == sqrt_bid,
            "slot0DecEqualsLastSwap": raw["slot0"]["decision"]["sqrtPriceX96"] == sqrt_dec,
            "decisionPriceUSDC": 1e12 / (int(sqrt_dec) / 2 ** 96) ** 2,
            "capAfterDecision": first_cap is None and any(op < s[0] and s[0] > dec and s[3] < tL for s in sw),
            "pool": raw["pool"]}


if __name__ == "__main__":
    for day in sys.argv[1:]:
        for k in range(3):
            try:
                raw = fetch(day)
                break
            except Exception as e:
                print(day, "retry", k, type(e).__name__, str(e)[:100], flush=True)
                time.sleep(10)
        else:
            print(day, "FAILED", flush=True)
            continue
        c = classify(raw)
        json.dump(c, open(os.path.join(HERE, f"rawclass-{day}.json"), "w"), indent=1)
        print(day, c["outcome"], c["swapsTerm"], c["priceMoves"], c["capSwapBlock"], flush=True)
