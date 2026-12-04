#!/usr/bin/env python3
"""Verifier: token order, decimals, pool address, PoolManager and tick-spacing facts read from Ethereum mainnet
(archive eth_call at a given block). Uses `cast keccak` / `cast abi-encode` offline for hashing only.
usage: python3 check/chainfacts.py BLOCK [BLOCK ...]   writes check/chainfacts.json
"""
import json, os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rawclass import rpc  # noqa: E402

USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
POOL = "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"
FACTORY = "0x1f98431c8ad98523631ae4a59f267346ea31f984"  # Uniswap v3 factory, Ethereum mainnet
PM = "0x000000000004444c5dc75cb358380d2e3de08a90"


def cast(*a):
    return subprocess.run(["cast", *a], capture_output=True, text=True, check=True).stdout.strip()


def call(to, data, blk):
    return rpc("eth_call", [{"to": to, "data": data}, hex(blk)])


def pad(a):
    return a[2:].lower().rjust(64, "0")


out = {}
for b in map(int, sys.argv[1:]):
    r = {}
    r["usdcDecimals"] = int(call(USDC, "0x313ce567", b), 16)
    r["wethDecimals"] = int(call(WETH, "0x313ce567", b), 16)
    r["usdcSymbol"] = bytes.fromhex(call(USDC, "0x95d89b41", b)[2:][128:]).rstrip(b"\0").decode()
    r["wethSymbol"] = bytes.fromhex(call(WETH, "0x95d89b41", b)[2:][128:]).rstrip(b"\0").decode()
    r["usdcLtWeth"] = int(USDC, 16) < int(WETH, 16)
    r["poolToken0"] = "0x" + call(POOL, "0x0dfe1681", b)[-40:]
    r["poolToken1"] = "0x" + call(POOL, "0xd21220a7", b)[-40:]
    r["poolFee"] = int(call(POOL, "0xddca3f43", b), 16)
    r["poolTickSpacing"] = int(call(POOL, "0xd0c93a7c", b), 16)
    r["poolFactory"] = "0x" + call(POOL, "0xc45a0155", b)[-40:]
    # getPool(address,address,uint24) = 0x1698ee82
    r["factoryGetPool"] = "0x" + call(FACTORY, "0x1698ee82" + pad(USDC) + pad(WETH) + hex(500)[2:].rjust(64, "0"), b)[-40:]
    r["poolManagerCodeLen"] = (len(rpc("eth_getCode", [PM, hex(b)])) - 2) // 2
    sp = {}
    for s in (10, 5, 2, 1):
        enc = cast("abi-encode", "f(address,address,uint24,int24,address)", USDC, WETH, "500", str(s),
                   "0x0000000000000000000000000000000000000000")
        pid = cast("keccak", enc)
        slot = cast("keccak", "0x" + pid[2:] + "6".rjust(64, "0"))
        v = int(call(PM, "0x1e2eaeaf" + slot[2:], b), 16)  # extsload(bytes32)
        sqrt = v & ((1 << 160) - 1)
        sp[s] = {"poolId": pid, "initialized": sqrt != 0}
    r["v4HooklessPools"] = sp
    out[b] = r
    print(b, json.dumps(r))
json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "chainfacts.json"), "w"), indent=1)
