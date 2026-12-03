#!/usr/bin/env python3
"""Compare fixed RangeCall bid schedules on checksummed ETHUSDT minute bars."""
import argparse
import calendar
import csv
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import runpy
from statistics import mean
from types import SimpleNamespace
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
annual = SimpleNamespace(**runpy.run_path(str(HERE.parent / "annual-replay" / "annual.py")))
model = annual.load_model()
TIMES = (90, 105, 119)
START, END = 60, 120
K, CAP, BPS = model.STRIKE, model.CAP, model.BPS
CAP_CASH = math.sqrt(K * CAP) - K
LIQUIDITY = 1 / (1 / math.sqrt(K) - 1 / math.sqrt(CAP))
RESERVE = K * 20 / BPS
OPENING_ASK = max(RESERVE, min(CAP_CASH, 4 * RESERVE))


@dataclass(frozen=True)
class Fill:
    outcome: str
    gross: float
    buyer_net: float
    seller_vs_plain: float


def ask(minute):
    if not START <= minute < END:
        raise ValueError("Bid outside auction")
    return OPENING_ASK - (OPENING_ASK - RESERVE) * (minute - START) / (END - START)


def replay_bid(bars, minute):
    premium = ask(minute)
    if any(b.high >= K for b in bars[:minute]) or bars[minute].open >= model.TICK**151:
        return None

    # At a live cap the position is removed and the cap claim irrevocably booked.
    final = bars[-1]
    cap_before_order = any(b.high >= CAP for b in bars[minute:-1]) or final.open >= CAP
    physical = not cap_before_order and bars[-2].close > K and final.open > K
    if physical:
        outcome = "physical"
        mark = final.open
    elif cap_before_order or final.high >= CAP:
        outcome = "cap"
        mark = CAP
    else:
        outcome = "lapse"
        mark = final.close

    x, y = model.range_amounts(mark, K, CAP, LIQUIDITY)
    plain = x * mark + y
    if outcome == "physical":
        cash = max(0.0, min(CAP_CASH, y - K * (1 - x)))
        gross = cash + x * (mark - K)
        seller = y - cash + x * K + premium
    elif outcome == "cap":
        gross = CAP_CASH
        seller = plain - CAP_CASH + premium
    else:
        gross = 0.0
        seller = plain + premium
    relative = seller - plain
    net = gross - premium
    if not math.isclose(relative, -net, abs_tol=1e-12):
        raise ArithmeticError("Buyer and matched seller transfers did not reconcile")
    return Fill(outcome, gross, net, relative)


def policies(day, bars):
    fills = {m: replay_bid(bars, m) for m in TIMES}
    midpoint = model.range_call(bars)
    fill = fills[TIMES[0]]
    if (midpoint is None) != (fill is None):
        raise ValueError(f"{day}: midpoint screen disagrees with reference")
    if midpoint is not None and not (
        math.isclose(fill.gross, midpoint["managed"], abs_tol=1e-12)
        and math.isclose(ask(TIMES[0]), midpoint["premium"], abs_tol=1e-12)
    ):
        raise ValueError(f"{day}: midpoint payoff or premium disagrees with reference")
    return day, fills


def year_rows(cache):
    sums = HERE.parent / "annual-replay" / "SHA256SUMS"
    hashes = {name: digest for digest, name in (ln.split() for ln in sums.read_text().splitlines())}
    for month in range(1, 13):
        name = f"ETHUSDT-1m-2025-{month:02d}.zip"
        archive = annual.verified_archive((name, hashes[name]), cache)
        first = datetime(2025, month, 1, tzinfo=timezone.utc)
        first_us = int(first.timestamp()) * 1_000_000
        expected_count = calendar.monthrange(2025, month)[1] * 1440
        count, bars = 0, []
        with ZipFile(archive) as zipped, zipped.open(archive.stem + ".csv") as source:
            for i, row in enumerate(csv.reader(io.TextIOWrapper(source, encoding="ascii"))):
                open_us = first_us + i * 60_000_000
                if int(row[0]) != open_us or int(row[6]) != open_us + 59_999_999:
                    raise ValueError(f"{name}: inconsistent timestamps at minute {i}")
                op, hi, lo, cl = map(float, row[1:5])
                if not (0 < lo <= min(op, cl) <= max(op, cl) <= hi and math.isfinite(hi)):
                    raise ValueError(f"{name}: invalid OHLC at minute {i}")
                if not bars:
                    opening = op
                bars.append(model.Bar(op / opening, hi / opening, lo / opening, cl / opening))
                count += 1
                if len(bars) == 1440:
                    yield policies(first.date() + timedelta(days=i // 1440), bars)
                    bars = []
        if count != expected_count or bars:
            raise ValueError(f"{name}: incomplete month")


def window_rows(year, cache):
    manifest = hashlib.sha256()
    for offset in range(14):
        day = date(year, 11, 19) + timedelta(days=offset)
        bars, digest = model.load_day(day, cache)
        manifest.update(f"{day} {digest}\n".encode())
        yield policies(day, bars)
    if manifest.hexdigest() != model.MANIFESTS[year]:
        raise ValueError(f"{year}: window input manifest mismatch")


def stats(rows, minute):
    fills = [f[minute] for _, f in rows if f[minute] is not None]
    losses = [(d, f[90]) for d, f in rows if f[90] is not None and f[minute] is None]
    gains = [d for d, f in rows if f[90] is None and f[minute] is not None]
    n = len(rows)
    result = {"offered": n, "fills": len(fills), "ask_bp": ask(minute) * BPS,
              "positive_net_fills": sum(f.buyer_net > 0 for f in fills),
              "outcomes": {s: sum(f.outcome == s for f in fills) for s in ("physical", "cap", "lapse")},
              "missed_midpoint": len(losses),
              "missed_midpoint_positive_gross": [d.isoformat() for d, f in losses if f.gross > 0],
              "missed_midpoint_positive_net": [d.isoformat() for d, f in losses if f.buyer_net > 0],
              "gained_fills": [d.isoformat() for d in gains]}
    for key, amounts in (("buyer_gross", [f.gross for f in fills]), ("premium", [ask(minute)] * len(fills)),
                         ("buyer_net", [f.buyer_net for f in fills]),
                         ("seller_vs_plain", [f.seller_vs_plain for f in fills])):
        result[key + "_per_fill_bp"] = mean(amounts) * BPS if fills else None
        result[key + "_per_offer_bp"] = sum(amounts) * BPS / n
    midpoint_total = sum(f[90].buyer_net for _, f in rows if f[90] is not None)
    result["buyer_net_change_per_offer_bp"] = result["buyer_net_per_offer_bp"] - midpoint_total * BPS / n
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--monthly-cache", type=Path, default=Path.home() / ".cache/uhi11-annual-replay")
    parser.add_argument("--daily-cache", type=Path, default=Path.home() / ".cache/uhi11-decision-replay")
    args = parser.parse_args()
    for d in (args.monthly_cache, args.daily_cache):
        d.mkdir(parents=True, exist_ok=True)
    full = list(year_rows(args.monthly_cache))
    if [day for day, _ in full] != [date(2025, 1, 1) + timedelta(days=i) for i in range(365)]:
        raise ValueError("Missing or duplicate 2025 dates")
    datasets = {"2025": full, "2024-window": list(window_rows(2024, args.daily_cache)),
                "2026-window": list(window_rows(2026, args.daily_cache))}
    for quarter in range(4):
        datasets[f"2025-Q{quarter + 1}"] = [(d, f) for d, f in full if (d.month - 1) // 3 == quarter]
    summary = {period: {f"{m//60:02}:{m%60:02}": stats(rows, m) for m in TIMES}
               for period, rows in datasets.items()}
    print(json.dumps(summary, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
