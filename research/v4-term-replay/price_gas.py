#!/usr/bin/env python3
"""Price signed local writer receipts against the same term blocks on Ethereum."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

from replay import Q96, SHARE, Chain, D, affordable_gas, depth_net, fee

HERE = Path(__file__).resolve().parent


def block_rates(chain, height):
    obj = chain.rpc("eth_feeHistory", ["0x1", hex(height), [50]])
    if int(obj["oldestBlock"], 16) != height or len(obj["baseFeePerGas"]) != 2:
        raise ValueError(f"wrong fee-history block for {height}")
    sqrt = chain.view("0xc815641c", height)[0]
    return {
        "height": height,
        "hash": chain.block(height)[1],
        "base_wei": int(obj["baseFeePerGas"][0], 16),
        "median_tip_wei": int(obj["reward"][0][0], 16),
        "eth_usdc": float((Q96 / D(sqrt)) ** 2 * 10**12),
    }


def transaction_cost(info, units, tip):
    priority = info["median_tip_wei"] if tip == "block-median" else tip * 10**9
    return units * (info["base_wei"] + priority) * info["eth_usdc"] / 10**18


def costs(days, units, tip, mode):
    out = []
    for i, day in enumerate(days):
        fund, settle, claim = day["funding"], day["settlement"], day["claim"]
        state = "full_exercise" if day["exercised"] else "no_exercise"
        cost = transaction_cost(fund, units["guarded_funding"], tip)
        cost += transaction_cost(claim, units[state + "_claim"], tip)
        if mode in ("one-approval", "writer-settles") and i == 0:
            cost += transaction_cost(day["approval"], units["approval"], tip)
        if mode == "writer-settles":
            cost += transaction_cost(settle, units[state + "_settlement"], tip)
        out.append(cost)
    return out


def best_bp(rows, fee_key, gas):
    # Same model as the term replay, with observed average gas in USDC replacing 1.
    def erosion(size):
        return mean(
            float(SHARE)
            * r[fee_key]
            * r["active_liquidity_equivalent_usdc"]
            * (size / (size + r["active_liquidity_equivalent_usdc"])) ** 2
            for r in rows
        )

    low, high = 0.0, 1.0
    while erosion(high) < 10000 * gas and high < 1e12:
        high *= 2
    if erosion(high) < 10000 * gas:
        return None, -mean(r["protection_bp"] + r["carry_bp"] for r in rows)
    for _ in range(80):
        mid = (low + high) / 2
        if erosion(mid) < 10000 * gas:
            low = mid
        else:
            high = mid
    return high, depth_net(rows, high, fee_key) + (1 - gas) * 10000 / high


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rpc", default=fee["RPC"])
    parser.add_argument(
        "--cache", type=Path, default=Path.home() / ".cache/uhi11-v4-term-replay"
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    rows = json.loads((HERE / "results.json").read_text())["daily"]
    receipts = json.loads((HERE / "local-writer-gas.json").read_text())
    units = {k: v["gas_used"] for k, v in receipts.items() if isinstance(v, dict)}
    chain = Chain(args.rpc, args.cache)
    if int(chain.rpc("eth_chainId", []), 16) != 1:
        raise ValueError("expected Ethereum mainnet")

    def collect(r):
        heights = {
            "approval": r["funded"],
            "funding": r["funded"] + 1,
            "settlement": r["exit"] + 1,
            "claim": r["exit"] + 2,
        }
        return {
            "day": r["day"],
            "exercised": r["trigger"],
            **{k: block_rates(chain, h) for k, h in heights.items()},
        }

    with ThreadPoolExecutor(max_workers=4) as pool:
        blocks = list(pool.map(collect, rows))
    summaries = []
    for tip in (0, 0.01, 0.1, 1, "block-median"):
        for mode in ("pre-approved", "one-approval", "writer-settles"):
            charges = costs(blocks, units, tip, mode)
            avg = mean(charges)
            summary = {
                "tip_gwei": tip,
                "mode": mode,
                "mean_cost_usdc": avg,
                "daily_costs_usdc": charges,
            }
            for key in ("fees_low_bp", "fees_high_bp"):
                size, limit = affordable_gas(rows, key)
                bp_size, bp = best_bp(rows, key, avg)
                summary[key] = {
                    "best_usdc_size": size,
                    "net_usdc": limit - avg,
                    "best_bp_size": bp_size,
                    "net_bp": bp,
                }
            summaries.append(summary)
    result = {"gas_units": units, "daily": blocks, "summaries": summaries}
    if args.json:
        print(json.dumps(result, indent=2))
        return
    print(
        "tip (gwei) | payer scenario | cost USDC | best mean net USDC, low..high | best mean net bp, low..high"
    )
    for s in summaries:
        a, b = (s[k] for k in ("fees_low_bp", "fees_high_bp"))
        print(
            f"{str(s['tip_gwei']):>12}  {s['mode']:>14}  {s['mean_cost_usdc']:.5f}  "
            f"{a['net_usdc']:+.5f}..{b['net_usdc']:+.5f}  {a['net_bp']:+.4f}..{b['net_bp']:+.4f}"
        )


if __name__ == "__main__":
    main()
