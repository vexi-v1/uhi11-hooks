"""Reprice the two fixed reserve policies against archived direct exact-output quotes."""

import argparse
import json
import runpy
import sys
import time
from collections import Counter
from decimal import Decimal as D
from functools import cache
from pathlib import Path
from statistics import mean
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
STUDY = runpy.run_path(str(HERE.parent / "replay.py"))
V3_DIR = HERE.parents[1] / "rangecall-fork/v3"
sys.path.insert(0, str(V3_DIR))
V3 = runpy.run_path(str(V3_DIR / "replay.py"))
F = V3["f"]
VENUES = ("v4-500", *(f"v3-{tier}" for tier in V3["TIERS"]))
UNIT = D(10**6)
FULL = STUDY["TARGET"]
URL = "https://gateway.tenderly.co/public/mainnet"
calldata = cache(F.demo.calldata)


def terms():
    marks = STUDY["read"](HERE.parent / "marks.json")
    rows = []
    for raw, mark in zip(STUDY["offer_rows"](), marks):
        if raw["date"] != STUDY["FIT"]:
            rows.append((mark, STUDY["priced"](raw, mark)))
    assert len(rows) == 27 and all(r[0][0] == r[1][0]["date"] for r in rows)
    return rows


def fetch(url, mark, tail, addresses, *, sell_amount=None):
    day, height, digest, timestamp, sqrt = mark
    pin = {"blockHash": digest, "requireCanonical": True}
    requests = [("chain", "eth_chainId", []), ("block", "eth_getBlockByNumber", [hex(height), False])]

    def call(key, to, sig, *args):
        requests.append((key, "eth_call", [{"to": to, "data": calldata(sig, *args)}, pin]))

    call("slot", F.STATE, "getSlot0(bytes32)", F.HISTORICAL_POOL_ID)
    call("manager", F.QUOTER, "poolManager()")
    call("factory", V3["QUOTER"], "factory()")
    for tier in V3["TIERS"]:
        call(f"pool-{tier}", V3["FACTORY"], "getPool(address,address,uint24)", F.USDC, F.WETH, tier)
    if sell_amount is None:
        amounts = [FULL] + ([tail] if 0 < tail < FULL else [])
        method, zero_for_one = "quoteExactOutputSingle", "true"
        token_in, token_out = F.USDC, F.WETH
    else:
        assert sell_amount > 0
        amounts = [sell_amount]
        method, zero_for_one = "quoteExactInputSingle", "false"
        token_in, token_out = F.WETH, F.USDC
    key = F.key(10, F.demo.ZERO)
    assert F.pool_id(key) == F.HISTORICAL_POOL_ID
    for qty in amounts:
        call(
            f"{qty}:v4-500",
            F.QUOTER,
            f"{method}(({F.demo.KEY},bool,uint128,bytes))",
            f"({key},{zero_for_one},{qty},0x)",
        )
        for tier in V3["TIERS"]:
            call(
                f"{qty}:v3-{tier}",
                V3["QUOTER"],
                f"{method}((address,address,uint256,uint24,uint160))",
                f"({token_in},{token_out},{qty},{tier},0)",
            )
    raw = {}
    for name, method, params in requests:
        request = Request(
            url,
            data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
            headers={"Content-Type": "application/json"},
        )
        for attempt in range(4):
            try:
                with urlopen(request, timeout=35) as res:
                    raw[name] = json.load(res)
                break
            except HTTPError as exc:
                if exc.code != 429 or attempt == 3:
                    raise
                pause = exc.headers.get("Retry-After")
                time.sleep(float(pause) if pause and pause.isdigit() else 2 ** (attempt + 1))
    header = raw["block"]["result"]
    assert raw["chain"]["result"] == "0x1" and (
        header["hash"],
        int(header["number"], 16),
        int(header["timestamp"], 16),
    ) == (digest, height, timestamp)

    def words(name):
        return F.demo.words(raw[name]["result"])

    assert words("slot")[0] == int(sqrt) and words("manager") == [int(F.MANAGER, 16)]
    assert words("factory") == [int(V3["FACTORY"], 16)]
    for tier in V3["TIERS"]:
        assert words(f"pool-{tier}") == [int(addresses[str(tier)], 16)]
    quotes = {}
    for qty in amounts:
        results = {}
        for venue in VENUES:
            tag = f"{qty}:{venue}"
            if "error" in raw[tag]:
                err = raw[tag]["error"]
                if "revert" not in err["message"].lower():
                    raise RuntimeError(err)
                results[venue] = {"revert": err}
            else:
                decoded = words(tag)
                assert len(decoded) == (2 if venue.startswith("v4") else 4) and decoded[0] > 0
                results[venue] = decoded[0]
        quotes[str(qty)] = results
    return {
        "date": day,
        "block": height,
        "hash": digest,
        "timestamp": timestamp,
        "sqrtPriceX96": sqrt,
        "quotes": quotes,
    }


def best(qty, row, venues=VENUES):
    if qty == 0:
        return 0, "no fill"
    choices = row["quotes"][str(qty)]
    assert set(choices) == set(VENUES)
    eligible = [
        (choices[name], i, name)
        for i, name in enumerate(venues)
        if isinstance(choices[name], int) and choices[name] > 0
    ]
    if not eligible:
        raise ValueError(f"No available direct quote for {row['date']} {qty} wei")
    amount, _, venue = min(eligible)
    return amount, venue


def reconcile(rows, samples, venues):
    output = []
    assert len(rows) == len(samples) == 27
    for (mark, policies), s in zip(rows, samples):
        assert list(mark) == [s[k] for k in ("date", "block", "hash", "timestamp", "sqrtPriceX96")]
        for p in policies:
            qty = p["spotWei"]
            assert set(map(int, s["quotes"])) == ({FULL, qty} - {0})
            full, full_venue = best(FULL, s, venues)
            rest, rest_venue = best(qty, s, venues)
            if p["outcome"] in ("latch", "lapse"):
                assert qty == FULL and full == rest and full_venue == rest_venue
                if p["outcome"] == "latch":
                    assert p["optionCloseBlock"] < s["block"]
                else:
                    assert p["optionCloseBlock"] > s["block"]
            else:
                assert p["outcome"] == "exercise" and p["optionCloseBlock"] == s["block"]
            option = p["premiumUSDC6"] + p["strikeUSDC6"] - p["cashUSDC6"] + rest
            gain = D(full - option) / UNIT
            output.append(
                {
                    "date": s["date"],
                    "bps": p["reserveBps"],
                    "outcome": p["outcome"],
                    "lateBlock": s["block"],
                    "markUSDCperWETH": str(p["lateUSDCperWETH"]),
                    "spotWei": qty,
                    "fullVenue": full_venue,
                    "tailVenue": rest_venue,
                    "lateSpotUSDC6": full,
                    "spotLegUSDC6": rest,
                    "optionTotalUSDC6": option,
                    "savingUSDC": gain,
                    "changeVsMarginalUSDC": gain - p["buyerUSDC"],
                }
            )
    return output


def summary(rows):
    for name, days in [
        ("Nov05–18 ex fit", [x for x in rows if x["date"] < "2026-11-19"]),
        ("Nov19–Dec02", [x for x in rows if x["date"] >= "2026-11-19"]),
        ("Pooled ex fit", rows),
    ]:
        for bps in (20, 134):
            group = [x for x in days if x["bps"] == bps]
            print(
                f"{name} | {bps} | {len(group)} | spot {mean(D(x['lateSpotUSDC6']) for x in group) / UNIT:.6f} | "
                f"option {mean(D(x['optionTotalUSDC6']) for x in group) / UNIT:.6f} | "
                f"saving {mean(x['savingUSDC'] for x in group):+.6f} | "
                f"change {mean(x['changeVsMarginalUSDC'] for x in group):+.6f} | "
                f"wins {sum(x['savingUSDC'] > 0 for x in group)}"
            )
    print("Full-order winners", dict(Counter(x["fullVenue"] for x in rows if x["bps"] == 134)))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--refresh",
        metavar="NEW_FILE",
        type=Path,
        help="capture public historical eth_call data into a new file",
    )
    p.add_argument("--rpc", default=URL)
    p.add_argument("--input", type=Path, default=HERE / "quotes.json")
    p.add_argument("--json", action="store_true", help="print date-level results for both reserves")
    p.add_argument(
        "--v4-only", action="store_true", help="sensitivity restricted to the canonical external v4 pool"
    )
    args = p.parse_args()
    rows = terms()
    prev = STUDY["read"](HERE.parents[1] / "rangecall-fork/v3/quotes.json")["tiers"]
    addresses = {tier: entries["address"] for tier, entries in prev.items()}
    if args.refresh:
        if args.refresh.exists():
            p.error("Choose a new path for the historical observations.")
        samples = [fetch(args.rpc, mark, policies[0]["spotWei"], addresses) for mark, policies in rows]
        with args.refresh.open("x") as out:
            out.write(
                "[\n" + ",\n".join("  " + json.dumps(x, separators=(",", ":")) for x in samples) + "\n]\n"
            )
    else:
        samples = STUDY["read"](args.input)
    results = reconcile(rows, samples, ("v4-500",) if args.v4_only else VENUES)
    if args.json:
        print(json.dumps(results, default=str, indent=2))
    else:
        summary(results)
