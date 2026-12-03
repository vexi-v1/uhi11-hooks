"""Preview a partial v3 NFT migration sized for the WETH remaining at the range midpoint."""

import argparse
import json
import runpy

from compare import ROOT, ZERO, address, calldata, cast, rpc_transport, words
from run import read_receipt
from safe_prepare import (
    HASH_TX,
    MANAGER,
    MULTISEND,
    PROXY_HASH,
    RUNTIMES,
    SAFE,
    multisend,
    simulate,
)

RANGES = runpy.run_path(str(ROOT / "research/rangecall-existing-ranges/replay.py"))
PM = "0xc36442b4a4522e871399cd717abdd847ab11fe88"
FACTORY = "0x1f98431c8ad98523631ae4a59f267346ea31f984"
POOL = "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"
USDC, WETH = RANGES["TOKEN0"], RANGES["TOKEN1"]
sqrt_tick, ceiling, signed, Q96, STATE = (
    RANGES[key] for key in ("sqrt_tick", "ceiling", "signed", "Q96", "STATE")
)
U128 = 2**128 - 1


def check(ok, message):
    if not ok:
        raise ValueError(message)


def opening_lot(lo, hi, target):
    """Least liquidity reaching the midpoint target, with v3 burn and v4 mint rounding."""
    check(0 < target <= U128, "Enter a positive midpoint WETH target in wei.")
    sl, sm, su = [sqrt_tick(t) for t in (lo, (lo + hi) // 2, hi)]
    liquidity = ceiling(target * Q96, sm - sl)
    return (
        liquidity,
        liquidity * (su - sl) // Q96,
        ceiling(liquidity * (su - sl), Q96),
        liquidity * (sm - sl) // Q96,
    )


def position_data(read, nft):
    """Report the manager's stored amounts separately from fees earned since its last update."""
    p = read(PM, "positions(uint256)", nft)
    check(
        len(p) == 12 and p[2:5] == [int(USDC, 16), int(WETH, 16), 500],
        "Expected a canonical v3 USDC/WETH 500 NFT.",
    )
    check(
        read(FACTORY, "getPool(address,address,uint24)", USDC, WETH, 500) == [int(POOL, 16)]
        and read(PM, "factory()") == [int(FACTORY, 16)],
        "Unexpected v3 factory or pool.",
    )
    lo, hi = map(signed, p[5:7])
    slot = read(POOL, "slot0()")
    tick = signed(slot[1])
    lower, upper = [read(POOL, "ticks(int24)", t) for t in (lo, hi)]
    check(p[7] > 0 and lower[-1] and upper[-1], "The NFT must have liquidity and initialized boundary ticks.")
    glob = [read(POOL, f"feeGrowthGlobal{i}X128()")[0] for i in (0, 1)]
    # v3 fee growth wraps uint256; the entire NFT accrues when decreaseLiquidity updates its record.
    modulo = 2**256
    below = lower[2:4] if tick >= lo else [(g - o) % modulo for g, o in zip(glob, lower[2:4])]
    above = upper[2:4] if tick < hi else [(g - o) % modulo for g, o in zip(glob, upper[2:4])]
    fresh = [
        p[7] * ((g - below_growth - above_growth - last) % modulo) // 2**128
        for g, below_growth, above_growth, last in zip(glob, below, above, p[8:10])
    ]
    return {
        "ticks": [lo, hi],
        "v3Tick": tick,
        "v3Sqrt": slot[0],
        "liquidity": p[7],
        "storedOwed": p[10:12],
        "newFees": fresh,
    }


def decrease(nft, liquidity, principal, deadline):
    return calldata(
        "decreaseLiquidity((uint256,uint128,uint256,uint256,uint256))",
        f"({nft},{liquidity},0,{principal},{deadline})",
    )


def collect(nft, holder, quantity):
    return calldata("collect((uint256,address,uint128,uint128))", f"({nft},{holder},0,{quantity})")


def preview(rpc, holder, nft, hook, series, target, max_weth, deadline=None, block_hash=None):
    holder, hook = address(holder), address(hook)
    chain = int(rpc("eth_chainId"), 16)
    check(chain in (1, 31337), "Supported on Ethereum and its private fork.")
    block = (
        rpc("eth_getBlockByHash", block_hash, False)
        if block_hash
        else rpc("eth_getBlockByNumber", "latest", False)
    )
    check(block and (not block_hash or block["hash"] == block_hash), "Unknown block hash.")
    pin = {"blockHash": block["hash"], "requireCanonical": True}

    def read(to, sig, *args):
        return words(rpc("eth_call", {"to": to, "data": calldata(sig, *args)}, pin))

    check(
        read(holder, "masterCopy()") == [int(SAFE, 16)]
        and all(
            cast("keccak", rpc("eth_getCode", a, pin)) == expected
            for a, expected in [
                (holder, PROXY_HASH),
                (SAFE, RUNTIMES[SAFE]),
                (MULTISEND, RUNTIMES[MULTISEND]),
            ]
        ),
        "Expected a standard Safe 1.4.1 and MultiSendCallOnly.",
    )
    check(read(PM, "ownerOf(uint256)", nft) == [int(holder, 16)], "The Safe does not own this v3 NFT.")
    info = position_data(read, nft)
    lo, hi = info["ticks"]
    key = [int(USDC, 16), int(WETH, 16), 500, 10, int(hook, 16)]
    check(
        int(hook, 16) & 0x3FFF == 0x2040
        and read(hook, "poolManager()") == [int(MANAGER, 16)]
        and read(hook, "poolKey()") == key
        and read(hook, "baseIsCurrency0()") == [0],
        "Expected the WETH-base RangeCall pool on the canonical v4 manager.",
    )
    receipt = read_receipt(read, hook, series)
    check(
        read(hook, "phase(uint256)", series) == [1] and list(map(signed, receipt[2:4])) == [lo, hi],
        "Need an open RangeCall series with the NFT's exact ticks.",
    )
    pid = cast("keccak", "0x" + "".join(f"{v:064x}" for v in key))
    dest = read(STATE, "getSlot0(bytes32)", pid)
    check(
        min(info["v3Sqrt"], dest[0]) >= sqrt_tick(hi),
        "Both pools must currently hold only WETH for this range.",
    )
    liquidity, principal, deposit, mid = opening_lot(lo, hi, target)
    check(liquidity < info["liquidity"], "The NFT must retain liquidity after supplying the midpoint target.")
    check(deposit <= max_weth <= 2**256 - 1, "The WETH deposit exceeds the caller's budget.")
    now = int(block["timestamp"], 16)
    deadline = now + 120 if deadline is None else deadline
    check(now < deadline < 2**256, "Deadline must be later than the pinned block.")
    check(
        all(a + b + c <= U128 for a, b, c in zip(info["storedOwed"], info["newFees"], (0, principal))),
        "v3 uint128 entitlement overflow.",
    )
    wallet = read(WETH, "balanceOf(address)", holder)[0]
    topup = max(0, deposit - principal - wallet)
    check(
        info["storedOwed"][1] + info["newFees"][1] >= topup,
        "The v3 burn leaves a rounding shortfall. The Safe or its NFT needs one WETH wei.",
    )
    withdraw = principal + topup
    check(withdraw <= U128, "Collection exceeds the v3 uint128 cap.")
    allowance = read(WETH, "allowance(address,address)", holder, hook)[0]
    legs = [(PM, decrease(nft, liquidity, principal, deadline)), (PM, collect(nft, holder, withdraw))]
    if allowance < deposit:
        legs.append((WETH, calldata("approve(address,uint256)", hook, deposit)))
    legs.append((hook, calldata("deposit(uint256,uint128,uint256)", series, liquidity, deposit)))
    inner = [{"to": to, "data": data} for to, data in legs]
    data = multisend(inner)
    result = {
        "chainId": chain,
        "blockHash": block["hash"],
        "safe": holder,
        "nft": nft,
        "series": series,
        "hook": hook,
        **info,
        "destinationTick": signed(dest[1]),
        "destinationSqrt": dest[0],
        "requestedAtMidpoint": target,
        "midpointTick": (lo + hi) // 2,
        "midpointWethWei": mid,
        "migratedLiquidity": liquidity,
        "remainingLiquidity": info["liquidity"] - liquidity,
        "removedWethPrincipalWei": principal,
        "depositWethWei": deposit,
        "fromOlderOwedOrFeesWei": topup,
        "collectRaw": [0, withdraw],
        "expectedRemainingOwedRaw": [
            info["storedOwed"][0] + info["newFees"][0],
            info["storedOwed"][1] + info["newFees"][1] - topup,
        ],
        "safeWethBeforeWei": wallet,
        "hookAllowanceBefore": allowance,
        "newApprovalWei": deposit if allowance < deposit else None,
        "callerBudgetWei": max_weth,
        "deadline": deadline,
        "simulation": simulate(rpc, holder, data, pin),
    }
    if result["simulation"]["status"] == "succeeded":
        nonce = read(holder, "nonce()")[0]
        result["safeTransaction"] = {
            "to": MULTISEND,
            "operation": 1,
            "data": data,
            "value": 0,
            "nonce": nonce,
            "safeTxGas": 0,
            "baseGas": 0,
            "gasPrice": 0,
            "gasToken": ZERO,
            "refundReceiver": ZERO,
        }
        result["safeDigest"] = (
            "0x" + f"{read(holder, HASH_TX, MULTISEND, 0, data, 1, 0, 0, 0, ZERO, ZERO, nonce)[0]:064x}"
        )
        result["innerCalls"] = inner
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rpc", required=True, help="Ethereum or local fork endpoint with EIP-1898 reads")
    p.add_argument("--safe", required=True, help="Safe 1.4.1 that owns the ordinary NFT")
    p.add_argument("--nft", type=int, required=True, help="Token ID in the official v3 NFT manager")
    p.add_argument("--hook", required=True, help="Intended WETH-base RangeCall hook")
    p.add_argument("--series", type=int, required=True, help="Open series ID with matching ticks")
    p.add_argument(
        "--midpoint-weth-wei", type=int, required=True, help="Minimum WETH inventory at the midpoint"
    )
    p.add_argument("--max-deposit-wei", type=int, required=True, help="Most WETH the Safe will deposit")
    p.add_argument(
        "--deadline", type=int, help="v3 decrease deadline as Unix seconds; defaults to block time + 120"
    )
    p.add_argument("--block-hash", help="Canonical block hash; defaults to the latest header at startup")
    a = p.parse_args()
    try:
        print(
            json.dumps(
                preview(
                    rpc_transport(a.rpc),
                    a.safe,
                    a.nft,
                    a.hook,
                    a.series,
                    a.midpoint_weth_wei,
                    a.max_deposit_wei,
                    a.deadline,
                    a.block_hash,
                ),
                indent=2,
            )
        )
    except (ValueError, RuntimeError) as e:
        p.exit(1, str(e) + "\n")
