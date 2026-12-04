"""Capture only the missing preceding market observation and its UTC boundary."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
C = runpy.run_path(str(HERE.parent / "capture.py"))
V = C["V"]
MIDNIGHT = int(datetime(2026, 10, 7, tzinfo=timezone.utc).timestamp())


def capture(rpc, cache):
    c = V["Chain"](rpc, cache / "height")
    assert int(c.rpc("eth_chainId", []), 16) == 1
    h = c.before(MIDNIGHT)
    archive = C["Archive"](rpc, cache / "headers", 2)
    pair = archive.headers([h, h + 1])
    a, b = pair[h], pair[h + 1]
    assert b["parentHash"] == a["hash"] and int(a["timestamp"], 16) < MIDNIGHT <= int(b["timestamp"], 16)
    call = {"to": V["STATE"], "data": C["SLOT"]}
    pin = {"blockHash": a["hash"], "requireCanonical": True}
    slot = V["WORDS"](c.rpc("eth_call", [call, pin]))
    assert slot[0] > 0 and slot[3] == 500
    return dict(
        chainId=1,
        pool=V["POOL"],
        stateView=V["STATE"],
        date="2026-10-07",
        block=h,
        hash=a["hash"],
        timestamp=int(a["timestamp"], 16),
        sqrtPriceX96=str(slot[0]),
        tick=slot[1],
        child=dict(
            block=h + 1, hash=b["hash"], parentHash=b["parentHash"], timestamp=int(b["timestamp"], 16)
        ),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path, help="New JSON file")
    output = p.parse_args().output
    with tempfile.TemporaryDirectory() as tmp:
        data = capture(os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"), Path(tmp))
    with output.open("x") as dest:
        dest.write(json.dumps(data, indent=2) + "\n")
