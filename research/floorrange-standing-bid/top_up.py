#!/usr/bin/env python3
"""Price an ordinary bidder's missing WETH principal at midnight on every date it fell short."""

import argparse
import os
import runpy
from pathlib import Path

from study import ETH, HERE, STUDIES, UNIT, D, json, load, read


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", type=Path)
    args = parser.parse_args()
    amounts = {
        r["day"]: (int((r["writerBase"] - r["standingBase"]) * ETH), r["standingQuote"])
        for r in load()
        if r["writerBase"] > r["standingBase"]
    }
    markets = {r["date"]: r["end"] for r in read(STUDIES / "rangecall-distance/market.json")["days"]}
    quoter = runpy.run_path(str(STUDIES / "rangecall-reserve/finite/quote.py"))
    if args.refresh:
        pools = read(STUDIES / "rangecall-fork/v3/quotes.json")["tiers"]
        addresses = {k: v["address"] for k, v in pools.items()}
        samples = []
        for day, (amount, _) in amounts.items():
            m = markets[day]
            assert 0 < amount < quoter["FULL"]
            mark = [day, m["block"], m["hash"], m["timestamp"], int(m["sqrt"])]
            samples.append(
                quoter["fetch"](os.getenv("UHI_ARCHIVE_RPC", quoter["URL"]), mark, amount, addresses)
            )
        with args.refresh.open("x") as out:
            json.dump(samples, out, indent=2)
            out.write("\n")
    else:
        samples = read(HERE / "top-up.json")
    assert {s["date"] for s in samples} == set(amounts)
    for s in samples:
        day = s["date"]
        m = markets[day]
        assert (s["block"], s["hash"], s["timestamp"], int(s["sqrtPriceX96"])) == (
            m["block"],
            m["hash"],
            m["timestamp"],
            int(m["sqrt"]),
        )
        amount, available = amounts[day]
        quotes = s["quotes"][str(amount)]
        eligible = {k: D(v) / UNIT for k, v in quotes.items() if isinstance(v, int)}
        assert set(quotes) == set(quoter["VENUES"]) and 0 < len(eligible)
        name = min(eligible, key=eligible.get)
        print(
            f"{day}: {D(amount) / ETH:.18f} WETH; cash before fees {available:.6f} USDC; "
            f"best {name} costs {eligible[name]:.6f}, leaves {available - eligible[name]:.6f}; "
            f"v4 costs {eligible['v4-500']:.6f}, leaves {available - eligible['v4-500']:.6f} USDC"
        )


if __name__ == "__main__":
    main()
