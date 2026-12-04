"""Capture the selected ordinary ranges, their fee growth, matched exits and action-block gas."""

import argparse
import json
import os
import runpy
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
R = HERE.parent
N = runpy.run_path(str(R / "floorrange-existing-ranges/replay.py"))
C = N["C"]
V = C["V4"]
read, sqrt, pool = C["read"], C["sqrt_tick"], C["POOL"]
Q96, Q128 = 2**96, 2**128


def opening_choice(history, day, root):
    grouped = defaultdict(int)
    tick = day["openingTick"]
    for (_, lo, hi, _), seq in history.items():
        if 100 <= tick - lo <= 2500 and 100 <= hi - tick <= 2500 and N["floor_x96"](sqrt(hi)) >= 2**32:
            grouped[lo, hi] += next((e[3] for e in reversed(seq) if e[0] <= day["open"]), 0)
    ranked = []
    for (lo, hi), units in grouped.items():
        q, b = N["balances"](root, sqrt(lo), sqrt(hi), units)
        ranked.append((-(q + b * Q96**2 // root**2), lo, hi))
    top = min(ranked)
    return list(top[1:]) if -top[0] >= N["LOT"] else None


def capture(chain):
    census = read(R / "floorrange-existing-ranges/results.json")
    history, hist = C["pool_history"](
        chain, read(R / "rangecall-existing-ranges/results.json")["history"]["lastBlock"]
    )
    assert hist["fullHistorySha256"] == census["historySha256"]
    early, late = read(R / "v4-holdout/results.json"), read(R / "v4-term-replay/results.json")
    days = census["days"]
    end = late["daily"][-1]["terminal"]
    events = {}
    for start, stop, digest in [
        (days[0]["open"], days[14]["open"], early["eventDigest"]),
        (days[14]["open"], end, late["event_digest"]),
    ]:
        group, actual = V["gather"](chain, [start, stop])
        assert actual == digest
        events.update(group)

    def inside(height, lo, hi):
        data = "0x53e9c1fb" + pool[2:] + f"{lo % 2**256:064x}{hi % 2**256:064x}"
        response = chain.rpc(
            "eth_call",
            [{"to": C["STATE"], "data": data}, {"blockHash": chain.block(height)[1], "requireCanonical": True}],
        )
        return V["WORDS"](response)

    def fees(a, b, lo, hi):
        start, finish = inside(a, lo, hi), inside(b, lo, hi)
        earned = [(v - u) % 2**256 for u, v in zip(start, finish)]
        assert all(x <= y for x, y in zip(earned, V["growth"](chain, a, b)))
        return earned

    def rate(height):
        block = chain.rpc("eth_feeHistory", ["0x1", hex(height), [50]])
        assert int(block["oldestBlock"], 16) == height
        return [
            height,
            chain.block(height)[1],
            int(block["baseFeePerGas"][0], 16),
            int(block["reward"][0][0], 16),
            str(chain.view("0xc815641c", height)[0]),
        ]

    def observe(arg):
        d, terminal = arg
        name = d["date"]
        midnight = (date.fromisoformat(name) - date(1970, 1, 1)).days * 86400
        op, fund = d["open"], d["fundingBlock"]
        opened = chain.view("0xc815641c", op)[0]
        choice = opening_choice(history, d, opened)
        eligible = sorted(
            (t for t in d["terms"] if "studyLiquidity" in t), key=lambda t: (-t["valueUsdcAtoms"], t["ticks"])
        )
        base = {"date": name, "openingChoice": choice}
        if not eligible:
            return {**base, "selected": None}
        t = eligible[0]
        lo, hi = t["ticks"]
        lot = int(t["studyLiquidity"])
        (pid,) = t["positions"]
        pos = census["positions"][pid]
        seq = history[pos["owner"], lo, hi, pos["salt"]]
        sh = sqrt(hi)
        exc = V["exit_block"](chain, events, fund, terminal, midnight, sh)
        close = exc or terminal
        end_sqrt = chain.view("0xc815641c", close)[0]
        if exc:
            assert end_sqrt > sh
        selected = {
            "range": [lo, hi],
            "position": pid,
            "lot": str(lot),
            "capacityAtoms": t["valueUsdcAtoms"],
            "floorX96": t["floorX96"],
            "escrowAtoms": t["studyEscrowUsdcAtoms"],
        }
        first_lost = next((e for e in seq if fund <= e[0] <= close and e[3] < lot), None)
        before_loss = first_lost[0] - 1 if first_lost else close
        assert before_loss >= fund
        pre = fees(op, fund, lo, hi)
        known = fees(fund, before_loss, lo, hi)
        high = known.copy()
        if first_lost:
            # With the actual LP gone, retaining the lot adds liquidity. Under fixed realized fee flow
            # its earnings can range from zero to the undiluted ordinary range estimate.
            _, upper, *_ = V["fee_bounds"](chain, events, before_loss, close, lo, hi)
            high = [k + u for k, u in zip(known, upper)]
        first_touch = next(
            (
                h
                for h in sorted(events)
                if fund < h <= terminal
                and any(topic == V["SWAP"] and data[4] >= hi for topic, data in events[h])
            ),
            None,
        )
        if chain.view("0xc815641c", fund)[1] >= hi:
            first_touch = fund
        cut = (
            {"height": first_lost[0], "hash": chain.block(first_lost[0])[1], "tx": first_lost[4]}
            if first_lost
            else None
        )
        assert N["escrow"](lot, sqrt(lo), sh) == selected["escrowAtoms"]
        principal = N["balances"](max(sqrt(lo), min(sh, end_sqrt)), sqrt(lo), sh, lot)
        payout = principal[1] * int(t["floorX96"]) // Q96 if exc else 0

        def summary_block(height):
            return [height, chain.block(height)[1]]

        return {
            **base,
            "selected": selected,
            "opening": summary_block(op),
            "funding": summary_block(fund),
            "closingMark": summary_block(close),
            "firstTouch": first_touch,
            "exercise": bool(exc),
            "firstShortfall": cut,
            "openingSqrt": str(opened),
            "exitSqrt": str(end_sqrt),
            "closingPrincipalRaw": list(principal),
            "floorPayoutAtoms": payout,
            "fundingSharePips": d["fundingBlockSharePips"],
            "escrowSeconds": (chain.block(exc)[0] if exc else midnight + 86400) - chain.block(fund)[0],
            "preGrowthX128": list(map(str, pre)),
            "postGrowthX128": [list(map(str, x)) for x in (known, high)],
            "fundGas": rate(fund),
            "closeGas": rate(close + 1),
            "approvalGas": rate(fund - 1) if name in ("2026-11-05", "2026-11-19") else None,
        }

    with ThreadPoolExecutor(max_workers=4) as executor:
        return list(executor.map(observe, zip(days, [x["open"] for x in days[1:]] + [end])))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument("--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"))
    args = p.parse_args()
    print(json.dumps(capture(V["Chain"](args.rpc, args.cache)), indent=2))
