"""Capture the original buyer's canonical bid and late fee marks, without sending transactions."""

import argparse
import gzip
import json
import os
import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOLD = HERE.parents[2]
sys.path.insert(0, str(HOLD))
import terms

OLD = runpy.run_path(str(terms.R / "rangecall-fork/unsold/dated/capture.py"))


def collect(cache_path):
    rpc = OLD["Archive"](
        os.environ.get("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"), cache_path, 2
    )
    assert int(rpc.many([("eth_chainId", [])])[0], 16) == 1
    pins = {d[k]["block"]: d[k] for d in terms.days() for k in ("bid", "late")}
    assert len(pins) == 110
    heights = sorted(pins)
    headers = rpc.headers(heights)
    calls = []
    for h in heights:
        assert headers[h]["hash"] == pins[h]["hash"]
        calls.extend(
            [
                ("eth_feeHistory", ["0x1", hex(h), [50]]),
                (
                    "eth_call",
                    [
                        {"to": OLD["V"]["STATE"], "data": OLD["SLOT"]},
                        {"blockHash": pins[h]["hash"], "requireCanonical": True},
                    ],
                ),
            ]
        )
    vals = iter(rpc.many(calls))
    result = {}
    for h in heights:
        hdr = headers[h]
        fee, state = next(vals), OLD["V"]["WORDS"](next(vals))
        assert int(fee["oldestBlock"], 16) == h and int(hdr["baseFeePerGas"], 16) == int(
            fee["baseFeePerGas"][0], 16
        )
        assert (
            int(hdr["timestamp"], 16) == pins[h]["timestamp"]
            and state[0] == pins[h]["sqrt"]
            and state[3] == 500
        )
        assert len(fee["reward"]) == len(fee["reward"][0]) == 1
        result[str(h)] = {
            "hash": hdr["hash"],
            "timestamp": pins[h]["timestamp"],
            "sqrtPriceX96": state[0],
            "baseWei": int(hdr["baseFeePerGas"], 16),
            "p50TipWei": int(fee["reward"][0][0], 16),
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    archive = collect(args.cache)
    args.out.write_bytes(gzip.compress((json.dumps(archive, indent=2) + "\n").encode(), mtime=0))
