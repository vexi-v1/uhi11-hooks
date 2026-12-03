"""Repeat the registered 0.75 WETH procurement decision using finite historical quotes."""

import argparse
import gzip
import json
import os
import runpy
from collections import Counter
from decimal import Decimal as D
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
R = HERE.parent.parent
CAPTURE = runpy.run_path(str(R / "rangecall-procurement-risk/capture.py"))
STUDY = CAPTURE["QUOTES"]["STUDY"]
FULL = STUDY["TARGET"]
INPUT = "quoteExactInputSingle"
OUTPUT = "quoteExactOutputSingle"
METHODS = ("early", "wait", "premiumBudgetSpot", "right")


def read_archive(path):
    with gzip.open(path, "rt") as data:
        return json.load(data)


def policy(day):
    late = day["anchors"]["late"]
    mark = [
        day["date"],
        late["block"],
        late["hash"],
        late["timestamp"],
        late["sqrtPriceX96"],
    ]
    return STUDY["priced"](day["callTerm"], mark)[0]


def selections(p, early_weth=None):
    premium = p["premiumUSDC6"] if p["insideFittedBidCeiling"] else 0
    if early_weth is None:
        return [("full", OUTPUT, FULL)] + (
            [("entryBudget", INPUT, premium)] if premium else []
        )
    late = [("full", OUTPUT, FULL)]
    if early_weth:
        late.append(("entryTail", OUTPUT, FULL - early_weth))
    if p["eligible"] and 0 < p["spotWei"] < FULL:
        late.append(("rangeTail", OUTPUT, p["spotWei"]))
    return late


def winner(sample, key, method, qty):
    order = sample["orders"][key]
    assert (order["method"], order["amount"]) == (method, qty)
    return CAPTURE["best"](order)


def fetch(day, rpc, cache, addresses):
    p = policy(day)

    def at(phase, orders):
        mark = day["anchors"][phase]
        path = cache / f"{day['date']}-{phase}-{mark['hash']}.json"
        if path.exists():
            result = json.loads(path.read_text())
        else:
            result = CAPTURE["capture"](
                rpc,
                day["date"],
                dict(mark, sqrt=mark["sqrtPriceX96"]),
                orders,
                addresses,
            )
            tmp = path.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(result))
            tmp.replace(path)
        validate(day, phase, result, orders)
        return result

    bid = at("bid", selections(p))
    early = (
        CAPTURE["best"](bid["orders"]["entryBudget"])[0]
        if "entryBudget" in bid["orders"]
        else 0
    )
    return {"bid": bid, "late": at("late", selections(p, early))}


def validate(day, phase, sample, orders):
    mark = day["anchors"][phase]
    assert sample["date"] == day["date"] and all(
        mark[k] == sample[k] for k in ("block", "hash", "timestamp")
    )
    assert set(sample["orders"]) == {key for key, _, _ in orders}
    for key, method, qty in orders:
        assert qty > 0
        winner(sample, key, method, qty)


def evaluate(day, sample):
    p = policy(day)
    bid, late = sample["bid"], sample["late"]
    accepted = p["insideFittedBidCeiling"]
    premium = p["premiumUSDC6"] if accepted else 0
    validate(day, "bid", bid, selections(p))
    budget = winner(bid, "full", OUTPUT, FULL)[0]
    early = winner(bid, "entryBudget", INPUT, premium)[0] if premium else 0
    assert 0 <= early < FULL
    validate(day, "late", late, selections(p, early))
    wait = winner(late, "full", OUTPUT, FULL)[0]
    cash_spot = winner(late, "entryTail", OUTPUT, FULL - early)[0] if early else wait
    residual = p["spotWei"]
    if residual == FULL:
        spot_leg = wait
    elif residual == 0:
        spot_leg = 0
    else:
        spot_leg = winner(late, "rangeTail", OUTPUT, residual)[0]
    uncapped = p["premiumUSDC6"] + p["strikeUSDC6"] - p["cashUSDC6"] + spot_leg
    right = uncapped if accepted else wait
    costs = {
        "early": budget,
        "wait": wait,
        "premiumBudgetSpot": premium + cash_spot,
        "right": right,
    }
    return {
        "date": day["date"],
        "outcome": p["outcome"],
        "eligible": p["eligible"],
        "inside10USDC": accepted,
        "askUSDC6": p["premiumUSDC6"],
        "premiumUSDC6": premium,
        "strikeUSDC6": p["strikeUSDC6"] if accepted else 0,
        "cashUSDC6": p["cashUSDC6"] if accepted else 0,
        "physicalWei": p["baseWei"] if accepted else 0,
        "earlySpotWei": early,
        "uncappedRightCostUSDC6": uncapped,
        "costUSDC6": costs,
        "savingAgainstWaitUSDC6": wait - right,
        "writerVsMatchedPlainUSDC": p["writerVsPlainUSDC"] if accepted else D(0),
        "overrunBps": {
            kind: D(10000) * (cost - budget) / budget for kind, cost in costs.items()
        },
    }


def summarize(rows, n):
    comparisons = {}
    for k in METHODS:
        worst = sorted(rows, key=lambda r: (-r["overrunBps"][k], r["date"]))[:n]
        comparisons[k] = {
            "meanCostUSDC": D(mean(D(r["costUSDC6"][k]) for r in rows)) / 10**6,
            "meanOverrunBps": mean(r["overrunBps"][k] for r in rows),
            "worstMeanOverrunBps": mean(r["overrunBps"][k] for r in worst),
            "worstDates": [r["date"] for r in worst],
        }

    def signs(key):
        values = [r[key] for r in rows]
        return {
            "gain": sum(v > 0 for v in values),
            "loss": sum(v < 0 for v in values),
            "unchanged": sum(v == 0 for v in values),
        }

    return {
        "dates": len(rows),
        "outcomes": dict(Counter(r["outcome"] for r in rows)),
        "within10USDC": sum(r["inside10USDC"] for r in rows),
        "eligibleAbove10USDC": sum(
            r["eligible"] and not r["inside10USDC"] for r in rows
        ),
        "physicalDates": sum(r["physicalWei"] > 0 for r in rows),
        "buyerVsWaiting": signs("savingAgainstWaitUSDC6"),
        "writerVsPlain": signs("writerVsMatchedPlainUSDC"),
        "meanSavingVsWaitUSDC": mean(D(r["savingAgainstWaitUSDC6"]) for r in rows)
        / 10**6,
        "meanWriterVsMatchedPlainUSDC": mean(
            r["writerVsMatchedPlainUSDC"] for r in rows
        ),
        "strategies": comparisons,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--refresh", type=Path, help="write fresh deterministic gzip quote archive"
    )
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--rpc", default=CAPTURE["QUOTES"]["URL"])
    args = parser.parse_args()
    days = read_archive(HERE.parent / "market.json.gz")["days"]
    assert (
        len(days) == 28
        and days[0]["date"] == "2026-10-08"
        and days[-1]["date"] == "2026-11-04"
    )
    if args.refresh:
        if not args.cache:
            parser.error("--refresh needs --cache")
        args.cache.mkdir(exist_ok=True, parents=True)
        tiers = json.loads((R / "rangecall-fork/v3/quotes.json").read_text())["tiers"]
        addresses = {tier: v["address"] for tier, v in tiers.items()}
        samples = [fetch(day, args.rpc, args.cache, addresses) for day in days]
        args.refresh.write_bytes(
            gzip.compress(json.dumps(samples, separators=(",", ":")).encode(), mtime=0)
        )
    else:
        samples = read_archive(HERE / "quotes.json.gz")
    rows = [evaluate(day, sample) for day, sample in zip(days, samples, strict=True)]
    result = {
        "first14": summarize(rows[:14], 3),
        "last14": summarize(rows[14:], 3),
        "all28": summarize(rows, 6),
        "days": rows,
    }
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
