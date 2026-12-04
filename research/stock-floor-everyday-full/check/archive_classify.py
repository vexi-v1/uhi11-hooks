#!/usr/bin/env python3
"""Classify sampled days from raw 4663 archive data and compare with run1 and with terms.csv.

Sample: every run1 knock-out day plus 20 token-days drawn with random.Random(20261209).sample from all 276 listed
token-days in (token, day) order, plus SPCX 2026-07-24 (the notForked day). For each day, from the archive only:
  - block headers on both sides of the opening, bid and decision boundaries (the boundary is then the only answer);
  - the real pool's slot0 and liquidity at the opening, every hour block, the bid and the decision block;
  - every v3 Swap event of the pool in (opening, decision] (eth_getLogs, 10,000-block windows).
Rules from src/rangecall/RangeCallHook.sol (own code): _reached (stock currency0: tick >= edge, else tick < edge),
_distance, MIN_BID_DISTANCE_TICKS = 50; entry edge tickLower (currency0) / tickUpper, cap edge tickUpper / tickLower;
a strike-reaching swap at or before the bid block voids the sale; the first cap-reaching swap after the bid block
knocks out; otherwise the 23:59 slot0 decides (above the strike price: exercise). The endpoint is read from
CHAINSTACK_RPC_4663 and never printed or written. Raw data goes to $VCHECK_RAW (outside the repo).
Writes out/archive_classify.json.
"""
import csv
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, getcontext
from datetime import datetime, timezone
import gzip
import json
import os
import random
import time
import urllib.error
import urllib.request
from pathlib import Path

getcontext().prec = 80
HERE = Path(__file__).resolve().parent
D = HERE.parent
REPO = D.parents[1]
RUN1 = D / "evidence/run1"
RAW = Path(os.environ["VCHECK_RAW"])
RAW.mkdir(parents=True, exist_ok=True)
URL = os.environ["CHAINSTACK_RPC_4663"].strip().strip('"').strip("'")
PRE = json.loads((D / "PREREG.json").read_text())
SWAP_V3 = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
MIN_BID = 50


def rpc(method, *params):
    body = json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=list(params))).encode()
    for attempt in range(12):
        try:
            req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=90) as r:
                rep = json.load(r)
            if "error" in rep:
                raise RuntimeError(str(rep["error"])[:200])
            return rep["result"]
        except (urllib.error.URLError, OSError, json.JSONDecodeError, RuntimeError) as exc:
            if attempt == 11:
                raise RuntimeError(f"{method} failed: {type(exc).__name__}") from None
            time.sleep(2 + 2 * attempt)


def ts(b):
    return int(rpc("eth_getBlockByNumber", hex(b), False)["timestamp"], 16)


def slot0(pool, b):
    r = rpc("eth_call", dict(to=pool, data="0x3850c7bd"), hex(b))[2:]
    sq = int(r[0:64], 16)
    t = int(r[64:128], 16)
    t = t - 2**256 if t >= 2**255 else t
    return sq, t


def liquidity(pool, b):
    return int(rpc("eth_call", dict(to=pool, data="0x1a686502"), hex(b)), 16)


# TickMath.getSqrtPriceAtTick, constants from lib/v4-periphery/lib/v4-core/src/libraries/TickMath.sol
K = [0xfff97272373d413259a46990580e213a, 0xfff2e50f5f656932ef12357cf3c7fdcc, 0xffe5caca7e10e4e61c3624eaa0941cd0,
     0xffcb9843d60f6159c9db58835c926644, 0xff973b41fa98c081472e6896dfb254c0, 0xff2ea16466c96a3843ec78b326b52861,
     0xfe5dee046a99a2a811c461f1969c3053, 0xfcbe86c7900a88aedcffc83b479aa3a4, 0xf987a7253ac413176f2b074cf7815e54,
     0xf3392b0822b70005940c7a398e4b70f3, 0xe7159475a2c29b7443b29c7fa6e889d9, 0xd097f3bdfd2022b8845ad8f792aa5825,
     0xa9f746462d870fdf8a65dc1f90e061e5, 0x70d869a156d2a1b890bb3df62baf32f7, 0x31be135f97d08fd981231505542fcfa6,
     0x9aa508b5b7a84e1c677de54f3e99bc9, 0x5d6af8dedb81196699c329225ee604, 0x2216e584f5fa1ea926041bedfe98,
     0x48a170391f7dc42444e8fa2]


def sqrt_at(tick):
    a = abs(tick)
    p = 0xfffcb933bd6fad37aa2d162d1a594001 if a & 1 else 1 << 128
    for i, k in enumerate(K):
        if a & (2 << i):
            p = (p * k) >> 128
    if tick > 0:
        p = (2**256 - 1) // p
    return (p >> 32) + (1 if p % (1 << 32) else 0)


def price(sq, b0):
    p = (Decimal(sq) / Decimal(2**96)) ** 2
    return p * 10**12 if b0 else Decimal(10**12) / p


def swaps(pool, lo, hi, key):
    f = RAW / f"swaps-{key}.json.gz"
    if f.exists():
        return json.load(gzip.open(f, "rt"))
    out = []
    a = lo
    while a <= hi:
        b = min(a + 9999, hi)
        for lg in rpc("eth_getLogs", dict(address=pool, topics=[SWAP_V3], fromBlock=hex(a), toBlock=hex(b))):
            w = lg["data"][2:]
            t = int(w[256:320], 16)
            t = t - 2**256 if t >= 2**255 else t
            out.append([int(lg["blockNumber"], 16), int(lg["logIndex"], 16), int(w[128:192], 16), t, lg["transactionHash"]])
        a = b + 1
    out.sort()
    with gzip.open(f, "wt") as fh:
        json.dump(out, fh)
    return out


def day_check(tok, day):
    pool = PRE["pools"][tok]["pool"]
    b0 = PRE["pools"][tok]["stockIsCurrency0"]
    ev = json.loads((RUN1 / tok / f"{day}.json").read_text())
    pp = ev["pricePath"]
    bd = pp["boundaries"]
    mid = int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())
    op, bid, dec = bd["opening"], bd["bid"], bd["decision"]
    hours = bd["hours"]
    hdr = dict(opening=ts(op) < mid <= ts(op + 1), bid=ts(bid - 1) < mid + 7140 <= ts(bid),
               decision=ts(dec) < mid + 86340 <= ts(dec + 1),
               hours=all(ts(v - 1) < mid + int(k[4:]) * 3600 <= ts(v) for k, v in hours.items()))
    s_open = slot0(pool, op)
    liq_open = liquidity(pool, op)
    res = dict(token=tok, day=day, headerChecks=hdr, openTick=s_open[1], liquidityAtOpen=liq_open,
               fork=ev["outcome"])
    # marks at end-of-block blocks against the archive
    mark_blocks = {"opening": op, "bid": bid, "decision": dec, **hours}
    arch = {k: slot0(pool, b) for k, b in mark_blocks.items()}
    ev_marks = {m["kind"]: m for m in pp["marks"]}
    res["marksEqualArchive"] = all(ev_marks[k]["sqrtPriceX96"] == arch[k][0] and ev_marks[k]["tick"] == arch[k][1]
                                   and ev_marks[k]["block"] == mark_blocks[k] for k in mark_blocks if k in ev_marks)
    res["marksCompared"] = sum(1 for k in mark_blocks if k in ev_marks)
    if liq_open == 0:
        res.update(liquidityHour01=liquidity(pool, hours["hour01"]), liquidityBid=liquidity(pool, bid),
                   tickHour01=arch["hour01"][1], tickBid=arch["bid"][1], archiveClass="notForked (zero liquidity)")
        return res
    u = s_open[1] if b0 else -s_open[1]
    center = -((-u) // 10) * 10
    near, far = center + 200, center + 690
    lo_t, hi_t = (near, far) if b0 else (-far, -near)
    strike_edge, cap_edge = (lo_t, hi_t) if b0 else (hi_t, lo_t)
    reached = (lambda t, e: t >= e) if b0 else (lambda t, e: t < e)
    sw = swaps(pool, op + 1, dec, f"{tok}-{day}")
    entry = next((s for s in sw if s[0] <= bid and reached(s[3], strike_edge)), None)
    bid_tick = arch["bid"][1]
    dist = lo_t - bid_tick if b0 else bid_tick - hi_t
    cap = next((s for s in sw if s[0] > bid and reached(s[3], cap_edge)), None)
    dsq, dtk = arch["decision"]
    strike_sq = sqrt_at(strike_edge)
    mark_p, strike_p = price(dsq, b0), price(strike_sq, b0)
    above_tick = reached(dtk, strike_edge)
    above_price = mark_p > strike_p
    if entry:
        cls = "void"
    elif dist < MIN_BID:
        cls = "unsold"
    elif cap:
        cls = "knockOut"
    else:
        cls = "liveExercise" if above_price else "lapse"
    rs = pp["realSwapPath"]
    res.update(geometry=dict(tickLower=lo_t, tickUpper=hi_t), geometryEqualsRun1=pp["geometry"]["tickLower"] == lo_t
               and pp["geometry"]["tickUpper"] == hi_t, swaps=len(sw), run1SwapsInTerm=rs["swapsInTerm"],
               entrySwap=entry, bidTick=bid_tick, distanceToStrike=dist, capSwap=cap,
               decisionTick=dtk, decisionUSDG=f"{mark_p:.6f}", strikeUSDG=f"{strike_p:.6f}",
               aboveStrikeByTick=above_tick, aboveStrikeByPrice=above_price, archiveClass=cls,
               run1Mark=dict((k, (ev_marks[k]["block"], ev_marks[k]["logIndex"])) for k in ("entrySwap", "capSwap") if k in ev_marks))
    if cap and "capSwap" in ev_marks:
        res["capSwapEqualsRun1"] = (ev_marks["capSwap"]["block"], ev_marks["capSwap"]["logIndex"]) == (cap[0], cap[1])
    if entry and "entrySwap" in ev_marks:
        res["entrySwapEqualsRun1"] = (ev_marks["entrySwap"]["block"], ev_marks["entrySwap"]["logIndex"]) == (entry[0], entry[1])
    return res


def main():
    every = [(t, x) for t in ("NVDA", "QQQ", "SPCX") for x in PRE["days"]["list"][t]]
    drawn = sorted(random.Random(20261209).sample(every, 20))
    ko = [(t, f.stem) for t in ("NVDA", "QQQ", "SPCX") for f in sorted((RUN1 / t).glob("20*.json"))
          if json.loads(f.read_text())["outcome"] == "knockOut"]
    sample = sorted(set(drawn) | set(ko) | {("SPCX", "2026-07-24")})
    terms = {(r["asset"], r["date"]): r["outcome"] for r in csv.DictReader(open(REPO / "research/floor-curator/results/terms.csv"))}
    with ThreadPoolExecutor(4) as ex:
        rows = list(ex.map(lambda td: day_check(*td), sample))
    MAP = dict(lapse="lapse", liveExercise="exercise", knockOut="knockOut", void="void", unsold="too close")
    for r in rows:
        r["model"] = terms.get((r["token"], r["day"]))
        r["archiveEqualsFork"] = r["archiveClass"] == r["fork"] or (r["fork"] == "notForked" and r["archiveClass"].startswith("notForked"))
        r["archiveEqualsModel"] = MAP.get(r["archiveClass"]) == r["model"]
    out = dict(seed=20261209, drawn=[" ".join(x) for x in drawn], knockOutDays=[" ".join(x) for x in ko], rows=rows,
               allArchiveEqualsFork=all(r["archiveEqualsFork"] for r in rows),
               allHeaders=all(all(r["headerChecks"].values()) for r in rows),
               allMarks=all(r["marksEqualArchive"] for r in rows))
    (HERE / "out").mkdir(exist_ok=True)
    (HERE / "out/archive_classify.json").write_text(json.dumps(out, indent=1) + "\n")
    for r in rows:
        print(r["token"], r["day"], r["fork"], r["archiveClass"], r.get("model"), r["archiveEqualsFork"], r["archiveEqualsModel"],
              all(r["headerChecks"].values()), r["marksEqualArchive"], r.get("swaps"), r.get("run1SwapsInTerm"), r.get("capSwap", [None])[:2] if r.get("capSwap") else None)


if __name__ == "__main__":
    main()
