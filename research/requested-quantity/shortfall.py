"""Measure when a fixed-size buyer can combine the last live inventory with ordinary spot."""

import json
import math
import runpy
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
fixed = runpy.run_path(str(HERE / "replay.py"))
model, timing = fixed["model"], fixed["timing"]


def analyze(rows, bid_minute, fraction, target):
    gains = []
    signals = 0
    for date, observations in rows:
        state = observations[bid_minute]
        if not state["eligible"] or (
            state["cash-fallback"]["outcome"] != "physical" and not state["insufficient"]
        ):
            continue
        signals += 1
        mark = state["market_cost"] / target
        base, quote = model.range_amounts(mark, timing.K, timing.CAP, timing.LIQUIDITY)
        inventory = fraction * base
        if not 0 < inventory < target:
            continue
        claim = fraction * max(0, min(timing.CAP_CASH, quote - timing.K * (1 - base)))
        cash_route = target * mark - claim
        partial_route = inventory * timing.K - claim + (target - inventory) * mark
        gain = inventory * (mark - timing.K)
        if not (math.isclose(cash_route - partial_route, gain, abs_tol=1e-14) and gain > 0):
            raise ArithmeticError(f"Unreconciled close on {date}")
        writer_cash = inventory * mark + fraction * quote - claim
        writer_partial = fraction * quote - claim + inventory * timing.K
        if not math.isclose(writer_cash - writer_partial, gain, abs_tol=1e-14):
            raise ArithmeticError(f"Writer differential on {date}")
        gains.append(
            {
                "date": str(date),
                "baseDeliveredEth": inventory * 100 / target,
                "gainShareOfOpeningInventory": gain,
                "gainUsdt": gain * state["opening_inventory_usdt"],
            }
        )
    return {
        "days": len(rows),
        "physicalSignals": signals,
        "shortfalls": len(gains),
        "meanImprovementBpPerOfferedDay": sum(g["gainShareOfOpeningInventory"] for g in gains)
        * 10000
        / len(rows),
        "meanImprovementUsdtPerShortfall": mean(g["gainUsdt"] for g in gains) if gains else None,
        "affectedDates": gains,
    }


def main():
    cache = Path.home() / ".cache"
    monthly, daily = cache / "uhi11-annual-replay", cache / "uhi11-decision-replay"
    for folder in (monthly, daily):
        folder.mkdir(parents=True, exist_ok=True)
    target = fixed["requested_fraction"]()
    results = {}
    for period, rows in fixed["read_samples"](monthly, daily, target):
        results[period] = {
            f"{t // 60:02}:{t % 60:02}": {
                label: analyze(rows, t, fraction, target)
                for label, fraction in (("full", 1), ("half", 0.5), ("oneSixth", 1 / 6))
            }
            for t in fixed["TIMES"]
        }
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
