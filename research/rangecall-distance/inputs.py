#!/usr/bin/env python3
"""Rebuild compact market inputs from the two existing Ethereum RPC response caches, entirely offline."""
import argparse
from bisect import bisect_right
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parent
V4 = runpy.run_path(str(RESEARCH / "v4-term-replay/replay.py"))
SLOT0 = "0xc815641c"


def read(path):
    return json.loads(path.read_text())


class CachedChain(V4["Chain"]):
    def __init__(self, cache):
        self.cache = cache

    def rpc(self, method, params):
        encoded = json.dumps([method, params], sort_keys=True).encode()
        path = self.cache / (sha256(encoded).hexdigest() + ".json")
        if not path.exists():
            raise FileNotFoundError(f"Missing {method} response at {path}")
        return read(path)


def record_lows(swaps):
    lows = []
    for height, _, tick in swaps:
        if not lows or tick < lows[-1][1]:
            lows.append([height, tick])
    return lows


def capture(chain, floor_rows, call_rows, late_marks, expected_digest):
    assert int(chain.rpc("eth_chainId", []), 16) == 1
    bounds = [r["opening"] for r in floor_rows] + [floor_rows[-1]["terminal"]]
    groups, digest = V4["gather"](chain, bounds)
    assert digest == expected_digest
    all_events = Counter(topic for group in groups.values() for topic, _ in group)
    counts = {name: all_events[V4[topic]] for name, topic in (
        ("Swap", "SWAP"), ("ModifyLiquidity", "MODIFY"), ("Donate", "DONATE")
    )}
    all_swaps = [(height, data[2], data[4]) for height in sorted(groups)
                 for topic, data in groups[height] if topic == V4["SWAP"]]
    days = []
    for i, (floor, call, mark) in enumerate(zip(floor_rows, call_rows, late_marks)):
        day, late_height, late_hash, late_time, late_sqrt = mark
        opening, end = bounds[i:i+2]
        bid = call["bidBlock"]
        assert day == floor["day"] == call["date"] and opening == call["openingBlock"] and end == floor["terminal"]
        assert opening < bid < late_height-1 < late_height <= end
        midnight = (date.fromisoformat(day) - date(1970, 1, 1)).days * 86400
        for target, first in ((midnight, opening+1), (midnight+119*60, bid),
                              (midnight+1439*60, late_height), (midnight+86400, end+1)):
            previous_time = chain.block(first-1)[0]
            assert previous_time < target
            # Ethereum timestamps strictly increase. A block at 23:59:59 already proves that its child
            # is on or after midnight even when the child header was not requested by the original study.
            if previous_time + 1 != target:
                assert target <= chain.block(first)[0]
        swaps = [s for s in all_swaps if opening < s[0] <= end]
        heights = [s[0] for s in swaps]
        open_state = chain.view(SLOT0, opening)
        assert open_state[3] == 500

        def checkpoint(height):
            timestamp, block_hash = chain.block(height)
            pos = bisect_right(heights, height) - 1
            sqrt, tick = swaps[pos][1:] if pos >= 0 else open_state[:2]
            # The final swap in a block determines its pool price. Liquidity changes and donations leave it intact.
            try:
                pinned = chain.view(SLOT0, height)
            except FileNotFoundError:
                pinned = None
            if pinned is not None:
                assert [sqrt, tick] == pinned[:2] and pinned[3] == 500
            return dict(block=height, hash=block_hash, timestamp=timestamp, sqrt=str(sqrt), tick=tick)

        day_row = {name: checkpoint(height) for name, height in (
            ("open", opening), ("bid", bid), ("previous", late_height-1), ("late", late_height), ("end", end)
        )}
        assert (day_row["late"]["hash"], day_row["late"]["timestamp"], day_row["late"]["sqrt"]) == (
            late_hash, late_time, late_sqrt
        )
        if days:
            assert days[-1]["end"] == day_row["open"]
        split = bisect_right(heights, bid)
        day_row.update(date=day, swapCount=len(swaps), preBidLows=record_lows(swaps[:split]),
                       postBidLows=record_lows(swaps[split:]))
        days.append(day_row)
    assert sum(row["swapCount"] for row in days) == counts["Swap"]
    return days, dict(start=days[0]["date"], end=days[-1]["date"], digest=digest, events=counts)


def rebuild(first_cache, second_cache):
    first = read(RESEARCH / "v4-holdout/results.json")
    first_manifest = read(RESEARCH / "v4-holdout/manifest.json")
    second_floor = read(RESEARCH / "v4-term-replay/results.json")
    second_call = read(RESEARCH / "rangecall-v4/results.json")
    marks = read(RESEARCH / "rangecall-reserve/marks.json")
    assert first["eventDigest"] == first_manifest["digest"]
    assert second_floor["event_digest"] == second_call["eventDigest"]
    first_days, first_source = capture(
        CachedChain(first_cache), [r["floor"] for r in first["daily"]],
        [r["call"]["119"] for r in first["daily"]], marks[:14], first_manifest["digest"]
    )
    later_days, later_source = capture(
        CachedChain(second_cache), second_floor["daily"], second_call["policies"]["119"], marks[14:],
        second_call["eventDigest"]
    )
    assert first_source["events"] == first_manifest["events"]
    assert later_source["events"] == {"Swap": 7358, "ModifyLiquidity": 15, "Donate": 0}
    boundaries = [r["open"] for r in first_days] + [first_days[-1]["end"]]
    for point, reference in zip(boundaries, first_manifest["blocks"]):
        assert (point["block"], point["hash"], point["timestamp"]) == (
            reference["height"], reference["hash"], reference["time"]
        )
    assert first_days[-1]["end"] == later_days[0]["open"]
    assert len(first_days) == len(later_days) == 14
    days = first_days + later_days
    assert [r["date"] for r in days] == [str(date(2026, 11, 5) + timedelta(days=i)) for i in range(28)]
    return dict(chainId=1, pool=V4["POOL"], manager=V4["MANAGER"], windows=[first_source, later_source], days=days)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first-cache", type=Path, required=True, help="November 5–18 response cache")
    parser.add_argument("--second-cache", type=Path, required=True, help="November 19–December 2 response cache")
    parser.add_argument("--output", type=Path, help="save a rebuilt copy; otherwise compare with market.json")
    args = parser.parse_args()
    market = rebuild(args.first_cache, args.second_cache)
    if args.output:
        # Keep each date on one line so a reader can inspect a changed day's observations independently.
        header = {k: v for k, v in market.items() if k != "days"}
        prefix = json.dumps(header, separators=(",", ":"))[:-1]
        days = ",\n".join(json.dumps(day, separators=(",", ":")) for day in market["days"])
        args.output.write_text(prefix + ',"days":[\n' + days + "\n]}\n")
    else:
        assert market == read(HERE / "market.json"), "The raw caches disagree with market.json"
    for window in market["windows"]:
        print(window["start"], window["end"], window["events"], window["digest"])


if __name__ == "__main__":
    main()
