#!/usr/bin/env python3
"""Exercise all BASE0 inventory or take 0.75 BASE with a net QUOTE credit."""
import argparse
import json
from pathlib import Path

from range_only import bid_calls, d, f, measure_at_close, verify
from safe_order import setup


def measure(node):
    def bid(safe, hook, base, quote):
        safe.batch("bounded.bid", bid_calls(d.calldata, quote, hook, 1, 10 * d.UNIT, safe.address))

    safe, hook, lens, _, base, quote = setup(node, bounded_bid=bid)
    return {name: measure_at_close(safe, hook, lens, base, quote, target)
            for name, target in (("inventory", None), ("netCredit", 3 * d.UNIT // 4))}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.verify:
        sample = json.loads(args.sample.read_text())
    else:
        if args.sample.exists():
            parser.error("Choose a new evidence filename.")
        with f.fork(26_423_850) as node:
            sample = measure(node)
    full, credit = sample["inventory"], sample["netCredit"]
    assert full["target"] == full["inventory"] and credit["target"] == 3 * d.UNIT // 4
    assert full["plan"]["blockHash"] == credit["plan"]["blockHash"] and full["safe"] == credit["safe"]
    assert credit["rows"]["fill"]["after"]["wallet"][1] > credit["rows"]["fill"]["before"]["wallet"][1]
    for result in (full, credit):
        assert int(result["base"], 16) < int(result["quote"], 16)
        verify(result)
    if not args.verify:
        with args.sample.open("x") as out:
            json.dump(sample, out, separators=(",", ":"))
            out.write("\n")
