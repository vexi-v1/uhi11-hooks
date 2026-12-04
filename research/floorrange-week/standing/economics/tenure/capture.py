"""Capture the eight pre-opening seven-day histories at their native liquidity amounts."""

import argparse
import gzip
import json
import os
import runpy
from bisect import bisect_right
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
STANDING = HERE.parents[1]
C = runpy.run_path(str(STANDING / "replay.py"))["C"]


def capture(chain):
    study = C["read"](STANDING / "results.json")
    weeks = json.loads(
        gzip.decompress((STANDING.parent / "observations.json.gz").read_bytes())
    )["weeks"]
    changes, history = C["pool_history"](chain, study["history"]["lastBlock"])
    assert history == study["history"]
    rows = []
    for index, (row, week) in enumerate(zip(study["weeks"], weeks, strict=True)):
        assert row["date"] == week["date"]
        selected = row["nativeCandidates"][0]
        pid = selected["position"]
        assert (
            pid
            == row["selected"]
            == C["position_id"](selected["owner"], *selected["ticks"], selected["salt"])
        )
        events = changes[(selected["owner"], *selected["ticks"], selected["salt"])]
        heights = [e[0] for e in events]
        midnight = (date.fromisoformat(row["date"]) - date(1970, 1, 1)).days * 86400
        lookback = midnight - 7 * 86400
        height = (
            weeks[index - 1]["opening"]["block"] if index else chain.before(lookback)
        )
        prior_ts, prior_hash = chain.block(height)
        assert prior_ts < lookback <= chain.block(height + 1)[0]
        a, b = (bisect_right(heights, h) for h in (height, row["opening"]))
        initial = events[a - 1][3] if a else 0
        required = int(selected["requiredLiquidity"])
        assert events[b - 1][3] == int(selected["openingLiquidity"])
        changes_in_window = events[a:b]
        minimum = min([initial] + [event[3] for event in changes_in_window])
        call = {"to": C["STATE"], "data": "0xf0928f29" + C["POOL"][2:] + pid[2:]}
        pin = {"blockHash": prior_hash, "requireCanonical": True}
        assert int(chain.rpc("eth_call", [call, pin]), 16) == initial
        rows.append(
            {
                "date": row["date"],
                "position": pid,
                "openingBlock": row["opening"],
                "required": str(required),
                "priorBlock": height,
                "priorHash": prior_hash,
                "priorTimestamp": prior_ts,
                "priorLiquidity": str(initial),
                "minimumLiquidity": str(minimum),
                "changes": [
                    [e[0], e[1], str(e[2]), str(e[3]), e[4]] for e in changes_in_window
                ],
                "passesAtOpening": minimum >= required,
                "retainedToCalendarExpiry": selected["expiry"]["firstShortfall"]
                is None,
            }
        )
    return {
        "pool": study["pool"],
        "historyDigest": history["fullHistorySha256"],
        "weeks": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument(
        "--rpc",
        default=os.environ.get(
            "UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"
        ),
    )
    args = parser.parse_args()
    print(json.dumps(capture(C["V4"]["Chain"](args.rpc, args.cache)), indent=2))
