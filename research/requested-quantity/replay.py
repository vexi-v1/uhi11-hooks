#!/usr/bin/env python3
"""Replay the demo's fixed delivery request on the three original ETHUSDT windows."""

import argparse
import hashlib
import json
import math
import runpy
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
timing = SimpleNamespace(
    **runpy.run_path(str(HERE.parent / "auction-timing/replay.py"))
)
model = timing.model
TIMES = (90, 119)
MODES = ("cash-fallback", "no-fallback", "cash-only-plus-market")


def requested_fraction():
    receipt = json.loads((ROOT / "demo/rangecall/example-receipt.json").read_text())
    target = receipt["bought"]
    initial = receipt["range"]["baseDeposited"]
    if target != receipt["minimumBase"] or (target, initial) != (
        100 * 10**18,
        1198016133099329708316,
    ):
        raise ValueError("Current demo does not match the preregistered quantity")
    return target / initial


def evaluate(bars, minute, target):
    # This is the unmodified, all-inventory policy and the original causal screen.
    original = timing.replay_bid(bars, minute)
    market_mark = bars[-1].open
    market_cost = target * market_mark
    if original is None:
        return {"eligible": False, "market_cost": market_cost}
    premium = timing.ask(minute)
    x, y = model.range_amounts(market_mark, timing.K, timing.CAP, timing.LIQUIDITY)
    available_cash = max(0.0, min(timing.CAP_CASH, y - timing.K * (1 - x)))
    signal = original.outcome == "physical"
    insufficient = signal and x < target
    result = {
        "eligible": True,
        "premium": premium,
        "market_cost": market_cost,
        "insufficient": insufficient,
        "original_net": original.buyer_net,
    }
    for mode in MODES:
        outcome = original.outcome
        bought = cash = 0.0
        if signal:
            if mode == "cash-only-plus-market":
                outcome = "cash"
            elif insufficient:
                outcome = (
                    "cash"
                    if mode == "cash-fallback"
                    else ("cap" if bars[-1].high >= timing.CAP else "lapse")
                )
            else:
                bought = target
            if outcome in ("physical", "cash"):
                cash = available_cash
        if outcome == "cap":
            cash = timing.CAP_CASH
        exit_mark = {"cap": timing.CAP, "lapse": bars[-1].close}.get(
            outcome, market_mark
        )
        lp_base, lp_quote = model.range_amounts(
            exit_mark, timing.K, timing.CAP, timing.LIQUIDITY
        )
        plain = lp_base * exit_mark + lp_quote
        writer = (
            (lp_base - bought) * exit_mark
            + lp_quote
            + bought * timing.K
            - cash
            + premium
        )
        spread = bought * (market_mark - timing.K)
        # Buy the missing amount on the market even on previously capped/expired rights.
        actual_cost = (
            premium + bought * timing.K + (target - bought) * market_mark - cash
        )
        net = cash + spread - premium
        if not (
            math.isclose(writer - plain, -net, abs_tol=1e-12)
            and math.isclose(market_cost - actual_cost, net, abs_tol=1e-12)
        ):
            raise ArithmeticError(
                "Matched LP, buyer and fixed procurement budget disagree"
            )
        result[mode] = {
            "outcome": outcome,
            "cash": cash,
            "spread": spread,
            "net": net,
            "seller_vs_plain": writer - plain,
            "procurement": actual_cost,
        }
    return result


def verify_inventory_edge(target):
    # Historical risk can be absent from a small sample. Exercise each guarded branch.
    boundary = 1 / (target / timing.LIQUIDITY + 1 / math.sqrt(timing.CAP)) ** 2
    spot = (boundary + timing.CAP) / 2
    bar = model.Bar
    for earlier_high, final_high, immediate, deferred in (
        (spot, spot, "cash", "lapse"),
        (spot, timing.CAP, "cash", "cap"),
        (timing.CAP, spot, "cap", "cap"),
    ):
        bars = [bar(1, 1, 1, 1)] * 1437 + [
            bar(1, earlier_high, 1, spot),
            bar(spot, spot, spot, spot),
            bar(spot, final_high, spot, spot),
        ]
        res = evaluate(bars, 119, target)
        if (
            res["cash-fallback"]["outcome"] != immediate
            or res["no-fallback"]["outcome"] != deferred
        ):
            raise ValueError("Cash fallback, deferred cap or cap priority failed")


def daily(bars, target):
    return {minute: evaluate(bars, minute, target) for minute in TIMES}


def read_samples(monthly, daily_cache, target):
    annual = timing.annual
    year_root = HERE.parent / "annual-replay"
    hashes = {
        name: digest
        for digest, name in (
            line.split() for line in (year_root / "SHA256SUMS").read_text().splitlines()
        )
    }
    # Reuse the existing month reader including its calendar, OHLC and timestamp validation.
    reader = SimpleNamespace(
        Bar=model.Bar,
        range_call=lambda bars: daily(bars, target),
        floor_range=model.floor_range,
    )
    full = []
    for month in range(1, 13):
        name = f"ETHUSDT-1m-2025-{month:02d}.zip"
        archive = annual.verified_archive((name, hashes[name]), monthly)
        full.extend((d, r) for d, r, _ in annual.month_rows(archive, month, reader))
    if [d for d, _ in full] != [
        date(2025, 1, 1) + timedelta(days=i) for i in range(365)
    ]:
        raise ValueError("Incomplete 2025 calendar")
    yield "2025", full
    for year in (2024, 2026):
        rows = []
        fold = hashlib.sha256()
        for offset in range(14):
            d = date(year, 11, 19) + timedelta(days=offset)
            bars, digest = model.load_day(d, daily_cache)
            fold.update(f"{d} {digest}\n".encode())
            rows.append((d, daily(bars, target)))
        if fold.hexdigest() != model.MANIFESTS[year]:
            raise ValueError(f"{year}: input manifest mismatch")
        yield f"{year}-window", rows


def summarize(rows, minute, original):
    offers = [r[minute] for _, r in rows]
    rights = [r for r in offers if r["eligible"]]
    n = len(offers)
    scale = model.BPS / n
    legacy = sum(r["original_net"] for r in rights) * scale
    if len(rights) != original["fills"] or not math.isclose(
        legacy, original["buyer_net_per_offer_bp"], abs_tol=1e-10
    ):
        raise ValueError("Original all-inventory study did not reproduce")
    market_total = sum(r["market_cost"] for r in offers)
    summary = {
        "offers": n,
        "fills": len(rights),
        "premium_bp_per_offer": sum(r["premium"] for r in rights) * scale,
        "premium_bp_per_fill": timing.ask(minute) * model.BPS,
        "legacy_net_bp_per_offer": legacy,
        "insufficient_dates": [
            str(d) for d, r in rows if r[minute].get("insufficient")
        ],
        "market_purchase_cost_bp_per_offer": market_total * scale,
    }
    for mode in MODES:
        counts = Counter(r[mode]["outcome"] for r in rights)
        outputs = {
            key + "_bp_per_offer": sum(r[mode][key] for r in rights) * scale
            for key in ("cash", "spread", "net", "seller_vs_plain")
        }
        outputs["cap_cash_bp_per_offer"] = (
            sum(r[mode]["cash"] for r in rights if r[mode]["outcome"] == "cap") * scale
        )
        all_cost = sum(
            r[mode]["procurement"] if r["eligible"] else r["market_cost"]
            for r in offers
        )
        outputs.update(
            outcomes=counts,
            wins_by_outcome=Counter(
                r[mode]["outcome"] for r in rights if r[mode]["net"] > 0
            ),
            wins=sum(r[mode]["net"] > 0 for r in rights),
            procurement_bp_per_offer=all_cost * scale,
            savings_bp_of_market_budget=(market_total - all_cost)
            / market_total
            * model.BPS,
        )
        summary[mode] = outputs
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--monthly-cache", type=Path, default=Path.home() / ".cache/uhi11-annual-replay"
    )
    p.add_argument(
        "--daily-cache", type=Path, default=Path.home() / ".cache/uhi11-decision-replay"
    )
    args = p.parse_args()
    for folder in (args.monthly_cache, args.daily_cache):
        folder.mkdir(parents=True, exist_ok=True)
    control = json.loads((HERE.parent / "auction-timing/results.json").read_text())
    target = requested_fraction()
    verify_inventory_edge(target)
    results = {}
    for period, rows in read_samples(args.monthly_cache, args.daily_cache, target):
        results[period] = {}
        for minute in TIMES:
            label = f"{minute // 60:02}:{minute % 60:02}"
            results[period][label] = summarize(rows, minute, control[period][label])
    print(json.dumps(results, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
