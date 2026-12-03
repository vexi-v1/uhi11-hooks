"""Price 1% increments of the original LP lot on the two cap-funded order dates."""

import gzip
import json
import sys
from pathlib import Path

SEPTEMBER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SEPTEMBER.parent / "rangecall-reserve"))
from replay import Q96, USDC, bounds, ceil_div, priced

LIFETIME = 2_000 * USDC
ENTRY = 25 * USDC
RESERVES = (10, 20)


def read_sample(name):
    with gzip.open(SEPTEMBER / (name + ".json.gz"), "rt") as source:
        return json.load(source)


def thresholds():
    experiment = read_sample("results")["reserves"]
    market = {d["date"]: d for d in read_sample("market")["days"]}
    writers = {d["date"]: d for d in read_sample("writer")["days"]}
    rows = []
    for bps in RESERVES:
        for day in experiment[str(bps)]["days"]:
            costs = day["costsUSDC6"]
            if not costs["bidOnly"] <= LIFETIME < min(costs["wait"], costs["ordinary25"]):
                continue
            date = day["date"]
            term = market[date]["callTerm"]
            late = market[date]["anchors"]["late"]
            mark = (date, late["block"], late["hash"], late["timestamp"], late["sqrtPriceX96"])
            assert term["outcome"] == "latch" and day["baseWei"] == 0
            full = writers[date]["liquidity"]
            lower, upper = (bounds(t)[1] for t in writers[date]["ticks"])
            grid = []
            for percent in range(1, 101):
                liquidity = full * percent // 100
                (leg,) = priced(term, mark, (bps,), {bps: ENTRY}, liquidity=liquidity)
                base = liquidity * (upper - lower) // Q96
                strike = ceil_div(ceil_div(base * Q96, upper) * Q96, upper)
                assert strike >= USDC and leg["insideFittedBidCeiling"]
                premium = leg["premiumUSDC6"]
                cash = leg["cashUSDC6"]
                remaining = LIFETIME - costs["wait"] - premium + cash
                grid.append(dict(percent=percent, premium=premium, claim=cash, remaining=remaining))
            assert grid[-1]["premium"] == day["contracts"]["fill"]
            assert grid[-1]["claim"] == day["claimUSDC6"]
            assert grid[-1]["remaining"] == LIFETIME - costs["bidOnly"]
            assert all(b["remaining"] > a["remaining"] for a, b in zip(grid, grid[1:]))
            i = next(i for i, point in enumerate(grid) if point["remaining"] >= 0)
            assert 0 < i < len(grid)
            rows.append(dict(date=date, reserveBps=bps, lastShort=grid[i - 1], firstFunded=grid[i]))
    assert len(rows) == 4 and {r["date"] for r in rows} == {"2026-09-23", "2026-09-27"}
    return rows


if __name__ == "__main__":
    print(json.dumps(thresholds(), indent=2))
