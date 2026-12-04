"""Reprice a fixed one-WETH listing and bound returns when some offers have no buyer."""

import argparse
import gzip
import json
import os
import runpy
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).resolve().parent
FORK = HERE.parent
RESEARCH = FORK.parent
FEES = runpy.run_path(str(FORK / "fees/fees.py"))
TERMS = runpy.run_path(str(RESEARCH / "rangecall-reserve/replay.py"))
FIT = "2026-11-15"
CUTOFF = 1794708000
END = 26_417_267
ZERO = D(0)
FILLED = ("exercise", "lapse", "latch")


def read(path):
    with (gzip.open if path.suffix == ".gz" else open)(path, "rt") as f:
        return json.load(f)


def archive_rates(path):
    url = os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
    assert int(FEES["rpc"](url, "eth_chainId"), 16) == 1
    example = read(FORK / "example.json")
    opening = FEES["observe"](example, url, example["anchors"]["open"]["block"])
    assert opening == read(FORK / "fees/observations.json")["open"]
    end = FEES["observe"](example, url, END)
    parent = FEES["rpc"](url, "eth_getBlockByNumber", hex(END - 1), False)
    save_rates(
        path,
        {
            "hash": parent["hash"],
            "height": int(parent["number"], 16),
            "timestamp": int(parent["timestamp"], 16),
        },
        end,
    )


def save_rates(path, parent, end):
    raw = (
        json.dumps({"parent": parent, "end": end}, separators=(",", ":")).encode()
        + b"\n"
    )
    path.write_bytes(gzip.compress(raw, mtime=0))


def gas_rates(path):
    opening = read(FORK / "fees/observations.json")["open"]
    example = read(FORK / "example.json")
    assert (opening["height"], opening["hash"]) == (
        example["anchors"]["open"]["block"],
        example["anchors"]["open"]["hash"],
    )
    sample = read(path)
    parent, end = sample["parent"], sample["end"]
    assert (
        parent["hash"] == end["parentHash"]
        and parent["height"] + 1 == end["height"] == END
    )
    assert parent["timestamp"] < CUTOFF <= end["timestamp"]
    rates = {}
    for role, block in (("opening", opening), ("auctionEnd", end)):
        tips = FEES["weight_tips"](block)
        assert len({row[0] for row in block["receipts"]}) == len(block["receipts"])
        p50 = block["baseFeeWei"] + tips[1]
        mark = D(10**12 * 2**192) / D(block["stateViewSqrtPriceX96"]) ** 2
        rates[role] = {
            "block": block["height"],
            "hash": block["hash"],
            "timestamp": block["timestamp"],
            "receipts": len(block["receipts"]),
            "p50Wei": p50,
            "usdcPerWeth": mark,
        }
    return rates


def daily_rows():
    oct_rows = read(RESEARCH / "v4-october/call/results.json")["days"]
    october = [
        (r["date"], r["outcome"], r["inside10USDC"], D(r["writerVsMatchedPlainUSDC"]))
        for r in oct_rows
    ]
    marks = read(RESEARCH / "rangecall-reserve/marks.json")
    november = []
    for term, mark in zip(TERMS["offer_rows"](), marks, strict=True):
        priced = TERMS["priced"](term, mark)[0]
        eligible = priced["insideFittedBidCeiling"]
        november.append(
            (
                term["date"],
                term["outcome"],
                eligible,
                priced["writerVsPlainUSDC"] if eligible else ZERO,
            )
        )
    assert len(october) == len(november) == 28
    assert sum(r[2] for r in october) == 26 and all(r[2] for r in november)
    assert all(eligible or gross == 0 for _, _, eligible, gross in october + november)
    nonfit = [r for r in november if r[0] != FIT]
    return {
        "octEarly": october[:14],
        "octLate": october[14:],
        "octAll": october,
        "novEarlyExFit": nonfit[:13],
        "novLate": nonfit[13:],
        "novAllExFit": nonfit,
        "pilotOnly": [r for r in november if r[0] == FIT],
    }


def costs(signed, rates, scenario, batch, curator=True):
    assert signed["chainId"] == 31337
    tx = signed["signed"]

    def gas(label):
        return tx[label]["gasUsed"]

    def per_unit(role):
        block = rates[role]
        return (
            D(block["p50Wei"] if scenario == "p50" else 10**9)
            * block["usdcPerWeth"]
            / 10**18
        )

    opening = per_unit("opening")
    ending = per_unit("auctionEnd")
    create = gas("series.open") * opening
    deposit = (gas("deposit.covered") - gas("deposit.ordinary")) * opening
    close = gas("unsold.batch") if batch else gas("unsold.close") + gas("unsold.redeem")
    recovery = (close - gas("unsold.ordinary")) * ending
    return {
        "fixed": deposit + create * int(curator),
        "curator": create,
        "depositDelta": deposit,
        "unsoldExitDelta": recovery,
    }


def nonnegative_region(at_zero, at_one):
    if min(at_zero, at_one) >= 0:
        return [ZERO, D(1)]
    if max(at_zero, at_one) < 0:
        return None
    root = -at_zero / (at_one - at_zero)
    return [root, D(1)] if at_one > at_zero else [ZERO, root]


def window(rows, listing_cost, skip_exit, sold_exit):
    # One whole series is listed each day. Only admissible bids change the no-fill cash flow.
    n = len(rows)
    fixed = listing_cost["fixed"]
    refund = listing_cost["unsoldExitDelta"]
    eligible = [r for r in rows if r[2]]
    m = len(eligible)
    assert m
    base = -n * fixed - m * refund - (n - m) * skip_exit
    # Replacing the ordinary refund with a sale saves its unsold recovery cost.
    inc = sorted(
        (gross - sold_exit[outcome] + refund, date)
        for date, outcome, _, gross in eligible
    )
    total = sum(delta for delta, _ in inc)

    def at_count(k):
        selected_low = inc[:k]
        selected_high = inc[m - k :]
        low = (base + sum(d for d, _ in selected_low)) / n
        high = (base + sum(d for d, _ in selected_high)) / n
        neutral = (base + D(k) * total / m) / n
        assert low - D("1e-75") <= neutral <= high + D("1e-75")
        return {
            "fills": k,
            "worstPerListing": low,
            "uniformPerListing": neutral,
            "bestPerListing": high,
        }

    bounds = [at_count(k) for k in range(m + 1)]

    # Consecutive profitable counts need not run to m when the unfavorable offers are included.
    def k_interval(key):
        counts = [r["fills"] for r in bounds if r[key] >= 0]
        if not counts:
            return None
        assert counts == list(range(counts[0], counts[-1] + 1))
        return [counts[0], counts[-1]]

    q = nonnegative_region(base, base + total)
    return {
        "listings": n,
        "eligible": m,
        "voidBeforeBid": n - m,
        "grossIfEveryEligibleSellsPerListing": sum(r[3] for r in eligible) / n,
        "allUnsold": base / n,
        "allEligibleSold": (base + total) / n,
        "uniformBreakEvenEligibleFraction": q,
        "uniformBreakEvenListingFraction": None
        if q is None
        else [x * m / n for x in q],
        "hindsightProfitableFillCounts": {
            "best": k_interval("bestPerListing"),
            "worst": k_interval("worstPerListing"),
        },
        "rankedFillDatesLowToHigh": [i for _, i in inc],
        "netUSDCByExactFillCount": bounds,
    }


def calculate(signed, rates, sold_exit, curator=True):
    assert signed["historical"]["open"]["hash"] == rates["opening"]["hash"]
    assert len({tuple(r["after"]["wallet"]) for r in signed["paths"].values()}) == 1
    legs = {}
    for label, tx in signed["signed"].items():
        if label not in (
            "series.open",
            "deposit.covered",
            "deposit.ordinary",
            "unsold.batch",
            "unsold.redeem",
            "unsold.close",
            "unsold.ordinary",
            "authorize.covered",
            "authorize.ordinary",
        ):
            continue
        receipt = tx["receipt"]
        assert (
            tx["chainId"] == 31337 and tx["status"] == int(receipt["status"], 16) == 1
        )
        assert (
            tx["hash"] == receipt["transactionHash"]
            and tx["gasUsed"] == int(receipt["gasUsed"], 16) > 0
        )
        legs[label] = {"gas": tx["gasUsed"], "transaction": tx["hash"]}
    signed_legs = legs
    groups = daily_rows()
    out = {}
    for sc in ("p50", "flat1"):
        out[sc] = {}
        for route in ("batch", "separate"):
            legs = costs(signed, rates, sc, route == "batch", curator)
            out[sc][route] = {
                "costs": legs,
                "groups": {
                    name: window(r, legs, legs["unsoldExitDelta"], sold_exit)
                    for name, r in groups.items()
                },
                "voidZeroExitSensitivity": {
                    name: window(r, legs, ZERO, sold_exit)
                    for name, r in groups.items()
                    if name.startswith("oct")
                },
            }
    return {
        "rates": rates,
        "signedGas": signed_legs,
        "soldExitUSDC": sold_exit,
        "includesCuratorOpening": curator,
        "scenarios": out,
    }


def json_value(value):
    if isinstance(value, D):
        return format(value.quantize(D("0.000000001")), "f")
    raise TypeError(type(value))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--signed", type=Path, default=HERE / "receipts.json.gz")
    parser.add_argument("--rates", type=Path, default=HERE / "auction-end-fees.json.gz")
    parser.add_argument(
        "--fetch-rates",
        type=Path,
        help="Refetch both pilot gas observations and store the auction-end inputs.",
    )
    parser.add_argument(
        "--sold-exit",
        action="append",
        default=[],
        metavar="OUTCOME=USDC",
        help="Incremental sold exit cost versus ordinary withdrawal for lapse, latch or exercise; signed USDC per sale.",
    )
    parser.add_argument(
        "--sponsored-curator",
        action="store_true",
        help="Show the writer's private economics when a sponsor pays opening.",
    )
    args = parser.parse_args()
    if args.fetch_rates:
        archive_rates(args.fetch_rates)
    else:
        overrides = {k: ZERO for k in FILLED}
        for assignment in args.sold_exit:
            role, sep, value = assignment.partition("=")
            if role not in FILLED or not sep:
                parser.error(
                    "--sold-exit requires lapse=USDC, latch=USDC or exercise=USDC"
                )
            overrides[role] = D(value)
            if not overrides[role].is_finite():
                parser.error("Use a finite USDC amount.")
        print(
            json.dumps(
                calculate(
                    read(args.signed),
                    gas_rates(args.rates),
                    overrides,
                    not args.sponsored_curator,
                ),
                default=json_value,
                separators=(",", ":"),
            )
        )
