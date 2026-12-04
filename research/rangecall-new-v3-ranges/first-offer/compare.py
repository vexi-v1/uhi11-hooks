"""Price the preselected first large v3 seller's range using the original buyer rule."""

import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from deposits import POOL, Q96, SWAP, V4, ceiling, decode, logs, signed, sqrt_tick, view

sys.path.insert(0, str(HERE.parents[1] / "rangecall-fork/v3"))
import replay as v3

f, d = v3.f, v3.f.demo
TARGET, LIMIT = 750_000_000_000_000_000, 10_000_000
U256 = 2**256


def inspect(chain):
    rows = json.loads((HERE.parent / "mints.json").read_text())
    selected = next(r for r in rows["eligible"] if int(r["rangeCallWethWei"]) >= TARGET)
    follow = json.loads((HERE.parent / "following-day.json").read_text())["primary"]
    assert follow["mint"]["tx"] == selected["transaction"] and follow["firstCap"] is None
    days = json.loads((HERE.parents[1] / "rangecall-distance/market.json").read_text())["days"]
    day = next(row for row in days if row["open"]["block"] < selected["block"] <= row["bid"]["block"])
    lo, hi = selected["lower"], selected["upper"]
    L = int(selected["units"])
    sl, su = map(sqrt_tick, (lo, hi))

    def strike(x):
        return ceiling(ceiling(x * Q96, su) * Q96, su)

    supply = L * (su - sl) // Q96
    assert supply == int(selected["rangeCallWethWei"]) and strike(supply) == int(
        selected["strikeUsdcAtoms"]
    )
    cap = (supply * Q96 // su) * Q96 // sl * (su - sl) // su
    reserve = ceiling(strike(supply) * 20, 10000)
    auction_start = (day["bid"]["timestamp"] // 86400) * 86400 + 3600
    premium_start = max(reserve, min(4 * reserve, cap))
    premium = premium_start - (premium_start - reserve) * (day["bid"]["timestamp"] - auction_start) // 3600
    assert row_times(day, chain, auction_start)

    def read(h, to, abi, *args):
        return view(chain, to, d.calldata(abi, *args), h)

    def state(h):
        m = read(h, POOL, "slot0()")
        v = read(h, f.STATE, "getSlot0(bytes32)", f.HISTORICAL_POOL_ID)
        return {
            "height": h,
            "hash": chain.block(h)[1],
            "timestamp": chain.block(h)[0],
            "v3": {"sqrt": str(m[0]), "tick": signed(m[1])},
            "v4": {"sqrt": str(v[0]), "tick": signed(v[1])},
        }

    touch = follow["firstNear"]
    t = touch["block"]
    times = {
        "opening": day["open"]["block"],
        "mint": selected["block"],
        "bid": day["bid"]["block"],
        "firstTouchParent": t - 1,
        "firstTouchClose": t,
        "nextBlock": t + 1,
        "decisionParent": day["previous"]["block"],
        "scheduledFill": day["late"]["block"],
        "lastBeforeExpiry": day["end"]["block"],
    }

    def state_pair(item):
        return item[0], state(item[1])

    with ThreadPoolExecutor(5) as workers:
        states = dict(workers.map(state_pair, times.items()))
    for snapshot, label in [
        ("opening", "open"),
        ("bid", "bid"),
        ("decisionParent", "previous"),
        ("scheduledFill", "late"),
        ("lastBeforeExpiry", "end"),
    ]:
        assert (
            states[snapshot]["hash"] == day[label]["hash"]
            and states[snapshot]["v4"]["sqrt"] == day[label]["sqrt"]
        )
    head, stop = times["opening"], times["bid"]

    def page(h):
        return logs(chain, POOL, [SWAP], h, min(stop, h + 149))

    with ThreadPoolExecutor(4) as workers:
        prebid = [e for events in workers.map(page, range(head + 1, stop + 1, 150)) for e in events]
    mint_timeline = [
        (int(e["logIndex"], 16), signed(decode(e["data"])[4]))
        for e in prebid
        if int(e["blockNumber"], 16) == selected["block"]
    ]
    before_tick = next(
        (tick for i, tick in reversed(mint_timeline) if i < selected["index"]),
        signed(read(selected["block"] - 1, POOL, "slot0()")[1]),
    )
    assert before_tick == selected["tickBeforeMint"] and before_tick - hi >= 100
    v3_prebid_min = min([states["opening"]["v3"]["tick"]] + [signed(decode(e["data"])[4]) for e in prebid])
    assert v3_prebid_min > hi and min(states["bid"][v]["tick"] - hi for v in ("v3", "v4")) >= 50
    observed = []
    for h in (t, t + 1):
        for event in logs(chain, POOL, [SWAP], h, h):
            w = decode(event["data"])
            observed.append(
                {
                    "block": h,
                    "index": int(event["logIndex"], 16),
                    "transaction": event["transactionHash"],
                    "tick": signed(w[4]),
                    "sqrt": str(w[2]),
                }
            )
    assert observed[0]["transaction"] == touch["tx"] and observed[0]["tick"] == touch["tick"]
    assert all(s["tick"] >= hi for s in [states["firstTouchClose"]["v3"], states["nextBlock"]["v3"]])
    day_min_v4 = min(tick for _, tick in day["preBidLows"] + day["postBidLows"])
    assert day_min_v4 > hi

    # Both endpoints are above the position, so v3 inside fee growth is upperOutside - lowerOutside.
    def fees_inside(h):
        assert read(h, POOL, "slot0()")[1] >= hi
        a, b = [read(h, POOL, "ticks(int24)", tick) for tick in (lo, hi)]
        assert a[-1] == b[-1] == 1
        return [(b[i] - a[i]) % U256 for i in (2, 3)]

    at_mint = fees_inside(selected["block"])

    def fees(h):
        return [((end - start) % U256) * L // 2**128 for start, end in zip(at_mint, fees_inside(h))]

    pools = {}
    for fee in v3.TIERS:
        token = read(times["bid"], v3.FACTORY, "getPool(address,address,uint24)", f.USDC, f.WETH, fee)[0]
        pools[fee] = f"0x{token:040x}" if token else None
    assert pools[500] == POOL

    def wallet_at(sqrt):
        p = max(sl, min(su, sqrt))
        x = L * (p - sl) // Q96
        y = L * Q96 * (su - p) // su // p
        claim = min(cap, max(0, y - strike(supply - x)))
        qty = min(TARGET, x)
        return {
            "ordinaryWethWei": str(x),
            "ordinaryUsdcAtoms": y,
            "cashClaimUsdcAtoms": claim,
            "physicalWethWei": str(qty),
            "strikeUsdcAtoms": strike(qty),
        }

    def spot_quotes(h):
        def get(tier):
            if pools[tier] is None:
                return f"v3/{tier}", None
            return f"v3/{tier}", read(
                h,
                v3.QUOTER,
                "quoteExactOutputSingle((address,address,uint256,uint24,uint160))",
                f"({f.USDC},{f.WETH},{TARGET},{tier},0)",
            )[0]

        with ThreadPoolExecutor(4) as workers:
            quotes = dict(workers.map(get, v3.TIERS))
        k = f.key(10, d.ZERO)
        quotes["v4/500"] = read(
            h, f.QUOTER, f"quoteExactOutputSingle(({d.KEY},bool,uint128,bytes))", f"({k},true,{TARGET},0x)"
        )[0]
        return quotes

    def at_close(name):
        s = states[name]
        offers = spot_quotes(s["height"])
        pick = min((v, k) for k, v in offers.items() if v is not None)
        paths = {}
        for venue in ("v3", "v4"):
            a = wallet_at(int(s[venue]["sqrt"]))
            assert int(a["physicalWethWei"]) == TARGET, (
                "Model a separate residual quotation before applying this comparison"
            )
            force = a["strikeUsdcAtoms"] - a["cashClaimUsdcAtoms"]
            paths[venue] = dict(
                **a, forcedNetDebitUsdcAtoms=force, spotLessForcedExerciseUsdcAtoms=pick[0] - force
            )
        return {
            "outsideExactOutputUsdcAtoms": offers,
            "bestSingleVenue": pick[1],
            "bestSpotUsdcAtoms": pick[0],
            "paths": paths,
            "ordinaryV3IncrementalFees_USDCatoms_WETHwei": fees(s["height"]),
        }

    points = {k: at_close(k) for k in ("nextBlock", "scheduledFill", "lastBeforeExpiry")}
    return {
        "mint": selected,
        "auctionStart": auction_start,
        "expiry": auction_start + 23 * 3600,
        "buyerWethWei": str(TARGET),
        "buyerMaxPremiumUsdcAtoms": LIMIT,
        "terms": {
            "totalBaseWei": str(supply),
            "notionalUsdcAtoms": strike(supply),
            "reserveUsdcAtoms": reserve,
            "capUsdcAtoms": cap,
            "startPremiumUsdcAtoms": premium_start,
            "bidPremiumUsdcAtoms": premium,
            "elapsedAuctionSeconds": day["bid"]["timestamp"] - auction_start,
            "underBuyerCeiling": premium <= LIMIT,
        },
        "firstV3Entry": touch,
        "v3OpeningToBidSwapCount": len(prebid),
        "v3OpeningToBidMinimumTick": v3_prebid_min,
        "v4WholeDayMinimumTick": day_min_v4,
        "firstTouchAndNextBlockV3Swaps": observed,
        "blockStates": states,
        "compare": points,
        "v3Pools": pools,
    }


def row_times(day, chain, start):
    for key, ts in [("bid", start + 59 * 60), ("late", start + 22 * 3600 + 59 * 60)]:
        if not (chain.block(day[key]["block"] - 1)[0] < ts <= day[key]["timestamp"]):
            return False
    expiry = start + 23 * 3600
    return day["end"]["timestamp"] < expiry <= chain.block(day["end"]["block"] + 1)[0]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", required=True, type=Path)
    p.add_argument(
        "--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
    )
    a = p.parse_args()
    print(json.dumps(inspect(V4["Chain"](a.rpc, a.cache)), indent=2))
