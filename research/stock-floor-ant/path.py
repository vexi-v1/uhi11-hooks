"""Real sampled price path of the ANT/USDG v3 pool on Robinhood Chain 4663, one daily term per UTC day (archive).

Rule fixed in PREREG.json before any ANT path was fetched (same rule on every day):
  * Days: every complete UTC day from the pool's first full day (the first day whose opening block is at or after
    the pool's first Swap) through 2026-12-02.
  * Boundaries: opening = last block before 00:00 UTC; hourNN = first block at or after NN:00; bid = first block
    at or after 01:59:00; decision = last block before 23:59:00. Found from block headers.
  * Geometry (research/stock-floor): u = -tick; center = ceil(u_open / 10) * 10; strike u = center + 200;
    cap u = center + 690.
  * Marks: end-of-block slot0() of the real pool at opening, hour01..hour23, bid and decision; plus the post-swap
    state of the first Swap in (opening, bid] that enters the range (entrySwap) and of the first Swap in
    (bid, decision] that ends beyond the cap (capSwap), from the pool's own Swap events.
  * Moves inside a block or between marks are not replayed, except the two swap marks.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
import threading

import forklib as F

POOL = "0x75ae79fd767a7cc410ab4eed13f8d3498e878d6a"
STOCK = "0xbbb6c29bcc3a1028a2b54310df73f4f7a3bcb373"
CREATED_BLOCK = 116710132  # research/stock-replay/results/01-pools.json (first block with pool code)
LAST_DAY = "2026-12-02"
BASE_IS_C0 = False
T_V3_SWAP = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
WINDOW = 10_000  # eth_getLogs block window
REPLAY_DAYS = F.ROOT / "research/stock-replay/results/01-days.json"

_lock = threading.Lock()


def _signed24(x):
    return x - 2**256 if x >= 2**255 else x


class Headers:
    def __init__(self, archive):
        self.a = archive
        self.path = F.CACHE / "headers.json"
        F.CACHE.mkdir(exist_ok=True)
        self.ts = {int(k): v[0] for k, v in json.loads(self.path.read_text()).items()} if self.path.exists() else {}
        self.hash = {int(k): v[1] for k, v in json.loads(self.path.read_text()).items()} if self.path.exists() else {}

    def get(self, block):
        if block not in self.ts:
            h = self.a.rpc("eth_getBlockByNumber", hex(block), False)
            with _lock:
                self.ts[block] = int(h["timestamp"], 16)
                self.hash[block] = h["hash"]
        return self.ts[block]

    def save(self):
        with _lock:
            self.path.write_text(json.dumps({str(k): [self.ts[k], self.hash[k]] for k in sorted(self.ts)}))

    def first_at_or_after(self, t, lo, hi):
        """Smallest block in [lo, hi] with timestamp >= t; requires ts(lo) < t <= ts(hi)."""
        F.demo.check(self.get(lo) < t <= self.get(hi), "Bracket does not contain the target time")
        while hi - lo > 1:
            tl, th = self.get(lo), self.get(hi)
            guess = lo + int((t - tl) * (hi - lo) / max(1, th - tl))
            for probe in sorted({min(hi - 1, max(lo + 1, guess + dlt)) for dlt in (-20, 0, 20)}):
                if self.get(probe) < t:
                    lo = max(lo, probe)
                else:
                    hi = min(hi, probe)
                    break
            if hi - lo > 1:
                mid = (lo + hi) // 2
                if self.get(mid) < t:
                    lo = mid
                else:
                    hi = mid
        return hi


def _midnight(day):
    return int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp())


def logs_window(archive, lo, hi):
    path = F.CACHE / "logs" / f"{lo}-{hi}.json"
    if path.exists():
        return json.loads(path.read_text())
    raw = archive.rpc("eth_getLogs", dict(address=POOL, topics=[T_V3_SWAP], fromBlock=hex(lo), toBlock=hex(hi)))
    rows = []
    for l in raw:
        w = F.demo.words(l["data"])  # amount0, amount1, sqrtPriceX96, liquidity, tick
        F.demo.check(l["address"].lower() == POOL and not l.get("removed"), "Unexpected log")
        rows.append([int(l["blockNumber"], 16), int(l["logIndex"], 16), w[2], _signed24(w[4]), l["transactionHash"]])
    rows.sort(key=lambda r: (r[0], r[1]))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows))
    return rows


def swaps(archive, lo, hi):
    """Every Swap of the pool in blocks [lo, hi], in chain order (aligned 10,000-block windows, cached)."""
    start = lo - lo % WINDOW
    wins = [(a, a + WINDOW - 1) for a in range(start, hi + 1, WINDOW)]
    with ThreadPoolExecutor(8) as ex:
        parts = list(ex.map(lambda w: logs_window(archive, *w), wins))
    return [r for part in parts for r in part if lo <= r[0] <= hi]


def first_full_day(archive, heads):
    def find():
        a = CREATED_BLOCK - CREATED_BLOCK % WINDOW
        while True:
            rows = [r for r in logs_window(archive, a, a + WINDOW - 1) if r[0] >= CREATED_BLOCK]
            if rows:
                return rows[0]
            a += WINDOW

    first = archive.cached("first-swap", find)
    ts = heads.get(first[0])
    d = datetime.fromtimestamp(ts, timezone.utc).date() + timedelta(days=1)
    # The opening block of d is the last block before d 00:00; it is at or after the first swap's block because
    # the first swap happened before midnight.
    return dict(firstSwapBlock=first[0], firstSwapLogIndex=first[1], firstSwapTx=first[4], firstSwapTimestamp=ts,
                firstFullDay=d.isoformat())


def boundaries(archive, heads, day):
    def find():
        mid = _midnight(day)
        hi = int(archive.rpc("eth_blockNumber"), 16)
        F.demo.check(heads.get(hi) > mid + 86400, "The archive head is not past the end of the day")
        opening = heads.first_at_or_after(mid, CREATED_BLOCK, hi) - 1
        hours = {}
        b = opening
        for h in range(1, 24):
            hours[f"hour{h:02d}"] = b = heads.first_at_or_after(mid + h * 3600, b, hi)
        bid = heads.first_at_or_after(mid + 7140, opening, hours["hour02"])
        decision = heads.first_at_or_after(mid + 86340, hours["hour23"], hi) - 1
        heads.save()
        return dict(day=day.isoformat(), midnightTs=mid, opening=opening, bid=bid, bidTargetTs=mid + 7140,
                    decision=decision, decisionTargetTs=mid + 86340, hours=hours)

    b = archive.cached(f"boundaries-{day.isoformat()}", find)
    # Re-check every boundary against the headers (cheap once cached).
    mid = b["midnightTs"]
    checks = dict(
        opening=heads.get(b["opening"]) < mid <= heads.get(b["opening"] + 1),
        bid=heads.get(b["bid"] - 1) < mid + 7140 <= heads.get(b["bid"]),
        decision=heads.get(b["decision"]) < mid + 86340 <= heads.get(b["decision"] + 1),
        hours=all(heads.get(v - 1) < mid + int(k[4:]) * 3600 <= heads.get(v) for k, v in b["hours"].items()))
    F.demo.check(all(checks.values()), f"Boundary check failed on {b['day']}")
    ref = json.loads(REPLAY_DAYS.read_text()).get(b["day"]) if REPLAY_DAYS.exists() else None
    cross = None
    if ref:
        cross = {k: dict(here=b[k], stockReplay=ref.get(k), equal=b[k] == ref.get(k))
                 for k in ("opening", "bid", "decision") if k in ref}
    return dict(b, headerChecks=checks, stockReplayCrossCheck=cross)


def mark(archive, heads, kind, block):
    tag = hex(block)
    slot0 = F.demo.words(archive.rpc("eth_call", {"to": POOL, "data": F.demo.calldata("slot0()")}, tag))
    liq = F.demo.words(archive.rpc("eth_call", {"to": POOL, "data": F.demo.calldata("liquidity()")}, tag))[0]
    heads.get(block)
    return dict(kind=kind, source="end-of-block slot0", block=block, logIndex=None, blockHash=heads.hash[block],
                timestamp=heads.ts[block], sqrtPriceX96=slot0[0], tick=_signed24(slot0[1]), liquidity=liq)


def geometry(open_tick):
    u_open = -open_tick
    center = -((-u_open) // 10) * 10
    near, far = center + 200, center + 690
    return dict(uOpen=u_open, center=center, nearU=near, farU=far, tickLower=-far, tickUpper=-near)


def entered(tick, g):
    return tick < g["tickUpper"]  # the hook's _reached on the strike tick (stock is currency1)


def capped(tick, g):
    return tick < g["tickLower"]  # the hook's _reached on the cap tick


def day_path(archive, heads, day):
    b = boundaries(archive, heads, day)

    def fetch_marks():
        ms = [mark(archive, heads, "opening", b["opening"])]
        ms += [mark(archive, heads, k, v) for k, v in sorted(b["hours"].items())]
        ms += [mark(archive, heads, "bid", b["bid"]), mark(archive, heads, "decision", b["decision"])]
        heads.save()
        return ms

    marks = archive.cached(f"marks-{b['day']}", fetch_marks)
    g = geometry(marks[0]["tick"])
    rows = archive.cached(f"swaps-{b['day']}", lambda: swaps(archive, b["opening"] + 1, b["decision"]))
    entry = next((r for r in rows if r[0] <= b["bid"] and entered(r[3], g)), None)
    cap = next((r for r in rows if r[0] > b["bid"] and capped(r[3], g)), None)
    extra = []
    for kind, r in (("entrySwap", entry), ("capSwap", cap)):
        if r:
            extra.append(dict(kind=kind, source="post-swap state of a real Swap event", block=r[0], logIndex=r[1],
                              transactionHash=r[4], blockHash=None, timestamp=heads.get(r[0]), sqrtPriceX96=r[2],
                              tick=r[3], liquidity=None))
    heads.save()
    path = sorted(marks + extra, key=lambda m: (m["block"], 1 if m["logIndex"] is None else 0, m["logIndex"] or 0))
    F.demo.check(path[0]["kind"] == "opening", "Path does not start at the opening")
    # Real swap-path facts used only to describe the day (not for the replay).
    ticks_after_bid = [r[3] for r in rows if r[0] > b["bid"]]
    stats = dict(swapsInTerm=len(rows), swapsAfterBid=len(ticks_after_bid),
                 maxStockPriceTickAfterBid=min(ticks_after_bid) if ticks_after_bid else None,
                 realPathEntersBeforeBid=entry is not None, realPathLatchesAfterBid=cap is not None)
    return dict(day=b["day"], boundaries=b, geometry=g, marks=path, realSwapPath=stats)


def sample(archive):
    heads = Headers(archive)
    first = first_full_day(archive, heads)
    d0 = date.fromisoformat(first["firstFullDay"])
    days = []
    d = d0
    while d <= date.fromisoformat(LAST_DAY):
        days.append(d)
        d += timedelta(days=1)
    out = dict(first=first, days=[day_path(archive, heads, x) for x in days])
    heads.save()
    return out


if __name__ == "__main__":
    import sys
    archive = F.Archive()
    s = sample(archive)
    print(json.dumps(s["first"]), file=sys.stderr)
    for p in s["days"]:
        print(p["day"], p["geometry"]["tickLower"], p["geometry"]["tickUpper"], len(p["marks"]),
              [m["kind"] for m in p["marks"] if m["kind"].endswith("Swap")], p["realSwapPath"]["swapsInTerm"],
              file=sys.stderr)
    print("requests", archive.requests, file=sys.stderr)
