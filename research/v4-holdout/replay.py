#!/usr/bin/env python3
"""Check both hooks against the bounded November 5–18 holdout on the same v4 pool."""

import argparse
import json
import runpy
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
STUDIES = HERE.parent
CALL = runpy.run_path(str(STUDIES / "rangecall-v4/replay.py"))
V4 = CALL["v4"]
sys.path.insert(0, str(STUDIES / "v4-term-replay"))
GAS = runpy.run_path(str(STUDIES / "v4-term-replay/price_gas.py"))
TARGET = D(100) / D("1198.016133099329708316")
BPS = D(10000)


def earlier_published_results(chain):
    # Only the two published physical closing marks need their purchased quantity repriced.
    baseline = json.loads((STUDIES / "rangecall-v4/results.json").read_text())
    out = {}
    for minute, rows in baseline["policies"].items():
        total = []
        for r in rows:
            inc = D(r.get("buyerNetBp", 0))
            if r["outcome"] == "exercise":
                start = CALL["usd"](chain.view("0xc815641c", r["openingBlock"])[0])
                mark = CALL["usd"](chain.view("0xc815641c", r["closeBlock"])[0]) / start
                strike, cap = (
                    D(10) ** 12 / (V4["TICK"] ** r[k] * start) for k in ("near", "far")
                )
                base, cash = CALL["exercise_amounts"](strike, cap, mark)
                if base < TARGET:
                    raise ValueError(
                        "Original sample requires a separate fallback comparison"
                    )
                inc = (cash + TARGET * (mark - strike)) * BPS - D(r["premiumBp"])
            total.append(inc)
        out[minute] = {
            "fullBp": mean(float(r.get("buyerNetBp", 0)) for r in rows),
            "exactBp": float(mean(total)),
            "exactWins": sum(v > 0 for v in total),
        }
    return out


def run(args):
    manifest = json.loads((HERE / "manifest.json").read_text())
    chain = V4["Chain"](args.rpc, args.cache)
    if int(chain.rpc("eth_chainId", []), 16) != 1:
        raise ValueError("Expected Ethereum mainnet")
    days = [date.fromisoformat(x["utcBoundary"]) for x in manifest["blocks"]]
    mids = [(d - date(1970, 1, 1)).days * 86400 for d in days]
    h = [x["height"] for x in manifest["blocks"]]
    if (days[-1] - days[0]).days != 14 or len(h) != 15:
        raise ValueError("Unexpected term window")

    def check(i):
        timestamp, hash_ = chain.block(h[i])
        if (timestamp, hash_) != (
            manifest["blocks"][i]["time"],
            manifest["blocks"][i]["hash"],
        ) or not timestamp < mids[i] <= chain.block(h[i] + 1)[0]:
            raise ValueError("Pinned block hash or UTC boundary changed")

    with ThreadPoolExecutor(4) as workers:
        list(workers.map(check, range(15)))
    events, digest = V4["gather"](chain, h)
    counts = Counter(t for arr in events.values() for t, _ in arr)
    if digest != manifest["digest"] or [
        counts[V4[k]] for k in ("SWAP", "MODIFY", "DONATE")
    ] != [manifest["events"][k] for k in ("Swap", "ModifyLiquidity", "Donate")]:
        raise ValueError("Pool event counts or ordered digest changed")
    for item in manifest["explorerMatchedSwapReceipts"]:
        rec = chain.rpc("eth_getTransactionReceipt", [item["hash"]])
        height = item["height"]
        if (
            int(rec["status"], 16) != 1
            or int(rec["blockNumber"], 16) != height
            or rec["blockHash"] != chain.block(height)[1]
        ):
            raise ValueError("Sampled mined swap receipt mismatch")
        if not any(
            l["topics"][:2] == [V4["SWAP"], V4["POOL"]]
            and (V4["SWAP"], V4["WORDS"](l["data"])) in events[height]
            for l in rec["logs"]
        ):
            raise ValueError("Expected pool swap missing from sampled receipt")

    def evaluate(i):
        funding = chain.before(mids[i] + 93 * 60)
        floor = V4["result"](chain, days[i], mids[i], h[i], funding, h[i + 1], events)
        swaps = [
            (height, x)
            for height in sorted(events)
            if h[i] < height <= h[i + 1]
            for topic, x in events[height]
            if topic == V4["SWAP"]
        ]
        calls = {
            str(m): CALL["term"](chain, days[i], h[i], h[i + 1], swaps, m, TARGET)
            for m in (90, 119)
        }
        gas_heights = {
            "approval": funding,
            "funding": funding + 1,
            "settlement": floor["exit"] + 1,
            "claim": floor["exit"] + 2,
        }
        rates = {
            "day": str(days[i]),
            "exercised": floor["trigger"],
            **{
                key: GAS["block_rates"](chain, height)
                for key, height in gas_heights.items()
            },
        }
        return floor, calls, rates

    with ThreadPoolExecutor(4) as workers:
        packed = list(workers.map(evaluate, range(14)))
    floors, calls, rates = zip(*packed)
    units = {
        k: v["gas_used"]
        for k, v in json.loads(
            (STUDIES / "v4-term-replay/local-writer-gas.json").read_text()
        ).items()
        if isinstance(v, dict)
    }
    call_summary = {}
    for m in ("90", "119"):
        sold = [x[m] for x in calls if "buyerNetBp" in x[m]]
        call_summary[m] = {
            "offers": 14,
            "eligible": len(sold),
            "outcomes": Counter(x[m]["outcome"] for x in calls),
            "fallbacks": sum(x["exactOutcome"] == "cash fallback" for x in sold),
            "means": {
                k: sum(float(x[k]) for x in sold) / 14
                for k in (
                    "premiumBp",
                    "buyerNetBp",
                    "exactNetBp",
                    "withoutFallbackNetBp",
                    "cashOnlyNetBp",
                )
            },
            "positive": {
                k: sum(D(x[k]) > 0 for x in sold) for k in ("buyerNetBp", "exactNetBp")
            },
        }
    means = {
        k: mean(x[k] for x in floors)
        for k in (
            "fees_low_bp",
            "fees_high_bp",
            "carry_bp",
            "protection_bp",
            "writer_low_bp",
            "writer_high_bp",
        )
    }
    gas_means = {
        str(tip): {
            p: mean(GAS["costs"](rates, units, tip, p))
            for p in ("one-approval", "writer-settles")
        }
        for tip in (0, "block-median")
    }
    floor_summ = {
        "means": means,
        "writerGasMeanUSDC": gas_means,
        "budgetSizeAndUSDC": {
            key: V4["affordable_gas"](floors, key)
            for key in ("fees_low_bp", "fees_high_bp")
        },
        "exercises": sum(x["trigger"] for x in floors),
        "postFundingSwaps": sum(x["swaps"] for x in floors),
        "openingPriceGuardPasses": sum(
            rate["funding"]["eth_usdc"] >= f["marked_eth_open"]
            for f, rate in zip(floors, rates)
        ),
        "exactFeeDays": sum(f["fees_low_bp"] == f["fees_high_bp"] for f in floors),
    }
    return {
        "eventDigest": digest,
        "floor": floor_summ,
        "call": call_summary,
        "originalCall": earlier_published_results(chain),
        "daily": [{"floor": f, "call": c, "writerRates": g} for f, c, g in packed],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cache", type=Path, default=Path.home() / ".cache/uhi11-v4-term-replay"
    )
    parser.add_argument("--rpc", default=V4["fee"]["RPC"])
    parser.add_argument(
        "--json", action="store_true", help="print daily marks as well as summaries"
    )
    args = parser.parse_args()
    result = run(args)
    if not args.json:
        del result["daily"]
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
