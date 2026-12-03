"""Cost an ordinary 7.5 WETH purchase with the same entry cash as each signed premium."""

import argparse
import json
from pathlib import Path

import spot

PREMIUMS = {"20": 37_600_841, "134": 244_845_314}
# Enter exactly this much using ordinary spot for every proposed premium at or above the observed seller floor.
FLOOR = {"sellerFloor": 235_543_313}


def capture(premiums):
    day, _ = spot.inputs()
    tiers = spot.C["read"](spot.RESEARCH / "rangecall-fork/v3/quotes.json")["tiers"]
    addresses = {tier: data["address"] for tier, data in tiers.items()}
    entry = [(bps, "quoteExactInputSingle", raw) for bps, raw in premiums.items()]
    bid = spot.C["capture"](spot.F.HISTORICAL_RPC, spot.DATE, day["bid"], entry, addresses)
    orders = [
        (bps, "quoteExactOutputSingle", spot.FULL - spot.C["best"](bid["orders"][bps])[0])
        for bps in premiums
    ]
    close = spot.C["capture"](spot.F.HISTORICAL_RPC, spot.DATE, day["late"], orders, addresses)
    return {"bid": bid, "close": close}


def report(data, premiums=PREMIUMS):
    day, _ = spot.inputs()
    for k, mark in (("bid", "bid"), ("close", "late")):
        assert all(data[k][name] == day[mark][name] for name in ("block", "hash", "timestamp"))
        assert set(data[k]["orders"]) == set(premiums)
    results = {}
    for bps, premium in premiums.items():
        bid, close = (data[k]["orders"][bps] for k in ("bid", "close"))
        assert bid["method"] == "quoteExactInputSingle" and bid["amount"] == premium
        received, early_venue = spot.C["best"](bid)
        assert 0 < received < spot.FULL and close["method"] == "quoteExactOutputSingle"
        assert received + close["amount"] == spot.FULL
        paid, late_venue = spot.C["best"](close)
        results[bps] = {
            "entryUSDC6": premium,
            "entryWETH18": received,
            "earlyVenue": early_venue,
            "closingWETH18": close["amount"],
            "closingUSDC6": paid,
            "lateVenue": late_venue,
            "totalUSDC6": premium + paid,
        }
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--refresh", type=Path, help="re-query the two independent archive states and save a new file"
    )
    parser.add_argument(
        "--floor",
        action="store_true",
        help="fixed entry spend at the measured seller floor, independent of reserve",
    )
    args = parser.parse_args()
    budgets = FLOOR if args.floor else PREMIUMS
    source = "floor.json" if args.floor else "budget.json"
    data = capture(budgets) if args.refresh else spot.C["read"](spot.HERE / source)
    print(json.dumps(report(data, budgets), indent=2))
    if args.refresh:
        with args.refresh.open("x") as out:
            json.dump(data, out, indent=2)
            out.write("\n")
