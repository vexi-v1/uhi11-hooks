"""Screen the ordinary pool's standing positions against the two prespecified FloorRange terms."""

import argparse
import bisect
import json
import os
import runpy
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
R = HERE.parent
C = runpy.run_path(str(R / "rangecall-existing-ranges/replay.py"))
Q96, sqrt_tick, ceil = C["Q96"], C["sqrt_tick"], C["ceiling"]
LOT = 1000 * 10**6


def floor_x96(sqrt_price):
    # WETH is currency1 in this pool.
    return 2**288 // sqrt_price**2


def balances(root, lo, hi, liquidity, up=False):
    div = ceil if up else lambda a, b: a // b
    return div(liquidity * Q96 * (hi - root), hi * root), div(liquidity * (root - lo), Q96)


def escrow(liquidity, lo, hi):
    floor = floor_x96(hi)
    return ceil(ceil(liquidity * (hi - lo), Q96) * floor, Q96)


def term(root, lower, upper, members, mark):
    lo, hi = sqrt_tick(lower), sqrt_tick(upper)
    liq = sum(units for _, units in members)
    assert 0 < liq < 2**127

    def value(amount):
        quote, base = balances(root, lo, hi, amount)
        return quote + base * Q96**2 // root**2

    capacity = value(liq)
    row = {
        "ticks": [lower, upper],
        "liquidity": str(liq),
        "positions": {pid: str(units) for pid, units in members},
        "valueUsdcAtoms": capacity,
        "escrowUsdcAtoms": escrow(liq, lo, hi),
        "floorX96": str(floor_x96(hi)),
        "openingGuard": mark >= floor_x96(root),
        "floorGuard": mark >= floor_x96(hi),
    }
    if capacity >= LOT:
        left, right = 1, liq
        while left < right:
            mid = (left + right) // 2
            if value(mid) >= LOT:
                right = mid
            else:
                left = mid + 1
        row.update(studyLiquidity=str(left), studyEscrowUsdcAtoms=escrow(left, lo, hi))
    # Each LP burns and re-adds its own standing units. Fees or other wallet tokens could cover the rounding.
    dust = [0, 0]
    for _, units in members:
        pay = balances(root, lo, hi, units, True)
        receive = balances(root, lo, hi, units)
        dust = [s + p - r for s, p, r in zip(dust, pay, receive)]
    row["migrationTopUpRaw"] = dust
    return row


def run(cache, rpc, verify_state):
    read = C["read"]
    prior = read(R / "rangecall-existing-ranges/results.json")
    windows = [r["floor"] for r in read(R / "v4-holdout/results.json")["daily"]] + read(
        R / "v4-term-replay/results.json"
    )["daily"]
    marks = read(R / "floorrange-entry/marks.json")["daily"]
    chain = C["V4"]["Chain"](rpc, cache)
    changes, history = C["pool_history"](chain, windows[-1]["terminal"])
    assert (
        all(prior["history"][k] == v for k, v in history.items())
        and len(changes) == prior["history"]["distinctCoreKeys"]
    )
    heights = {k: [x[0] for x in seq] for k, seq in changes.items()}
    output, positions, checks = [], {}, set()
    for idx, (day, rc) in enumerate(zip(windows, prior["terms"], strict=True)):
        opening, funded = day["opening"], day["funded"]
        name = day["day"]
        assert name == rc["date"] == str(date(2026, 11, 5) + timedelta(days=idx))
        assert rc["opening"] == opening < funded < rc["bid"] < day["terminal"]
        midnight = int(datetime.fromisoformat(name).replace(tzinfo=timezone.utc).timestamp())
        open_second, before_second, fund_second = (
            chain.block(h)[0] - midnight for h in (opening, funded, funded + 1)
        )
        assert open_second < 0 and before_second < 5580 <= fund_second < 7200
        assert 600 <= 3600 - open_second <= 7 * 86400
        block_share = 100000 + (400000 - 100000) * (fund_second - 3600) // 3600
        ot = rc["openingTick"]
        root = int(marks[name]["openingSqrt"])
        fund_root = int(marks[name]["fundingSqrt"])
        previous = int(marks[name].get("beforeSwapSqrt", fund_root))
        assert sqrt_tick(ot) <= root <= sqrt_tick(ot + 1)
        expected = [ot // 10 * 10 - 840, ot // 10 * 10 + 840]
        assert expected == day["range"] and floor_x96(sqrt_tick(expected[1])) == int(marks[name]["floorX96"])
        groups = defaultdict(list)
        open_count = continuous = at_bid = active_bid = 0
        for key, seq in changes.items():
            owner, lo, hi, salt = key
            a, b, c = (bisect.bisect_right(heights[key], h) for h in (opening, funded, rc["bid"]))
            if c and seq[c - 1][3]:
                at_bid += 1
                if lo <= rc["bidTick"] < hi:
                    active_bid += seq[c - 1][3]
            if not a or seq[a - 1][3] == 0:
                continue
            open_count += 1
            present = min(e[3] for e in seq[a - 1 : b])
            if not present:
                continue
            continuous += 1
            if not (100 <= ot - lo <= 2500 and 100 <= hi - ot <= 2500):
                continue
            assert lo % 10 == hi % 10 == 0 and -887270 <= lo < hi <= 887270
            s_l, s_u = sqrt_tick(lo), sqrt_tick(hi)
            if not s_l < root < s_u or floor_x96(s_u) < 2**32:
                continue
            pid = C["position_id"](*key)
            positions[pid] = {"owner": owner, "lower": lo, "upper": hi, "salt": salt, "firstTx": seq[0][4]}
            groups[lo, hi].append((pid, present))
            checks.update([(opening, pid, seq[a - 1][3]), (funded, pid, seq[b - 1][3])])
        assert at_bid == rc["outstanding"] and active_bid == int(rc["verifiedActiveLiquidity"])
        rows = sorted(
            (term(root, lo, hi, members, floor_x96(fund_root)) for (lo, hi), members in groups.items()),
            key=lambda x: (-x["valueUsdcAtoms"], x["ticks"]),
        )
        for t in rows:
            assert (floor_x96(previous) >= int(t["floorX96"])) == t["floorGuard"]
            assert (floor_x96(previous) >= floor_x96(root)) == t["openingGuard"]
        output.append(
            {
                "date": name,
                "open": opening,
                "lastBeforeFunding": funded,
                "fundingBlock": funded + 1,
                "openingTick": ot,
                "fundingUtcSecond": fund_second,
                "fundingBlockSharePips": block_share,
                "referenceTicks": expected,
                "outstandingAtOpen": open_count,
                "continuousToFunding": continuous,
                "terms": rows,
            }
        )
    assert len(output) == 28
    if verify_state:

        def check(args):
            height, pid, units = args
            bh = chain.block(height)[1]
            call = {"to": C["STATE"], "data": "0xf0928f29" + C["POOL"][2:] + pid[2:]}
            actual = chain.rpc("eth_call", [call, {"blockHash": bh, "requireCanonical": True}])
            assert int(actual, 16) == units

        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(check, sorted(checks)))
    return {
        "pool": C["POOL"],
        "historySha256": history["fullHistorySha256"],
        "candidateBoundaryReads": len(checks),
        "positions": positions,
        "days": output,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", required=True, type=Path)
    p.add_argument("--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"))
    p.add_argument(
        "--verify-state",
        action="store_true",
        help="cross-check every candidate's opening and funding liquidity against StateView at a pinned hash",
    )
    opt = p.parse_args()
    print(json.dumps(run(opt.cache, opt.rpc, opt.verify_state), indent=2))
