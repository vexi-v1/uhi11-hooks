#!/usr/bin/env python3
"""Verify and compact the two published v4 swap histories for the 200-tick daily ranges."""

import argparse
import json
import runpy
from pathlib import Path

HERE = Path(__file__).resolve().parent
DISTANCE = runpy.run_path(str(HERE.parent / "rangecall-distance/inputs.py"))
V4 = DISTANCE["V4"]


def compact(chain, days, source):
    bounds = [d["open"]["block"] for d in days] + [days[-1]["end"]["block"]]
    groups, digest = V4["gather"](chain, bounds)
    assert source["digest"] == digest
    state_by_block = {}
    count = 0
    for height, logs in groups.items():
        swaps = [words for topic, words in logs if topic == V4["SWAP"]]
        if swaps:
            # The hook observes every swap. The reader can only quote the completed block.
            count += len(swaps)
            state_by_block[height] = (min(x[4] for x in swaps), swaps[-1][2], swaps[-1][4])
    assert count == source["events"]["Swap"]
    rows = {}
    for day in days:
        near = day["open"]["tick"] // 10 * 10 - 200
        bid, late = day["bid"]["block"], day["late"]["block"]
        assert day["bid"]["tick"] > near
        previous_in_range = False
        records = []
        for height in sorted(h for h in state_by_block if bid < h <= late):
            lowest, sqrt, last_tick = state_by_block[height]
            # Also keep the first end-of-block exit, so a frozen plan sees any reversal at its next block.
            if lowest < near or previous_in_range:
                records.append([height, lowest, str(sqrt)])
            previous_in_range = last_tick < near
        rows[day["date"]] = records
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first-cache", type=Path, required=True)
    parser.add_argument("--second-cache", type=Path, required=True)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    market = DISTANCE["read"](HERE.parent / "rangecall-distance/market.json")
    rows = {}
    for directory, window, days in zip(
        (args.first_cache, args.second_cache), market["windows"], (market["days"][:14], market["days"][14:])
    ):
        rows.update(compact(DISTANCE["CachedChain"](directory), days, window))
    path = HERE / "blocks.json"
    if args.write:
        lines = [
            json.dumps(day) + ":" + json.dumps(records, separators=(",", ":"))
            for day, records in rows.items()
        ]
        path.write_text("{\n" + ",\n".join(lines) + "\n}\n")
    else:
        assert json.loads(path.read_text()) == rows, (
            "Published observations differ from cached Ethereum events"
        )
    print("Verified", len(rows), "daily histories and", sum(map(len, rows.values())), "relevant blocks")


if __name__ == "__main__":
    main()
