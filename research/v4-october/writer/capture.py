"""Reprice the original October writer's equal-cash WETH sale at each eligible bid."""

import argparse
import gzip
import json
import os
import runpy
from concurrent.futures import ThreadPoolExecutor
from decimal import getcontext
from pathlib import Path

HERE = Path(__file__).resolve().parent
NOV = HERE.parents[1] / "rangecall-reserve/writer-buffer"
W = runpy.run_path(str(NOV / "capture.py"))
B, V = W["B"], W["V"]
Q96, ETH = W["Q96"], W["ETH"]


def terms(market):
    def price(day):
        getcontext().prec = 90
        term = day["callTerm"]
        anchors = day["anchors"]
        opening, bid, late = (anchors[k] for k in ("opening", "bid", "late"))
        marked = [
            day["date"],
            late["block"],
            late["hash"],
            late["timestamp"],
            late["sqrtPriceX96"],
        ]
        raw = B["priced"](term, marked)[0]
        assert raw["reserveBps"] == 20
        sold = raw["insideFittedBidCeiling"]
        lo, hi = term["far"], term["near"]
        liq = ETH * Q96 // (B["bounds"](hi)[0] - B["bounds"](lo)[0])
        assert int(opening["sqrtPriceX96"]) >= B["bounds"](hi)[1]
        if sold:
            assert int(bid["sqrtPriceX96"]) >= B["bounds"](hi)[1]
        ask = raw["premiumUSDC6"]
        assert sold == (raw["eligible"] and 0 < ask <= 10 * 10**6)
        return {
            "date": day["date"],
            "outcome": term["outcome"],
            "sold": sold,
            "eligible": raw["eligible"],
            "ask": ask,
            "ticks": [lo, hi],
            "liquidity": liq,
            "cash": ask if sold else 0,
            "cashClaim": raw["cashUSDC6"] if sold else 0,
            "strike": raw["strikeUSDC6"] if sold else 0,
            "physical": raw["baseWei"] if sold else 0,
            "opened": point(opening),
            "bid": point(bid),
        }

    return [price(day) for day in market["days"]]


def point(a):
    return {k: a[k] for k in ("block", "hash", "timestamp", "tick")} | {
        "sqrt": a["sqrtPriceX96"]
    }


def collect_quotes(chain, rows):
    def capture(row):
        quote = W["quotes"](chain, row["bid"], row["cash"]) if row["sold"] else None
        lo, hi = (B["bounds"](tick)[1] for tick in row["ticks"])
        cost = quote["wethWei"] if quote else 0
        small = min(row["liquidity"], (ETH - cost) * Q96 // (hi - lo))
        return row | {"swap": quote, "bufferLiquidity": small}

    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(capture, rows))


def collect_fees(chain, market, rows):
    from fees import prepare

    study = prepare(chain, market)

    def measured(pair):
        day, row = pair
        depth, matched, held = study.point(
            day, row["outcome"], *row["ticks"], row["sold"]
        )
        return row | {"depthFloor": depth, "matched": matched, "held": held}

    with ThreadPoolExecutor(4) as pool:
        days = list(pool.map(measured, zip(market["days"], rows, strict=True)))
    return {"days": days, "archive": study.metadata}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument(
        "--rpc",
        default=os.getenv(
            "UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"
        ),
    )
    p.add_argument("--market", type=Path, default=HERE.parent / "market.json.gz")
    p.add_argument("--quotes-only", action="store_true")
    args = p.parse_args()
    with (gzip.open if args.market.suffix == ".gz" else open)(args.market, "rt") as f:
        market = json.load(f)
    chain = V["Chain"](args.rpc, args.cache)
    assert (
        market["pool"] == V["POOL"]
        and int(chain.rpc("eth_chainId", []), 16) == market["chainId"] == 1
    )
    rows = collect_quotes(chain, terms(market))
    print(
        json.dumps(
            rows if args.quotes_only else collect_fees(chain, market, rows),
            separators=(",", ":"),
        )
    )
