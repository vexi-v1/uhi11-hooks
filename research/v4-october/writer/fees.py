"""Reconstruct bounds on the fees of the prespecified October RangeCall LPs."""

import argparse
import gzip
import json
import os
import runpy
from bisect import bisect_right
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import getcontext, localcontext
from pathlib import Path

RESEARCH = Path(__file__).resolve().parents[2]
V4 = runpy.run_path(str(RESEARCH / "v4-term-replay/replay.py"))
RANGES = runpy.run_path(str(RESEARCH / "rangecall-existing-ranges/replay.py"))
RESERVE = runpy.run_path(str(RESEARCH / "rangecall-reserve/replay.py"))
HISTORY_END = 26_545_881
EVENT_NAMES = {
    V4[key]: name
    for key, name in (
        ("SWAP", "Swap"),
        ("MODIFY", "ModifyLiquidity"),
        ("DONATE", "Donate"),
    )
}


# Canonical StateView gaps at the publication cutoff. Inside a crossing block each
# missing endpoint invalidates the corresponding two-point growth difference.
INSIDE = "0x53e9c1fb"
GLOBAL = "0x9ec538c8"
BITMAP = "0x1c7ccb4c"
FIVE_CROSSINGS = (26234379, 26234398, 26234616, 26236621, 26236938)
FIVE_PRE = tuple(h - 1 for h in FIVE_CROSSINGS)
FIVE_PAIRS = tuple(sorted((*FIVE_PRE, *FIVE_CROSSINGS)))
MISSING = (
    *((BITMAP, (word,), FIVE_PRE) for word in (76, 77, 78)),
    (INSIDE, (197390, 197860), (26188465,)),
    (INSIDE, (197390, 197960), (26188464, 26188465)),
    (INSIDE, (197610, 198070), (26183555,)),
    (INSIDE, (197610, 198210), (26183554, 26183555)),
    (INSIDE, (197770, 198210), FIVE_PAIRS),
    (INSIDE, (197770, 198270), FIVE_PAIRS),
    (GLOBAL, (), (26234379, 26234397, 26234616, 26236620, 26236938)),
)
COARSE = (26183555, 26188465, *FIVE_CROSSINGS)


def gross_fee_limits(events, previous_tick, lo, hi):
    limits = [0, 0]
    for topic, swap in events:
        if topic != V4["SWAP"]:
            continue
        tick = swap[4]
        if min(previous_tick, tick) < hi and max(previous_tick, tick) >= lo:
            # Every usable tick plus the endpoints bounds the number of rounding steps.
            steps = abs(tick - previous_tick) // 10 + 3
            for token, unsigned in enumerate(swap[:2]):
                gross = 2**256 - unsigned if unsigned >= 2**255 else 0
                limits[token] += min(
                    gross, RESERVE["ceil_div"](gross * swap[5], 10**6) + steps
                )
        previous_tick = tick
    return limits


def boundary(tick):
    # TickMath transcription uses decimal coefficients before integer rounding.
    with localcontext() as ctx:
        ctx.prec = 90
        return RESERVE["bounds"](tick)[1]


def snapshot(chain, anchor):
    height = anchor["block"]
    assert chain.block(height) == (anchor["timestamp"], anchor["hash"])
    sqrt, tick, _, fee = chain.view("0xc815641c", height)
    assert (sqrt, tick, fee) == (int(anchor["sqrtPriceX96"]), anchor["tick"], 500)
    return {k: anchor[k] for k in ("block", "hash", "timestamp", "tick")} | {
        "sqrt": str(sqrt)
    }


class Study:
    def __init__(self, chain, events, positions, metadata, opening, refine):
        self.chain = chain
        self.events = events
        self.positions = positions
        self.metadata = metadata
        self.refine = refine
        # On an unhooked v4 pool only swaps change tick/price after initialization.
        self.slots = {opening["block"]: (int(opening["sqrtPriceX96"]), opening["tick"])}
        for h, pool_events in events.items():
            for topic, data in pool_events:
                if topic == V4["SWAP"]:
                    self.slots[h] = (data[2], data[4])
        self.heights = sorted(self.slots)

    def view(self, selector, h, *args):
        if selector == "0xc815641c":
            return self.slots[self.heights[bisect_right(self.heights, h) - 1]]
        return self.chain.view(selector, h, *args)

    def bitmap(self, height, word):
        bits = 0
        for (_, lo, hi, _), seq in self.positions.items():
            ticks = [t for t in (lo, hi) if (t // 10) // 256 == word]
            if ticks and next((x[3] for x in reversed(seq) if x[0] <= height), 0):
                for tick in ticks:
                    bits |= 1 << ((tick // 10) % 256)
        return bits

    def depth_floor(self, lo, hi, start, end):
        # Each included position covers the entire interval throughout every credited swap.
        total = 0
        for (_, left, right, _), seq in self.positions.items():
            if left <= lo and hi <= right:
                initial = next((x[3] for x in reversed(seq) if x[0] <= start), 0)
                if initial:
                    total += min([initial] + [x[3] for x in seq if start < x[0] <= end])
        return total

    def growth(self, start, end, lo, hi):
        low = [0, 0]
        high = [0, 0]
        cross = loose = 0
        holes = [] if self.refine else [h for h in COARSE if start < h <= end]
        cursor = start
        fallback = []
        for h in [*holes, end + 1]:
            if cursor < h - 1:
                lower, upper, n, c, _, _, donations = V4["fee_bounds"](
                    self, self.events, cursor, h - 1, lo, hi
                )
                assert donations == 0 and all(0 <= a <= b for a, b in zip(lower, upper))
                low = [a + b for a, b in zip(low, lower)]
                high = [a + b for a, b in zip(high, upper)]
                cross += n
                loose += c
            if h > end:
                break
            previous = self.view("0xc815641c", h - 1)[1]
            ticks = [previous] + [d[4] for t, d in self.events[h] if t == V4["SWAP"]]
            assert (
                min(ticks) < hi
                and max(ticks) >= lo
                and (min(ticks) < lo or max(ticks) >= hi)
            )
            if h in FIVE_CROSSINGS:
                # Bound *historical marginal* per-unit growth. Continuous Hmin covers
                # every in-range step, including modifications within this block.
                depth = self.depth_floor(lo, hi, h - 1, h)
                assert depth > 0
                amounts = gross_fee_limits(self.events[h], previous, lo, hi)
                upper = [RESERVE["ceil_div"](x * 2**128, depth) for x in amounts]
                detail = {
                    "method": "gross swap fee / historical depth",
                    "depthFloor": depth,
                    "grossInputFeeLimitAtoms": amounts,
                }
            else:
                upper = V4["growth"](self, h - 1, h)
                detail = {"method": "whole-block global fee growth"}
            high = [a + b for a, b in zip(high, upper)]
            cross += 1
            loose += 1
            fallback.append({"block": h, "growthHighX128": upper, **detail})
            cursor = h
        return {
            "growthLowX128": low,
            "growthHighX128": high,
            "crossingBlocks": cross,
            "coarseBlocks": loose,
        } | ({"fallback": fallback} if fallback else {})

    def cap_point(self, day, height, index, words, lo, hi):
        chain = self.chain
        anchor = day["anchors"]["cap"]
        # This anchor describes the block end, which can already have reversed.
        snapshot(chain, anchor)
        ordered = sorted(
            chain.events((height, height)), key=lambda log: int(log["logIndex"], 16)
        )
        raw = ordered[index]
        assert raw["blockHash"] == anchor["hash"] and not raw["removed"]
        assert raw["address"].lower() == V4["MANAGER"] and raw["topics"][:2] == [
            V4["SWAP"],
            V4["POOL"],
        ]
        assert V4["WORDS"](raw["data"]) == words
        prior = self.growth(day["opening"], height - 1, lo, hi)
        previous = self.view("0xc815641c", height - 1)[1]
        # The cap may be reached after earlier swaps in the same block.
        limits = gross_fee_limits(
            self.events[height][: index + 1], previous, -887273, 887273
        )
        fees = self.growth(day["opening"], height, lo, hi) | {
            "preCapBlockGrowthLowX128": prior["growthLowX128"],
            "preCapBlockGrowthHighX128": prior["growthHighX128"],
            "inputFeeThroughCapAtoms": limits,
        }
        return {
            "block": height,
            "hash": anchor["hash"],
            "timestamp": anchor["timestamp"],
            "sqrt": str(words[2]),
            "tick": words[4],
            "capPoolEventIndex": index,
            "transactionHash": raw["transactionHash"],
            "logIndex": int(raw["logIndex"], 16),
            "fees": fees,
        }

    def point(self, day, outcome, lo, hi, sold):
        anchors, term = day["anchors"], day["callTerm"]
        assert outcome == term["outcome"] and [lo, hi] == [term["far"], term["near"]]
        opening, bid = (snapshot(self.chain, anchors[k]) for k in ("opening", "bid"))
        start, when, end = opening["block"], bid["block"], day["terminal"]
        assert day["opening"] == start and start < when < end
        # The same one-WETH deposit must have been feasible for the ordinary LP even on skips.
        upper_sqrt = boundary(hi)
        assert opening["tick"] - hi >= 100 and int(opening["sqrt"]) >= upper_sqrt
        swaps = [
            (h, i, words)
            for h in sorted(self.events)
            if start < h <= end
            for i, (topic, words) in enumerate(self.events[h])
            if topic == V4["SWAP"]
        ]
        assert len(swaps) == day["swapCount"]
        if sold:
            assert outcome in ("exercise", "lapse", "latch")
            assert bid["tick"] - hi >= 50 and int(bid["sqrt"]) >= upper_sqrt
            assert all(words[4] >= hi for h, _, words in swaps if h <= when)
        depth = self.depth_floor(lo, hi, start, end)
        if not sold or outcome != "latch":
            ref = anchors["late" if sold and outcome == "exercise" else "end"]
            point = snapshot(self.chain, ref)
            if sold:
                assert term["closeBlock"] == point["block"]
                assert not any(
                    words[4] < lo for h, _, words in swaps if when < h <= point["block"]
                )
            point["fees"] = self.growth(start, point["block"], lo, hi)
            return depth, point, point
        height, i, swap = next(s for s in swaps if s[0] > when and s[2][4] < lo)
        assert height == term["closeBlock"] == anchors["cap"]["block"]
        # A downward crossing can end precisely at the lower bound with tick=lo-1.
        assert swap[2] <= boundary(lo)
        cap = self.cap_point(day, height, i, swap, lo, hi)
        held = snapshot(self.chain, anchors["late"])
        late = held["block"]
        assert height <= late
        held["fees"] = self.growth(start, late, lo, hi)
        held["postCapFees"] = {
            "growthLowX128": self.growth(height, late, lo, hi)["growthLowX128"],
            "growthHighX128": self.growth(height - 1, late, lo, hi)["growthHighX128"],
        }
        return depth, cap, held


def prepare(chain, market, *, refine=False):
    assert market["pool"] == V4["POOL"] and market["manager"].lower() == V4["MANAGER"]
    assert market["chainId"] == int(chain.rpc("eth_chainId", []), 16) == 1
    days = market["days"]
    assert len(days) == 28 and (days[0]["date"], days[-1]["date"]) == (
        "2026-10-08",
        "2026-11-04",
    )
    events, digest = V4["gather"](chain, [days[0]["opening"], days[-1]["terminal"]])
    counts = Counter(EVENT_NAMES[t] for ev in events.values() for t, _ in ev)
    assert (
        digest == market["eventDigest"]
        and counts == {EVENT_NAMES[V4[k]]: v for k, v in market["counts"].items() if v}
        and not counts["Donate"]
    )
    positions, history = RANGES["pool_history"](chain, HISTORY_END)
    saved = json.loads(
        (RESEARCH / "rangecall-existing-ranges/results.json").read_text()
    )["history"]
    assert history.items() <= saved.items()
    # Later logs authenticate the existing archive; no later balance enters the October depth.
    end = days[-1]["terminal"]
    positions = {
        k: [x for x in seq if x[0] <= end]
        for k, seq in positions.items()
        if seq[0][0] <= end
    }
    windows = []
    for half in (days[:14], days[14:]):
        start, stop = half[0]["opening"], half[-1]["terminal"]
        counts = Counter(
            EVENT_NAMES[t]
            for h, ev in events.items()
            if start < h <= stop
            for t, _ in ev
        )
        windows.append(
            {
                "from": half[0]["date"],
                "to": half[-1]["date"],
                "startBlock": start,
                "endBlock": stop,
                "events": {name: counts[name] for name in EVENT_NAMES.values()},
            }
        )
    study = Study(
        chain,
        events,
        positions,
        {"eventDigest": digest, "positionHistory": history, "windows": windows},
        days[0]["anchors"]["opening"],
        refine,
    )
    if not refine:
        hashes = {}
        start = days[0]["opening"] + 1
        for h in COARSE:
            batch = start + 1000 * ((h - start) // 1000)
            page = chain.events((batch, min(batch + 999, end)))
            match = {
                log["blockHash"] for log in page if int(log["blockNumber"], 16) == h
            }
            assert len(match) == 1
            hashes[str(h)] = match.pop()
        bitmap = {
            str(h): {str(w): str(study.bitmap(h, w)) for w in (76, 77, 78)}
            for h in FIVE_PRE
        }
        # Cross-check the same three bitmap words at a retained archive checkpoint.
        checkpoint = days[12]["opening"]
        # A prior retained crossing from the identical day also has word snapshots.
        for h in sorted(events):
            if not checkpoint < h < FIVE_PRE[0]:
                continue
            swaps = [d[4] for t, d in events[h] if t == V4["SWAP"]]
            previous = study.view("0xc815641c", h - 1)[1]
            if swaps and min(previous, *swaps) < days[12]["callTerm"]["near"] <= max(
                previous, *swaps
            ):
                for w in (76, 77, 78):
                    assert study.bitmap(h - 1, w) == chain.view(BITMAP, h - 1, w)[0]
                break
        else:
            raise ValueError("missing bitmap control crossing")
        study.metadata["archiveFallback"] = {
            "unavailable": [
                {"selector": sig, "arguments": list(args), "blocks": list(blocks)}
                for sig, args, blocks in MISSING
            ],
            "crossingBlockHashes": hashes,
            "reconstructedBitmapWords": bitmap,
            "bitmapControlBlock": h - 1,
        }
    return study


def read_json(path):
    if path.suffix == ".gz":
        with gzip.open(path, "rt") as source:
            return json.load(source)
    return json.loads(path.read_text())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("market", type=Path)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument(
        "--rpc",
        default=os.getenv(
            "UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"
        ),
    )
    p.add_argument(
        "--check",
        type=Path,
        help="Verify compact study output against an earlier JSON capture.",
    )
    p.add_argument(
        "--complete-growth",
        action="store_true",
        help="Request every original fee-growth observation and recompute potentially tighter bounds.",
    )
    args = p.parse_args()
    market = read_json(args.market)
    study = prepare(
        V4["Chain"](args.rpc, args.cache), market, refine=args.complete_growth
    )

    def row(day):
        getcontext().prec = 90
        term = day["callTerm"]
        mark = day["anchors"]["late"]
        priced = RESERVE["priced"](
            term,
            [
                day["date"],
                mark["block"],
                mark["hash"],
                mark["timestamp"],
                mark["sqrtPriceX96"],
            ],
        )[0]
        depth, primary, held = study.point(
            day,
            term["outcome"],
            term["far"],
            term["near"],
            priced["insideFittedBidCeiling"],
        )
        entry = {"date": day["date"], "depthFloor": depth, "matched": primary}
        if primary != held:
            entry["held"] = held
        return entry

    with ThreadPoolExecutor(4) as pool:
        result = study.metadata | {"days": list(pool.map(row, market["days"]))}
    if args.check:
        assert result == read_json(args.check), "fee capture changed"
        print("verified 28 archived fee records")
    else:
        print(json.dumps(result, separators=(",", ":")))
