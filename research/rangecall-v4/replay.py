#!/usr/bin/env python3
"""Replay a hypothetical RangeCall series over the same blocks as the FloorRange study."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal as D
import json
from pathlib import Path
import runpy

ROOT = Path(__file__).resolve().parents[1]
v4 = runpy.run_path(str(ROOT / "v4-term-replay/replay.py"))
Q96, BPS, TICK = D(2) ** 96, D(10000), D("1.0001")
EVENT_DIGEST = "f1420f69e7789bf18f44676e9f92f7a8f60768a6d155ed3efd9b50ade76a42ca"


def usd(sqrt_price):
    return D(10) ** 12 * (Q96 / D(sqrt_price)) ** 2


def exercise_amounts(strike, cap, mark):
    """Remaining base and quote cash claim per unit of original base at the live mark."""
    liquidity = 1 / (1 / strike.sqrt() - 1 / cap.sqrt())
    base = liquidity * (1 / mark.sqrt() - 1 / cap.sqrt())
    quote = liquidity * (mark.sqrt() - strike.sqrt())
    cap_cash = (strike * cap).sqrt() - strike
    return base, max(D(0), min(cap_cash, quote - strike * (1 - base)))


def term(chain, day, opening, end, events, bid_minute, requested_fraction=None):
    if requested_fraction is not None and not 0 < requested_fraction <= 1:
        raise ValueError("requested fraction must be in (0, 1]")
    midnight = int(datetime.combine(day, time.min, timezone.utc).timestamp())
    bid = chain.before(midnight + 60 * bid_minute) + 1
    decision = chain.before(midnight + 23 * 3600 + 59 * 60)
    exercise = decision + 1
    actual_time = chain.block(bid)[0]
    open_state = chain.view("0xc815641c", opening)
    if open_state[3] != 500 or not 690 <= open_state[1] < 887272:
        raise ValueError("unexpected fee or raw tick for the pinned WETH pool")
    center = open_state[1] // 10 * 10
    near, far = center - 200, center - 690
    start = usd(open_state[0])
    strike, cap = (D(10) ** 12 / (TICK ** t * start) for t in (near, far))
    spot_at_bid = chain.view("0xc815641c", bid)
    row = {"date": str(day), "bidBlock": bid, "openingBlock": opening, "near": near, "far": far}
    if actual_time >= midnight + 7200:
        return dict(row, outcome="auction ended")
    if any(h <= bid and swap[4] < near for h, swap in events):
        return dict(row, outcome="entered before bid")
    if spot_at_bid[1] - near < 50:
        return dict(row, outcome="too close")

    cap_cash = (strike * cap).sqrt() - strike
    reserve = D(20) * strike / BPS
    ask = max(reserve, min(4 * reserve, cap_cash))
    premium = ask - (ask - reserve) * (actual_time - midnight - 3600) / 3600
    future = [(h, swap) for h, swap in events if h > bid]
    first_cap = next((h for h, swap in future if swap[4] < far), None)
    gross = passive = cap_cash if first_cap else D(0)
    outcome = "latch" if first_cap else "lapse"
    close = first_cap or end
    exact = deferred = gross
    cash_alone = gross
    exact_outcome = outcome
    available = None
    if exercise <= end and (first_cap is None or first_cap > exercise):
        observed = usd(chain.view("0xc815641c", decision)[0]) / start
        fill = usd(chain.view("0xc815641c", exercise)[0]) / start
        if min(observed, fill) > strike:
            if fill > cap:
                raise ValueError("the price passed the cap without a recorded latch")
            base, cash = exercise_amounts(strike, cap, fill)
            gross = cash + base * (fill - strike)
            outcome, close = "exercise", exercise
            if requested_fraction is not None:
                available = base
                cash_alone = cash
                if base >= requested_fraction:
                    exact = deferred = cash + requested_fraction * (fill - strike)
                    exact_outcome = "exercise"
                else:
                    exact = cash
                    deferred = passive  # failed minimum leaves the right live until cap/expiry
                    exact_outcome = "cash fallback"

    def bp(value):
        return str((value * BPS).quantize(D("0.000001")))

    if requested_fraction is not None:
        row.update(exactOutcome=exact_outcome, exactNetBp=bp(exact-premium),
                   withoutFallbackNetBp=bp(deferred-premium), cashOnlyNetBp=bp(cash_alone-premium),
                   availableFraction=str(available) if available is not None else None)
    return dict(row, outcome=outcome, closeBlock=close, bidTimeUTC=actual_time - midnight,
                premiumBp=bp(premium), passiveGrossBp=bp(passive), scheduledGrossBp=bp(gross),
                buyerNetBp=bp(gross - premium), sellerVsPlainBp=bp(premium - gross),
                passiveNetBp=bp(passive - premium))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path.home() / ".cache/uhi11-v4-term-replay")
    parser.add_argument("--rpc", default=v4["fee"]["RPC"], help="archive-capable Ethereum RPC")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    chain = v4["Chain"](args.rpc, args.cache)
    if int(chain.rpc("eth_chainId", []), 16) != 1:
        raise ValueError("expected Ethereum mainnet")
    dates = [v4["FIRST"] + timedelta(days=i) for i in range(v4["DAYS"] + 1)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        bounds = list(pool.map(chain.before, [int(datetime.combine(d, time.min, timezone.utc).timestamp()) for d in dates]))
    groups, digest = v4["gather"](chain, bounds)
    if digest != EVENT_DIGEST:
        raise ValueError("pool events differ from the matched study")
    events = [(h, data) for h in sorted(groups) for topic, data in groups[h] if topic == v4["SWAP"]]
    results = {}
    for minute in (90, 119):
        jobs = [(chain, day, first, last, [(h, x) for h, x in events if first < h <= last], minute)
                for day, first, last in zip(dates, bounds, bounds[1:])]
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(pool.map(lambda a: term(*a), jobs))
        results[str(minute)] = rows
    if args.json:
        print(json.dumps({"eventDigest": digest, "policies": results}, indent=2))
        return
    for minute, rows in results.items():
        sold = [r for r in rows if "buyerNetBp" in r]
        total = sum((D(r["buyerNetBp"]) for r in sold), D(0))
        print(f"{int(minute)//60:02}:{int(minute)%60:02} UTC | {len(sold)}/{len(rows)} filled | "
              f"{total/len(rows):+.2f} bp per offered term | "
              + (f"{total/len(sold):+.2f} bp per fill" if sold else "no filled terms"))
        print("  " + ", ".join(f"{label}: {sum(r['outcome']==label for r in rows)}" for label in sorted({r["outcome"] for r in rows})))


if __name__ == "__main__":
    main()
