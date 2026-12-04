#!/usr/bin/env python3
"""Step 1: UTC day boundary blocks, recomputed from block headers with research/stock-replay's definitions.

opening = last block with timestamp < 00:00 UTC; bid = first block with timestamp >= 01:59:00; decision = last block
with timestamp < 23:59:00 (exercise = decision + 1). Swap timestamps of the cached paths (block -> timestamp, exact,
from the logs' blockTimestamp) bracket each boundary; headers finish the search. Every boundary is verified with the
headers of the block and its neighbour. Output: results/01-days.json (same fields as stock-replay's 01-days.json).
"""
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import dr_common as D
from rpcx import Rpc


class Headers:
    def __init__(self, r):
        self.r = r
        self.f = D.CACHE / "timestamps.json"
        self.ts = {int(k): v for k, v in D.read_json(self.f).items()} if self.f.exists() else {}

    def many(self, blocks):
        need = sorted({b for b in blocks if b not in self.ts})
        for i in range(0, len(need), 10):
            chunk = need[i:i + 10]
            res = self.r.batch([("eth_getBlockByNumber", [hex(b), False]) for b in chunk])
            for b, h in zip(chunk, res):
                if h is None:
                    h = self.r.call("eth_getBlockByNumber", [hex(b), False])
                self.ts[b] = int(h["timestamp"], 16)
        return [self.ts[b] for b in blocks]

    def first_at_or_after(self, t, lo, hi):
        """smallest block in [lo, hi] with ts >= t; requires ts(lo) < t <= ts(hi)."""
        while hi - lo > 1:
            # probe 9 evenly spaced blocks per round trip
            step = max(1, (hi - lo) // 10)
            probes = list(range(lo + step, hi, step))[:9]
            got = self.many(probes)
            nlo, nhi = lo, hi
            for b, x in zip(probes, got):
                if x < t:
                    nlo = b
                else:
                    nhi = b
                    break
            lo, hi = nlo, nhi
        return hi

    def save(self):
        D.write_json(self.f, {str(k): v for k, v in self.ts.items()})


def main():
    r = Rpc()
    h = Headers(r)
    anchors = {}
    first = None
    for t in D.TOKENS:
        rows = D.swaps(t["symbol"])
        for row in rows[:: max(1, len(rows) // 400000)]:
            anchors[row[0]] = row[4]
        d0 = datetime.fromtimestamp(rows[0][4], timezone.utc).date()
        first = d0 if first is None else min(first, d0)
    ab = sorted(anchors)
    at = [anchors[b] for b in ab]
    assert all(at[i] <= at[i + 1] for i in range(len(at) - 1))
    head_ts = h.many([D.HEAD])[0]

    def bracket(t):
        i = bisect_left(at, t)
        lo = ab[i - 1] if i > 0 else 0
        hi = ab[i] if i < len(ab) else D.HEAD
        return lo, hi

    def first_ge(t):
        lo, hi = bracket(t)
        tl, th = h.many([lo, hi])
        assert tl < t <= th, (t, lo, hi, tl, th)
        return h.first_at_or_after(t, lo, hi)

    keys = []
    d = first
    last = date.fromisoformat(D.LAST_DAY) + timedelta(days=1)
    while d <= last:
        keys.append(d)
        d += timedelta(days=1)

    def one(d):
        mid = int(datetime.combine(d, datetime.min.time(), timezone.utc).timestamp())
        row = {"midnightTs": mid, "opening": first_ge(mid) - 1, "bid": first_ge(mid + 7140)}
        if mid + 86340 <= head_ts:
            row["decision"] = first_ge(mid + 86340) - 1
        return str(d), row

    days = {}
    with ThreadPoolExecutor(8) as ex:
        for k, row in ex.map(one, keys):
            days[k] = row
            if len(days) % 20 == 0:
                print("  days", len(days), "requests", r.n, flush=True)
    for key, row in days.items():
        mid = row["midnightTs"]
        a, a1, bd, bd0 = h.many([row["opening"], row["opening"] + 1, row["bid"], row["bid"] - 1])
        assert a < mid <= a1 and bd0 < mid + 7140 <= bd, key
        if "decision" in row:
            x, x1 = h.many([row["decision"], row["decision"] + 1])
            assert x < mid + 86340 <= x1, key
            row["exerciseTs"] = x1
        row["bidTs"] = bd
    h.save()
    D.write_json(D.RESULTS / "01-days.json", days, indent=1)
    print(f"{len(days)} days {min(days)}..{max(days)}, requests {r.n}")


if __name__ == "__main__":
    main()
