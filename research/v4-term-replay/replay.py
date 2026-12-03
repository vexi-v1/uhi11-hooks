#!/usr/bin/env python3
"""Matched daily terms using pinned Ethereum state, pool events and post-fill fee growth."""

import argparse
import json
import runpy
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from decimal import DefaultContext, getcontext
from hashlib import sha256
from pathlib import Path
from urllib.request import Request, urlopen

DefaultContext.prec = 75
getcontext().prec = 75
fee = runpy.run_path(str(Path(__file__).resolve().parents[1] / "v4-fees/measure.py"))
POOL, MANAGER, STATE = fee["POOL"], fee["MANAGER"], fee["STATE_VIEW"]
SWAP, DONATE, MODIFY = fee["SWAP"], fee["DONATE"], fee["MODIFY"]
WORDS, Q96, Q128 = fee["words"], fee["Q96"], fee["Q128"]
TICK = D("1.0001")
SHARE = D("0.265")
ANCHOR = (
    26538707  # last block before 2026-12-02 UTC, pinned in the independent fee check
)
FIRST = date(2026, 11, 19)
DAYS = 14


class Chain:
    def __init__(self, rpc, cache):
        self.url = rpc
        self.cache = cache
        cache.mkdir(parents=True, exist_ok=True)

    def rpc(self, method, params):
        key = sha256(json.dumps([method, params], sort_keys=True).encode()).hexdigest()
        path = self.cache / (key + ".json")
        if path.exists():
            return json.loads(path.read_text())
        data = json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        ).encode()
        req = Request(self.url, data=data, headers={"Content-Type": "application/json"})
        for attempt in range(3):
            try:
                with urlopen(req, timeout=35) as response:
                    obj = json.load(response)
                if "error" in obj or obj.get("result") is None:
                    raise ValueError(f"{method}: {obj.get('error', 'missing result')}")
                result = obj["result"]
                break
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(1 + attempt)
        if method == "eth_getBlockByNumber":
            result = {k: result[k] for k in ("number", "hash", "timestamp")}
        with tempfile.NamedTemporaryFile(mode="w", dir=self.cache, delete=False) as tmp:
            json.dump(result, tmp, separators=(",", ":"))
        Path(tmp.name).replace(path)
        return result

    def block(self, height):
        obj = self.rpc("eth_getBlockByNumber", [hex(height), False])
        if int(obj["number"], 16) != height:
            raise ValueError("block number mismatch")
        return int(obj["timestamp"], 16), obj["hash"]

    def before(self, ts):
        """Last block strictly before the target timestamp. Account for missed slots."""
        guess = ANCHOR + int((ts - self.block(ANCHOR)[0]) / 12.04)
        while True:
            current = self.block(guess)[0]
            if current < ts and current + 12 >= ts:
                return guess
            if current < ts and self.block(guess + 1)[0] >= ts:
                return guess
            # A missed slot can straddle the target. Always advance at least one block.
            guess += (
                max(1, (ts - current) // 12)
                if current < ts
                else min(-1, (ts - current) // 12)
            )

    def view(self, selector, height, *args):
        data = selector + POOL[2:] + "".join(f"{x % (2**256):064x}" for x in args)
        return WORDS(self.rpc("eth_call", [{"to": STATE, "data": data}, hex(height)]))

    def events(self, heights):
        start, end = heights
        return self.rpc(
            "eth_getLogs",
            [
                {
                    "address": MANAGER,
                    "topics": [[SWAP, MODIFY, DONATE], POOL],
                    "fromBlock": hex(start),
                    "toBlock": hex(end),
                }
            ],
        )


def gather(chain, boundaries):
    # One shared pass over the entire fixed history, with bounded concurrency.
    spans = [
        (lo, min(boundaries[-1], lo + 999))
        for lo in range(boundaries[0] + 1, boundaries[-1] + 1, 1000)
    ]
    with ThreadPoolExecutor(max_workers=4) as pool:
        chunks = list(pool.map(chain.events, spans))
    groups = defaultdict(list)
    seen = set()
    digest = sha256()
    for chunk in chunks:
        for log in sorted(
            chunk, key=lambda r: (int(r["blockNumber"], 16), int(r["logIndex"], 16))
        ):
            key = (log["blockHash"], log["logIndex"])
            if (
                key in seen
                or log["removed"]
                or log["address"].lower() != MANAGER
                or log["topics"][1] != POOL
            ):
                raise ValueError("unexpected, repeated or removed pool event")
            seen.add(key)
            h = int(log["blockNumber"], 16)
            digest.update(
                f"{h} {log['blockHash']} {log['logIndex']} {log['topics'][0]} {log['data']}\n".encode()
            )
            topic = log["topics"][0]
            data = WORDS(log["data"])
            if topic == MODIFY:
                for i in range(3):
                    if data[i] >= 2**255:
                        data[i] -= 2**256
            groups[h].append((topic, data))
    return groups, digest.hexdigest()


def exit_block(chain, events, funded, terminal, start, ceiling_sqrt):
    """Check only spells below the economic floor. An unchanged pool carries its last price."""
    initial = chain.view("0xc815641c", funded)[0]
    start_of_spell = funded if D(initial) > ceiling_sqrt else None

    def confirmed_exit(begin, recovery):
        # The state after the first below-floor block must be available before the minute.
        boundary = max(start + 94 * 60, (chain.block(begin)[0] // 60 + 1) * 60)
        if boundary >= start + 86400 or boundary > chain.block(recovery)[0] + 12:
            return None
        fill = chain.before(boundary) + 1
        if fill <= terminal and fill < recovery:
            return fill
        return None

    for h in sorted(events):
        if not funded < h <= terminal:
            continue
        swaps = [data for topic, data in events[h] if topic == SWAP]
        if not swaps:
            continue
        below = D(swaps[-1][2]) > ceiling_sqrt
        if below and start_of_spell is None:
            start_of_spell = h
        if not below and start_of_spell is not None:
            fill = confirmed_exit(start_of_spell, h)
            if fill is not None:
                return fill
            start_of_spell = None
    if start_of_spell is not None:
        return confirmed_exit(start_of_spell, terminal + 1)
    return None


def growth(chain, start, end, selector="0x9ec538c8", *args):
    a, b = (chain.view(selector, h, *args) for h in (start, end))
    return [(v - u) % (2**256) for u, v in zip(a, b)]


def tick_neighbors(chain, height, target):
    # Inspect the target bitmap word and its immediate neighbors. An uninitialized
    # or distant bracket remains a valid economic unknown and gets coarser bounds.
    word = (target // 10) // 256
    ticks = []
    for w in (word - 1, word, word + 1):
        bitmap = chain.view("0x1c7ccb4c", height, w)[0]
        ticks.extend((w * 256 + bit) * 10 for bit in range(256) if bitmap >> bit & 1)
    return max((t for t in ticks if t <= target), default=None), min(
        (t for t in ticks if t >= target), default=None
    )


def fee_bounds(chain, events, funded, exit_at, lo, hi):
    inside_runs, crossings = [], []
    price_tick = chain.view("0xc815641c", funded)[1]
    start = funded if lo <= price_tick < hi else None
    nswaps = donations = zero_swaps = 0
    for h in sorted(events):
        if not funded < h <= exit_at:
            continue
        swaps = [data for topic, data in events[h] if topic == SWAP]
        nswaps += len(swaps)
        zero_swaps += sum(data[3] == 0 for data in swaps)
        donations += sum(topic == DONATE for topic, _ in events[h])
        if not swaps:
            continue
        ticks = [price_tick] + [data[4] for data in swaps]
        price_tick = ticks[-1]
        if lo <= min(ticks) and max(ticks) < hi:
            continue
        if start is not None:
            inside_runs.append((start, h - 1))
            start = None
        if min(ticks) < hi and max(ticks) >= lo:
            crossings.append((h, min(ticks), max(ticks)))
        if lo <= price_tick < hi:
            start = h
    if start is not None:
        inside_runs.append((start, exit_at))
    if price_tick != chain.view("0xc815641c", exit_at)[1]:
        raise ValueError("swaps failed to reconcile with terminal tick")
    lower = [0, 0]
    for a, b in inside_runs:
        if b > a:
            certain = growth(chain, a, b)
            lower = [x + y for x, y in zip(lower, certain)]
    upper = lower.copy()
    loose = 0
    for h, minimum, maximum in crossings:
        whole = growth(chain, h - 1, h)
        lesser, greater = [0, 0], whole
        # A tick that is never crossed can be used directly. Its outside growth
        # is constant even if virtual; modifications invalidate this shortcut.
        modified = {
            tick for topic, data in events[h] if topic == MODIFY for tick in data[:2]
        }
        lower_lo, upper_lo = (
            tick_neighbors(chain, h - 1, lo) if minimum < lo <= maximum else (lo, lo)
        )
        lower_hi, upper_hi = (
            tick_neighbors(chain, h - 1, hi) if minimum < hi <= maximum else (hi, hi)
        )
        if (
            upper_lo is not None
            and lower_hi is not None
            and upper_lo < lower_hi
            and modified.isdisjoint((upper_lo, lower_hi))
        ):
            lesser = growth(chain, h - 1, h, "0x53e9c1fb", upper_lo, lower_hi)
        if (
            lower_lo is not None
            and upper_hi is not None
            and lower_lo < upper_hi
            and modified.isdisjoint((lower_lo, upper_hi))
        ):
            greater = growth(chain, h - 1, h, "0x53e9c1fb", lower_lo, upper_hi)
        if lesser == [0, 0] and greater == whole and any(whole):
            loose += 1
        if any(not 0 <= a <= b <= g for a, b, g in zip(lesser, greater, whole)):
            raise ValueError(f"{h}: fee bounds failed nested-interval reconciliation")
        lower = [x + y for x, y in zip(lower, lesser)]
        upper = [x + y for x, y in zip(upper, greater)]
    return lower, upper, len(crossings), loose, nswaps, zero_swaps, donations


def liquidity_and_donations(chain, events, funded, exit_at, lo, hi):
    tick = chain.view("0xc815641c", funded)[1]
    active = chain.view("0xfa6793d5", funded)[0]
    observed_zero = active == 0
    donation_growth = [0, 0]
    for h in sorted(events):
        if not funded < h <= exit_at:
            continue
        for topic, data in events[h]:
            if topic == SWAP:
                active, tick = data[3:5]
            elif topic == MODIFY and data[0] <= tick < data[1]:
                active += data[2]
            elif topic == DONATE and lo <= tick < hi:
                for i in range(2):
                    donation_growth[i] += (data[i] << 128) // active
            if active < 0:
                raise ValueError("negative reconstructed active liquidity")
            observed_zero |= active == 0
    if active != chain.view("0xfa6793d5", exit_at)[0]:
        raise ValueError("reconstructed terminal liquidity disagrees with StateView")
    return observed_zero, donation_growth


def result(chain, day, midnight, opening, funded, terminal, events):
    sqrt_open, tick, _, static_fee = chain.view("0xc815641c", opening)
    if static_fee != 500 or not sqrt_open:
        raise ValueError(f"{day}: pool is uninitialized or unexpected fee")
    center = 10 * (tick // 10)
    lo, hi = center - 840, center + 840
    sl, sh = [TICK ** (D(t) / 2) for t in (lo, hi)]
    exercised = exit_block(chain, events, funded, terminal, midnight, Q96 * sh)
    close = exercised or terminal
    mark = chain.view("0xc815641c", close)[0]
    lower, upper, cross, loose, n, zero_swaps, donations = fee_bounds(
        chain, events, funded, close, lo, hi
    )
    zero, donation_growth = liquidity_and_donations(
        chain, events, funded, close, lo, hi
    )
    sp = D(sqrt_open) / Q96
    price_open = 1 / sp**2
    price_end = (Q96 / D(mark)) ** 2
    deposit = (1 / sp - 1 / sh) + (sp - sl) * price_open
    escrow = (sh - sl) / sh**2
    protection = (sh - sl) * (1 / sh**2 - price_end) if exercised else D(0)

    def marked_bp(amounts):
        return (amounts[0] + amounts[1] * price_end) * 10000 / (Q128 * deposit)

    f_lo, f_hi = marked_bp(lower), marked_bp(upper)
    d_bp = 10000 * protection / deposit
    activation_capacity = D(chain.view("0xfa6793d5", funded)[0]) * deposit / 10**6
    removal_sqrt = max(sl, min(sh, D(mark) / Q96))
    principal = (1 / removal_sqrt - 1 / sh) + (removal_sqrt - sl) * price_end
    principal_per_1000 = 1000 * principal / deposit
    ratio = escrow / deposit
    # For the carry scenario, the hypothetical escrow starts at 01:33:00, not in
    # the preceding reference block. Expiry is midnight; a modeled exercise ends at its block.
    end_time = chain.block(close)[0] if exercised else midnight + 86400
    seconds = end_time - (midnight + 93 * 60)
    carry_bps = ratio * D("0.05") * seconds * 10000 / (365 * 86400)
    return {
        "day": str(day),
        "opening": opening,
        "funded": funded,
        "exit": close,
        "terminal": terminal,
        "trigger": exercised is not None,
        "seconds": seconds,
        "range": [lo, hi],
        "marked_eth_open": float(price_open * 10**12),
        "marked_eth_exit": float(price_end * 10**12),
        "swaps": n,
        "observed_zero_liquidity": zero,
        "zero_postswap": zero_swaps,
        "donations": donations,
        "donation_bp": float(marked_bp(donation_growth)),
        "crossing_blocks": cross,
        "coarse_blocks": loose,
        "escrow_deposit": float(ratio),
        "active_liquidity_equivalent_usdc": float(activation_capacity),
        "protection_bp": float(d_bp),
        "matched_principal_per_1000": float(principal_per_1000),
        "plain_per_1000": [float(principal_per_1000 + f / 10) for f in (f_lo, f_hi)],
        "covered_per_1000": [
            float(principal_per_1000 + ((1 - SHARE) * f + d_bp) / 10)
            for f in (f_lo, f_hi)
        ],
        "fees_low_bp": float(f_lo),
        "fees_high_bp": float(f_hi),
        "carry_bp": float(carry_bps),
        "writer_low_bp": float(SHARE * f_lo - d_bp),
        "writer_high_bp": float(SHARE * f_hi - d_bp),
    }


def depth_net(days, size, fee_key):
    total = 0.0
    for row in days:
        depth = row["active_liquidity_equivalent_usdc"]
        gross = float(SHARE) * row[fee_key] * depth / (size + depth)
        total += gross - row["protection_bp"] - row["carry_bp"]
    return total / len(days) - 10000 / size


def maximum_depth_net(days):
    # For the upper fee bracket and a 1 USDC charge, multiply the derivative
    # by size^2. The result falls monotonically, giving the unique maximum.
    def slope(size):
        erosion = sum(
            float(SHARE)
            * r["fees_high_bp"]
            * r["active_liquidity_equivalent_usdc"]
            * (size / (size + r["active_liquidity_equivalent_usdc"])) ** 2
            for r in days
        )
        return 10000 - erosion / len(days)

    high = 1.0
    while slope(high) > 0 and high < 1e12:
        high *= 2
    if slope(high) > 0:
        raise ValueError("no finite optimum under the fixed-depth scenario")
    low = 0.0
    for _ in range(80):
        mid = (low + high) / 2
        if slope(mid) > 0:
            low = mid
        else:
            high = mid
    return high, depth_net(days, high, "fees_high_bp")


def affordable_gas(days, fee_key):
    # Gas affordable in USDC is size/10000 * the after-carry, pre-gas margin
    # in bp. Its derivative drops monotonically as additional capital dilutes fees.
    def slope(size):
        return sum(
            float(SHARE)
            * r[fee_key]
            * (
                r["active_liquidity_equivalent_usdc"]
                / (r["active_liquidity_equivalent_usdc"] + size)
            )
            ** 2
            - r["protection_bp"]
            - r["carry_bp"]
            for r in days
        ) / len(days)

    if slope(0) <= 0:
        return 0.0, 0.0
    high = 1.0
    while slope(high) > 0:
        high *= 2
    low = 0.0
    for _ in range(80):
        mid = (low + high) / 2
        if slope(mid) > 0:
            low = mid
        else:
            high = mid
    # depth_net already deducts the illustrative 1 USDC charge.
    affordable = depth_net(days, high, fee_key) * high / 10000 + 1
    return high, affordable


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--rpc", default=fee["RPC"], help="archive-capable public Ethereum endpoint"
    )
    parser.add_argument(
        "--cache", type=Path, default=Path.home() / ".cache" / "uhi11-v4-term-replay"
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print the complete machine-readable results",
    )
    args = parser.parse_args()
    chain = Chain(args.rpc, args.cache)
    if int(chain.rpc("eth_chainId", []), 16) != 1:
        raise ValueError("expected Ethereum mainnet")
    if chain.block(ANCHOR)[1] != fee["BOUNDARIES"][0][2]:
        raise ValueError("unexpected anchor block")
    dates = [FIRST + timedelta(days=i) for i in range(DAYS + 1)]
    midnights = [
        int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())
        for d in dates
    ]
    with ThreadPoolExecutor(max_workers=4) as pool:
        openings = list(pool.map(chain.before, midnights))
        fills = list(pool.map(chain.before, [t + 93 * 60 for t in midnights[:-1]]))
    events, digest = gather(chain, openings)
    if digest != "f1420f69e7789bf18f44676e9f92f7a8f60768a6d155ed3efd9b50ade76a42ca":
        raise ValueError("ordered chain log sequence differs from the verified replay")
    with ThreadPoolExecutor(max_workers=4) as pool:
        daily = list(
            pool.map(
                lambda i: result(
                    chain,
                    dates[i],
                    midnights[i],
                    openings[i],
                    fills[i],
                    openings[i + 1],
                    events,
                ),
                range(DAYS),
            )
        )
    if args.json:
        print(json.dumps({"event_digest": digest, "daily": daily}, indent=2))
        return
    print(
        "day         exit block  ex   swaps   crossed    fee bp               protection    writer bp"
    )
    for r in daily:
        print(
            f"{r['day']}  {r['exit']:8}  {int(r['trigger'])}  {r['swaps']:5}  {r['crossing_blocks']:8}"
            f"  {r['fees_low_bp']:8.4f}..{r['fees_high_bp']:<8.4f}  {r['protection_bp']:8.4f}"
            f"  {r['writer_low_bp']:8.4f}..{r['writer_high_bp']:.4f}"
        )

    def mean(key):
        return sum(r[key] for r in daily) / len(daily)

    print("Input event digest:", digest)
    print("Means in bp of equal-dollar opening deposits")
    for key in (
        "fees_low_bp",
        "fees_high_bp",
        "protection_bp",
        "writer_low_bp",
        "writer_high_bp",
        "carry_bp",
    ):
        print(f"{key}: {mean(key):.4f}")
    for haircut in (0, 0.25, 0.50):
        a, b = [
            float(SHARE) * (1 - haircut) * mean(k) - mean("protection_bp")
            for k in ("fees_low_bp", "fees_high_bp")
        ]
        print(
            f"Writer with {haircut:.0%} fee haircut: {a:.4f}..{b:.4f} bp before costs"
        )
    print("With 5% simple funding and 1 USDC gas paid by the writer per term:")
    for size in (1000, 10000):
        fixed_cost = mean("carry_bp") + 10000 / size
        base = [mean(key) - fixed_cost for key in ("writer_low_bp", "writer_high_bp")]
        print(
            f"  {size:,} USDC opening deposit, marginal fees: {base[0]:.4f}..{base[1]:.4f} bp"
        )
        bounds = [
            depth_net(daily, size, key) for key in ("fees_low_bp", "fees_high_bp")
        ]
        print(f"  At constant activation depth: {bounds[0]:.4f}..{bounds[1]:.4f} bp")
    best_size, best_net = maximum_depth_net(daily)
    print(
        f"  Best upper bound in the fixed-depth scenario: {best_net:.4f} bp at {best_size:,.0f} USDC"
    )
    for fee_key in ("fees_low_bp", "fees_high_bp"):
        size, gas = affordable_gas(daily, fee_key)
        print(
            f"  Maximum affordable all-in writer gas at {fee_key}: {gas:.4f} USDC per term at {size:,.0f} USDC opening deposit"
        )
    print(
        "Covered LP minus matched plain LP is the negative of writer P&L before costs."
    )


if __name__ == "__main__":
    run()
