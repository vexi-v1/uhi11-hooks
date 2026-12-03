"""Capture the fixed October Ethereum v4 cohort and its original RangeCall decisions."""

import argparse
import json
import os
import runpy
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
R = HERE.parent
CALL = runpy.run_path(str(R / "rangecall-v4/replay.py"))
V4 = CALL["v4"]
FIRST = date(2026, 10, 8)
DAYS = 28
SLOT = "0xc815641c"


def capture(chain, first=FIRST):
    assert int(chain.rpc("eth_chainId", []), 16) == 1
    dates = [first + timedelta(days=i) for i in range(DAYS + 1)]
    seconds = [(d - date(1970, 1, 1)).days * 86400 for d in dates]

    def boundary(midnight):
        height = chain.before(midnight)
        assert chain.block(height)[0] < midnight <= chain.block(height + 1)[0]
        return height

    with ThreadPoolExecutor(4) as pool:
        boundaries = list(pool.map(boundary, seconds))
    events, digest = V4["gather"](chain, boundaries)
    kinds = {V4[k]: k for k in ("SWAP", "MODIFY", "DONATE")}
    totals = Counter(
        kinds[topic] for records in events.values() for topic, _ in records
    )
    entries = sorted(events.items())

    def anchor(h):
        stamp, block_hash = chain.block(h)
        value = V4["WORDS"](
            chain.rpc(
                "eth_call",
                [
                    {"to": V4["STATE"], "data": SLOT + V4["POOL"][2:]},
                    {"blockHash": block_hash, "requireCanonical": True},
                ],
            )
        )
        assert chain.view(SLOT, h) == value and value[3] == 500
        return {
            "block": h,
            "hash": block_hash,
            "timestamp": stamp,
            "sqrtPriceX96": str(value[0]),
            "tick": value[1],
        }

    def evaluate(i):
        start, end = boundaries[i : i + 2]
        day, midnight = dates[i], seconds[i]
        swaps = [
            (h, vals)
            for h, records in entries
            if start < h <= end
            for topic, vals in records
            if topic == V4["SWAP"]
        ]
        row = CALL["term"](chain, day, start, end, swaps, 119)
        bid, late = (
            chain.before(midnight + 119 * 60) + 1,
            chain.before(midnight + 23 * 3600 + 59 * 60) + 1,
        )
        assert bid == row["bidBlock"] and start < bid < late <= end
        anchors = {
            k: anchor(h)
            for k, h in {
                "opening": start,
                "bid": bid,
                "signal": late - 1,
                "late": late,
                "end": end,
            }.items()
        }
        if row["outcome"] == "latch":
            anchors["cap"] = anchor(row["closeBlock"])
        return {
            "date": str(day),
            "midnight": midnight,
            "opening": start,
            "terminal": end,
            "fundingPrevious": chain.before(midnight + 93 * 60),
            "swapCount": len(swaps),
            "anchors": anchors,
            "callTerm": row,
        }

    with ThreadPoolExecutor(4) as pool:
        days = list(pool.map(evaluate, range(DAYS)))
    assert sum(r["swapCount"] for r in days) == totals["SWAP"]
    samples = []
    for low, high in (
        (boundaries[0], boundaries[14]),
        (boundaries[14], boundaries[-1]),
    ):
        h = next(
            h
            for h, logs in entries
            if low < h <= high and any(topic == V4["SWAP"] for topic, _ in logs)
        )
        log = next(l for l in chain.events((h, h)) if l["topics"][0] == V4["SWAP"])
        receipt = chain.rpc("eth_getTransactionReceipt", [log["transactionHash"]])
        assert (
            receipt["blockHash"] == log["blockHash"] == chain.block(h)[1]
            and receipt["status"] == "0x1"
        )
        assert any(
            l["address"].lower() == V4["MANAGER"]
            and l["logIndex"] == log["logIndex"]
            and l["topics"] == log["topics"]
            and l["data"] == log["data"]
            for l in receipt["logs"]
        )
        samples.append(
            {
                "block": h,
                "hash": receipt["blockHash"],
                "tx": log["transactionHash"],
                "logIndex": int(log["logIndex"], 16),
                "data": log["data"],
            }
        )
    return {
        "chainId": 1,
        "pool": V4["POOL"],
        "manager": V4["MANAGER"],
        "eventDigest": digest,
        "counts": dict(sorted(totals.items())),
        "days": days,
        "sampleReceipts": samples,
    }


def corroborate(src, other):
    assert int(other.rpc("eth_chainId", []), 16) == 1
    anchors = [
        src["days"][0]["anchors"]["opening"],
        src["days"][13]["anchors"]["end"],
        src["days"][-1]["anchors"]["end"],
    ]
    for a in anchors:
        assert other.block(a["block"]) == (a["timestamp"], a["hash"])
    for sample in src["sampleReceipts"]:
        logs = other.rpc(
            "eth_getLogs",
            [
                {
                    "blockHash": sample["hash"],
                    "address": src["manager"],
                    "topics": [V4["SWAP"], src["pool"]],
                }
            ],
        )
        assert any(
            int(log["logIndex"], 16) == sample["logIndex"]
            and log["transactionHash"] == sample["tx"]
            and log["blockHash"] == sample["hash"]
            and log["address"].lower() == src["manager"]
            and log["topics"][:2] == [V4["SWAP"], src["pool"]]
            and log["data"] == sample["data"]
            and not log["removed"]
            for log in logs
        )
    return {
        "boundaryHashes": [a["hash"] for a in anchors],
        "swapLogs": [
            {"transaction": s["tx"], "block": s["block"], "index": s["logIndex"]}
            for s in src["sampleReceipts"]
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument("--first", type=date.fromisoformat, default=FIRST, help="first UTC date in the 28-day window")
    parser.add_argument(
        "--rpc",
        default=os.getenv(
            "UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"
        ),
    )
    parser.add_argument(
        "--corroborate",
        type=Path,
        help="check a captured market's boundary headers and sample swap logs on the specified RPC",
    )
    args = parser.parse_args()
    chain = V4["Chain"](args.rpc, args.cache)
    report = (
        corroborate(json.loads(args.corroborate.read_text()), chain)
        if args.corroborate
        else capture(chain, args.first)
    )
    print(json.dumps(report, indent=2, default=str))
