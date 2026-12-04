"""Preview an atomic migration of part of an ordinary Ethereum v4 USDC/WETH NFT into FloorRange."""

import argparse
import json
from pathlib import Path
import re
import runpy
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "tools/rangecall-holder"))
from compare import Reverted, address, rpc_transport
from safe_prepare import (
    HASH_TX,
    MANAGER,
    MULTISEND,
    PROXY_HASH,
    RUNTIMES,
    SAFE,
    ZERO,
    abi,
    calldata,
    cast,
    multisend,
    simulate,
    words,
)

MATH = runpy.run_path(str(ROOT / "research/floorrange-existing-ranges/replay.py"))
PM = "0xbd216513d74c8cf14cf4747e6aaa6420ff64ee9e"
STATE = "0x7ffe42c4a5deea5b0fec41c94c136cf115597227"
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
ADDRESSES = (USDC, WETH)
# Official Ethereum deployment runtimes at block 26,143,955.
PM_HASH = "0x77e36c08b19959a30dde46dec9abe6208e371ff2f56884a56fe1e1a53615528b"
STATE_HASH = "0xd7947778589cf4aac9a092a4451292a2056380941635ab7006d3c691d8dfd878"
KEY = "(address,address,uint24,int24,address)"
MAX128 = 2**128 - 1


def prepare(rpc, holder, nft, hook, term, liquidity, block, expected_hook_codehash):
    holder, hook = address(holder), address(hook)
    if block == "latest":
        header = rpc("eth_getBlockByNumber", "latest", False)
    elif re.fullmatch(r"0x[0-9a-fA-F]{64}", block):
        header = rpc("eth_getBlockByHash", block, False)
        if not header or header["hash"].lower() != block.lower():
            raise ValueError("The returned block hash differs from the request.")
    else:
        raise ValueError("Supply latest or an explicit block hash.")
    chain = int(rpc("eth_chainId"), 16)
    pin = {"blockHash": header["hash"], "requireCanonical": True}
    now = int(header["timestamp"], 16)
    result = dict(
        status="unavailable",
        chainId=chain,
        blockHash=header["hash"],
        blockNumber=int(header["number"], 16),
        safe=holder,
        nft=nft,
        hook=hook,
        term=term,
        liquidity=liquidity,
        tokens=list(ADDRESSES),
    )

    def fail(reason):
        return dict(result, reason=reason)

    def read(to, method, *args):
        return words(rpc("eth_call", {"to": to, "data": calldata(method, *args)}, pin))

    def uint(to, method, *args):
        (value,) = read(to, method, *args)
        return value

    if chain not in (1, 31337) or not 0 < liquidity <= MAX128 or min(nft, term) <= 0:
        return fail("Requires Ethereum or its private fork and positive NFT, term and uint128 liquidity.")
    for addr, digest in [
        (PM, PM_HASH),
        (STATE, STATE_HASH),
        (MANAGER, RUNTIMES[MANAGER]),
        (SAFE, RUNTIMES[SAFE]),
        (MULTISEND, RUNTIMES[MULTISEND]),
        (holder, PROXY_HASH),
    ]:
        if cast("keccak", rpc("eth_getCode", addr, pin)) != digest:
            return fail("Unsupported runtime at " + addr)
    if uint(holder, "masterCopy()") != int(SAFE, 16) or not uint(holder, "getThreshold()"):
        return fail("Expected an initialized standard Safe.")
    runtime = rpc("eth_getCode", hook, pin)
    if not re.fullmatch(r"0x[0-9a-fA-F]{64}", expected_hook_codehash):
        raise ValueError("Supply the verified runtime hash for this specific FloorRange deployment.")
    result["hookRuntimeHash"] = cast("keccak", runtime)
    if runtime == "0x" or result["hookRuntimeHash"] != expected_hook_codehash.lower():
        return fail("The target hook does not match the supplied deployment runtime hash.")
    if any(uint(v, "poolManager()") != int(MANAGER, 16) for v in (PM, STATE, hook)):
        return fail("Expected the official v4 PoolManager for both positions.")
    try:
        owner = uint(PM, "ownerOf(uint256)", nft)
    except Reverted:
        return fail("The ordinary position NFT does not exist at this block.")
    if owner != int(holder, 16):
        return fail("The Safe must own the ordinary position NFT.")
    info = read(PM, "getPoolAndPositionInfo(uint256)", nft)
    prefix = [int(USDC, 16), int(WETH, 16), 500, 10]
    if (
        len(info) != 6
        or info[:5] != prefix + [0]
        or read(hook, "poolKey()") != prefix + [int(hook, 16)]
        or read(hook, "baseIsCurrency0()") != [0]
    ):
        return fail("Expected the ordinary USDC/WETH 500/10 NFT and a matching WETH-base FloorRange pool.")

    def tick(offset):
        raw = (info[5] >> offset) & (2**24 - 1)
        return raw if raw < 2**23 else raw - 2**24

    lo, hi = tick(8), tick(32)
    config = read(hook, "getTerm(uint256)", term)
    if len(config) != 32 or read(hook, "phaseOf(uint256)", term) != [1] or now >= config[3]:
        return fail("The target term must be in its deposit window.")
    if config[:2] != [t % (2**256) for t in (lo, hi)]:
        return fail("The existing NFT and target term must have identical ticks.")
    room = config[7] - config[14]
    deadline = min(config[3] - 1, now + 120)
    result.update(ticks=[lo, hi], depositEnd=config[3], capacityRemaining=room, deadline=deadline)
    if room < liquidity or deadline <= now:
        return fail("Insufficient capacity or time to add the requested liquidity.")

    def pool_id(h):
        return cast("keccak", abi(KEY, f"({USDC},{WETH},500,10,{h})"))

    source, target = pool_id(ZERO), pool_id(hook)
    salt = f"0x{nft:064x}"
    full, last0, last1 = read(
        STATE, "getPositionInfo(bytes32,address,int24,int24,bytes32)", source, PM, lo, hi, salt
    )
    if full != uint(PM, "getPositionLiquidity(uint256)", nft):
        return fail("StateView and PositionManager disagree on NFT liquidity.")
    result.update(sourcePoolId=source, targetPoolId=target, sourceLiquidity=full)
    if full < liquidity:
        return fail("The NFT has less than the requested liquidity.")
    sl, sh = map(MATH["sqrt_tick"], (lo, hi))
    roots = [read(STATE, "getSlot0(bytes32)", pool)[0] for pool in (source, target)]
    if not all(roots):
        return fail("Both pools must be initialized at the pinned block.")
    minimum, maximum = [
        list(MATH["balances"](max(sl, min(sh, p)), sl, sh, liquidity, up))
        for p, up in zip(roots, (False, True))
    ]
    inside = read(STATE, "getFeeGrowthInside(bytes32,int24,int24)", source, lo, hi)
    fees = [((g - last) % (2**256)) * full // 2**128 for g, last in zip(inside, (last0, last1))]
    balances = [uint(t, "balanceOf(address)", holder) for t in ADDRESSES]
    allowances = [uint(t, "allowance(address,address)", holder, hook) for t in ADDRESSES]
    from_wallet = [
        max(0, need - principal - earned) for need, principal, earned in zip(maximum, minimum, fees)
    ]
    result.update(
        sourceSqrtPriceX96=roots[0],
        targetSqrtPriceX96=roots[1],
        minimumOut=minimum,
        maximumIn=maximum,
        sourceFees=fees,
        walletBalances=balances,
        requiredFromWallet=from_wallet,
        allowancesBefore=allowances,
        sourceLiquidityAfter=full - liquidity,
    )
    if max(minimum) > MAX128 or any(b < need for b, need in zip(balances, from_wallet)):
        return fail(
            "Principal minima exceed the router limit or the Safe lacks the required rounding or price difference."
        )
    decrease = abi("uint256,uint256,uint128,uint128,bytes", nft, liquidity, *minimum, "0x")
    take = abi("address,address,address", USDC, WETH, holder)
    command = abi("bytes,bytes[]", "0x0111", f"[{decrease},{take}]")
    calls = []

    def append(addr, data):
        calls.append(dict(to=addr, value="0", operation=0, data=data))

    append(PM, calldata("modifyLiquidities(bytes,uint256)", command, deadline))
    for token, needed, previous in zip(ADDRESSES, maximum, allowances):
        if needed and needed != previous:
            append(token, calldata("approve(address,uint256)", hook, needed))
    append(hook, calldata("deposit(uint256,uint128,uint256,uint256)", term, liquidity, *maximum))
    # Mirror each original allowance even if the deposit used fewer atoms than quoted.
    for token, needed, previous in zip(ADDRESSES, maximum, allowances):
        if needed:
            append(token, calldata("approve(address,uint256)", hook, previous))
    packed = multisend(calls)
    simulated = simulate(rpc, holder, packed, pin)
    result["simulation"] = simulated
    if simulated["status"] != "succeeded":
        return fail("Safe simulation did not confirm the entire migration at the pinned block.")
    nonce = uint(holder, "nonce()")
    values = (MULTISEND, 0, packed, 1, 0, 0, 0, ZERO, ZERO, nonce)
    digest = uint(holder, HASH_TX, *values)
    return dict(
        result,
        status="prepared",
        innerCalls=calls,
        safeNonce=nonce,
        safeTransaction=dict(
            to=MULTISEND,
            value="0",
            data=packed,
            operation=1,
            safeTxGas="0",
            baseGas="0",
            gasPrice="0",
            gasToken=ZERO,
            refundReceiver=ZERO,
            nonce=nonce,
        ),
        safeTransactionHash=f"0x{digest:064x}",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg, kind in (
        ("rpc", str),
        ("holder", str),
        ("nft", int),
        ("hook", str),
        ("term", int),
        ("liquidity", int),
    ):
        parser.add_argument("--" + arg, type=kind, required=True)
    parser.add_argument("--block", default="latest")
    parser.add_argument(
        "--hook-code-hash", required=True, help="Expected deployed runtime hash from the verified build."
    )
    a = parser.parse_args()
    print(
        json.dumps(
            prepare(
                rpc_transport(a.rpc), a.holder, a.nft, a.hook, a.term, a.liquidity, a.block, a.hook_code_hash
            ),
            indent=2,
        )
    )
