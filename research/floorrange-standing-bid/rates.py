#!/usr/bin/env python3
"""Fetch fee samples only at newly encountered standing-order withdrawal blocks."""

import argparse
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

from capture import HERE, V4, boundary


def fetch(url, request):
    with urlopen(
        Request(url, json.dumps(request).encode(), {"Content-Type": "application/json"}), timeout=30
    ) as r:
        replies = json.load(r)
    return {v["id"]: v["result"] for v in replies}


def capture(url):
    market = json.loads((HERE / "observations.json").read_text())["daily"]
    terms = [r["floor"] for r in json.loads((HERE.parent / "v4-holdout/results.json").read_text())["daily"]]
    terms += json.loads((HERE.parent / "v4-term-replay/results.json").read_text())["daily"]
    output = []
    for term, row in zip(terms, market):
        end = boundary(term["range"][1] + 10)
        first = next((h for h, p in row["ordinaryBlockEnds"] if int(p) >= end), None)
        if first is None:
            continue
        height = min(first + 1, term["terminal"])
        tag = hex(height)
        req = lambda i, m, p: {"jsonrpc": "2.0", "id": i, "method": m, "params": p}
        r = fetch(
            url,
            [
                req(1, "eth_chainId", []),
                req(2, "eth_getBlockByNumber", [tag, False]),
                req(3, "eth_feeHistory", ["0x1", tag, [50]]),
            ],
        )
        block, fees = r[2], r[3]
        assert int(r[1], 16) == 1 and int(block["number"], 16) == int(fees["oldestBlock"], 16) == height
        assert block["baseFeePerGas"] == fees["baseFeePerGas"][0]
        pin = {"blockHash": block["hash"], "requireCanonical": True}
        call = {"to": V4["STATE"], "data": "0xc815641c" + V4["POOL"][2:]}
        values = V4["WORDS"](fetch(url, [req(1, "eth_call", [call, pin])])[1])
        planned = next(
            (int(p) for h, p in row["ordinaryBlockEnds"] if h == height),
            next(int(p) for h, p in row["ordinaryBlockEnds"] if h == first),
        )
        assert values[0] == planned
        output.append(
            {
                "day": term["day"],
                "height": height,
                "hash": block["hash"],
                "sqrt": str(planned),
                "base_wei": int(block["baseFeePerGas"], 16),
                "median_tip_wei": int(fees["reward"][0][0], 16),
            }
        )
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = capture(os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"))
    with args.output.open("x") as fd:
        json.dump(data, fd, indent=2)
        fd.write("\n")
