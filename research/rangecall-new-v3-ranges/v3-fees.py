"""Reconcile one observed addition's 24-hour Uniswap v3 fee accrual from hash-pinned pool state."""

import argparse
import json
import os
import runpy
import subprocess
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, localcontext
from pathlib import Path

HERE = Path(__file__).resolve().parent
V4 = runpy.run_path(str(HERE.parent / "v4-term-replay/replay.py"))
POOL = "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"
OWNER = "0x00000000000005e4693adc8ec0f12d686f728198"
LOWER, UPPER = 198340, 199060
UNITS = 9487318795229879
FIRST, INDEX, LAST = 26352093, 207, 26359268
MOD = 2**256
Q128 = 2**128


def cast(*args):
    return subprocess.check_output(["cast", *map(str, args)], text=True).strip()


def signed(x):
    return x - MOD if x >= 2**255 else x


def state(chain, h):
    ts, bh = chain.block(h)
    pin = {"blockHash": bh, "requireCanonical": True}
    key = cast("keccak", OWNER + f"{LOWER:06x}{UPPER:06x}")
    queries = {
        "lower": "0xf30dba93" + f"{LOWER:064x}",
        "upper": "0xf30dba93" + f"{UPPER:064x}",
        "position": "0x514ea4bf" + key[2:],
        "slot0": "0x3850c7bd",
        "global0": "0xf3058399",
        "global1": "0x46141319",
    }

    def read(data):
        return V4["WORDS"](chain.rpc("eth_call", [{"to": POOL, "data": data}, pin]))

    with ThreadPoolExecutor(4) as pool:
        raw = dict(zip(queries, pool.map(read, queries.values())))
    g = [raw["global0"][0], raw["global1"][0]]
    t = signed(raw["slot0"][1])
    lo = raw["lower"][2:4]
    hi = raw["upper"][2:4]
    below = lo if t >= LOWER else [(x - y) % MOD for x, y in zip(g, lo)]
    above = hi if t < UPPER else [(x - y) % MOD for x, y in zip(g, hi)]
    inside = [(x - y - z) % MOD for x, y, z in zip(g, below, above)]
    return {
        "height": h,
        "hash": bh,
        "time": ts,
        "tick": t,
        "sqrtPriceX96": raw["slot0"][0],
        "globalGrowth": g,
        "lowerOutside": lo,
        "upperOutside": hi,
        "inside": inside,
        "position": raw["position"],
        "initialized": [raw["lower"][-1], raw["upper"][-1]],
    }


def fees(g1, g0, liq):
    return [liq * ((a - b) % MOD) // Q128 for a, b in zip(g1, g0)]


def get_logs(chain, topics, left, right):
    rows = chain.rpc(
        "eth_getLogs", [{"address": POOL, "topics": topics, "fromBlock": hex(left), "toBlock": hex(right)}]
    )
    if len(rows) >= 900 and left < right:
        mid = (left + right) // 2
        return get_logs(chain, topics, left, mid) + get_logs(chain, topics, mid + 1, right)
    assert len(rows) < 1000
    assert len({eventpos(row) for row in rows}) == len(rows)
    assert all(
        not row["removed"] and row["address"].lower() == POOL and left <= eventpos(row)[0] <= right
        for row in rows
    )
    return rows


def eventpos(row):
    return int(row["blockNumber"], 16), int(row["logIndex"], 16)


def first_entry(chain, topic, upper_sqrt):
    """Scan in log order. A post-mint swap starting above upper reaches it at sqrt <= upper."""
    count = 0
    mint_block = []
    for batch in range(FIRST, LAST + 1, 600):
        intervals = [(n, min(n + 149, LAST)) for n in range(batch, min(LAST + 1, batch + 600), 150)]
        with ThreadPoolExecutor(4) as pool:
            parts = pool.map(lambda pair: get_logs(chain, [topic], *pair), intervals)
        for part in parts:
            for row in sorted(part, key=eventpos):
                h, i = eventpos(row)
                if (h, i) <= (FIRST, INDEX):
                    continue
                data = V4["WORDS"](row["data"])
                if h == FIRST:
                    mint_block.append([i, signed(data[4])])
                if data[2] <= upper_sqrt:
                    return row, count, mint_block
                count += 1
    raise ValueError("no crossing in fixed interval")


def event_ref(row):
    h, i = eventpos(row)
    return {"block": h, "blockHash": row["blockHash"], "log": i, "tx": row["transactionHash"]}


def run(chain):
    with ThreadPoolExecutor(3) as ex:
        pre, begin, end = ex.map(lambda h: state(chain, h), (FIRST - 1, FIRST, LAST))
    key = f"0x{int(OWNER, 16):064x}"
    mint = cast("keccak", "Mint(address,address,int24,int24,uint128,uint256,uint256)")
    burn = cast("keccak", "Burn(address,int24,int24,uint128,uint256,uint256)")
    collect = cast("keccak", "Collect(address,address,int24,int24,uint128,uint128)")
    swap = cast("keccak", "Swap(address,address,int256,int256,uint160,uint128,int24)")
    pokes = sorted(
        get_logs(chain, [[mint, burn, collect], key, f"0x{LOWER:064x}", f"0x{UPPER:064x}"], FIRST, LAST),
        key=eventpos,
    )
    row = next(r for r in pokes if eventpos(r) == (FIRST, INDEX))
    assert (
        row["topics"][0] == mint
        and row["blockHash"] == begin["hash"]
        and V4["WORDS"](row["data"])[1:] == [UNITS, 0, 7046081896204048869]
    )
    # Mint and Collect are the only core-key updates over this interval.
    minted, collected = pokes
    assert minted == row and collected["topics"][0] == collect
    assert eventpos(collected)[0] == FIRST and minted["transactionHash"] == collected["transactionHash"]
    assert begin["time"] + 86400 == end["time"] < chain.block(LAST + 1)[0]
    assert begin["position"] == end["position"] and begin["inside"] == begin["position"][1:3]
    old_liquidity = pre["position"][0]
    total_liquidity = end["position"][0]
    assert old_liquidity + UNITS == total_liquidity
    payment = V4["WORDS"](collected["data"])
    recipient = f"0x{payment[0]:040x}"
    assert fees(begin["inside"], pre["position"][1:3], old_liquidity) == payment[1:]
    assert pre["position"][3:] == begin["position"][3:]
    receipt = chain.rpc("eth_getTransactionReceipt", [minted["transactionHash"]])
    assert receipt["blockHash"] == begin["hash"] and int(receipt["status"], 16) == 1
    transfer = cast("keccak", "Transfer(address,address,uint256)")
    sender = f"0x{int(POOL, 16):064x}"
    to = f"0x{payment[0]:064x}"
    usdc = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
    weth = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
    pin = {"blockHash": begin["hash"], "requireCanonical": True}
    for selector, expected in [
        ("0x0dfe1681", int(usdc, 16)),
        ("0xd21220a7", int(weth, 16)),
        ("0xddca3f43", 500),
    ]:
        assert int(chain.rpc("eth_call", [{"to": POOL, "data": selector}, pin]), 16) == expected
    transfers = []
    for token, amount in zip([usdc, weth], payment[1:]):
        matches = [
            r
            for r in receipt["logs"]
            if r["address"].lower() == token
            and r["topics"] == [transfer, sender, to]
            and int(r["data"], 16) == amount
            and INDEX < eventpos(r)[1] < eventpos(collected)[1]
        ]
        assert len(matches) == 1
        transfers.append({"log": eventpos(matches[0])[1], "token": token, "amount": amount})
    tick_sqrt = runpy.run_path(str(HERE.parent / "rangecall-existing-ranges/replay.py"))["sqrt_tick"]
    crossing, prior_swaps, mint_swaps = first_entry(chain, swap, tick_sqrt(UPPER))
    entered_at = eventpos(crossing)[0]
    with ThreadPoolExecutor(2) as pool:
        before_entry, entry = pool.map(lambda h: state(chain, h), (entered_at - 1, entered_at))
    assert crossing["blockHash"] == entry["hash"]
    assert all(x["initialized"] == [1, 1] for x in (pre, begin, before_entry, entry, end))
    assert before_entry["inside"] == begin["inside"]
    assert pre["tick"] >= UPPER and begin["tick"] >= UPPER and end["tick"] >= UPPER
    added = fees(end["inside"], begin["inside"], UNITS)
    old = fees(end["inside"], begin["inside"], old_liquidity)
    whole = fees(end["inside"], end["position"][1:3], total_liquidity)
    principal = UNITS * (tick_sqrt(UPPER) - tick_sqrt(LOWER)) // 2**96
    with localcontext() as ctx:
        ctx.prec = 60
        mark = Decimal(10**12) * (Decimal(2**96) / end["sqrtPriceX96"]) ** 2
        fee_value = Decimal(added[0]) / 10**6 + Decimal(added[1]) / 10**18 * mark
        principal_value = Decimal(principal) / 10**18 * mark
        value_with_fees = principal_value + fee_value
    return {
        "sources": [
            "https://github.com/Uniswap/v3-core/blob/v1.0.0/contracts/libraries/Tick.sol",
            "https://github.com/Uniswap/v3-core/blob/v1.0.0/contracts/libraries/Position.sol",
            "https://github.com/Uniswap/v3-core/blob/v1.0.0/contracts/UniswapV3Pool.sol",
        ],
        "scope": "Ethereum v3 USDC/WETH fee 500. All token pairs below are raw [USDC atoms, WETH wei]. One selected addition, 24 hours. End mark excludes sale costs and gas.",
        "method": (
            "Apply canonical Tick.getFeeGrowthInside at each pinned block. Per token, take "
            "floor(liquidity * ((endInside - startInside) modulo 2^256) / 2^128). "
            "The mint receipt and unchanged post-mint watermarks validate the initial reference. "
            "The position uses a shared core key. The new units are attributed their own rounded-down share."
        ),
        "pool": POOL,
        "owner": OWNER,
        "lower": LOWER,
        "upper": UPPER,
        "liquidityAdded": UNITS,
        "mint": {**event_ref(minted), "paid": V4["WORDS"](minted["data"])[2:]},
        "collectionInMintTransaction": {
            "event": event_ref(collected),
            "oldLiquidity": old_liquidity,
            "amounts": payment[1:],
            "recipient": recipient,
            "transfers": transfers,
        },
        "firstEntry": {
            "event": event_ref(crossing),
            "postSwapTick": signed(V4["WORDS"](crossing["data"])[4]),
            "secondsAfterMint": entry["time"] - begin["time"],
            "postMintSwapsBeforeEntry": prior_swaps,
            "postMintSameBlockLogAndTick": mint_swaps,
            "addedFeesThroughPreviousBlock": fees(before_entry["inside"], begin["inside"], UNITS),
            "addedFeesThroughWholeEntryBlock": fees(entry["inside"], begin["inside"], UNITS),
        },
        "cutoff": {
            "newUnitsFees": added,
            "oldUnitsFees": old,
            "wholeKeyNewAccrual": whole,
            "wholeKeyMinusOldUnits": [x - y for x, y in zip(whole, old)],
            "wholeKeyStoredTokensOwed": end["position"][3:],
            "wholeKeyCollectableAfterFeeUpdate": [x + y for x, y in zip(end["position"][3:], whole)],
            "newUnitsFeesCollected": [0, 0],
            "newUnitsPrincipalOnRemoval": [0, principal],
            "markUSDCPerWETH": str(mark),
            "newUnitsFeesAtMarkUSDC": str(fee_value),
            "newUnitsPrincipalAtMarkUSDC": str(principal_value),
            "newUnitsPrincipalPlusFeesAtMarkUSDC": str(value_with_fees),
        },
        "coreKeyUpdatesInWindow": [event_ref(r) for r in pokes],
        "states": {
            "preMintBlock": pre,
            "mintBlock": begin,
            "beforeEntryBlock": before_entry,
            "entryBlock": entry,
            "cutoffBlock": end,
        },
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument(
        "--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
    )
    a = p.parse_args()
    print(json.dumps(run(V4["Chain"](a.rpc, a.cache)), indent=2))
