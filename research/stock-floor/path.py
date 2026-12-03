"""Real price marks of a Uniswap v3 stock/USDG pool on Robinhood Chain 4663 over one daily term (archive, cached).

Rule fixed before the fork run (same rule for every token):
  * Term: 2026-11-23 UTC, the term on which research/stock-replay recorded a cap latch for both NVDA (cap block
    121,457,952) and SPCX (cap block 121,479,555). Its day boundaries (opening, bid, decision, end blocks) are
    taken from research/stock-replay/results/01-days.json and re-checked here against block headers.
  * Range geometry is the stock-replay rule (PREREG): u = tick if the stock is currency0, else -tick;
    center = ceil(u_open / 10) * 10; strike edge u = center + 200; cap u = center + 690 (width 490).
  * Marks: slot0() and liquidity() of the real pool at the end of each of these real blocks: the opening block;
    the first block at or after every whole UTC hour 01:00..23:00; the bid block (01:59); the replay's cap block
    and the block before it; the decision block (23:59). Each mark records its header timestamp and block hash.
  * Moves inside a block or between marks are not replayed.
"""
import json
from pathlib import Path

import forklib as F

DAYS = F.ROOT / "research/stock-replay/results/01-days.json"
TERMS = F.ROOT / "research/stock-replay/results/02-terms.csv"
DAY = "2026-11-23"
POOLS = {
    "NVDA": "0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3",
    "SPCX": "0xc61284332117c3fb23a2a56cceffd07f7af60029",
}


def term_row(symbol):
    import csv
    with TERMS.open() as f:
        for r in csv.DictReader(f):
            if r["symbol"] == symbol and r["date"] == DAY:
                return r
    raise SystemExit(f"No {symbol} {DAY} row in the stock-replay terms")


def day():
    return json.loads(DAYS.read_text())[DAY]


def _ts(archive, block):
    return int(archive.rpc("eth_getBlockByNumber", hex(block), False)["timestamp"], 16)


def first_at_or_after(archive, ts, lo, hi):
    """First block in [lo, hi] whose header timestamp is >= ts (headers are monotone)."""
    while lo < hi:
        mid = (lo + hi) // 2
        if _ts(archive, mid) >= ts:
            hi = mid
        else:
            lo = mid + 1
    return lo


def boundaries(archive):
    """Hour blocks of the term, found by binary search on headers, plus a check of the stock-replay boundaries."""
    d = day()

    def fetch():
        lo, hi = d["opening"], d["decision"] + 2000
        hours = {}
        for h in range(1, 24):
            hours[h] = first_at_or_after(archive, d["midnightTs"] + h * 3600, lo, hi)
            lo = hours[h]
        checks = {}
        for name, block, ts in (("opening", d["opening"], d["midnightTs"]), ("bid", d["bid"], d["bidTs"]),
                                ("decision", d["decision"], d["exerciseTs"])):
            checks[name] = dict(block=block, timestamp=_ts(archive, block), previousTimestamp=_ts(archive, block - 1),
                                target=ts)
        return dict(hours=hours, checks=checks)

    return archive.cached(f"term-{DAY}-boundaries", fetch)


def mark(archive, pool, block):
    tag = hex(block)
    header = archive.rpc("eth_getBlockByNumber", tag, False)
    slot0 = F.demo.words(archive.rpc("eth_call", {"to": pool, "data": F.demo.calldata("slot0()")}, tag))
    liq = F.demo.words(archive.rpc("eth_call", {"to": pool, "data": F.demo.calldata("liquidity()")}, tag))[0]
    tick = slot0[1] - 2**256 if slot0[1] >= 2**255 else slot0[1]
    return dict(block=block, blockHash=header["hash"], timestamp=int(header["timestamp"], 16),
                sqrtPriceX96=slot0[0], tick=tick, liquidity=liq)


def term_marks(archive, symbol):
    pool = POOLS[symbol]
    d = day()
    b = boundaries(archive)
    row = term_row(symbol)
    cap_block = int(row["capBlock"]) if row["capBlock"] else None
    wanted = [("opening", d["opening"])] + [(f"hour{int(h):02d}", blk) for h, blk in sorted(b["hours"].items(), key=lambda kv: int(kv[0]))]
    wanted += [("bid", d["bid"]), ("decision", d["decision"])]
    if cap_block:
        wanted += [("capBlockMinus1", cap_block - 1), ("capBlock", cap_block)]

    def fetch():
        return [dict(kind=k, **mark(archive, pool, blk)) for k, blk in wanted]

    marks = archive.cached(f"marks-{DAY}-{pool[:12]}", fetch)
    marks.sort(key=lambda m: (m["block"], m["kind"]))
    return dict(pool=pool, boundaries=b, replayRow=row, marks=marks)


def geometry(open_tick, base_is_currency0):
    u_open = open_tick if base_is_currency0 else -open_tick
    center = -((-u_open) // 10) * 10
    near, far = center + 200, center + 690
    if base_is_currency0:
        return dict(uOpen=u_open, center=center, nearU=near, farU=far, tickLower=near, tickUpper=far)
    return dict(uOpen=u_open, center=center, nearU=near, farU=far, tickLower=-far, tickUpper=-near)


def u_of(tick, base_is_currency0):
    return tick if base_is_currency0 else -tick


def capped(tick, g, base_is_currency0):
    """The hook's latch condition (_reached on the cap tick) and the stock-replay's capped(u)."""
    return tick >= g["tickUpper"] if base_is_currency0 else tick < g["tickLower"]


def entered(tick, g, base_is_currency0):
    return tick >= g["tickLower"] if base_is_currency0 else tick < g["tickUpper"]


if __name__ == "__main__":
    import sys
    archive = F.Archive()
    for sym, b0 in (("NVDA", False), ("SPCX", True)):
        t = term_marks(archive, sym)
        g = geometry(t["marks"][0]["tick"], b0)
        print(sym, json.dumps(g), file=sys.stderr)
        for m in t["marks"]:
            print(f"  {m['kind']:>15} {m['block']} {m['timestamp']} tick {m['tick']} u {u_of(m['tick'], b0)} "
                  f"entered {entered(m['tick'], g, b0)} capped {capped(m['tick'], g, b0)}", file=sys.stderr)
    print("requests", archive.requests, file=sys.stderr)
