"""Fetch only missing five-venue orders for the fixed morning-wallet holdout."""

import argparse
import gzip
import json
import os
import runpy
from pathlib import Path

from terms import days, seed_quotes

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parents[1]
CAPTURE = runpy.run_path(str(RESEARCH / "rangecall-procurement-risk/capture.py"))
INPUT, OUTPUT = "quoteExactInputSingle", "quoteExactOutputSingle"
TARGET, WALLET = 750 * 10**15, 25 * 10**6


def allocations(day):
    return {
        "wait": 0,
        "ordinary25": WALLET,
        "bidOnly": 0,
        "bidAndSpot": WALLET - day["ask"] if day["accepted"] else WALLET,
    }


def winning(order):
    return CAPTURE["best"](order)


def snapshot_orders(sample):
    out = {}
    for a in sample:
        for k, o in a["orders"].items():
            assert int(k) == o["amount"] and o["amount"] > 0
            assert set(o["venues"]) == set(CAPTURE["VENUES"])
            key = (a["hash"], o["method"], o["amount"])
            assert key not in out or out[key] == o
            out[key] = o
    return out


def inventory_choices(day, early):
    need = TARGET - early
    return min(need, day["inventory"]) if day["accepted"] and day["outcome"] == "exercise" else 0


def acquire(endpoint, cache_dir, *, frame=None, saved=None, entry_choices=allocations):
    cache_dir.mkdir(exist_ok=True, parents=True)
    if saved is None:
        saved = seed_quotes()
    addresses = {
        s: v["address"]
        for s, v in CAPTURE["read"](RESEARCH / "rangecall-fork/v3/quotes.json")["tiers"].items()
    }

    def capture_day(day):
        additions = []
        morning = {}
        choices = entry_choices(day)
        for phase, method in (("bid", INPUT), ("late", OUTPUT)):
            anchor = day[phase]
            amounts = set(choices.values()) if phase == "bid" else set()
            if phase == "late":
                for name, qty in choices.items():
                    early = morning.get(qty, 0)
                    need = TARGET - early
                    amounts.add(need)
                    if name in ("bidOnly", "bidAndSpot"):
                        amounts.add(need - inventory_choices(day, early))
            amounts.discard(0)
            missing = sorted(n for n in amounts if (anchor["hash"], method, n) not in saved)
            if missing:
                path = cache_dir / f"{day['date']}-{phase}-{anchor['hash']}.json"
                if path.exists():
                    sample = json.loads(path.read_text())
                else:
                    opts = [(str(n), method, n) for n in missing]
                    sample = CAPTURE["capture"](endpoint, day["date"], anchor, opts, addresses)
                    tmp = path.with_suffix(".write")
                    tmp.write_text(json.dumps(sample))
                    tmp.replace(path)
                assert (sample["hash"], sample["block"], sample["timestamp"]) == (
                    anchor["hash"],
                    anchor["block"],
                    anchor["timestamp"],
                )
                assert {int(k) for k in sample["orders"]} == set(missing)
                additions.append(sample)
            if phase == "bid":
                quotes = dict(saved)
                quotes.update(snapshot_orders(additions))
                morning = {n: winning(quotes[(anchor["hash"], method, n)])[0] for n in amounts}
        return additions

    nested = [capture_day(day) for day in (days() if frame is None else frame)]
    new = [s for group in nested for s in group]
    assert not (set(snapshot_orders(new)) & set(saved))
    return new


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--rpc", default=os.environ.get("UHI_ARCHIVE_RPC", CAPTURE["QUOTES"]["URL"]))
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Supply a new path")
    result = acquire(args.rpc, args.cache)
    args.output.write_bytes(gzip.compress(json.dumps(result, separators=(",", ":")).encode(), mtime=0))
