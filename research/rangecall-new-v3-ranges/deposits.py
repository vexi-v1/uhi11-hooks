"""Rebuild newly funded v3 ranges from historical Ethereum logs and before-Mint prices."""

import argparse
import json
import os
import runpy
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
RANGES = runpy.run_path(str(HERE.parent / "rangecall-existing-ranges/replay.py"))
V4 = RANGES["V4"]
POOL = "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"
FACTORY = "0x1f98431c8ad98523631ae4a59f267346ea31f984"
NFPM = "0xc36442b4a4522e871399cd717abdd847ab11fe88"
TOKEN0, TOKEN1 = (RANGES[k] for k in ("TOKEN0", "TOKEN1"))
decode, signed, ceiling = V4["WORDS"], RANGES["signed"], RANGES["ceiling"]
sqrt_tick, Q96 = RANGES["sqrt_tick"], RANGES["Q96"]
MINT, SWAP, INCREASE, DECREASE = map(
    RANGES["keccak"],
    (
        "Mint(address,address,int24,int24,uint128,uint256,uint256)",
        "Swap(address,address,int256,int256,uint160,uint128,int24)",
        "IncreaseLiquidity(uint256,uint128,uint256,uint256)",
        "DecreaseLiquidity(uint256,uint128,uint256,uint256)",
    ),
)
TERMS = json.loads((HERE.parent / "rangecall-existing-ranges/results.json").read_text())["terms"]


def logs(chain, address, topics, first, last):
    request = {"address": address, "topics": topics, "fromBlock": hex(first), "toBlock": hex(last)}
    rows = chain.rpc("eth_getLogs", [request])
    # Split high-volume pages before accepting a result that may hit an RPC result limit.
    if len(rows) >= 900 and first < last:
        middle = (first + last) // 2
        return logs(chain, address, topics, first, middle) + logs(chain, address, topics, middle + 1, last)
    assert len(rows) < 1000
    for item in rows:
        assert (
            not item["removed"]
            and item["address"].lower() == address
            and first <= int(item["blockNumber"], 16) <= last
        )
    return sorted(rows, key=RANGES["log_key"])


def view(chain, to, data, height):
    pin = {"blockHash": chain.block(height)[1], "requireCanonical": True}
    return decode(chain.rpc("eth_call", [{"to": to, "data": data}, pin]))


def table(chain):
    first, last = TERMS[0]["opening"] + 1, TERMS[-1]["expiryBlock"]
    assert int(chain.rpc("eth_chainId", []), 16) == 1
    factory_data = "0x1698ee82" + "".join(f"{n:064x}" for n in (int(TOKEN0, 16), int(TOKEN1, 16), 500))
    assert view(chain, FACTORY, factory_data, last) == [int(POOL, 16)]
    assert view(chain, POOL, "0xd0c93a7c", last) == [10]
    starts = range(first, last + 1, 1000)

    def fetch(start):
        return logs(chain, POOL, [MINT], start, min(start + 999, last))

    with ThreadPoolExecutor(4) as workers:
        events = [log for batch in workers.map(fetch, starts) for log in batch]
    keys = [RANGES["log_key"](log) for log in events]
    assert keys == sorted(set(keys))
    candidates = []
    weth_only = possible_width = 0
    digest = sha256()
    for log in events:
        h, i = RANGES["log_key"](log)
        digest.update(
            json.dumps(
                [h, i, log["blockHash"], log["transactionHash"], log["topics"], log["data"]],
                separators=(",", ":"),
            ).encode()
            + b"\n"
        )
        topic, owner, lower, upper = log["topics"]
        assert topic == MINT
        lower, upper = (signed(int(t, 16)) for t in (lower, upper))
        _, units, usdc, weth = decode(log["data"])
        if usdc or not weth:
            continue
        weth_only += 1
        if not 480 <= upper - lower <= 960:
            continue
        possible_width += 1
        candidates.append(
            {
                "block": h,
                "index": i,
                "transaction": log["transactionHash"],
                "blockHash": log["blockHash"],
                "coreOwner": "0x" + owner[-40:],
                "lower": lower,
                "upper": upper,
                "units": str(units),
                "paidWethWei": str(weth),
            }
        )

    def prices(h):
        parent_tick = signed(view(chain, POOL, "0x3850c7bd", h - 1)[1])
        swaps = logs(chain, POOL, [SWAP], h, h)
        timeline = [(RANGES["log_key"](s)[1], signed(decode(s["data"])[4])) for s in swaps]
        assert (timeline[-1][1] if timeline else parent_tick) == signed(view(chain, POOL, "0x3850c7bd", h)[1])
        return h, (parent_tick, timeline)

    with ThreadPoolExecutor(4) as workers:
        exact = dict(workers.map(prices, sorted({r["block"] for r in candidates})))
    eligible = []
    for row in candidates:
        h, i = row["block"], row["index"]
        assert chain.block(h)[1] == row["blockHash"]
        parent, timeline = exact[h]
        tick = next((t for index, t in reversed(timeline) if index < i), parent)
        if tick - row["upper"] < 100:
            continue
        sl, su = sqrt_tick(row["lower"]), sqrt_tick(row["upper"])
        numerator = int(row["units"]) * (su - sl)
        base = numerator // Q96
        assert ceiling(numerator, Q96) == int(row["paidWethWei"])
        strike = ceiling(ceiling(base * Q96, su) * Q96, su)
        if strike >= RANGES["MIN_LOT"]:
            eligible.append(
                dict(row, tickBeforeMint=tick, rangeCallWethWei=str(base), strikeUsdcAtoms=str(strike))
            )
    large = [r for r in eligible if int(r["rangeCallWethWei"]) >= RANGES["TARGET"]]
    chosen = next(iter(large or eligible), None)
    return {
        "chain": 1,
        "pool": POOL,
        "firstBlock": first,
        "firstBlockHash": chain.block(first)[1],
        "lastBlock": last,
        "lastBlockHash": chain.block(last)[1],
        "mintCount": len(events),
        "mintLogSha256": digest.hexdigest(),
        "wethOnly": weth_only,
        "wethOnlyAtAllowedWidth": possible_width,
        "eligible": eligible,
        "eligibleCount": len(eligible),
        "eligibleDistinctRanges": len({(r["lower"], r["upper"]) for r in eligible}),
        "canCoverOrder": len(large),
        "actualPaidWethWei": str(sum(int(r["paidWethWei"]) for r in eligible)),
        "selectedTransaction": chosen["transaction"] if chosen else None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument(
        "--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
    )
    args = parser.parse_args()
    print(json.dumps(table(V4["Chain"](args.rpc, args.cache)), indent=2))
