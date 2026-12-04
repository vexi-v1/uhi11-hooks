#!/usr/bin/env python3
"""Extract fixed standing-order states from two fully captured historical Ethereum pool windows."""

import argparse
import json
import runpy
from decimal import ROUND_HALF_EVEN
from decimal import Decimal as D
from functools import cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
STUDIES = HERE.parent
OFFLINE = runpy.run_path(str(STUDIES / "rangecall-distance/inputs.py"))
V4 = OFFLINE["V4"]
Q96 = 2**96


@cache
def boundary(tick):
    # The published ranges use positive even ticks. Rebuild v4 TickMath's rounded Q128
    # multipliers, truncate each multiplication, reciprocate, and round up to Q96.
    assert 0 < tick <= 887272 and tick % 2 == 0
    ratio = 2**128
    for bit in range(1, tick.bit_length()):
        if tick & (1 << bit):
            multiplier = int(
                (D(2**128) / D("1.0001") ** (2 ** (bit - 1))).to_integral_value(rounding=ROUND_HALF_EVEN)
            )
            ratio = ratio * multiplier >> 128
    return ((2**256 - 1) // ratio + 2**32 - 1) >> 32


def signed(value):
    return value - 2**256 if value >= 2**255 else value


def collect(chain, terms, digest):
    boundaries = [t["opening"] for t in terms] + [terms[-1]["terminal"]]
    groups, check = V4["gather"](chain, boundaries)
    assert digest == check
    assert not any(topic == V4["DONATE"] for rows in groups.values() for topic, _ in rows)
    output = []
    for t in terms:
        a, b = [boundary(t["range"][1] + delta) for delta in (0, 10)]
        state = lambda h: chain.view("0xc815641c", h)[0]
        start, terminal = t["funded"], t["terminal"]
        spot = start_spot = state(start)
        assert spot <= a
        touches, block_ends = [], []
        inside_or_full = False
        for height in sorted(h for h in groups if start < h <= terminal):
            swaps = [values for topic, values in groups[height] if topic == V4["SWAP"]]
            if not swaps:
                continue
            was_in = inside_or_full
            for values in swaps:
                new = values[2]
                left, right = (max(a, min(b, x)) for x in (spot, new))
                if left != right:
                    index = 1 if right > left else 0
                    gross = -signed(values[index])
                    assert gross > 0
                    touches.append([height, str(spot), str(new), str(gross), values[5]])
                spot = new
            inside_or_full = spot > a
            if was_in or inside_or_full:
                block_ends.append([height, str(spot)])
        assert spot == state(terminal)
        growth = V4["fee_bounds"](chain, groups, start, t["exit"], *t["range"])[:2]
        output.append(
            {
                "day": t["day"],
                "funded": start,
                "terminal": terminal,
                "fundedSqrt": str(start_spot),
                "exitSqrt": str(state(t["exit"])),
                "endSqrt": str(spot),
                "openSqrt": str(state(t["opening"])),
                "ordinaryBlockEnds": block_ends,
                "touchedSwaps": touches,
                "broadFeeGrowthX128": [[str(v) for v in side] for side in growth],
            }
        )
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first-cache", type=Path, required=True)
    parser.add_argument("--second-cache", type=Path, required=True)
    parser.add_argument("--write", type=Path)
    args = parser.parse_args()
    first = OFFLINE["read"](STUDIES / "v4-holdout/results.json")
    second = OFFLINE["read"](STUDIES / "v4-term-replay/results.json")
    rows = collect(
        OFFLINE["CachedChain"](args.first_cache), [r["floor"] for r in first["daily"]], first["eventDigest"]
    )
    rows += collect(OFFLINE["CachedChain"](args.second_cache), second["daily"], second["event_digest"])
    data = {
        "ethereumPool": V4["POOL"],
        "digests": [first["eventDigest"], second["event_digest"]],
        "daily": rows,
    }
    path = HERE / "observations.json"
    if args.write:
        with args.write.open("x") as f:
            f.write(json.dumps(data, separators=(",", ":")) + "\n")
    else:
        assert data == json.loads(path.read_text())
        print(
            "Both complete swap digests, 28 activation/exit marks and all narrow-range observations match."
        )


if __name__ == "__main__":
    main()
