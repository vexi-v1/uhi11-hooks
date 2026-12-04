#!/usr/bin/env python3
"""Rerun ../run.py unchanged for chosen days while recording every raw receipt and raw transaction.

  UHI_MEME_CHAIN=4663 UHI_MEME_ANVIL_PORT=18656 FOUNDRY_OUT=... FOUNDRY_CACHE_PATH=... \
    python3 -B research/floor-meme/check/capture.py --out <new dir> --raw <new json> --days D1,D2

../run.py is only the driver (same transactions, same order). This wrapper wraps Fork.tx to keep, per label and in
order, the raw eth_getTransactionReceipt and eth_getTransactionByHash of every transaction it sends. verify_fork.py
then recomputes the holder / writer / proof numbers from those raw logs and calldata with its own decoder.
"""
import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import forklib as F  # noqa: E402
import run as R  # noqa: E402

RAW = {"days": {}}
CUR = {"day": None}
_tx = F.Fork.tx


def tx(self, sender, data, to=None, expected_status=1, label=None, value=0, gas=30_000_000):
    rc = _tx(self, sender, data, to, expected_status, label, value, gas)
    t = self.rpc("eth_getTransactionByHash", rc["transactionHash"])
    blk = self.rpc("eth_getBlockByNumber", rc["blockNumber"], False)
    RAW["days"].setdefault(CUR["day"], []).append(dict(label=label, receipt=rc, tx=t, timestamp=int(blk["timestamp"], 16)))
    return rc


F.Fork.tx = tx
_term = R.term


def term(n, p, actors):
    CUR["day"] = p["day"]
    return _term(n, p, actors)


R.term = term


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--raw", required=True)
    ap.add_argument("--days", required=True)
    a = ap.parse_args()
    raw = Path(a.raw)
    assert not raw.exists(), "--raw must be a new file"
    sys.argv = ["run.py", "--out", a.out, "--days", a.days]
    R.main()
    raw.write_text(json.dumps(RAW))
    print("raw:", raw, sum(len(v) for v in RAW["days"].values()), "transactions")


if __name__ == "__main__":
    main()
