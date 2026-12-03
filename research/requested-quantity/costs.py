#!/usr/bin/env python3
"""Price the 2025 fixed-quantity buyer against buying the same amount on spot daily."""

import argparse
import csv
import hashlib
import json
import runpy
from collections import Counter
from datetime import date, timedelta
from io import TextIOWrapper
from pathlib import Path
from statistics import mean, median
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
STUDY = runpy.run_path(str(HERE / "replay.py"))
FUNDING = 0.05 * 22 / (365 * 24)
GAS_SHA = "696bcf226cf7a4dbccc4327ed2995906fc4c0e49589297b9e86a7f2e1afc1fd0"


def daily_gwei():
    lines = (HERE / "ethereum-average-gas-2025.csv").read_text().splitlines()
    # Original rows use CRLF. Reconstruct them on checkouts that normalize line endings.
    if (
        hashlib.sha256(("\r\n".join(lines) + "\r\n").encode("ascii")).hexdigest()
        != GAS_SHA
    ):
        raise ValueError("Etherscan's fixed 2025 CSV has changed")
    return {
        (date(1970, 1, 1) + timedelta(days=int(r["UnixTimeStamp"]) // 86400)): int(
            r["Value (Wei)"]
        )
        / 1e9
        for r in csv.DictReader(lines)
    }


def absolute_marks(cache):
    # The parent study validates these same ZIPs, hashes, dates, column order and all 525,600 bars.
    marks = {}
    for month in range(1, 13):
        z = cache / f"ETHUSDT-1m-2025-{month:02d}.zip"
        with ZipFile(z) as archive, archive.open(z.stem + ".csv") as raw:
            for i, r in enumerate(csv.reader(TextIOWrapper(raw, encoding="ascii"))):
                minute = i % 1440
                if minute == 0:
                    opening, maximum = float(r[1]), 0.0
                if minute == 119:
                    bid = float(r[1])
                if 119 <= minute < 1439:
                    maximum = max(maximum, float(r[2]))
                if minute == 1439:
                    d = date(1970, 1, 1) + timedelta(days=int(r[0]) // 86_400_000_000)
                    mark = float(r[1])
                    if (
                        max(maximum, mark)
                        < opening * STUDY["timing"].CAP
                        <= float(r[2])
                    ):
                        raise ValueError("A last-minute cap needs a later claim price")
                    marks[d] = (opening, bid, mark)
    return marks


def collect(cache):
    target = STUDY["requested_fraction"]()
    inventory = 100 / target
    receipt = json.loads((ROOT / "demo/rangecall/example-receipt.json").read_text())
    gas = receipt["buyerComparison"]["gasUsed"]
    caps = json.loads((HERE / "cap-gas.json").read_text())
    cap = int(caps["capClaim"]["gasUsed"], 16)
    close_units = int(caps["voluntaryLapsedClose"]["gasUsed"], 16)
    if not all(
        int(caps[key]["status"], 16) == 1
        for key in ("capClaim", "voluntaryLapsedClose")
    ):
        raise ValueError("Missing successful local receipts")
    _, normalized = next(
        STUDY["read_samples"](
            cache, Path.home() / ".cache/uhi11-decision-replay", target
        )
    )
    fees, marks = daily_gwei(), absolute_marks(cache)
    if (
        len(normalized) != 365
        or {d for d, _ in normalized} != set(marks)
        or set(marks) != set(fees)
    ):
        raise ValueError("Dates do not align")
    rows = []
    allowances = 0
    for d, values in normalized:
        entry = values[119]
        elig = entry["eligible"]
        outcome = entry.get("cash-fallback", {}).get("outcome", "skip")
        opening, bid, mark = marks[d]
        if abs(entry["market_cost"] - target * mark / opening) > 1e-12:
            raise ValueError("Procurement mark mismatch")
        approval = gas["approveHook"] if elig and not allowances else 0
        allowances += bool(approval)
        start = (gas["bid"] if elig else 0) + approval
        end = {
            "physical": gas["exercise"] - gas["spotSwap"],
            "cap": cap,
            "lapse": 0,
            "skip": 0,
        }[outcome]
        premium = entry.get("premium", 0.0)
        net = entry.get("cash-fallback", {}).get("net", 0.0)
        rows.append(
            {
                "quarter": (d.month - 1) // 3 + 1,
                "outcome": outcome,
                "gwei": fees[d],
                "inventory": inventory * opening,
                "market": 100 * mark,
                "market_gas_usdt_per_gwei": gas["spotSwap"] * mark / 1e9,
                "gross": net + premium,
                "premium": premium,
                "gas": start + end,
                "gas_usdt_per_gwei": (start * bid + end * mark) / 1e9,
                "cleanup_usdt_per_gwei": close_units * mark / 1e9
                if outcome == "lapse"
                else 0.0,
            }
        )
    if allowances != 1 or Counter(r["outcome"] for r in rows) != {
        "physical": 55,
        "cap": 24,
        "lapse": 266,
        "skip": 20,
    }:
        raise ValueError("Historical outcomes or allowance count changed")
    return rows, close_units


def stats(rows, rate="daily", reserve=False, cleanup=False):
    target = STUDY["requested_fraction"]()
    frequency = mean(r["outcome"] != "skip" for r in rows)
    reserve_cost = target * STUDY["timing"].K * FUNDING if reserve else 0.0
    gas_usdt = []
    gas_bp = []
    usd_per_gwei = []
    bp_per_gwei = []
    pre_gas = []
    net_usdt = []
    net_bp = []
    market_bill = []
    for r in rows:
        # gas per gwei in USDT uses contemporaneous ETHUSDT; gas rates are scenarios.
        coeff = r["gas_usdt_per_gwei"] + cleanup * r["cleanup_usdt_per_gwei"]
        priced_gwei = r["gwei"] if rate == "daily" else rate
        cost = priced_gwei * coeff
        market_bill.append(r["market"] + priced_gwei * r["market_gas_usdt_per_gwei"])
        pre = (
            r["gross"]
            - (1 + FUNDING) * r["premium"]
            - (reserve_cost if r["outcome"] != "skip" else 0)
        )
        x = pre * r["inventory"] - cost
        gas_usdt.append(cost)
        gas_bp.append(10000 * cost / r["inventory"])
        usd_per_gwei.append(coeff)
        bp_per_gwei.append(10000 * coeff / r["inventory"])
        pre_gas.append(pre)
        net_usdt.append(x)
        net_bp.append(10000 * x / r["inventory"])
    gross_bp = 10000 * mean(r["gross"] for r in rows)
    premium_bp = 10000 * mean(r["premium"] for r in rows)
    net_pre = 10000 * mean(pre_gas)
    ask_before_gas = gross_bp - 10000 * reserve_cost * frequency
    price_ceiling = (ask_before_gas - mean(gas_bp)) / (frequency * (1 + FUNDING))
    opening_limit = mean(gas_usdt) / mean(pre_gas) if net_pre > 0 else None
    tickets = {}
    for purchase_budget in (100, 1000, 10000):
        opening_inventory = purchase_budget / target
        gas_at_size_bp = 10000 * mean(gas_usdt) / opening_inventory
        tickets[purchase_budget] = {
            "net_usdt_per_offer": opening_inventory * mean(pre_gas) - mean(gas_usdt),
            "net_bp_per_offer": net_pre - gas_at_size_bp,
            "max_ask_bp_per_fill": (ask_before_gas - gas_at_size_bp)
            / (frequency * (1 + FUNDING)),
        }
    return {
        "offers": len(rows),
        "constant_opening_purchase_budgets_usdt": tickets,
        "modeled_positive_rights": sum(x > 1e-8 for x in net_usdt),
        "gross_bp_per_offer": gross_bp,
        "premium_bp_per_offer": premium_bp,
        "premium_carry_bp_per_offer": premium_bp * FUNDING,
        "reserve_carry_bp_per_offer": 10000 * reserve_cost * frequency,
        "mean_gas_usdt": mean(gas_usdt),
        "gas_bp_per_offer": mean(gas_bp),
        "net_bp_per_offer": mean(net_bp),
        "net_usdt_per_offer": mean(net_usdt),
        "market_mark_usdt_per_offer": mean(r["market"] for r in rows),
        "market_bill_usdt_per_offer": mean(market_bill),
        "range_plus_market_bill_usdt_per_offer": mean(market_bill) - mean(net_usdt),
        "savings_bp_of_total_market_bill": 10000 * sum(net_usdt) / sum(market_bill),
        "max_ask_bp_per_fill": price_ceiling,
        "flat_gwei_break_even_equal_day_bp": net_pre / mean(bp_per_gwei),
        "flat_gwei_break_even_fixed_100_eth_dollars": mean(
            p * r["inventory"] for p, r in zip(pre_gas, rows)
        )
        / mean(usd_per_gwei),
        "constant_opening_inventory_break_even_usdt": opening_limit,
        "constant_opening_purchase_budget_break_even_usdt": target * opening_limit
        if opening_limit is not None
        else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--monthly-cache", type=Path, default=Path.home() / ".cache/uhi11-annual-replay"
    )
    args = parser.parse_args()
    args.monthly_cache.mkdir(parents=True, exist_ok=True)
    rows, close_units = collect(args.monthly_cache)
    result = {
        "outcomes": Counter(r["outcome"] for r in rows),
        "extra_hook_approvals": 1,
        "mean_incremental_gas_units": mean(r["gas"] for r in rows),
        "optional_lapse_cleanup_gas_units": close_units,
        "daily_network_gwei_median": median(r["gwei"] for r in rows),
        "cases": {str(k): stats(rows, rate=k) for k in ("daily", 0, 1, 10, 30, 100)},
        "buyer_reserves_strike": stats(rows, reserve=True),
        "buyer_funds_lapse_close": stats(rows, cleanup=True),
        "both_extra_costs": stats(rows, reserve=True, cleanup=True),
        "quarters": {
            i: stats([r for r in rows if r["quarter"] == i]) for i in range(1, 5)
        },
    }
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
