#!/usr/bin/env python3
"""Step 1: pull every Swap of the five stock pools from creation to the pinned head, and the UTC day boundary blocks.

Read-only JSON-RPC. v3 swaps: CHAINSTACK_RPC_4663 eth_getLogs in 10,000-block windows with one address array.
v4 SPY swaps: keyless public Robinhood RPC (PoolManager, topic1 = poolId), windows shrink on the 10,000-log cap.
Each window is cached compactly under ./cache (block, logIndex, pool index, tick, sqrtPriceX96, block timestamp).
Outputs: results/01-pools.json, results/01-days.json; cache/swaps-<symbol>.json.gz (ordered compact paths).
"""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import sr_common as S

C = S.C


def code_size(r, addr, block):
    return (len(r.call("eth_getCode", [addr, hex(block)])) - 2) // 2


def creation_block(r, addr):
    lo, hi = 0, S.HEAD
    assert code_size(r, addr, hi) > 0
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if code_size(r, addr, mid) > 0:
            hi = mid
        else:
            lo = mid
    return hi


def v4_init_block(pub, pool_id):
    step = 9_000_000
    for a in range(0, S.HEAD + 1, step):
        b = min(S.HEAD, a + step - 1)
        logs = pub.call("eth_getLogs", [{"address": S.PM, "topics": [S.T_V4_INIT, pool_id], "fromBlock": hex(a), "toBlock": hex(b)}])
        if logs:
            return int(logs[0]["blockNumber"], 16)
    raise SystemExit("v4 Initialize not found")


def compact_v3(logs, index):
    out = []
    for l in logs:
        w = C.words(l["data"])
        tick = S.s32(w[4])
        ts = int(l["blockTimestamp"], 16) if l.get("blockTimestamp") else 0
        out.append([int(l["blockNumber"], 16), int(l["logIndex"], 16), index[l["address"].lower()], tick, str(int(w[2], 16)), ts])
    return out


def compact_v4(logs):
    out = []
    for l in logs:
        w = C.words(l["data"])  # amount0, amount1, sqrtPriceX96, liquidity, tick, fee
        out.append([int(l["blockNumber"], 16), int(l["logIndex"], 16), 0, S.s32(w[4]), str(int(w[2], 16)), 0])
    return out


def v3_window(r, addrs, index, lo, hi):
    f = S.CACHE / "v3" / f"{lo}-{hi}.json.gz"
    if f.exists():
        return S.read_json(f)
    logs = r.call("eth_getLogs", [{"address": addrs, "topics": [S.T_V3_SWAP], "fromBlock": hex(lo), "toBlock": hex(hi)}])
    rows = compact_v3(logs, index)
    f.parent.mkdir(exist_ok=True)
    S.write_json(f, rows, gz=True)
    return rows


def v4_range(pub, pool_id, lo, hi):
    """Public RPC, adaptive windows; caches each answered window."""
    d = S.CACHE / "v4-spy"
    d.mkdir(exist_ok=True)
    out, a, span = [], lo, 2_000_000
    while a <= hi:
        b = min(hi, a + span - 1)
        f = d / f"{a}-{b}.json.gz"
        if f.exists():
            out += S.read_json(f)
            a = b + 1
            continue
        hit = sorted(d.glob(f"{a}-*.json.gz"))
        if hit:
            b = int(hit[0].name.split("-")[1].split(".")[0])
            out += S.read_json(hit[0])
            a = b + 1
            continue
        try:
            logs = pub.call("eth_getLogs", [{"address": S.PM, "topics": [S.T_V4_SWAP, pool_id], "fromBlock": hex(a), "toBlock": hex(b)}])
        except C.RpcError as e:
            if span <= 1000:
                raise
            span //= 2
            continue
        rows = compact_v4(logs)
        S.write_json(f, rows, gz=True)
        out += rows
        a = b + 1
        if len(logs) < 4000:
            span = min(9_000_000, span * 2)
    return out


def main():
    t0 = time.time()
    r = S.rpc()
    pub = C.public_rpc_4663()
    pools_f = S.RESULTS / "01-pools.json"
    pools = S.read_json(pools_f) if pools_f.exists() else {}
    for t in S.TOKENS:
        if t["symbol"] in pools:
            continue
        b = creation_block(r, t["pool"]) if t["venue"] == "v3" else v4_init_block(pub, t["pool"])
        ts = int(r.call("eth_getBlockByNumber", [hex(b), False])["timestamp"], 16)
        pools[t["symbol"]] = {**t, "createdBlock": b, "createdUtc": datetime.fromtimestamp(ts, timezone.utc).isoformat()}
        print(t["symbol"], "created", b, pools[t["symbol"]]["createdUtc"], flush=True)
    S.write_json(pools_f, pools, indent=1)

    v3 = [t for t in S.TOKENS if t["venue"] == "v3"]
    addrs = [t["pool"] for t in v3]
    index = {a: i for i, a in enumerate(addrs)}
    if not all((S.CACHE / f"swaps-{t['symbol']}.json.gz").exists() and "swaps" in pools[t["symbol"]] for t in S.TOKENS):
        lo = min(pools[t["symbol"]]["createdBlock"] for t in v3)
        spans = [(a, min(S.HEAD, a + 9_999)) for a in range(lo, S.HEAD + 1, 10_000)]
        print(f"v3: {len(spans)} windows from {lo}", flush=True)
        rows, done = [], [0]

        def one(sp):
            x = v3_window(r, addrs, index, *sp)
            done[0] += 1
            if done[0] % 500 == 0:
                print(f"  v3 {done[0]}/{len(spans)} windows {time.time() - t0:.0f}s req {r.n}", flush=True)
            return x

        with ThreadPoolExecutor(12) as ex:
            for x in ex.map(one, spans):
                rows.extend(x)
        rows.sort(key=lambda z: (z[0], z[1]))
        for t in v3:
            i = index[t["pool"]]
            path = [[b, li, tick, sq, ts] for b, li, k, tick, sq, ts in rows if k == i]
            S.write_json(S.CACHE / f"swaps-{t['symbol']}.json.gz", path, gz=True)
            pools[t["symbol"]]["swaps"] = len(path)
            print(t["symbol"], len(path), "swaps", flush=True)

        spy = pools["SPY"]
        path = v4_range(pub, spy["pool"], spy["createdBlock"], S.HEAD)
        path.sort(key=lambda z: (z[0], z[1]))
        path = [[b, li, tick, sq, ts] for b, li, k, tick, sq, ts in path]
        S.write_json(S.CACHE / "swaps-SPY.json.gz", path, gz=True)
        pools["SPY"]["swaps"] = len(path)
        print("SPY", len(path), "swaps", flush=True)
        S.write_json(pools_f, pools, indent=1)

    # Day boundaries: opening (last block < 00:00), bid (first block >= 01:59), decision (last block < 23:59).
    # Brackets come from the swap logs' own block timestamps (Chainstack fills log.blockTimestamp); the exact
    # boundary block inside each bracket is then found from headers.
    h = S.Headers(r)
    anchors = {}
    for t in v3:
        for row in S.read_json(S.CACHE / f"swaps-{t['symbol']}.json.gz"):
            anchors[row[0]] = row[4]
    ab = sorted(anchors)
    ats = [anchors[b] for b in ab]
    assert all(x <= y for x, y in zip(ats, ats[1:])), "log timestamps not monotonic"
    from bisect import bisect_left

    def first_at_or_after(t):
        i = bisect_left(ats, t)
        lo = ab[i - 1] if i > 0 else lo0
        hi = ab[i] if i < len(ab) else S.HEAD
        if hi - lo <= 200:
            span = list(range(lo + 1, hi + 1))
            for b, x in zip(span, h.get_many(span)):
                if x >= t:
                    return b
            return hi
        return h.first_at_or_after(t, lo, hi)

    lo0 = min(p["createdBlock"] for p in pools.values())
    first = min(datetime.fromisoformat(p["createdUtc"]).date() for p in pools.values()) + timedelta(days=1)
    last = date.fromisoformat(S.LAST_DAY)
    days_f = S.RESULTS / "01-days.json"
    days = {}
    head_ts = h.get(S.HEAD)
    def one_day(d):
        mid = int(datetime.combine(d, datetime.min.time(), timezone.utc).timestamp())
        row = {"midnightTs": mid, "opening": first_at_or_after(mid) - 1, "bid": first_at_or_after(mid + 119 * 60)}
        if mid + 86340 <= head_ts:
            row["decision"] = first_at_or_after(mid + 23 * 3600 + 59 * 60) - 1
        return str(d), row

    span = [first + timedelta(days=i) for i in range((last - first).days + 2)]
    with ThreadPoolExecutor(8) as ex:
        days = dict(ex.map(one_day, span))
    h.save()
    # verify boundary semantics on every day with exact headers
    for key, row in days.items():
        mid = row["midnightTs"]
        a, a1, bd, bd0 = h.get_many([row["opening"], row["opening"] + 1, row["bid"], row["bid"] - 1])
        assert a < mid <= a1 and bd0 < mid + 7140 <= bd, key
        if "decision" in row:
            x, x1 = h.get_many([row["decision"], row["decision"] + 1])
            assert x < mid + 86340 <= x1, key
            row["exerciseTs"] = x1
        row["bidTs"] = bd
    h.save()
    S.write_json(days_f, days, indent=1)
    print(f"done {time.time() - t0:.0f}s, chainstack requests {r.n}, public requests {pub.n}", flush=True)


if __name__ == "__main__":
    main()
