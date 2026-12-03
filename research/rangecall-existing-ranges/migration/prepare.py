"""Preview a full WETH-only ordinary v4 NFT migration into an open matching RangeCall series."""

import argparse
import json
import runpy
import sys

from study import PM, STUDIES, d, deposit_legs, f, remove

sys.path.insert(0, str(f.ROOT / "tools/rangecall-holder"))
from compare import address, rpc_transport
from safe_prepare import MULTISEND, PROXY_HASH, RUNTIMES, SAFE, multisend, simulate

bounds = runpy.run_path(str(STUDIES / "rangecall-reserve/replay.py"))["bounds"]


def preview(rpc, holder, nft, hook, series, deadline=None):
    holder, hook = address(holder), address(hook)
    chain_id = int(rpc("eth_chainId"), 16)
    if chain_id not in (1, 31337):
        raise ValueError("This preview supports Ethereum and its private fork.")
    block = rpc("eth_getBlockByNumber", "latest", False)
    pin = {"blockHash": block["hash"], "requireCanonical": True}

    def read(to, sig, *args):
        return d.words(rpc("eth_call", {"to": to, "data": d.calldata(sig, *args)}, pin))

    def check(ok, msg):
        if not ok:
            raise ValueError(msg)

    check(
        read(PM, "poolManager()") == read(hook, "poolManager()") == [int(f.MANAGER, 16)],
        "Unexpected manager.",
    )
    check(
        read(holder, "masterCopy()") == [int(SAFE, 16)]
        and all(
            d.cast("keccak", rpc("eth_getCode", addr, pin)) == expected
            for addr, expected in [
                (holder, PROXY_HASH),
                (SAFE, RUNTIMES[SAFE]),
                (MULTISEND, RUNTIMES[MULTISEND]),
            ]
        ),
        "Expected the standard Ethereum Safe and MultiSendCallOnly deployment.",
    )
    check(
        read(PM, "ownerOf(uint256)", nft) == [int(holder, 16)], "The Safe does not own this ordinary NFT."
    )
    info = read(PM, "getPoolAndPositionInfo(uint256)", nft)
    key = [int(f.USDC, 16), int(f.WETH, 16), 500, 10]
    check(
        info[:5] == key + [0]
        and read(hook, "poolKey()") == key + [int(hook, 16)]
        and read(hook, "baseIsCurrency0()") == [0],
        "Expected an ordinary USDC/WETH 500 pool and matching WETH-base hook.",
    )

    def signed24(i):
        return i - 2**24 if i >= 2**23 else i

    lo, hi = [signed24(info[5] >> offset & (2**24 - 1)) for offset in (8, 32)]
    receipt = read(hook, "receipt(uint256)", series)
    check(
        receipt[2:4] == [lo, hi] and read(hook, "phase(uint256)", series) == [1],
        "NFT range and open series must match.",
    )
    check(lo > 0 and lo % 2 == 0 and hi % 2 == 0, "Expected positive even USDC/WETH ticks.")
    liq = read(PM, "getPositionLiquidity(uint256)", nft)[0]
    check(liq > 0, "The ordinary NFT has no liquidity.")
    src = f.HISTORICAL_POOL_ID
    dest = f.pool_id(f.key(10, hook))
    hi_sqrt = bounds(hi)[1]
    for pid in (src, dest):
        check(
            read(f.STATE, "getSlot0(bytes32)", pid)[0] >= hi_sqrt,
            "Position must be entirely WETH in both pools.",
        )
    num = liq * (hi_sqrt - bounds(lo)[1])
    principal = num // d.Q96
    cap = (num + d.Q96 - 1) // d.Q96
    stamp = int(block["timestamp"], 16)
    deadline = stamp + 120 if deadline is None else deadline
    check(deadline > stamp, "Deadline must be later than the pinned block.")
    legs = [
        (PM, remove(nft, liq, principal, holder, deadline)),
        *deposit_legs(hook, liq, cap, cap, series=series),
    ]
    data = multisend([{"to": to, "data": data} for to, data in legs])
    outcome = simulate(rpc, holder, data, pin)
    result = {
        "chainId": chain_id,
        "hook": hook,
        "series": series,
        "blockHash": block["hash"],
        "safe": holder,
        "sourceTokenId": nft,
        "ticks": [lo, hi],
        "liquidity": liq,
        "principalWETH": principal,
        "maxDepositWETH": cap,
        "baseRoundingWei": cap - principal,
        "hookAllowanceBefore": read(f.WETH, "allowance(address,address)", holder, hook)[0],
        "safeWETH": read(f.WETH, "balanceOf(address)", holder)[0],
        "deadline": deadline,
        "simulation": outcome,
    }
    if outcome["status"] == "succeeded":
        result["safeTransaction"] = {
            "to": MULTISEND,
            "value": "0",
            "operation": 1,
            "data": data,
            "nonce": read(holder, "nonce()")[0],
            "safeTxGas": "0",
            "baseGas": "0",
            "gasPrice": "0",
            "gasToken": d.ZERO,
            "refundReceiver": d.ZERO,
        }
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("rpc", "safe", "hook"):
        p.add_argument("--" + name, required=True)
    for name in ("nft", "series"):
        p.add_argument("--" + name, required=True, type=int)
    a = p.parse_args()
    try:
        print(json.dumps(preview(rpc_transport(a.rpc), a.safe, a.nft, a.hook, a.series), indent=2))
    except (ValueError, RuntimeError) as e:
        p.exit(1, str(e) + "\n")
