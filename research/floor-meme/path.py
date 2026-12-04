"""Real sampled price path of the selected memecoin pool, one daily term per UTC day (archive reads only).

Adapted from research/stock-floor-ant/path.py for any token order, any decimals and a v3 or v4 price source.
The pool and the days come from results/target-<chainId>.json, written by select.py under PREREG.json:
  * Days: the 14 complete UTC days 2026-11-19 .. 2026-12-02.
  * Boundaries: opening = last block before 00:00 UTC; hourNN = first block at or after NN:00; bid = first block
    at or after 01:59:00; decision = last block before 23:59:00. Found from block headers.
  * Geometry (research/stock-floor): u = tick if the token is currency0, else -tick; center = ceil(u_open / 10) * 10;
    strike u = center + 200; cap u = center + 690.
  * Marks: end-of-block price of the real pool (v3 slot0/liquidity, v4 StateView getSlot0/getLiquidity) at opening,
    hour01..hour23, bid and decision; plus the post-swap state of the first Swap in (opening, bid] that enters the
    range (entrySwap) and of the first Swap in (bid, decision] that ends beyond the cap (capSwap).
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
import threading

import forklib as F

T_V3_SWAP = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
T_V4_SWAP = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"
TARGET = json.loads((F.HERE / "results" / f"target-{F.CHAIN_ID}.json").read_text())
SEL = TARGET["selected"]
POOL = SEL["id"]  # v3 pool address or v4 pool id
VENUE = SEL["venue"]
TOKEN = SEL["token"]
QUOTE = SEL["quoteAddress"]
B0 = SEL["baseIsCurrency0"]
PM = TARGET["chain"]["poolManager"]
STATE = TARGET["chain"]["stateView"]
CREATED_BLOCK = SEL["createdBlock"]
WINDOW = TARGET["chain"]["logWindow"]
DAYS = TARGET["days"]
USD_REF = TARGET["chain"]["usdRef"]  # ETH/USD reference pool for a WETH quote

_lock = threading.Lock()


def _signed24(x):
    return x - 2**256 if x >= 2**255 else x


class Headers:
    def __init__(self, archive):
        self.a = archive
        self.path = F.CACHE / f"run-{F.CHAIN_ID}" / "headers.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        raw = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.ts = {int(k): v[0] for k, v in raw.items()}
        self.hash = {int(k): v[1] for k, v in raw.items()}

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
    path = F.CACHE / f"run-{F.CHAIN_ID}" / "logs" / f"{POOL[:18]}-{lo}-{hi}.json"
    if path.exists():
        return json.loads(path.read_text())
    if VENUE == "v3":
        q = dict(address=POOL, topics=[T_V3_SWAP], fromBlock=hex(lo), toBlock=hex(hi))
    else:
        q = dict(address=PM, topics=[T_V4_SWAP, POOL], fromBlock=hex(lo), toBlock=hex(hi))
    try:
        raw = archive.rpc("eth_getLogs", q)
    except RuntimeError as exc:
        if hi <= lo or not any(s in str(exc).lower() for s in ("limit", "range", "exceed", "too many", "size")):
            raise
        mid = (lo + hi) // 2
        return logs_window(archive, lo, mid) + logs_window(archive, mid + 1, hi)
    rows = []
    for l in raw:
        w = F.demo.words(l["data"])  # v3: amount0, amount1, sqrtPriceX96, liquidity, tick; v4: same + fee
        F.demo.check(not l.get("removed") and (l["address"].lower() == POOL if VENUE == "v3" else
                                               l["topics"][1].lower() == POOL), "Unexpected log")
        rows.append([int(l["blockNumber"], 16), int(l["logIndex"], 16), w[2], _signed24(w[4]), l["transactionHash"]])
    rows.sort(key=lambda r: (r[0], r[1]))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows))
    return rows


def swaps(archive, lo, hi):
    """Every Swap of the pool in blocks [lo, hi], in chain order (aligned windows, cached)."""
    start = lo - lo % WINDOW
    wins = [(a, a + WINDOW - 1) for a in range(start, hi + 1, WINDOW)]
    with ThreadPoolExecutor(8) as ex:
        parts = list(ex.map(lambda w: logs_window(archive, *w), wins))
    return [r for part in parts for r in part if lo <= r[0] <= hi]


def boundaries(archive, heads, day):
    def find():
        mid = _midnight(day)
        hi = int(archive.rpc("eth_blockNumber"), 16)
        F.demo.check(heads.get(hi) > mid + 86400, "The archive head is not past the end of the day")
        lo = CREATED_BLOCK if heads.get(CREATED_BLOCK) < mid else 1
        opening = heads.first_at_or_after(mid, lo, hi) - 1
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
    mid = b["midnightTs"]
    checks = dict(
        opening=heads.get(b["opening"]) < mid <= heads.get(b["opening"] + 1),
        bid=heads.get(b["bid"] - 1) < mid + 7140 <= heads.get(b["bid"]),
        decision=heads.get(b["decision"]) < mid + 86340 <= heads.get(b["decision"] + 1),
        hours=all(heads.get(v - 1) < mid + int(k[4:]) * 3600 <= heads.get(v) for k, v in b["hours"].items()))
    F.demo.check(all(checks.values()), f"Boundary check failed on {b['day']}")
    return dict(b, headerChecks=checks)


def read_price(archive, block):
    """(sqrtPriceX96, tick, liquidity) of the real pool at the end of `block`."""
    tag = hex(block)
    if VENUE == "v3":
        s0 = F.demo.words(archive.rpc("eth_call", {"to": POOL, "data": F.demo.calldata("slot0()")}, tag))
        liq = F.demo.words(archive.rpc("eth_call", {"to": POOL, "data": F.demo.calldata("liquidity()")}, tag))[0]
    else:
        s0 = F.demo.words(archive.rpc("eth_call", {"to": STATE, "data": F.demo.calldata("getSlot0(bytes32)", POOL)}, tag))
        liq = F.demo.words(archive.rpc("eth_call", {"to": STATE, "data": F.demo.calldata("getLiquidity(bytes32)", POOL)},
                                       tag))[0]
    return s0[0], _signed24(s0[1]), liq


def quote_usd(archive, block):
    """USD per quote unit at the end of `block`: 1 for a stablecoin quote, else the ETH/USD reference pool."""
    if not SEL["quoteIsWeth"]:
        return "1"
    s0 = F.demo.words(archive.rpc("eth_call", {"to": USD_REF["pool"], "data": F.demo.calldata("slot0()")}, hex(block)))
    from decimal import Decimal
    p = (Decimal(s0[0]) / 2**96) ** 2
    return str(p * Decimal(10) ** 12 if USD_REF["wethIsCurrency0"] else Decimal(10) ** 12 / p)


def mark(archive, heads, kind, block):
    sp, tick, liq = read_price(archive, block)
    heads.get(block)
    return dict(kind=kind, source="end-of-block price", block=block, logIndex=None, blockHash=heads.hash[block],
                timestamp=heads.ts[block], sqrtPriceX96=sp, tick=tick, liquidity=liq)


def geometry(open_tick):
    u_open = open_tick if B0 else -open_tick
    center = -((-u_open) // 10) * 10
    near, far = center + 200, center + 690
    if B0:
        return dict(uOpen=u_open, center=center, nearU=near, farU=far, tickLower=near, tickUpper=far)
    return dict(uOpen=u_open, center=center, nearU=near, farU=far, tickLower=-far, tickUpper=-near)


def entered(tick, g):
    """The hook's _reached on the strike tick."""
    return tick >= g["tickLower"] if B0 else tick < g["tickUpper"]


def capped(tick, g):
    """The hook's _reached on the cap tick."""
    return tick >= g["tickUpper"] if B0 else tick < g["tickLower"]


def day_path(archive, heads, day):
    b = boundaries(archive, heads, day)

    def fetch_marks():
        ms = [mark(archive, heads, "opening", b["opening"])]
        ms += [mark(archive, heads, k, v) for k, v in sorted(b["hours"].items())]
        ms += [mark(archive, heads, "bid", b["bid"]), mark(archive, heads, "decision", b["decision"])]
        heads.save()
        return ms

    marks = archive.cached(f"marks-{b['day']}", fetch_marks)
    qusd = archive.cached(f"quoteusd-{b['day']}", lambda: dict(opening=quote_usd(archive, b["opening"]),
                                                               decision=quote_usd(archive, b["decision"])))
    if marks[0]["sqrtPriceX96"] == 0:
        return dict(day=b["day"], boundaries=b, geometry=None, marks=marks, quoteUsd=qusd, realSwapPath=None)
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
    u = (lambda t: t) if B0 else (lambda t: -t)
    after = [u(r[3]) for r in rows if r[0] > b["bid"]]
    allu = [u(r[3]) for r in rows]
    stats = dict(swapsInTerm=len(rows), swapsAfterBid=len(after),
                 maxUAfterBid=max(after) if after else None, maxUInTerm=max(allu) if allu else None,
                 minUInTerm=min(allu) if allu else None,
                 realPathEntersBeforeBid=entry is not None, realPathLatchesAfterBid=cap is not None)
    return dict(day=b["day"], boundaries=b, geometry=g, marks=path, quoteUsd=qusd, realSwapPath=stats)


def sample(archive):
    heads = Headers(archive)
    days = [day_path(archive, heads, date.fromisoformat(x)) for x in DAYS]
    heads.save()
    return dict(days=days)


if __name__ == "__main__":
    import sys
    archive = F.Archive()
    s = sample(archive)
    for p in s["days"]:
        g = p["geometry"]
        print(p["day"], g and (g["tickLower"], g["tickUpper"]), len(p["marks"]),
              [m["kind"] for m in p["marks"] if m["kind"].endswith("Swap")],
              p["realSwapPath"] and p["realSwapPath"]["swapsInTerm"], file=sys.stderr)
    print("requests", archive.requests, file=sys.stderr)
