"""Real hourly price marks of a Uniswap v3 stock/USDG pool on Robinhood Chain 4663 (archive eth_call, cached).

Rule fixed before the fork run (same rule for every token):
  * Window: the 7 days ending at the pinned block (stage-1 pin, results/pin.json of research/stock-pools).
  * Hourly sample blocks: block7d + round(h * 3600 * blocksPerSecond), h = 0..168, with blocksPerSecond the
    average over the window; each sample's actual header timestamp is fetched and recorded.
  * Mark = slot0() of the real pool at that block (sqrtPriceX96, tick), plus liquidity() at that block.
  * UP path = the largest move of the stock's price in the strike direction (stock price up) between two hourly
    marks at most 96 hours apart; ties go to the earliest start. The path is every hourly mark from the start
    to the peak. This is a selected, favourable window for an exercise, not a random one.
  * DOWN path = the mirror rule: the largest fall of the stock's price between two hourly marks at most 96 hours
    apart; ties go to the earliest start. The path is every hourly mark from the start to the trough. The range
    is placed above its own start, so the last mark is below the strike whenever the fall is positive.
"""
import json
from pathlib import Path

import forklib as F

STAGE1_PIN = F.ROOT / "research/stock-pools/results/pin.json"
MAX_SPAN_HOURS = 96


def pin():
    p = json.loads(STAGE1_PIN.read_text())
    return dict(block=p["head"], ts=p["headTs"], block7d=p["block7d"], ts7d=p["block7dTs"])


def hourly_marks(archive, pool):
    p = pin()
    rate = (p["block"] - p["block7d"]) / (p["ts"] - p["ts7d"])

    def fetch():
        marks = []
        for h in range(0, 169):
            block = min(p["block7d"] + round(h * 3600 * rate), p["block"])
            tag = hex(block)
            header = archive.rpc("eth_getBlockByNumber", tag, False)
            slot0 = F.demo.words(archive.rpc("eth_call", {"to": pool, "data": F.demo.calldata("slot0()")}, tag))
            liq = F.demo.words(archive.rpc("eth_call", {"to": pool, "data": F.demo.calldata("liquidity()")}, tag))[0]
            tick = slot0[1] - 2**256 if slot0[1] >= 2**255 else slot0[1]
            marks.append(dict(hour=h, block=block, blockHash=header["hash"], timestamp=int(header["timestamp"], 16),
                              sqrtPriceX96=slot0[0], tick=tick, liquidity=liq))
        return marks

    return archive.cached(f"marks-{pool[:12]}-{p['block7d']}-{p['block']}", fetch)


def select(marks, base_is_currency0, kind="up"):
    s = 1 if base_is_currency0 else -1
    if kind == "down":
        s = -s
    best = None
    for i, a in enumerate(marks):
        for b in marks[i + 1:i + 1 + MAX_SPAN_HOURS]:
            rise = s * (b["tick"] - a["tick"])
            if best is None or rise > best[0]:
                best = (rise, a["hour"], b["hour"])
    rise, i, j = best
    return dict(startHour=i, peakHour=j, riseTicks=rise, marks=marks[i:j + 1])


if __name__ == "__main__":
    import sys
    archive = F.Archive()
    for pool, b0 in (("0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3", False),
                     ("0xc61284332117c3fb23a2a56cceffd07f7af60029", True)):
        m = hourly_marks(archive, pool)
        for kind in ("up", "down"):
            sel = select(m, b0, kind)
            print(kind, pool, sel["startHour"], sel["peakHour"], sel["riseTicks"], sel["marks"][0]["tick"], sel["marks"][-1]["tick"],
                  min(x["tick"] for x in sel["marks"]), max(x["tick"] for x in sel["marks"]), file=sys.stderr)
