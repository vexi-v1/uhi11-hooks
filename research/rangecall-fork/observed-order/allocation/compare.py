"""Bound every inventory fraction and price selected alternatives to the full-day sell budget."""

import argparse
import gzip
import json
import os
import runpy
import sys
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
sys.path.insert(0, str(PARENT))
import market

BUDGET = runpy.run_path(str(PARENT / "sell-budget.py"))
Q96 = 2**96
BASE = market.F
VENUES = BUDGET["VENUES"]


def allocations(lot, inventory):
    candidates = {inventory * n // 4 for n in range(5)}
    full_strike = lot.strike(inventory)
    for difference in range(1, 4):
        target = full_strike - difference
        q = (target * lot.upper // Q96) * lot.upper // Q96
        assert q < inventory and lot.strike(q) <= target < lot.strike(q + 1)
        candidates.update((q, q + 1))
    return sorted(candidates)


def capture(chain, reference, fixed):
    assert int(chain.rpc("eth_chainId", []), 16) == 1
    states = {}
    lo, hi = reference["lotTicks"]
    lot = market.LOT(hi, lo)
    for key, snapshot in fixed["markets"].items():
        height, parent = int(key), reference["states"][key]
        assert chain.block(height) == (parent["timestamp"], parent["hash"])
        assert snapshot["hash"] == parent["hash"]

        def read(address, function, *args, at=height):
            return market.view(chain, address, BASE.demo.calldata(function, *args), at)

        assert read(BASE.QUOTER, "poolManager()") == [int(BASE.MANAGER, 16)]
        assert read(market.V3["QUOTER"], "factory()") == [int(market.V3["FACTORY"], 16)]
        prices = {}
        for venue in VENUES:
            if venue == "v4-500":
                sqrt, _, protocol_fee, lp_fee = read(
                    BASE.STATE, "getSlot0(bytes32)", BASE.HISTORICAL_POOL_ID
                )
                assert sqrt == int(parent["sqrtPriceX96"]) and lp_fee == 500
                prices[venue] = {
                    "sqrtPriceX96": sqrt,
                    "feePips": lp_fee,
                    "protocolFee": protocol_fee,
                }
            else:
                fee = int(venue.split("-")[1])
                pool = parent["pools"][venue]
                assert read(
                    market.V3["FACTORY"],
                    "getPool(address,address,uint24)",
                    BASE.USDC,
                    BASE.WETH,
                    fee,
                ) == [int(pool, 16)]
                assert read(pool, "fee()") == [fee] and read(pool, "token0()") == [
                    int(BASE.USDC, 16)
                ]
                sqrt = read(pool, "slot0()")[0]
                prices[venue] = {"sqrtPriceX96": sqrt, "feePips": fee}
        inventory, claim, strike = lot.exercise(
            int(parent["sqrtPriceX96"]), int(reference["cowWethWei"])
        )
        assert (
            inventory == int(parent["deliverableForOrder"])
            and strike == snapshot["strike"]
            and claim == snapshot["claim"]
        )
        funding = reference["cowUsdcAtoms"] - reference["paidPremium"] + claim
        quantities = allocations(lot, inventory)
        inputs = sorted({funding - lot.strike(q) for q in quantities})
        assert inputs[0] > 0

        def quote(pair):
            amount, venue = pair
            return amount, venue, BUDGET["quoter"](read, venue, amount)

        quotes = {amount: {} for amount in inputs}
        with ThreadPoolExecutor(4) as pool:
            for amount, venue, output in pool.map(
                quote, [(a, v) for a in inputs for v in VENUES]
            ):
                assert output > 0
                quotes[amount][venue] = output
        states[key] = {"hash": parent["hash"], "prices": prices, "quotes": quotes}
    return states


def compare(raw, reference, fixed):
    states = {}
    lo, hi = reference["lotTicks"]
    lot = market.LOT(hi, lo)
    strike_rate = Fraction(Q96**2, lot.upper**2)
    for key, sample in raw.items():
        matched, parent = fixed["markets"][key], reference["states"][key]
        assert parent["hash"] == sample["hash"] == matched["hash"]
        assert set(sample["prices"]) == set(VENUES)
        marginal_rates = {}
        for venue, params in sample["prices"].items():
            fee = params["feePips"]
            if venue == "v4-500":
                protocol_fee = params["protocolFee"] & 0xFFF
                assert 0 <= protocol_fee <= 1000 and fee == 500
                fee += protocol_fee - protocol_fee * fee // 10**6
            else:
                assert fee == int(venue.split("-")[1])
            marginal_rates[venue] = Fraction(
                params["sqrtPriceX96"] ** 2 * (10**6 - fee), Q96**2 * 10**6
            )
        assert sample["prices"]["v4-500"]["sqrtPriceX96"] == int(parent["sqrtPriceX96"])
        x = int(parent["deliverableForOrder"])
        funding = (
            reference["cowUsdcAtoms"] - reference["paidPremium"] + matched["claim"]
        )
        observed = {}
        for qty in allocations(lot, x):
            strike = lot.strike(qty)
            spend = funding - strike
            quotes = sample["quotes"][str(spend)]
            assert set(quotes) == set(VENUES) and strike >= qty * strike_rate
            assert all(
                out <= spend * marginal_rates[venue] for venue, out in quotes.items()
            )
            observed[qty] = {v: qty + out for v, out in quotes.items()}
        assert observed[x] == {
            v: x + out for v, out in matched["rows"]["fullDay"]["outputs"].items()
        }
        certificates = {}
        for label, venues in (("oneV4Pool", ["v4-500"]), ("fivePoolSplit", VENUES)):
            top = max(marginal_rates[v] for v in venues)
            upper = max(funding * top, x + (funding - strike_rate * x) * top)
            upper_wei = upper.numerator // upper.denominator
            endpoint = max(observed[q][v] for q in (0, x) for v in venues)
            best_quantity, best_venue = max(
                ((q, v) for q in observed for v in venues),
                key=lambda i: observed[i[0]][i[1]],
            )
            best = observed[best_quantity][best_venue]
            assert upper_wei >= best >= endpoint
            gap = upper_wei - endpoint
            price = Fraction(Q96**2, int(parent["sqrtPriceX96"]) ** 2)
            certificates[label] = {
                "bestSampleBase": best_quantity,
                "bestSampleVenue": best_venue,
                "cashEndpointWeth": max(observed[0][v] for v in venues),
                "inventoryEndpointWeth": max(observed[x][v] for v in venues),
                "bestSampleWeth": best,
                "sampledGainWei": best - endpoint,
                "upperWeth": upper_wei,
                "upperGainWei": gap,
                "upperGainUSDCAtomsRoundedUp": -(
                    -(gap * price).numerator // (gap * price).denominator
                ),
                "fastestMarginalVenue": max(venues, key=marginal_rates.__getitem__),
            }
        states[key] = {
            "hash": sample["hash"],
            "cashAvailableAfterClaim": funding,
            "inventory": x,
            "samples": [
                {
                    "quantity": q,
                    "strike": lot.strike(q),
                    "totalByVenue": r,
                    "venuesMeetingOrderMinimum": [
                        v for v, amount in r.items() if amount >= BUDGET["MINIMUM"]
                    ],
                }
                for q, r in observed.items()
            ],
            "bounds": certificates,
        }
    return states


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--refresh",
        type=Path,
        help="capture historical marginal prices and quotes into a new JSON file",
    )
    parser.add_argument("--cache", type=Path)
    parser.add_argument(
        "--rpc",
        default=os.getenv(
            "UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"
        ),
    )
    args = parser.parse_args()
    ref = json.loads((PARENT / "market.json").read_text())
    fixed = json.loads(gzip.decompress((PARENT / "sell-budget.json.gz").read_bytes()))
    if args.refresh:
        if not args.cache:
            parser.error("--refresh requires --cache")
        data = capture(market.V4["Chain"](args.rpc, args.cache), ref, fixed)
        args.refresh.write_text(json.dumps(data, indent=2) + "\n")
    source = args.refresh or HERE / "markets.json"
    print(json.dumps(compare(json.loads(source.read_text()), ref, fixed), indent=2))
