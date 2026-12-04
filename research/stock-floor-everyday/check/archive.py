#!/usr/bin/env python3
"""Independent archive reads for the stock-floor-everyday check (read-only, stdlib only).

Does not import any file of the builder. For every token and UTC day in PREREG.json:
  - day boundaries found here by batched k-ary search on block headers (opening, hour01..hour23, bid, decision),
    each confirmed by the two headers around it;
  - end-of-block slot0() of the real Uniswap v3 pool at every boundary block (archive eth_call);
  - every v3 Swap event of the pool in (opening, decision] (eth_getLogs, 10,000-block windows).
Raw results go to $VCHECK_DIR (outside the repo). The endpoint is read from $CHAINSTACK_RPC_4663 and is never
printed or written.

  VCHECK_DIR=<scratch> python3 research/stock-floor-everyday/check/archive.py
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import gzip
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
PREREG = json.loads((HERE.parent / "PREREG.json").read_text())
DAYS = PREREG["days"]["list"]
POOLS = {s: PREREG["pools"][s]["pool"] for s in ("NVDA", "SPCX")}
SWAP_V3 = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
SLOT0 = "0x3850c7bd"
OUT = Path(os.environ["VCHECK_DIR"]) / "raw"
OUT.mkdir(parents=True, exist_ok=True)
URL = os.environ["CHAINSTACK_RPC_4663"].strip().strip('"').strip("'")
LOCK = threading.Lock()
COUNT = {"requests": 0, "items": 0}


def redact(s):
    return re.sub(r"https?://\S+", "<url>", str(s).replace(URL, "<url>"))


RATE = float(os.environ.get("VCHECK_RATE", "18"))  # JSON-RPC items per second, all threads together
_next = [0.0]


def throttle(items):
    with LOCK:
        now = time.time()
        start = max(now, _next[0])
        _next[0] = start + items / RATE
    if start > now:
        time.sleep(start - now)


def post(payload):
    throttle(len(payload) if isinstance(payload, list) else 1)
    body = json.dumps(payload).encode()
    for attempt in range(8):
        try:
            req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as r:
                reply = json.load(r)
            with LOCK:
                COUNT["requests"] += 1
                COUNT["items"] += len(payload) if isinstance(payload, list) else 1
            return reply
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
            if attempt == 7:
                raise RuntimeError(redact(f"request failed: {type(exc).__name__} {exc}")) from None
            time.sleep(1 + 2 * attempt)


def limited(reply):
    items = reply if isinstance(reply, list) else [reply]
    return any(isinstance(r, dict) and isinstance(r.get("error"), dict) and r["error"].get("code") in (-32005, 429)
               for r in items) or isinstance(reply, dict) and reply.get("error", {}).get("code") in (-32005, 429)


def post_retry(payload):
    for attempt in range(30):
        reply = post(payload)
        if not limited(reply):
            return reply
        with LOCK:
            COUNT["rateLimited"] = COUNT.get("rateLimited", 0) + 1
        time.sleep(0.5 + 0.5 * attempt)
    raise RuntimeError("rate limited 30 times in a row")


def rpc(method, *params):
    reply = post_retry(dict(jsonrpc="2.0", id=1, method=method, params=list(params)))
    if "error" in reply:
        raise RuntimeError(redact(f"{method}: {reply['error']}"))
    return reply["result"]


HEADERS = {}


def headers(blocks):
    need = sorted({b for b in blocks if b not in HEADERS})
    for i in range(0, len(need), 10):
        chunk = need[i:i + 10]
        reply = post_retry([dict(jsonrpc="2.0", id=k, method="eth_getBlockByNumber", params=[hex(b), False])
                      for k, b in enumerate(chunk)])
        by_id = {r["id"]: r for r in reply}
        for k, b in enumerate(chunk):
            r = by_id[k]
            if "error" in r or r.get("result") is None:
                raise RuntimeError(redact(f"header {b}: {r.get('error')}"))
            with LOCK:
                HEADERS[b] = int(r["result"]["timestamp"], 16)
    return {b: HEADERS[b] for b in blocks}


def first_at_or_after(t, guess):
    """Smallest block with timestamp >= t, by k-ary search on batched headers."""
    lo, hi = guess - 60000, guess + 60000
    h = headers([lo, hi])
    while h[lo] >= t:
        lo -= 120000
        h = headers([lo])
    while h[hi] < t:
        hi += 120000
        h = headers([hi])
    # invariant: ts(lo) < t <= ts(hi)
    while hi - lo > 1:
        step = max(1, (hi - lo) // 64)
        pts = list(range(lo, hi + 1, step))
        if pts[-1] != hi:
            pts.append(hi)
        h = headers(pts)
        new_lo = max(b for b in pts if h[b] < t)
        new_hi = min(b for b in pts if h[b] >= t)
        lo, hi = new_lo, new_hi
    hb = headers([hi - 1, hi])
    assert hb[hi - 1] < t <= hb[hi]
    return hi


def midnight(day):
    return int(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())


def boundaries(day, anchor):
    path = OUT / f"bounds-{day}.json"
    if path.exists():
        return json.loads(path.read_text())
    a_block, a_ts = anchor
    rate = 9.5

    def guess(t):
        return int(a_block + (t - a_ts) * rate)

    m = midnight(day)
    targets = {"open": m}
    for hh in range(1, 24):
        targets[f"hour{hh:02d}"] = m + hh * 3600
    targets["bid"] = m + 3600 + 59 * 60
    targets["decision"] = m + 23 * 3600 + 59 * 60
    hyp = json.loads((HERE.parent / "evidence/run1/NVDA" / f"{day}.json").read_text())["pricePath"]["boundaries"]
    hyp_first = {"open": hyp["opening"] + 1, "bid": hyp["bid"], "decision": hyp["decision"] + 1, **hyp["hours"]}
    found, searched = {}, []
    for k, t in targets.items():
        b = hyp_first[k]
        hb = headers([b - 1, b])
        if hb[b - 1] < t <= hb[b]:  # timestamps never decrease, so this block is the unique answer
            found[k] = b
        else:
            found[k] = first_at_or_after(t, guess(t))
            searched.append(k)
    res = {"day": day, "midnightTs": m,
           "opening": found["open"] - 1,  # last block with ts < midnight
           "bid": found["bid"],  # first block with ts >= 01:59
           "decision": found["decision"] - 1,  # last block with ts < 23:59
           "hours": {k: v for k, v in found.items() if k.startswith("hour")},
           "method": "run1 block taken as a hypothesis and accepted only if ts(b-1) < target <= ts(b); otherwise searched",
           "searched": searched}
    hb = headers([res["opening"], res["opening"] + 1, res["bid"] - 1, res["bid"], res["decision"],
                  res["decision"] + 1])
    res["headerChecks"] = {
        "opening": hb[res["opening"]] < m <= hb[res["opening"] + 1],
        "bid": hb[res["bid"] - 1] < targets["bid"] <= hb[res["bid"]],
        "decision": hb[res["decision"]] < targets["decision"] <= hb[res["decision"] + 1]}
    res["timestamps"] = {str(b): HEADERS[b] for b in [res["opening"], res["bid"], res["decision"],
                                                       *res["hours"].values()]}
    path.write_text(json.dumps(res))
    return res


def slot0(pool, block):
    raw = rpc("eth_call", {"to": pool, "data": SLOT0}, hex(block))
    w = [int(raw[2 + 64 * i: 2 + 64 * (i + 1)], 16) for i in range(2)]
    tick = w[1] - 2**256 if w[1] >= 2**255 else w[1]
    return [str(w[0]), tick]


def get_logs(pool, lo, hi):
    out = []
    a = lo
    while a <= hi:
        b = min(hi, a + 9999)
        logs = rpc("eth_getLogs", {"address": pool, "topics": [SWAP_V3], "fromBlock": hex(a), "toBlock": hex(b)})
        for lg in logs:
            bn = int(lg["blockNumber"], 16)
            assert a <= bn <= b and lg["address"].lower() == pool and lg["topics"][0] == SWAP_V3
            if lg.get("removed"):
                continue
            data = lg["data"][2:]
            words = [int(data[64 * i:64 * (i + 1)], 16) for i in range(5)]
            sq, liq, tk = words[2], words[3], words[4]
            tk = tk - 2**256 if tk >= 2**255 else tk
            out.append([bn, int(lg["logIndex"], 16), str(sq), tk, str(liq), lg["transactionHash"]])
        a = b + 1
    out.sort(key=lambda r: (r[0], r[1]))
    return out


def day_job(sym, day, b):
    path = OUT / f"{sym}-{day}.json.gz"
    if path.exists():
        return
    pool = POOLS[sym]
    marks = {"opening": b["opening"], **b["hours"], "bid": b["bid"], "decision": b["decision"]}
    s0 = {k: [blk, *slot0(pool, blk)] for k, blk in marks.items()}
    swaps = get_logs(pool, b["opening"] + 1, b["decision"])
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt") as f:
        json.dump({"symbol": sym, "day": day, "pool": pool, "slot0": s0, "swaps": swaps}, f)
    tmp.replace(path)
    print(sym, day, len(swaps), "swaps", flush=True)


def main():
    assert rpc("eth_chainId") == hex(4663), "endpoint is not chain 4663"
    head = int(rpc("eth_blockNumber"), 16)
    a_ts = headers([head])[head]
    t0 = time.time()
    with ThreadPoolExecutor(4) as ex:
        bounds = dict(zip(DAYS, ex.map(lambda d: boundaries(d, (head, a_ts)), DAYS)))
    print("boundaries done", round(time.time() - t0), "s", COUNT, flush=True)
    jobs = [(s, d) for d in DAYS for s in ("NVDA", "SPCX")]
    with ThreadPoolExecutor(int(os.environ.get("VCHECK_THREADS", "6"))) as ex:
        list(ex.map(lambda j: day_job(j[0], j[1], bounds[j[1]]), jobs))
    print("done", round(time.time() - t0), "s", COUNT, flush=True)
    (OUT / "requests.json").write_text(json.dumps(COUNT))


if __name__ == "__main__":
    sys.exit(main())
