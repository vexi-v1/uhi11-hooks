"""Intersect two frozen RangeCall planner outputs with Ethereum mainnet's 12-second slot schedule."""

import argparse
import json
import os
import runpy
from concurrent.futures import ThreadPoolExecutor
from decimal import ROUND_CEILING, ROUND_FLOOR
from functools import cache
from pathlib import Path

from assess import ELAPSED, assess, curve

HERE = Path(__file__).resolve().parent
FEES = HERE.parent / "fees"
SOURCE = json.loads((FEES / "results.json").read_text())["blocks"]
ANCHOR = SOURCE["bid"]
SLOT = 12
FIRST_POS = 15537394
RPC = runpy.run_path(str(FEES / "fees.py"))["rpc"]


def limits(start, end, opening, reserve, shares, total, cap, minimum):
    """First permissible buyer second / last permissible LP second on one frozen Dutch curve."""
    if not (
        0 < start < end
        and 0 < reserve <= opening
        and 0 <= shares <= total
        and total > 0
        and min(cap, minimum) >= 0
    ):
        raise ValueError("invalid auction, prices, shares, or raw-token limit")
    if not shares:
        return 0, 0

    def ask(t):
        return opening - (opening - reserve) * (t - start) // (end - start)

    def first_at_most(bound):
        lo, hi = start, end
        while lo < hi:
            mid = (lo + hi) // 2
            if ask(mid) <= bound:
                hi = mid
            else:
                lo = mid + 1
        return lo

    buyer = first_at_most(cap)
    # floor(ask * shares / total) >= minimum iff ask >= ceil(minimum * total / shares).
    min_whole = (minimum * total + shares - 1) // shares
    last = first_at_most(min_whole - 1) - 1
    return (buyer if buyer < end else 0, last if last >= start else 0)


class UnfinalizedWindow(ValueError):
    """The history does not yet contain a finalized descendant of the requested window."""


def history(url, first, last):
    """Read consecutive finalized EL headers bracketing the entire inclusive wall-clock interval."""
    if int(RPC(url, "eth_chainId"), 16) != 1:
        raise ValueError("an Ethereum mainnet RPC is required")

    @cache
    def header(tag):
        obj = RPC(url, "eth_getBlockByNumber", hex(tag) if isinstance(tag, int) else tag, False)
        if not obj:
            raise ValueError("missing canonical block")
        h, t = int(obj["number"], 16), int(obj["timestamp"], 16)
        if isinstance(tag, int) and h != tag:
            raise ValueError("wrong block number")
        return {"height": h, "timestamp": t, "hash": obj["hash"], "parent": obj["parentHash"]}

    finalized = header("finalized")
    if first <= header(FIRST_POS)["timestamp"]:
        raise ValueError("the historical interval must start after the first post-Merge block")
    if finalized["timestamp"] <= last:
        raise UnfinalizedWindow("the complete window and its successor are not finalized")

    def before(t):
        lo, hi = FIRST_POS, finalized["height"]
        while lo + 1 < hi:
            mid = (lo + hi) // 2
            if header(mid)["timestamp"] < t:
                lo = mid
            else:
                hi = mid
        return lo

    a = before(first)
    b = before(last + 1) + 1
    with ThreadPoolExecutor(5) as pool:
        return list(pool.map(header, range(a, b + 1)))


def measure(buyer_next, writer_last, observed, headers=None):
    """Zero denotes 'no eligible second' in the upstream planners. Both limits are inclusive."""
    if min(buyer_next, writer_last, observed) < 0:
        raise ValueError("negative Unix second")
    first = max(buyer_next, observed + 1)
    accepted = bool(buyer_next and writer_last and first <= writer_last)
    if accepted and first < 1663224179:
        raise ValueError("only post-Merge Ethereum mainnet slots are supported")
    first_grid = first + (ANCHOR["timestamp"] - first) % SLOT
    count = (writer_last - first_grid) // SLOT + 1 if accepted and first_grid <= writer_last else 0
    result = {
        "priceCompatibleSeconds": ([first, writer_last] if accepted else None),
        "secondsCount": writer_last - first + 1 if accepted else 0,
        "potentialSlots": count,
        "firstPotential": first_grid if count else None,
        "lastPotential": first_grid + SLOT * (count - 1) if count else None,
        "observedBlocks": None,
    }
    if headers is not None:
        if accepted and (
            not headers or headers[0]["timestamp"] >= first or headers[-1]["timestamp"] <= writer_last
        ):
            raise ValueError("history must bracket both ends of the complete window")
        for index, row in enumerate(headers[1:]):
            previous = headers[index]
            if (
                previous["hash"] != row["parent"]
                or row["height"] != previous["height"] + 1
                or row["timestamp"] <= previous["timestamp"]
            ):
                raise ValueError("incomplete or inconsistent historical header chain")
        if any(
            (item["timestamp"] - ANCHOR["timestamp"]) % SLOT or item["height"] < FIRST_POS for item in headers
        ):
            raise ValueError("header is not on the post-Merge mainnet slot schedule")
        result["observedBlocks"] = [
            {"height": v["height"], "timestamp": v["timestamp"], "hash": v["hash"]}
            for v in headers
            if accepted and first <= v["timestamp"] <= writer_last
        ]
    return result


def example(refresh):
    orig = json.loads((HERE / "original.json").read_text())
    repriced = json.loads((HERE / "repriced.json").read_text())
    evaluated = assess(orig, SOURCE)
    seller, buyer = evaluated["combined"]
    low = int((seller * 10**6).to_integral_value(rounding=ROUND_CEILING))
    high = int((buyer * 10**6).to_integral_value(rounding=ROUND_FLOOR))
    bid = ANCHOR["timestamp"]
    start = bid - ELAPSED

    def individual(bps, max_pay, min_net, shares, total):
        return limits(start, start + 3600, curve(bps, 0), curve(bps, 3600), shares, total, max_pay, min_net)

    eligible = individual(134, high, low, 1, 1)
    histfile = HERE / "slot-headers.json"
    record = json.loads(histfile.read_text())
    headers = record["jointWindow"]
    gap = record["missedAndNext"]
    missed = gap[0]["timestamp"] + SLOT
    if refresh and (history(refresh, *eligible) != headers or history(refresh, missed, missed + SLOT) != gap):
        raise ValueError("historical headers changed")
    if not any(
        h["height"] == ANCHOR["height"] and h["hash"] == ANCHOR["hash"] and h["timestamp"] == bid
        for h in headers
    ):
        raise ValueError("published historical bid anchor missing")

    def run(bps, max_pay, min_net, shares, total, after=start - 1):
        a, b = individual(bps, max_pay, min_net, shares, total)
        return measure(a, b, after, headers)

    normal = run(134, high, low, 1, 1)
    snapshot = repriced["receipts"]["safe.bid"]
    assert (
        repriced["premiumUSDC"] == curve(134, ELAPSED)
        and repriced["joint"]["elapsedAuctionSeconds"] == ELAPSED
    )
    assert [x - start for x in normal["priceCompatibleSeconds"]] == [
        evaluated["auctions"][134][k] for k in ("firstJointSecond", "lastJointSecond")
    ]
    assert bid in [x["timestamp"] for x in normal["observedBlocks"]]
    # Fix the adjacent-second window relative to the originally selected bid before checking its headers.
    cap = curve(134, ELAPSED - 1)
    net = curve(134, ELAPSED) // 2
    narrow = run(134, cap, net, 1, 2)
    tighter = run(134, cap, net + 1, 1, 2)
    assert narrow["priceCompatibleSeconds"] == [bid - 1, bid] and [
        x["timestamp"] for x in narrow["observedBlocks"]
    ] == [bid]
    assert (
        tighter["priceCompatibleSeconds"] == [bid - 1, bid - 1]
        and tighter["observedBlocks"] == []
        and tighter["potentialSlots"] == 0
    )
    late = run(134, cap, net, 1, 2, after=bid)
    assert late["secondsCount"] == 0 and late["observedBlocks"] == []
    assert measure(*eligible, start - 1)["observedBlocks"] is None

    def exact_second(t):
        raw = curve(134, t - start)
        bounds = individual(134, raw, raw, 1, 1)
        assert bounds == (t, t)
        return {"equalBuyerMaxAndWriterMinimum": raw, "window": measure(*bounds, start - 1, gap)}

    skipped, next_slot = exact_second(missed), exact_second(missed + SLOT)
    assert skipped["window"]["potentialSlots"] == 1 and skipped["window"]["observedBlocks"] == []
    assert [x["timestamp"] for x in next_slot["window"]["observedBlocks"]] == [missed + SLOT]
    basedir = HERE.parents[1]
    market = json.loads((basedir / "rangecall-distance/market.json").read_text())
    day = next(row for row in market["days"] if row["date"] == "2026-11-15")
    strike_tick = json.loads((HERE.parent / "example.json").read_text())["lotTicks"][1]
    last_height = normal["observedBlocks"][-1]["height"]
    low_tick = min(
        [day["open"]["tick"]] + [t for h, t in day["preBidLows"] + day["postBidLows"] if h <= last_height]
    )
    assert day["bid"]["hash"] == ANCHOR["hash"] and low_tick - strike_tick >= 50
    return {
        "date": "2026-11-15",
        "ordinaryPoolMinimumTickThroughWindow": low_tick,
        "strikeTick": strike_tick,
        "skippedSlotAndNext": {"skipped": skipped, "next": next_slot},
        "roundedWholeLotBoundsRawUSDC": [low, high],
        "localSignedBidTimestamp": snapshot["timestamp"],
        "historicalBidTimestamp": bid,
        "20bps": run(20, high, low, 1, 1),
        "134bps": normal,
        "halfShareExample": {
            "buyerMax": cap,
            "writerMinimum": net,
            "window": narrow,
            "floorPlusOneAtom": tighter,
            "afterOnlySlot": late,
        },
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    cmd = p.add_subparsers(dest="cmd", required=True)
    ex = cmd.add_parser("example", help="check the historical 20 / 134 bp comparison and one-atom controls")
    plan = cmd.add_parser(
        "plan", help="use the two compatible eligibility reports from the same frozen observation"
    )
    plan.add_argument("--buyer-next", type=int, required=True)
    plan.add_argument("--writer-last", type=int, required=True)
    lot = cmd.add_parser(
        "quote", help="intersect a buyer maximum and an existing LP's minimum on a frozen auction"
    )
    lot.add_argument("--auction", type=int, nargs=2, metavar=("START", "EXCLUSIVE_END"), required=True)
    lot.add_argument("--prices", type=int, nargs=2, metavar=("OPENING_ASK", "RESERVE"), required=True)
    lot.add_argument("--shares", type=int, nargs=2, metavar=("LP", "TOTAL"), required=True)
    lot.add_argument("--buyer-max", type=int, required=True)
    lot.add_argument("--writer-min", type=int, required=True)
    for sub in (plan, lot):
        sub.add_argument("--observed", type=int, required=True)
    for sub in (ex, plan, lot):
        sub.add_argument(
            "--rpc",
            nargs="?",
            const=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"),
            help="read finalized historical Ethereum mainnet headers; default is offline",
        )
    a = p.parse_args()
    if a.cmd == "example":
        output = example(a.rpc)
    else:
        bounds = (
            (a.buyer_next, a.writer_last)
            if a.cmd == "plan"
            else limits(*a.auction, *a.prices, *a.shares, a.buyer_max, a.writer_min)
        )
        output = measure(*bounds, a.observed)
        if a.rpc and output["secondsCount"]:
            try:
                headers = history(a.rpc, *output["priceCompatibleSeconds"])
                output = measure(*bounds, a.observed, headers)
            except UnfinalizedWindow as exc:
                output["historyStatus"] = str(exc)
        elif a.rpc:
            output["observedBlocks"] = []
    print(json.dumps(output, indent=2))
