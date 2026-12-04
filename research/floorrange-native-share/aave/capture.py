"""Capture Ethereum Aave V3 Core USDC passive income and redeemable reserve cash at fixed blocks."""

import argparse
import json
import os
import runpy
import subprocess
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
V4 = runpy.run_path(str(HERE.parents[1] / "v4-term-replay/replay.py"))
POOL = "0x87870bca3f3fd6335c3f4ce8392d69350b4fa4e2"
PROVIDER = "0x2f39d218133afab8f2b819b1066c7e434ad94e9e"
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
ATOKEN = "0x98c23e9d8f34fefb1b7bd6a91b7ff122f4e16f5c"
MULTICALL = "0xca11bde05977b3631167028862be2a173976ca11"
EIP_SLOT = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"
RAY = 10**27
OBS = json.loads((HERE.parent / "observations.json").read_text())


@cache
def cast(*args):
    return subprocess.check_output(["cast", *args], text=True).strip()


def grouped_read(chain, pin, height):
    calls = [
        (PROVIDER, "getPool()"),
        (POOL, "ADDRESSES_PROVIDER()"),
        (POOL, "getReserveAToken(address)", USDC),
        (ATOKEN, "POOL()"),
        (ATOKEN, "UNDERLYING_ASSET_ADDRESS()"),
        (ATOKEN, "decimals()"),
        (USDC, "decimals()"),
        (USDC, "paused()"),
        (USDC, "isBlacklisted(address)", ATOKEN),
        (POOL, "getConfiguration(address)", USDC),
        (POOL, "getReserveNormalizedIncome(address)", USDC),
        (POOL, "getVirtualUnderlyingBalance(address)", USDC),
        (USDC, "balanceOf(address)", ATOKEN),
        (ATOKEN, "scaledTotalSupply()"),
        (ATOKEN, "totalSupply()"),
        (ATOKEN, "ATOKEN_REVISION()"),
        (POOL, "POOL_REVISION()"),
    ]
    items = [f"({to},{cast('calldata', sig, *args)})" for to, sig, *args in calls]
    encoded = cast("calldata", "aggregate((address,bytes)[])", "[" + ",".join(items) + "]")
    raw = bytes.fromhex(chain.rpc("eth_call", [{"to": MULTICALL, "data": encoded}, pin])[2:])
    # Each selected getter returns exactly one 32-byte word. Check every ABI offset rather than
    # interpreting an absent, malformed or reverted call as a zero balance.
    word = lambda i: int.from_bytes(raw[i : i + 32], "big")
    assert word(0) == height and word(32) == 64 and word(64) == len(calls)
    data = 96
    result = []
    for i in range(len(calls)):
        start = data + word(data + i * 32)
        assert start + 64 <= len(raw) and word(start) == 32
        result.append(word(start + 32))
    expect = [int(addr, 16) for addr in (POOL, PROVIDER, ATOKEN, POOL, USDC)] + [6, 6, 0, 0]
    assert result[:9] == expect
    config, index, virtual, physical, scaled, supply, atoken_revision, pool_revision = result[9:]
    active, frozen, paused = (bool((config >> k) & 1) for k in (56, 57, 60))
    assert (config >> 48) & 255 == 6 and active and not paused
    assert supply == scaled * index // RAY
    return {
        "incomeRay": str(index),
        "virtualUSDC": virtual,
        "physicalUSDC": physical,
        "frozen": frozen,
        "aTokenRevision": atoken_revision,
        "poolRevision": pool_revision,
    }


def collect(chain):
    assert int(chain.rpc("eth_chainId", []), 16) == 1
    blocks = {}
    date_keys = {}
    for row in OBS:
        if row["selected"] is None:
            continue
        funding = tuple(row["funding"])
        exit_point = tuple(row["closingMark"] if row["exercise"] else row["closeGas"][:2])
        blocks.update([funding, exit_point])
        date_keys[row["date"]] = (funding[0], exit_point[0])

    def fetch(pair):
        height, block_hash = pair
        stamp, actual = chain.block(height)
        assert actual == block_hash
        pin = {"blockHash": actual, "requireCanonical": True}
        return height, dict(block=height, hash=actual, timestamp=stamp, **grouped_read(chain, pin, height))

    with ThreadPoolExecutor(4) as exe:
        states = dict(exe.map(fetch, sorted(blocks.items())))
    # Check proxy implementations at first and last anchors, then recover every intervening upgrade
    # event. This distinguishes implementations during the window from today's address book.
    addresses = [POOL, ATOKEN, USDC]
    slots = [EIP_SLOT, EIP_SLOT, cast("keccak", "org.zeppelinos.proxy.implementation")]
    first, last = min(blocks), max(blocks)

    def code_ids(height):
        pin = {"blockHash": chain.block(height)[1], "requireCanonical": True}
        result = {}
        for proxy, slot in zip(addresses, slots):
            word = int(chain.rpc("eth_getStorageAt", [proxy, slot, pin]), 16)
            assert 0 < word < 2**160
            address = f"0x{word:040x}"
            runtime = chain.rpc("eth_getCode", [address, pin])
            assert len(runtime) > 2
            result[proxy] = {"implementation": address, "runtimeKeccak": cast("keccak", runtime)}
        return result

    upgrades = []
    for start in range(first, last + 1, 10000):
        query = {
            "address": addresses,
            "topics": [cast("keccak", "Upgraded(address)")],
            "fromBlock": hex(start),
            "toBlock": hex(min(last, start + 9999)),
        }
        upgrades.extend(chain.rpc("eth_getLogs", [query]))

    def summarize(e):
        height = int(e["blockNumber"], 16)
        assert e["blockHash"] == chain.block(height)[1] and not e["removed"]
        implementation = int(e["topics"][1] if len(e["topics"]) > 1 else e["data"], 16)
        assert 0 < implementation < 2**160
        return {
            "height": height,
            "hash": e["blockHash"],
            "tx": e["transactionHash"],
            "proxy": e["address"].lower(),
            "newImplementation": f"0x{implementation:040x}",
        }

    changes = [
        summarize(e)
        for e in sorted(upgrades, key=lambda e: (int(e["blockNumber"], 16), int(e["logIndex"], 16)))
    ]
    identity = {str(h): code_ids(h) for h in sorted({first, last, *[e["height"] for e in changes]})}
    for proxy in addresses:
        changed = [e for e in changes if e["proxy"] == proxy]
        end = changed[-1]["newImplementation"] if changed else identity[str(first)][proxy]["implementation"]
        assert end == identity[str(last)][proxy]["implementation"]
    assert all(
        x[ATOKEN]["implementation"] == "0xadc45df3cf1584624c97338bef33363bf5b97ada"
        for x in identity.values()
    )
    days = []
    for row in OBS:
        if row["selected"] is None:
            days.append({"date": row["date"], "escrowUSDC": 0})
            continue
        a, b = [states[i] for i in date_keys[row["date"]]]
        qty = row["selected"]["escrowAtoms"]
        assert min(a["virtualUSDC"], a["physicalUSDC"]) >= qty and int(b["incomeRay"]) >= int(
            a["incomeRay"]
        )
        cutoff = a["timestamp"] + row["escrowSeconds"]
        if row["exercise"]:
            assert cutoff == b["timestamp"]
        else:
            assert chain.block(b["block"] - 1)[0] < cutoff <= b["timestamp"]
        days.append(
            {
                "date": row["date"],
                "escrowUSDC": qty,
                "exercise": row["exercise"],
                "funding": a,
                "exit": b,
                "releaseDelaySeconds": b["timestamp"] - cutoff,
            }
        )
    return {
        "chainId": 1,
        "provider": PROVIDER,
        "pool": POOL,
        "underlying": USDC,
        "aToken": ATOKEN,
        "proxyImplementations": identity,
        "upgrades": changes,
        "dates": days,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument(
        "--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
    )
    a = p.parse_args()
    print(json.dumps(collect(V4["Chain"](a.rpc, a.cache)), indent=2))
