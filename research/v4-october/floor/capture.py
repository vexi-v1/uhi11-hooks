"""Observe the 28 fixed October FloorRange offers on the ordinary Ethereum v4 pool."""

import argparse
import json
import os
import runpy
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
R = HERE.parents[1]
V = runpy.run_path(str(R / "v4-term-replay/replay.py"))
N = runpy.run_path(str(R / "floorrange-existing-ranges/replay.py"))
A = runpy.run_path(str(R / "floorrange-native-share/aave/capture.py"))
Q = 2**96
DATES = [date(2026, 10, 8) + timedelta(days=i) for i in range(28)]
LOT = 1_000 * 10**6


def portfolio(opening, lo, hi):
    # Use the largest liquidity whose rounded-up mint requirements fit the
    # marked 1,000 USDC portfolio. Retain the sub-atom marked remainder.
    def fits(lot):
        quote, base = N["balances"](opening, lo, hi, lot, up=True)
        return quote * opening**2 + base * Q**2 <= LOT * opening**2

    low, high = 0, 1 << 96
    assert not fits(high)
    while high - low > 1:
        mid = (low + high) // 2
        if fits(mid):
            low = mid
        else:
            high = mid
    return low, N["balances"](opening, lo, hi, low, up=True)


def capture(chain):
    assert int(chain.rpc("eth_chainId", []), 16) == 1
    midnights = [(d - date(1970, 1, 1)).days * 86400 for d in DATES]
    with ThreadPoolExecutor(4) as pool:
        boundaries = list(pool.map(chain.before, [*midnights, midnights[-1] + 86400]))
    events, digest = V["gather"](chain, boundaries)

    def anchor(n):
        ts, h = chain.block(n)
        return {"block": n, "timestamp": ts, "hash": h}

    def slot(n):
        pin = {"blockHash": chain.block(n)[1], "requireCanonical": True}
        assert len(V["POOL"]) == 66
        return V["WORDS"](
            chain.rpc("eth_call", [{"to": V["STATE"], "data": "0xc815641c" + V["POOL"][2:]}, pin])
        )

    def rate(n):
        fees = chain.rpc("eth_feeHistory", ["0x1", hex(n), [50]])
        assert int(fees["oldestBlock"], 16) == n
        return dict(
            anchor(n),
            base=int(fees["baseFeePerGas"][0], 16),
            tip=int(fees["reward"][0][0], 16),
            sqrt=str(slot(n)[0]),
        )

    def aave(n, escrow):
        at = anchor(n)
        pin = {"blockHash": at["hash"], "requireCanonical": True}
        info = A["grouped_read"](chain, pin, n)
        implementation = int(chain.rpc("eth_getStorageAt", [A["ATOKEN"], A["EIP_SLOT"], pin]), 16)
        assert implementation == int("0xadc45df3cf1584624c97338bef33363bf5b97ada", 16), (
            "Check aToken rounding for this implementation"
        )
        assert min(info["virtualUSDC"], info["physicalUSDC"]) >= escrow
        return dict(at, **info)

    def pool_bounds(start, end, tick):
        # Assign all LP and protocol swap fees, including steps at crossed ticks,
        # and all donations to one portfolio to get a separate, deliberately loose cap.
        cap = [0, 0]
        max_tick = tick
        for h in sorted(events):
            if not start < h <= end:
                continue
            for topic, data in events[h]:
                if topic == V["DONATE"]:
                    cap = [a + b for a, b in zip(cap, data[:2])]
                if topic != V["SWAP"]:
                    continue
                after, fee = data[4:6]
                # At most one step per spacing-aligned boundary plus the two partial endpoints.
                steps = abs(after // 10 - tick // 10) + 3
                tick = after
                max_tick = max(max_tick, tick)
                for j, n in enumerate(data[:2]):
                    gross = max(0, -N["C"]["signed"](n))
                    cap[j] += min(gross, (gross * fee + 999999) // 1000000 + steps)
        return cap, max_tick

    def trace_floor(fund, end, midnight, ceiling):
        # Independent minute-signal check. Only a spell that survives the last
        # swap in its block can be visible to an LP at a future minute boundary.
        start_below = fund if slot(fund)[0] > ceiling else None
        intrablock = []
        end_below = []
        spells = []
        for h in sorted(events):
            if not fund < h <= end:
                continue
            prices = [data[2] for topic, data in events[h] if topic == V["SWAP"]]
            if not prices:
                continue
            if max(prices) >= ceiling and prices[-1] < ceiling:
                intrablock.append(h)
            if prices[-1] > ceiling:
                end_below.append(h)
                if start_below is None:
                    start_below = h
            elif start_below is not None:
                spells.append((start_below, h))
                start_below = None
        if start_below is not None:
            spells.append((start_below, end + 1))
        signal = []
        for a, b in spells:
            begin, stop = chain.block(a)[0], chain.block(b)[0]
            for minute in range(midnight + 94 * 60, midnight + 86400, 60):
                if not begin < minute <= stop:
                    continue
                parent = chain.before(minute)
                assert a <= parent < b and slot(parent)[0] > ceiling
                if parent + 1 <= end:
                    signal.append([minute, parent, parent + 1, slot(parent + 1)[0] > ceiling])
        return dict(
            intrablockTouchAndRecovery=intrablock,
            swapBlocksEndingBelow=end_below,
            signals=signal,
            exercise=next((x[2] for x in signal if x[3]), None),
        )

    def day(i):
        midnight, start, end = midnights[i], boundaries[i], boundaries[i + 1]
        fund = chain.before(midnight + 93 * 60) + 1
        assert chain.block(start)[0] < midnight <= chain.block(start + 1)[0]
        assert chain.block(fund - 1)[0] < midnight + 93 * 60 <= chain.block(fund)[0] < midnight + 7200
        assert chain.block(end)[0] < midnight + 86400 <= chain.block(end + 1)[0]
        root, tick, _, fee = slot(start)
        assert fee == 500 and root
        center = 10 * (tick // 10)
        lo, hi = center - 840, center + 840
        sl, sh = map(N["sqrt_tick"], (lo, hi))
        lot, openingPaid = portfolio(root, sl, sh)
        exercised = V["exit_block"](chain, events, fund, end, midnight, sh)
        trace = trace_floor(fund, end, midnight, sh)
        assert trace["exercise"] == exercised
        close = exercised or end
        final = slot(close)[0]
        assert not exercised or final > sh
        principal = N["balances"](max(sl, min(sh, final)), sl, sh, lot)
        escrow = N["escrow"](lot, sl, sh)
        floor = N["floor_x96"](sh)
        pay = principal[1] * floor // Q if exercised else 0
        pre, post = [
            V["fee_bounds"](chain, events, a, b, lo, hi) for a, b in [(start, fund), (fund, close)]
        ]
        liquidity = [
            V["liquidity_and_donations"](chain, events, a, b, lo, hi)
            for a, b in [(start, fund), (fund, close)]
        ]
        for (lower, upper, *_), (zero, donation) in zip((pre, post), liquidity):
            assert all(0 <= a <= b for a, b in zip(lower, upper)) and all(
                a <= b for a, b in zip(donation, upper)
            )
        incomeEnd = close if exercised else end + 1
        share = 100000 + 300000 * (chain.block(fund)[0] - midnight - 3600) // 3600
        prior, first = slot(fund - 1)[0], slot(fund)[0]
        fundingSwaps = [e[2] for t, e in events.get(fund, []) if t == V["SWAP"]]
        assert first == (fundingSwaps[-1] if fundingSwaps else prior)
        fee_caps = []
        for a, b, tick0, growth in [(start, fund, tick, pre), (fund, close, slot(fund)[1], post)]:
            cap, max_tick = pool_bounds(a, b, tick0)
            assert all(g * lot // 2**128 <= c for g, c in zip(growth[1], cap))
            fee_caps.append(cap)
        if max_tick < hi:
            assert not exercised
        return {
            "date": str(DATES[i]),
            "opening": anchor(start),
            "funding": anchor(fund),
            "terminal": anchor(end),
            "exit": anchor(close),
            "exercise": bool(exercised),
            "floorTouchTrace": trace,
            "ticks": [lo, hi],
            "liquidity": str(lot),
            "openSqrt": str(root),
            "fundingParentSqrt": str(prior),
            "fundingSwaps": list(map(str, fundingSwaps)),
            "exitSqrt": str(final),
            "openPaid": openingPaid,
            "exitPrincipal": principal,
            "floorX96": str(floor),
            "escrowUSDC": escrow,
            "floorPaidUSDC": pay,
            "sharePips": share,
            "allPoolFeeCaps": fee_caps,
            "maximumTickThroughExitAfterFunding": max_tick,
            "preFeeBounds": pre,
            "postFeeBounds": post,
            "liquidityChecks": liquidity,
            "fundGas": rate(fund),
            "closeGas": rate(close + 1),
            "approvalGas": rate(fund - 1) if i % 14 == 0 else None,
            "contractualSeconds": (chain.block(close)[0] if exercised else midnight + 86400)
            - chain.block(fund)[0],
            "fundingIndex": aave(fund, escrow),
            "exitIndex": aave(incomeEnd, escrow),
        }

    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(day, range(28)))
    return dict(chainId=1, poolId=V["POOL"], orderedEventDigest=digest, days=rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
    )
    p.add_argument("--cache", type=Path, default=Path("/tmp/uhi-oct2026-v4-archive"))
    a = p.parse_args()
    print(json.dumps(capture(V["Chain"](a.rpc, a.cache)), indent=2))
