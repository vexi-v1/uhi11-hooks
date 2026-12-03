"""Capture one-WETH writer proceeds inputs, bid-time cash quotes and conservative fee ceilings."""

import argparse
import json
import os
import runpy
import subprocess
from concurrent.futures import ThreadPoolExecutor
from decimal import getcontext
from functools import cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
R = HERE.parents[1]
B = runpy.run_path(str(HERE.parent / "replay.py"))
V = runpy.run_path(str(R / "v4-term-replay/replay.py"))
P = runpy.run_path(str(R / "rangecall-distance/replay.py"))
READ = B["read"]
Q96, Q128, ETH = B["Q96"], 2**128, 10**18
V3 = "0x61ffe014ba17989e743c5f6cb21bf9697530b21e"
V4 = "0x99bd42b2b22e531f283b7f8a86dFf631EB16A9D1"
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
TIERS = (100, 500, 3000, 10000)


@cache
def cast(*args):
    return subprocess.check_output(["cast", *map(str, args)], text=True).strip()


def quotes(chain, bid, amount):
    pin = {"blockHash": bid["hash"], "requireCanonical": True}

    def call(to, sig, *args):
        return V["WORDS"](
            chain.rpc(
                "eth_call", [{"to": to, "data": cast("calldata", sig, *args)}, pin]
            )
        )

    assert call(V4, "poolManager()") == [int(V["MANAGER"], 16)] and call(
        V3, "factory()"
    ) == [int("1f98431c8ad98523631ae4a59f267346ea31f984", 16)]
    assert call(V["STATE"], "getSlot0(bytes32)", V["POOL"])[0] == int(bid["sqrt"])
    key = f"({USDC},{WETH},500,10,0x{'0' * 40})"
    jobs = [
        (
            "v4-500",
            V4,
            "quoteExactOutputSingle(((address,address,uint24,int24,address),bool,uint128,bytes))",
            f"({key},false,{amount},0x)",
        ),
        *[
            (
                f"v3-{fee}",
                V3,
                "quoteExactOutputSingle((address,address,uint256,uint24,uint160))",
                f"({WETH},{USDC},{amount},{fee},0)",
            )
            for fee in TIERS
        ],
    ]
    result = {}
    for label, to, sig, args in jobs:
        try:
            val = call(to, sig, args)[0]
            assert val > 0
            result[label] = {"wethWei": val}
        except ValueError as e:
            if "revert" not in str(e).lower():
                raise
            result[label] = {"status": "reverted"}
    costs = [
        (x["wethWei"], i, k)
        for i, (k, x) in enumerate(result.items())
        if "wethWei" in x
    ]
    cost, _, venue = min(costs)
    return {"exactOutUSDC6": amount, "offers": result, "venue": venue, "wethWei": cost}


def capture(chain):
    market = READ(R / "rangecall-distance/market.json")
    raw = B["offer_rows"]()
    marks = READ(HERE.parent / "marks.json")
    assert int(chain.rpc("eth_chainId", []), 16) == 1
    events = {}
    for i, w in enumerate(market["windows"]):
        days = market["days"][i * 14 : i * 14 + 14]
        groups, digest = V["gather"](
            chain, [d["open"]["block"] for d in days] + [days[-1]["end"]["block"]]
        )
        assert w["digest"] == digest and w["events"]["Donate"] == 0
        events.update(groups)
    positions, history = runpy.run_path(str(R / "rangecall-existing-ranges/replay.py"))[
        "pool_history"
    ](chain, market["days"][-1]["end"]["block"])
    assert (
        history.items()
        <= READ(R / "rangecall-existing-ranges/results.json")["history"].items()
    )

    def depth_floor(lo, hi, start, end):
        total = 0
        for (_, left, right, _), seq in positions.items():
            if left > lo or right < hi:
                continue
            initial = next((v[3] for v in reversed(seq) if v[0] <= start), 0)
            if initial:
                total += min([initial] + [v[3] for v in seq if start < v[0] <= end])
        return total

    def collect(idx):
        getcontext().prec = 90
        day, r, mark = market["days"][idx], raw[idx], marks[idx]
        assert day["date"] == r["date"] == mark[0]
        term = B["priced"](r, mark)[0]
        lower, upper = r["far"], r["near"]
        liq = ETH * Q96 // (B["bounds"](upper)[0] - B["bounds"](lower)[0])
        lower_x, upper_x = (B["bounds"](i)[1] for i in (lower, upper))
        opening, bid = day["open"], day["bid"]
        assert chain.block(bid["block"]) == (bid["timestamp"], bid["hash"])
        assert chain.block(opening["block"]) == (opening["timestamp"], opening["hash"])
        dec = term["insideFittedBidCeiling"]
        cash = term["premiumUSDC6"] if dec else 0
        spot = quotes(chain, bid, cash) if cash else None
        if cash:
            assert int(bid["sqrt"]) >= upper_x and all(
                t >= upper for _, t in day["preBidLows"]
            )
        cost = spot["wethWei"] if cash else 0
        buf = min(liq, (ETH - cost) * Q96 // (upper_x - lower_x))
        start = opening["block"]
        end = r.get("closeBlock") or day["end"]["block"]

        def fee_high(h, from_block=start):
            # Published bounds account for crossings, uninitialized boundary ticks and actual global growth.
            low, high, cross, loose, *_ = V["fee_bounds"](
                chain, events, from_block, h, lower, upper
            )
            assert all(0 <= a <= b for a, b in zip(low, high))
            return {
                "growthLowX128": low,
                "growthHighX128": high,
                "crossingBlocks": cross,
                "coarseBlocks": loose,
            }

        base = {
            "depthFloor": depth_floor(lower, upper, start, day["end"]["block"]),
            "date": r["date"],
            "outcome": r["outcome"],
            "opened": opening,
            "bid": bid,
            "ticks": [lower, upper],
            "liquidity": liq,
            "bufferLiquidity": buf,
            "sold": dec,
            "cash": cash,
            "cashClaim": term["cashUSDC6"] if dec else 0,
            "strike": term["strikeUSDC6"] if dec else 0,
            "physical": term["baseWei"] if dec else 0,
            "swap": spot,
        }

        def snapshot(point):
            assert chain.block(point["block"]) == (point["timestamp"], point["hash"])
            return {k: point[k] for k in ("block", "hash", "timestamp", "sqrt", "tick")}

        if r["outcome"] != "latch":
            ref = day["late"] if r["outcome"] == "exercise" else day["end"]
            assert ref["block"] == end
            primary = snapshot(ref) | {"fees": fee_high(end)}
            return base | {"matched": primary, "held": primary}
        assert end == next(h for h, t in day["postBidLows"] if t < lower)
        capidx, capdata = next(
            (idx, data)
            for idx, (log, data) in enumerate(events[end])
            if log == V["SWAP"] and data[4] < lower
        )
        timestamp, blockhash = chain.block(end)
        prior = fee_high(end - 1)
        full = fee_high(end)
        limited = [0, 0]
        last_tick = chain.view("0xc815641c", end - 1)[1]
        for log, words in events[end][: capidx + 1]:
            if log != V["SWAP"]:
                continue
            # Each swap step can round fees up. Count every usable tick plus boundary steps.
            max_steps = abs(words[4] - last_tick) // 10 + 3
            last_tick = words[4]
            for t, raw_delta in enumerate(words[:2]):
                qty = max(0, 2**256 - raw_delta) if raw_delta >= 2**255 else 0
                limited[t] += min(qty, B["ceil_div"](qty * words[5], 10**6) + max_steps)
        cap = {
            "block": end,
            "hash": blockhash,
            "timestamp": timestamp,
            "sqrt": str(capdata[2]),
            "tick": capdata[4],
            "capPoolEventIndex": capidx,
            "fees": full
            | {
                "preCapBlockGrowthHighX128": prior["growthHighX128"],
                "preCapBlockGrowthLowX128": prior["growthLowX128"],
                "inputFeeThroughCapAtoms": limited,
            },
        }
        late = day["late"]["block"]
        post = {
            "growthLowX128": fee_high(late, end)["growthLowX128"],
            "growthHighX128": fee_high(late, end - 1)["growthHighX128"],
        }
        return base | {
            "matched": cap,
            "held": snapshot(day["late"])
            | {"fees": fee_high(late), "postCapFees": post},
        }

    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(collect, range(28)))
    return {
        "positionHistory": history,
        "pool": V["POOL"],
        "manager": V["MANAGER"],
        "windows": market["windows"],
        "days": rows,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument(
        "--rpc",
        default=os.getenv(
            "UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"
        ),
    )
    args = p.parse_args()
    print(json.dumps(capture(V["Chain"](args.rpc, args.cache)), separators=(",", ":")))
