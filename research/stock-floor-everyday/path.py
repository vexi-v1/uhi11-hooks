"""Real sampled price path of the NVDA/USDG and SPCX/USDG v3 pools on Robinhood Chain 4663, one daily term per UTC day.

Rule fixed in PREREG.json before any path of this folder was fetched (same rule on every day and token):
  * Days: every complete UTC day of the 30-day window 2026-11-04 .. 2026-12-03.
  * Boundaries: opening = last block before 00:00 UTC; hourNN = first block at or after NN:00; bid = first block
    at or after 01:59:00; decision = last block before 23:59:00. Found from block headers.
  * Geometry (research/stock-floor): u = tick if the stock is currency0, else -tick; center = ceil(u_open / 10) * 10;
    strike u = center + 200; cap u = center + 690.
  * Marks: end-of-block slot0() of the real pool at opening, hour01..hour23, bid and decision; plus the post-swap
    state of the first Swap in (opening, bid] that enters the range (entrySwap) and of the first Swap in
    (bid, decision] that ends beyond the cap (capSwap).

Reuse of earlier fetches (read-only; each is optional, the script fetches whatever is missing):
  * Swap events up to block 129,185,073 come from research/stock-replay/cache/swaps-<SYMBOL>.json.gz (its pinned
    head); later blocks are read with eth_getLogs. The reuse is checked at every end-of-block mark: the last swap at
    or before the mark's block must have the archive's slot0 price.
  * Day boundaries for days that research/stock-floor-ant already found (same definition) are read from its cache
    and re-checked against block headers. Its header cache seeds this folder's header cache.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import gzip
import json
import threading

import forklib as F

TOKENS = {
    "NVDA": dict(pool="0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3", stock="0xd0601ce157db5bdc3162bbac2a2c8af5320d9eec",
                 b0=False, created=15511376),
    "SPCX": dict(pool="0xc61284332117c3fb23a2a56cceffd07f7af60029", stock="0x4a0e65a3eccec6dbe60ae065f2e7bb85fae35eea",
                 b0=True, created=17268377),
}
PREREG = json.loads((F.HERE / "PREREG.json").read_text())
DAYS = PREREG["days"]["list"]
T_V3_SWAP = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
WINDOW = 10_000  # eth_getLogs block window
REPLAY_HEAD = 129185073  # research/stock-replay/sr_common.py HEAD: its swap caches cover blocks <= this
REPLAY_SWAPS = F.ROOT / "research/stock-replay/cache"
REPLAY_DAYS = F.ROOT / "research/stock-replay/results/01-days.json"
ANT_CACHE = F.ROOT / "research/stock-floor-ant/cache"
LOW_BLOCK = 15511376  # lowest bracket for header searches (NVDA pool creation)

_lock = threading.Lock()


def _signed(x):
    return x - 2**256 if x >= 2**255 else x


class Headers:
    def __init__(self, archive):
        self.a = archive
        self.path = F.CACHE / "headers.json"
        F.CACHE.mkdir(exist_ok=True)
        self.ts, self.hash = {}, {}
        for p in (ANT_CACHE / "headers.json", self.path):  # seed from stock-floor-ant, then this folder's own cache
            if p.exists():
                for k, v in json.loads(p.read_text()).items():
                    self.ts[int(k)], self.hash[int(k)] = v[0], v[1]

    def get(self, block):
        if block not in self.ts:
            h = self.a.rpc("eth_getBlockByNumber", hex(block), False)
            with _lock:
                self.ts[block] = int(h["timestamp"], 16)
                self.hash[block] = h["hash"]
        return self.ts[block]

    def save(self):
        with _lock:
            data = json.dumps({str(k): [self.ts[k], self.hash[k]] for k in sorted(self.ts)})
        tmp = self.path.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_text(data)
        tmp.replace(self.path)  # atomic, so a concurrent reader never sees a partial file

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
    d = datetime.fromisoformat(day)
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())


def _cached(archive, name, fn):
    return archive.cached(name, fn)


def boundaries(archive, heads, day, head):
    def find():
        ant = ANT_CACHE / f"boundaries-{day}.json"
        if ant.exists():
            return dict(json.loads(ant.read_text()), source="research/stock-floor-ant/cache (same definition)")
        mid = _midnight(day)
        F.demo.check(heads.get(head) > mid + 86400, "The archive head is not past the end of the day")
        ref = json.loads(REPLAY_DAYS.read_text()).get(day, {}) if REPLAY_DAYS.exists() else {}
        lo = ref["opening"] - 5000 if "opening" in ref and heads.get(ref["opening"] - 5000) < mid else LOW_BLOCK
        opening = heads.first_at_or_after(mid, lo, head) - 1
        end = heads.first_at_or_after(mid + 86400, opening, head)
        hours = {}
        b = opening
        for h in range(1, 24):
            hours[f"hour{h:02d}"] = b = heads.first_at_or_after(mid + h * 3600, b, end)
        bid = heads.first_at_or_after(mid + 7140, opening, hours["hour02"])
        decision = heads.first_at_or_after(mid + 86340, hours["hour23"], end) - 1
        return dict(day=day, midnightTs=mid, opening=opening, bid=bid, bidTargetTs=mid + 7140,
                    decision=decision, decisionTargetTs=mid + 86340, hours=hours, source="found here from headers")

    b = _cached(archive, f"boundaries-{day}", find)
    mid = b["midnightTs"]
    checks = dict(
        opening=heads.get(b["opening"]) < mid <= heads.get(b["opening"] + 1),
        bid=heads.get(b["bid"] - 1) < mid + 7140 <= heads.get(b["bid"]),
        decision=heads.get(b["decision"]) < mid + 86340 <= heads.get(b["decision"] + 1),
        hours=all(heads.get(v - 1) < mid + int(k[4:]) * 3600 <= heads.get(v) for k, v in b["hours"].items()))
    F.demo.check(all(checks.values()), f"Boundary check failed on {day}")
    ref = json.loads(REPLAY_DAYS.read_text()).get(day) if REPLAY_DAYS.exists() else None
    cross = None
    if ref:
        cross = {k: dict(here=b[k], stockReplay=ref.get(k), equal=b[k] == ref.get(k))
                 for k in ("opening", "bid", "decision") if k in ref}
    return dict(b, headerChecks=checks, stockReplayCrossCheck=cross)


def mark(archive, heads, pool, kind, block):
    tag = hex(block)
    slot0 = F.demo.words(archive.rpc("eth_call", {"to": pool, "data": F.demo.calldata("slot0()")}, tag))
    liq = F.demo.words(archive.rpc("eth_call", {"to": pool, "data": F.demo.calldata("liquidity()")}, tag))[0]
    if block not in heads.hash:
        heads.get(block)
    return dict(kind=kind, source="end-of-block slot0", block=block, logIndex=None, blockHash=heads.hash[block],
                timestamp=heads.ts[block], sqrtPriceX96=slot0[0], tick=_signed(slot0[1]), liquidity=liq)


def geometry(open_tick, b0):
    u_open = open_tick if b0 else -open_tick
    center = -((-u_open) // 10) * 10
    near, far = center + 200, center + 690
    if b0:
        return dict(uOpen=u_open, center=center, nearU=near, farU=far, tickLower=near, tickUpper=far)
    return dict(uOpen=u_open, center=center, nearU=near, farU=far, tickLower=-far, tickUpper=-near)


def u_of(tick, b0):
    return tick if b0 else -tick


def entered(tick, g, b0):
    """The hook's _reached on the strike tick."""
    return tick >= g["tickLower"] if b0 else tick < g["tickUpper"]


def capped(tick, g, b0):
    """The hook's _reached on the cap tick (the latch condition)."""
    return tick >= g["tickUpper"] if b0 else tick < g["tickLower"]


_replay = {}


def replay_rows(sym):
    """research/stock-replay swap cache: [block, logIndex, tick, sqrtPriceX96 (str), timestamp], chain order."""
    if sym not in _replay:
        f = REPLAY_SWAPS / f"swaps-{sym}.json.gz"
        if not f.exists():
            _replay[sym] = None
        else:
            _replay[sym] = [r for r in json.load(gzip.open(f, "rt")) if r[0] >= 100_000_000]  # window starts later
    return _replay[sym]


def logs_window(archive, sym, lo, hi):
    pool = TOKENS[sym]["pool"]
    path = F.CACHE / "logs" / f"{sym}-{lo}-{hi}.json"
    if path.exists():
        return json.loads(path.read_text())
    raw = archive.rpc("eth_getLogs", dict(address=pool, topics=[T_V3_SWAP], fromBlock=hex(lo), toBlock=hex(hi)))
    rows = []
    for l in raw:
        w = F.demo.words(l["data"])  # amount0, amount1, sqrtPriceX96, liquidity, tick
        F.demo.check(l["address"].lower() == pool and not l.get("removed"), "Unexpected log")
        rows.append([int(l["blockNumber"], 16), int(l["logIndex"], 16), w[2], _signed(w[4]), l["transactionHash"]])
    rows.sort(key=lambda r: (r[0], r[1]))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows))
    return rows


def swaps(archive, sym, lo, hi):
    """Every Swap of the pool in blocks [lo, hi]: [block, logIndex, sqrtPriceX96, tick, txHash or None]."""
    out, src = [], []
    if lo <= REPLAY_HEAD and replay_rows(sym) is not None:
        top = min(hi, REPLAY_HEAD)
        out += [[r[0], r[1], int(r[3]), r[2], None] for r in replay_rows(sym) if lo <= r[0] <= top]
        src.append(dict(blocks=[lo, top], source="research/stock-replay/cache/swaps-%s.json.gz" % sym))
        lo = top + 1
    if lo <= hi:
        wins = [(a, min(hi, a + WINDOW - 1)) for a in range(lo, hi + 1, WINDOW)]
        with ThreadPoolExecutor(8) as ex:
            parts = list(ex.map(lambda w: logs_window(archive, sym, *w), wins))
        out += [r for part in parts for r in part if lo <= r[0] <= hi]
        src.append(dict(blocks=[lo, hi], source="eth_getLogs (this folder)"))
    out.sort(key=lambda r: (r[0], r[1]))
    return dict(rows=out, sources=src)


def tx_hash(archive, sym, block, log_index):
    pool = TOKENS[sym]["pool"]
    raw = archive.rpc("eth_getLogs", dict(address=pool, topics=[T_V3_SWAP], fromBlock=hex(block), toBlock=hex(block)))
    (l,) = [x for x in raw if int(x["logIndex"], 16) == log_index]
    return l["transactionHash"]


def day_path(archive, heads, sym, day, head):
    tok = TOKENS[sym]
    b0 = tok["b0"]
    b = boundaries(archive, heads, day, head)

    def fetch_marks():
        wanted = [("opening", b["opening"])] + sorted(b["hours"].items()) + [("bid", b["bid"]), ("decision", b["decision"])]
        with ThreadPoolExecutor(8) as ex:
            ms = list(ex.map(lambda kv: mark(archive, heads, tok["pool"], *kv), wanted))
        return ms

    marks = _cached(archive, f"marks-{sym}-{day}", fetch_marks)
    g = geometry(marks[0]["tick"], b0)
    sw = _cached(archive, f"swaps-{sym}-{day}", lambda: swaps(archive, sym, b["opening"] + 1, b["decision"]))
    rows = sw["rows"]
    entry = next((r for r in rows if r[0] <= b["bid"] and entered(r[3], g, b0)), None)
    cap = next((r for r in rows if r[0] > b["bid"] and capped(r[3], g, b0)), None)
    extra = []
    for kind, r in (("entrySwap", entry), ("capSwap", cap)):
        if r:
            txh = r[4] or _cached(archive, f"tx-{sym}-{r[0]}-{r[1]}", lambda: tx_hash(archive, sym, r[0], r[1]))
            extra.append(dict(kind=kind, source="post-swap state of a real Swap event", block=r[0], logIndex=r[1],
                              transactionHash=txh, blockHash=None, timestamp=heads.get(r[0]), sqrtPriceX96=r[2],
                              tick=r[3], liquidity=None))
    # Check of the swap source: price continuity at every end-of-block mark.
    cont = []
    for m in marks[1:]:
        before = [r for r in rows if r[0] <= m["block"]]
        expect = before[-1][2] if before else marks[0]["sqrtPriceX96"]
        cont.append(expect == m["sqrtPriceX96"])
    path = sorted(marks + extra, key=lambda m: (m["block"], 1 if m["logIndex"] is None else 0, m["logIndex"] or 0))
    F.demo.check(path[0]["kind"] == "opening", "Path does not start at the opening")
    after = [r[3] for r in rows if r[0] > b["bid"]]
    stats = dict(swapsInTerm=len(rows), swapsAfterBid=len(after),
                 highestStockPriceTickAfterBid=(max(after) if b0 else min(after)) if after else None,
                 realPathEntersBeforeBid=entry is not None, realPathLatchesAfterBid=cap is not None,
                 swapSources=sw["sources"],
                 swapSourceCheck=dict(rule="at every end-of-block mark after the opening, the last swap at or before "
                                           "the mark's block (or the opening price if none) equals the archive slot0",
                                      marksChecked=len(cont), equal=sum(cont), allEqual=all(cont)))
    return dict(day=day, symbol=sym, boundaries=b, geometry=g, marks=path, realSwapPath=stats)


def sample(archive, sym, days=None):
    heads = Headers(archive)
    head = int(archive.rpc("eth_blockNumber"), 16)
    days = days or DAYS
    out = []
    for x in days:
        out.append(day_path(archive, heads, sym, x, head))
        heads.save()
    return out


if __name__ == "__main__":
    import sys
    archive = F.Archive()
    syms = sys.argv[1:] or list(TOKENS)
    for sym in syms:
        for p in sample(archive, sym):
            rs = p["realSwapPath"]
            print(sym, p["day"], p["geometry"]["tickLower"], p["geometry"]["tickUpper"], len(p["marks"]),
                  [m["kind"] for m in p["marks"] if m["kind"].endswith("Swap")], rs["swapsInTerm"],
                  "sourceCheck", rs["swapSourceCheck"]["allEqual"], file=sys.stderr, flush=True)
        _replay.pop(sym, None)
    print("requests", archive.requests, file=sys.stderr)
