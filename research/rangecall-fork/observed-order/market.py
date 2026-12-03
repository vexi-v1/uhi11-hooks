"""Compare the original term with a customer's actual WETH order at the creation and settlement blocks."""

import argparse
import json
import os
import runpy
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parents[1]
sys.path.insert(0, str(RESEARCH / "rangecall-new-v3-ranges"))
from deposits import RANGES, V4, decode, signed, view

FINITE = runpy.run_path(str(RESEARCH / "rangecall-reserve/finite/quote.py"))
VENUES, V3, F = (FINITE[k] for k in ("VENUES", "V3", "F"))
LOT = runpy.run_path(str(RESEARCH / "rangecall-exercise-window/replay.py"))["Lot"]
DEMO = json.loads((HERE.parent / "example.json").read_text())
SAFE = json.loads((HERE.parent / "safe-example.json").read_text())


def valuations(chain, height, request, lot, cap_hit, premium):
    stamp, block_hash = chain.block(height)

    def read(to, signature, *args):
        return view(chain, to, F.demo.calldata(signature, *args), height)

    sqrt, tick, *_ = read(F.STATE, "getSlot0(bytes32)", F.HISTORICAL_POOL_ID)
    assert read(F.QUOTER, "poolManager()") == [int(F.MANAGER, 16)]
    assert read(V3["QUOTER"], "factory()") == [int(V3["FACTORY"], 16)]
    pools = {}
    for fee in V3["TIERS"]:
        (number,) = read(
            V3["FACTORY"], "getPool(address,address,uint24)", F.USDC, F.WETH, fee
        )
        address = f"0x{number:040x}"
        assert read(address, "fee()") == [fee] and read(address, "token0()") == [
            int(F.USDC, 16)
        ]
        assert read(address, "token1()") == [int(F.WETH, 16)]
        pools[f"v3-{fee}"] = address
    inventory, claim, strike = lot.exercise(sqrt, request)
    if cap_hit:
        inventory, claim, strike = lot.exercise(lot.lower, request)
    quantities = sorted({amount for amount in (request, request - inventory) if amount})

    def quote(args):
        amt, venue = args
        try:
            if venue == "v4-500":
                key = F.key(10, F.demo.ZERO)
                assert F.pool_id(key) == F.HISTORICAL_POOL_ID
                cost, _ = read(
                    F.QUOTER,
                    f"quoteExactOutputSingle(({F.demo.KEY},bool,uint128,bytes))",
                    f"({key},true,{amt},0x)",
                )
            else:
                tier = int(venue.split("-")[1])
                cost, *_ = read(
                    V3["QUOTER"],
                    "quoteExactOutputSingle((address,address,uint256,uint24,uint160))",
                    f"({F.USDC},{F.WETH},{amt},{tier},0)",
                )
            assert cost > 0
            return amt, venue, cost
        except ValueError as error:
            if "revert" not in str(error).lower():
                raise
            return amt, venue, {"status": "reverted"}

    quotes = {str(amount): {} for amount in quantities}
    with ThreadPoolExecutor(4) as workers:
        for amt, venue, cost in workers.map(
            quote, [(amt, v) for amt in quantities for v in VENUES]
        ):
            quotes[str(amt)][venue] = cost

    def cheapest(amount):
        if not amount:
            return 0, None
        candidates = quotes[str(amount)]
        price, _, venue = min(
            (candidates[v], i, v)
            for i, v in enumerate(VENUES)
            if isinstance(candidates[v], int)
        )
        return price, venue

    full, full_venue = cheapest(request)
    shortfall, tail_venue = cheapest(request - inventory)
    close_cost = strike - claim + shortfall
    return {
        "block": height,
        "hash": block_hash,
        "timestamp": stamp,
        "tick": signed(tick),
        "sqrtPriceX96": str(sqrt),
        "capHit": cap_hit,
        "deliverableForOrder": str(inventory),
        "topUpWeth": str(request - inventory),
        "claim": claim,
        "grossStrike": strike,
        "pools": pools,
        "rawQuotes": quotes,
        "fullVenue": full_venue,
        "fullUsdc": full,
        "shortfallVenue": tail_venue,
        "shortfallUsdc": shortfall,
        "holderCost": close_cost,
        "allInCostBeforeGas": premium + close_cost,
    }


def capture(chain, report):
    (row,) = report["2026-11-15"]["rows"]
    assert report["2026-11-06"]["bandOrders"] == 0 and row["receiver"] == row["owner"]
    assert int(chain.rpc("eth_chainId", []), 16) == 1
    tx = chain.rpc("eth_getTransactionReceipt", [row["tx"]])
    h = int(tx["blockNumber"], 16)
    assert (
        h == row["block"]
        and tx["blockHash"] == row["blockHash"]
        and tx["status"] == "0x1"
    )
    creation = datetime.strptime(
        row["orderbook"]["creationDate"], "%Y-%m-%dT%H:%M:%S.%f%z"
    )
    # The observed millisecond lies within a Unix second. Include any block at that second.
    known = chain.before(int(creation.timestamp()) + 1)
    assert chain.block(known)[0] <= creation.timestamp() < chain.block(known + 1)[0]
    bid = DEMO["anchors"]["bid"]
    assert (
        chain.block(bid["block"]) == (bid["timestamp"], bid["hash"])
        and bid["block"] < known < h
    )
    start = bid["block"] + 1

    def page(lo):
        result = RANGES["get_logs"](chain, RANGES["SWAP"], lo, min(h, lo + 179))
        assert len(result) < 900
        return result

    with ThreadPoolExecutor(4) as workers:
        logs = [
            event
            for batch in workers.map(page, range(start, h + 1, 180))
            for event in batch
        ]
    indices = [RANGES["log_key"](event) for event in logs]
    assert indices == sorted(set(indices))
    lo, hi = DEMO["lotTicks"]
    lot = LOT(hi, lo)
    assert lot.liquidity == DEMO["lotLiquidity"]
    records = [
        (height, index, signed(decode(log["data"])[4]), log["transactionHash"])
        for (height, index), log in zip(indices, logs)
    ]
    first_cap = next((r for r in records if r[2] < lo), None)
    cases = {
        "lastBlockBeforeOrderCreation": known,
        "firstBlockAfterOrderCreation": known + 1,
        "lastBlockBeforeSettlement": h - 1,
        "settlementBlockClose": h,
    }
    states = {
        str(height): valuations(
            chain,
            height,
            int(row["bought"]),
            lot,
            first_cap is not None and first_cap[0] <= height,
            SAFE["premiumUSDC"],
        )
        for height in sorted(set(cases.values()))
    }
    for state in states.values():
        state["allInSavingsVsCoW"] = int(row["sold"]) - state["allInCostBeforeGas"]
        state["allInSavingsVsDirectSpot"] = (
            state["fullUsdc"] - state["allInCostBeforeGas"]
        )
    return {
        "chainId": 1,
        "cowTransaction": row["tx"],
        "orderUid": row["uid"],
        "orderCreation": row["orderbook"]["creationDate"],
        "cowWethWei": str(row["bought"]),
        "cowUsdcAtoms": int(row["sold"]),
        "bidBlock": bid["block"],
        "bidHash": bid["hash"],
        "lotTicks": [lo, hi],
        "lotLiquidity": lot.liquidity,
        "paidPremium": SAFE["premiumUSDC"],
        "swapCount": len(records),
        "minimumTick": min(r[2] for r in records),
        "firstCap": first_cap,
        "swapDigest": sha256(
            json.dumps(records, separators=(",", ":")).encode()
        ).hexdigest(),
        "observations": cases,
        "states": states,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--order-report",
        type=Path,
        default=RESEARCH / "call-demand/cow-buyers/results.json",
    )
    p.add_argument("--cache", required=True, type=Path)
    p.add_argument(
        "--rpc",
        default=os.getenv(
            "UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"
        ),
    )
    args = p.parse_args()
    print(
        json.dumps(
            capture(
                V4["Chain"](args.rpc, args.cache),
                json.loads(args.order_report.read_text()),
            ),
            indent=2,
        )
    )
