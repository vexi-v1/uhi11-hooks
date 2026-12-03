"""Quote a 7.5 WETH purchase on five canonical Ethereum pools at the fixed finalist anchors."""

import argparse
import json
import runpy
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parents[1]
C = runpy.run_path(str(RESEARCH / "rangecall-procurement-risk/capture.py"))
F = C["F"]
FULL = 75 * 10**17
DATE = "2026-11-15"


def inputs():
    day = next(
        row
        for row in C["read"](RESEARCH / "rangecall-distance/market.json")["days"]
        if row["date"] == DATE
    )
    assert (day["bid"]["block"], day["late"]["block"]) == (26_417_262, 26_423_850)
    lo, hi = (F.sqrt_even_tick(tick) for tick in (200840, 201330))
    lot = 10**19 * F.demo.Q96 // (hi - lo)
    close = int(day["late"]["sqrt"])
    assert lo < close < hi
    return day, FULL - lot * (close - lo) // F.demo.Q96


def parts(total):
    """Each tuple sums exactly to the order, including indivisible wei."""
    return [(total * numerator // 4, total - total * numerator // 4) for numerator in (1, 2, 3)]


def quantities(totals):
    return sorted(set(totals) | {q for total in totals for pair in parts(total) for q in pair})


def capture(url):
    day, tail = inputs()
    tiers = C["read"](RESEARCH / "rangecall-fork/v3/quotes.json")["tiers"]
    addresses = {tier: details["address"] for tier, details in tiers.items()}
    data = {"fullWETH18": FULL, "residualWETH18": tail}
    for epoch, orders in (("bid", [FULL]), ("late", quantities([FULL, tail]))):
        calls = [(str(q), "quoteExactOutputSingle", q) for q in orders]
        row = C["capture"](url, DATE, day[epoch], calls, addresses)
        data[epoch] = {
            "block": row["block"],
            "hash": row["hash"],
            "timestamp": row["timestamp"],
            "quotesUSDC6": {k: v["venues"] for k, v in row["orders"].items()},
        }
    return data


def best_routes(quotes, total):
    """An additional independent ordinary twin can be included as one column for every quantity."""
    full = quotes[str(total)]
    direct = min((price, name) for name, price in full.items() if isinstance(price, int))
    splits = []
    for a, b in combinations(sorted(full), 2):
        for qa, qb in parts(total):
            ca, cb = quotes[str(qa)][a], quotes[str(qb)][b]
            if isinstance(ca, int) and isinstance(cb, int):
                splits.append((ca + cb, a, qa, b, qb))
    return {"direct": direct, "grid": min(splits), "availablePairAllocations": len(splits)}


def report(data):
    day, tail = inputs()
    assert (data["fullWETH18"], data["residualWETH18"]) == (FULL, tail)
    for epoch, expected in (("bid", [FULL]), ("late", quantities([FULL, tail]))):
        row = data[epoch]
        assert all(row[k] == day[epoch][k] for k in ("block", "hash", "timestamp"))
        assert sorted(map(int, row["quotesUSDC6"])) == expected
        for venues in row["quotesUSDC6"].values():
            assert set(venues) == set(C["VENUES"])
            assert all(
                (isinstance(x, int) and x > 0) or (isinstance(x, dict) and "revert" in x)
                for x in venues.values()
            )
    bid = data["bid"]["quotesUSDC6"][str(FULL)]
    return {
        "bidDirect": min((c, v) for v, c in bid.items() if isinstance(c, int)),
        "closeFull": best_routes(data["late"]["quotesUSDC6"], FULL),
        "closeResidual": best_routes(data["late"]["quotesUSDC6"], tail),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--refresh", type=Path, help="re-query the archive and write quotes to a new file"
    )
    args = parser.parse_args()
    if args.refresh:
        result = capture(F.HISTORICAL_RPC)
        with args.refresh.open("x") as out:
            json.dump(result, out, indent=2)
            out.write("\n")
    else:
        result = C["read"](HERE / "spot.json")
    print(json.dumps(report(result), indent=2))
