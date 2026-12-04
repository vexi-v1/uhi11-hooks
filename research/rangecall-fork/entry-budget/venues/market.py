"""Read all five direct spot venues at the finalist's Ethereum morning bid hash."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
FORK = HERE.parents[1]
sys.path.insert(0, str(FORK / "v3"))
import replay as v3

f, d = v3.f, v3.f.demo
TARGET, BALANCE, ASK, PAID = v3.FULL, 2_000_000_000, 3_763_095, 3_760_085
SIZES = {"full": TARGET, "ask": ASK, "ten": 10_000_000, "fiveHundred": 500_000_000}
ANCHOR = json.loads((FORK / "example.json").read_text())["anchors"]["bid"]


def capture(read):
    key = f.key(10, d.ZERO)
    pid = f.pool_id(key)
    assert pid == f.HISTORICAL_POOL_ID and read(v3.QUOTER, "factory()") == [int(v3.FACTORY, 16)]

    def one(fee):
        if fee is None:
            slot = read(f.STATE, "getSlot0(bytes32)", pid)
            assert slot == ANCHOR["slot0"]
            state = dict(
                protocol="v4",
                fee=500,
                poolId=pid,
                slot0=slot,
                liquidity=read(f.STATE, "getLiquidity(bytes32)", pid)[0],
            )
        else:
            (addr,) = read(v3.FACTORY, "getPool(address,address,uint24)", f.USDC, f.WETH, fee)
            if not addr:
                return dict(protocol="v3", fee=fee, pool=None, status="no_pool")
            pool = f"0x{addr:040x}"
            assert [read(pool, m)[0] for m in ("token0()", "token1()", "fee()", "factory()")] == [
                int(f.USDC, 16),
                int(f.WETH, 16),
                fee,
                int(v3.FACTORY, 16),
            ]
            state = dict(
                protocol="v3",
                fee=fee,
                pool=pool,
                slot0=read(pool, "slot0()"),
                liquidity=read(pool, "liquidity()")[0],
            )
        quotes = {}
        for label, qty in SIZES.items():
            method = "quoteExactOutputSingle" if label == "full" else "quoteExactInputSingle"
            if fee is None:
                result = read(f.QUOTER, method + f"(({d.KEY},bool,uint128,bytes))", f"({key},true,{qty},0x)")
            else:
                result = read(
                    v3.QUOTER,
                    method + "((address,address,uint256,uint24,uint160))",
                    f"({f.USDC},{f.WETH},{qty},{fee},0)",
                )
            assert result[0] > 0
            quotes[label] = result[0]
        return dict(state, quotes=quotes)

    with ThreadPoolExecutor(3) as pool:
        return dict(source=ANCHOR, markets=list(pool.map(one, [None, *v3.TIERS])))


def archived():
    tag = {"blockHash": ANCHOR["hash"], "requireCanonical": True}
    header = f.archive("eth_getBlockByNumber", hex(ANCHOR["block"]), False)
    assert header["hash"] == ANCHOR["hash"] and int(header["timestamp"], 16) == ANCHOR["timestamp"]

    def read(addr, sig, *args):
        return d.words(f.archive("eth_call", {"to": addr, "data": d.calldata(sig, *args)}, tag))

    return capture(read)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    path = p.parse_args().output
    if path.exists():
        p.error("Choose a new archive capture filename")
    result = archived()
    with path.open("x") as out:
        print(json.dumps(result, indent=2), file=out)
