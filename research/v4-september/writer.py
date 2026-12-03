"""Bound diluted ordinary LP fees on the original swap flow and value one WETH at the matched exit."""

import argparse
from bisect import bisect_right
from collections import defaultdict
import gzip
from itertools import accumulate
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
R = HERE.parent
OLD = runpy.run_path(str(R / "v4-october/writer/fees.py"))
V4, RANGES, RESERVE = (OLD[n] for n in ("V4", "RANGES", "RESERVE"))
principal = runpy.run_path(str(R / "rangecall-distance/replay.py"))["principal"]
Q, Q128, PPM, ONE = 2**96, 2**128, 10**6, 10**18
ceil = RESERVE["ceil_div"]


class Depth:
    def __init__(self, history, opening):
        self.net = defaultdict(int)
        for (_, lo, hi, _), changes in history.items():
            active = next((row[3] for row in reversed(changes) if row[0] <= opening), 0)
            self.net[lo] += active
            self.net[hi] -= active
        self.refresh()

    def refresh(self):
        self.ticks = sorted(k for k, v in self.net.items() if v)
        self.amount = [0, *accumulate(self.net[t] for t in self.ticks)]
        assert self.amount[-1] == 0 and min(self.amount) >= 0

    def active(self, tick):
        return self.amount[bisect_right(self.ticks, tick)]

    def bounds(self, left, right):
        levels = self.amount[bisect_right(self.ticks, left):bisect_right(self.ticks, right) + 1]
        return min(levels), max(levels)


def point(anchor):
    return {k: anchor[k] for k in ("block", "hash", "timestamp", "tick")} | {
        "sqrt": int(anchor["sqrtPriceX96"])
    }


def capture_day(day, events, log_at, positions):
    raw, a = day["callTerm"], day["anchors"]
    date, outcome = day["date"], raw["outcome"]
    sold = outcome in ("latch", "exercise", "lapse")
    start = day["opening"]
    last = raw["closeBlock"] if sold else day["terminal"]
    closing_key = {"latch": "cap", "exercise": "late"}.get(outcome, "end")
    stop = point(a[closing_key])
    assert last == stop["block"] and start == raw["openingBlock"]
    lo, hi = raw["far"], raw["near"]
    lower, upper = (RESERVE["bounds"](t)[1] for t in (lo, hi))
    size = ONE * Q // (RESERVE["bounds"](hi)[0] - RESERVE["bounds"](lo)[0])
    idle = ONE - ceil(size * (upper - lower), Q)
    assert idle >= 0 and point(a["opening"])["sqrt"] >= upper
    depths = Depth(positions, start)
    tick = a["opening"]["tick"]
    low, high = [0, 0], [0, 0]
    counts = defaultdict(int)
    cap = None
    for h in sorted(h for h in events if start < h <= last):
        for index, (topic, data) in enumerate(events[h]):
            if topic == V4["MODIFY"]:
                left, right, delta = data[:3]
                depths.net[left] += delta
                depths.net[right] -= delta
                depths.refresh()
                continue
            if topic == V4["DONATE"]:
                counts["donations"] += 1
                if lo <= tick < hi:
                    active = depths.active(tick)
                    assert active > 0 and len(data) == 2
                    for token, qty in enumerate(data):
                        growth = qty * Q128 // (active + size)
                        low[token] += growth
                        high[token] += growth
                continue
            assert topic == V4["SWAP"]
            after = data[4]
            assert depths.active(after) == data[3], (date, h, index, "active liquidity")
            counts["checkedSwaps"] += 1
            bottom, top = sorted((tick, after))
            if bottom < hi and lo <= top:
                # Swap price is monotone inside one log; inspect every log even when the block returns outside.
                interior = lo <= bottom and top < hi
                counts["insideSwaps" if interior else "boundarySwaps"] += 1
                min_depth, max_depth = depths.bounds(max(bottom, lo), min(top, hi - 1))
                steps = (top - bottom) // 10 + 3  # At most one step per usable grid boundary plus endpoints.
                # Static LP fee = 500 pips. For p<=1,000 protocol pips, floor(500*p/1e6)=0.
                total = data[5]
                protocol = total - 500
                assert 0 <= protocol <= 1000
                for token, word in enumerate(data[:2]):
                    gross = 2**256 - word if word >= 2**255 else 0
                    if not gross:
                        continue
                    # Per historical step with gross input g, the LP receives ceil(g*total/1e6)
                    # minus floor(g*protocol/1e6). Sum the step rounding outwards on this swap.
                    least_fee = ceil(gross * total, PPM) - gross * protocol // PPM
                    most_fee = min(gross, least_fee + 2 * (steps - 1))
                    if interior:
                        # Each Q128 growth increment floors independently.
                        low[token] += max(0, least_fee * Q128 // (max_depth + size) - (steps - 1))
                    # For a boundary swap grant the interval all its fees at its most favorable active depth.
                    high[token] += most_fee * Q128 // (min_depth + size)
            tick = after
            if sold and h > raw["bidBlock"] and after < lo:
                assert outcome == "latch" and h == last and data[2] <= lower
                log = log_at[h][index]
                assert log["blockHash"] == stop["hash"] and V4["WORDS"](log["data"]) == data
                cap = dict(capPoolEventIndex=index, transactionHash=log["transactionHash"],
                           logIndex=int(log["logIndex"], 16))
                stop.update(sqrt=data[2], tick=after, **cap)
                break
        if cap:
            break
    assert bool(cap) == (outcome == "latch") and tick == stop["tick"]
    base, quote = principal(size, lower, upper, stop["sqrt"])
    fees = [[size * growth // Q128 for growth in side] for side in (low, high)]
    assert all(a <= b for a, b in zip(*fees, strict=True))
    return dict(date=date, outcome=outcome, ticks=[lo, hi], liquidity=size, opened=point(a["opening"]),
                bid=point(a["bid"]), matched=stop, principalUSDC6=quote, principalWETHWei=base + idle,
                idleWETHWei=idle, feeBounds=fees, coverage=dict(counts))


def capture(market, chain, history_chain):
    rows = market["days"]
    assert market["pool"] == V4["POOL"] and market["manager"].lower() == V4["MANAGER"] and market["chainId"] == 1
    positions, history = RANGES["pool_history"](history_chain, OLD["HISTORY_END"])
    published = json.loads((R / "rangecall-existing-ranges/results.json").read_text())["history"]
    assert history.items() <= published.items()
    log_at = defaultdict(list)

    class Pages:
        def events(self, heights):
            logs = chain.events(heights)
            for log in sorted(logs, key=lambda row: int(row["logIndex"], 16)):
                log_at[int(log["blockNumber"], 16)].append(log)
            return logs

    events, digest = V4["gather"](Pages(), [rows[0]["opening"], rows[-1]["terminal"]])
    assert digest == market["eventDigest"]
    results = [capture_day(row, events, log_at, positions) for row in rows]
    return {"eventDigest": digest, "fullHistorySha256": history["fullHistorySha256"], "days": results}


def check_october(holdings):
    """Compare all prior exit marks and each token's bounds to the published independent fee-growth analysis."""
    sys.path.insert(0, str(R / "rangecall-reserve/writer-buffer"))
    prior = runpy.run_path(str(R / "rangecall-reserve/writer-buffer/analyze.py"))
    previous = json.loads(gzip.decompress((R / "v4-october/writer/observations.json.gz").read_bytes()))
    assert len(holdings["days"]) == len(previous["days"]) == 28
    for new, old in zip(holdings["days"], previous["days"], strict=True):
        a, b = new["matched"], old["matched"]
        assert new["date"] == old["date"] and (a["block"], a["hash"], a["sqrt"]) == (b["block"], b["hash"], int(b["sqrt"]))
        assert all(a.get(k) == b.get(k) for k in ("capPoolEventIndex", "transactionHash", "logIndex"))
        old_low, old_high = prior["fees"](b["fees"], old["liquidity"], old["depthFloor"])
        low, high = new["feeBounds"]
        assert all(max(x, u) <= min(y, v) for x, y, u, v in zip(low, high, old_low, old_high, strict=True))
    print("Verified 28 October exits and all 56 fee-bound intersections.", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market", type=Path, default=HERE / "market.json.gz")
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--history-cache", type=Path)
    parser.add_argument("--check-october", action="store_true", help="use with the October market archive")
    parser.add_argument("--rpc", default="https://gateway.tenderly.co/public/mainnet")
    args = parser.parse_args()
    chain = V4["Chain"](args.rpc, args.cache)
    history_chain = V4["Chain"](args.rpc, args.history_cache or args.cache)
    result = capture(json.loads(gzip.decompress(args.market.read_bytes())), chain, history_chain)
    if args.check_october:
        check_october(result)
    print(json.dumps(result, separators=(",", ":")))
