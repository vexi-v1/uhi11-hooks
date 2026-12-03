"""Unsigned call builders for a RangeCall Safe that starts with zero allowance to the hook."""
import argparse
import json
import os
import sys

from compare import address, calldata, cast, rpc_transport, words
from safe_prepare import HASH_TX, KEY, MANAGER, MULTISEND, PERMIT2, PROXY_HASH, QUOTER, ROUTER, RUNTIMES, SAFE, ZERO
from safe_prepare import abi as encode, multisend, simulate


def bid_calls(abi, token, hook, series, cap, safe):
    """Bound a bid's token pull and clear any difference from its final Dutch auction price."""
    return [
        (token, abi("approve(address,uint256)", hook, cap)),
        (hook, abi("bid(uint256,uint256,address)", series, cap, safe)),
        (token, abi("approve(address,uint256)", hook, 0)),
    ]


def range_calls(abi, token, hook, series, quantity, minimum_claim, maximum_strike):
    """Guard exact BASE delivery and clear any unused net payment authorization."""
    due = max(0, maximum_strike - minimum_claim)
    exercise = abi("exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)",
                   series, quantity, quantity, minimum_claim, maximum_strike, "0x")
    calls = [(token, abi("approve(address,uint256)", hook, due))] if due else []
    calls.append((hook, exercise))
    if due:
        calls.append((token, abi("approve(address,uint256)", hook, 0)))
    return calls


def close_calls(abi, token, hook, series, target_from_hook, minimum_claim, maximum_strike,
                ordinary_key, zero_for_one, base, exact_spot, max_spot, deadline):
    """Buy the exact shortfall with router-owned prefunding and refund only this swap's credit."""
    if not (0 < exact_spot < 2**128 and 0 < max_spot < 2**128):
        raise ValueError("Expected positive uint128 spot amounts")
    swap = encode(f"({KEY},bool,uint128,uint128,bytes)",
                  f"({ordinary_key},{str(zero_for_one).lower()},{exact_spot},{max_spot},0x)")
    # Settle the exact prefund even if the swap improves. Any resulting PoolManager
    # QUOTE credit belongs to this unlock. TAKE_ALL returns only that credit to the Safe.
    settle = encode("address,uint256,bool", token, max_spot, "false")
    take_base = encode("address,uint256", base, exact_spot)
    refund = encode("address,uint256", token, 0)
    actions = encode("bytes,bytes[]", "0x080b0f0f", f"[{swap},{settle},{take_base},{refund}]")
    spot = abi("execute(bytes,bytes[],uint256)", "0x10", f"[{actions}]", deadline)
    calls = range_calls(abi, token, hook, series, target_from_hook, minimum_claim, maximum_strike)
    calls.extend([(token, abi("transfer(address,uint256)", ROUTER, max_spot)), (ROUTER, spot)])
    return calls


def prepare(rpc, holder, hook, series, bid_cap=None, target=None, lens=None, expected_pool=None, block="latest"):
    """Resolve both currencies and quote the funded batch at one canonical archive block."""
    if (bid_cap is None) == (target is None) or not 0 < series < 2**256:
        raise ValueError("Choose one bid ceiling or closing target and a positive series")
    if bid_cap is not None and not 0 < bid_cap < 2**256:
        raise ValueError("Bid ceiling must be a positive uint256")
    if target is not None and (not lens or not 0 < target < 2**128):
        raise ValueError("An exact positive uint128 BASE target and trusted lens are required at close")
    holder, hook = address(holder), address(hook)
    chain = int(rpc("eth_chainId"), 16)
    if chain not in (1, 31337):
        raise ValueError("Requires the supported Ethereum or local Ethereum fork deployments")
    head = rpc("eth_getBlockByNumber", "latest", False) if block == "latest" else rpc("eth_getBlockByHash", block, False)
    if not head:
        raise ValueError("Requested observation block is unavailable")
    pin = dict(blockHash=head["hash"], requireCanonical=True)

    def read(to, sig, *args):
        return words(rpc("eth_call", {"from": holder, "to": to, "data": calldata(sig, *args)}, pin))

    def require_runtime(dest, expected):
        if cast("keccak", rpc("eth_getCode", dest, pin)) != expected:
            raise ValueError(f"Unexpected runtime at {dest}")

    require_runtime(holder, PROXY_HASH)
    for dest in (SAFE, MULTISEND, MANAGER, PERMIT2):
        require_runtime(dest, RUNTIMES[dest])
    if read(holder, "masterCopy()") != [int(SAFE, 16)] or read(hook, "poolManager()") != [int(MANAGER, 16)]:
        raise ValueError("Unexpected Safe singleton or hook PoolManager")
    c0, c1, fee, spacing, emitter = read(hook, "poolKey()")
    flag, = read(hook, "baseIsCurrency0()")
    if not 0 < c0 < c1 < 2**160 or emitter != int(hook, 16) or flag not in (0, 1):
        raise ValueError("Expected the selected hook's sorted ERC-20 pool")
    c0, c1 = (f"0x{x:040x}" for x in (c0, c1))
    base, quote = (c0, c1) if flag else (c1, c0)
    allowances = [read(quote, "allowance(address,address)", holder, spender)[0] for spender in (hook, PERMIT2)]
    router_amount, router_expiry, router_nonce = read(PERMIT2, "allowance(address,address,address)", holder, quote, ROUTER)
    allowances.append(router_amount)
    if allowances[0]:
        raise ValueError("The scoped plan needs zero allowance to the hook. Use the standing-approval holder flow to retain an existing hook allowance.")
    nonce, = read(holder, "nonce()")
    terms = {}
    if bid_cap is not None:
        calls = bid_calls(calldata, quote, hook, series, bid_cap, holder)
        terms["maxPremiumRaw"] = str(bid_cap)
    else:
        lens = address(lens)
        if read(hook, "balanceOf(address,uint256)", holder, series) != [1] or read(hook, "phase(uint256)", series) != [4]:
            raise ValueError("The Safe needs a live right")
        amount = min(target, read(hook, "quote(uint256)", series)[2])
        if not amount:
            raise ValueError("No live range inventory is available for this purchase")
        lens_data = read(lens, "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)",
                         hook, series, amount, amount, 0, "0x")
        bought, claim, strike = lens_data[:3]
        if bought != amount:
            raise ValueError("Lens delivery and range inventory differ")
        shortfall = target - bought
        terms.update(targetBaseRaw=str(target), rangeBaseRaw=str(bought),
                     minimumClaimRaw=str(claim), maximumStrikeRaw=str(strike))
        if not shortfall:
            calls = range_calls(calldata, quote, hook, series, bought, claim, strike)
        else:
            if not expected_pool:
                raise ValueError("A spot pool ID is required for the remaining BASE shortfall")
            key = f"({c0},{c1},{fee},{spacing},{ZERO})"
            pool_id = cast("keccak", encode(KEY, key))
            if expected_pool.lower() != pool_id:
                raise ValueError("Expected ordinary pool ID differs from the matched hookless pool")
            for dest in (ROUTER, QUOTER):
                require_runtime(dest, RUNTIMES[dest])
            maximum, _ = read(QUOTER, f"quoteExactOutputSingle(({KEY},bool,uint128,bytes))",
                              f"({key},{str(not flag).lower()},{shortfall},0x)")
            deadline = int(head["timestamp"], 16) + 120
            calls = close_calls(calldata, quote, hook, series, bought, claim, strike, key, not flag,
                                base, shortfall, maximum, deadline)
            terms.update(ordinaryPoolId=pool_id, spotPrefundRaw=str(maximum), deadline=deadline)

    legs = [dict(to=to, data=data, value="0", operation=0) for to, data in calls]
    payload = multisend(legs)
    result = simulate(rpc, holder, payload, pin)
    if result["status"] != "succeeded":
        raise ValueError("Pinned Safe batch simulation did not succeed")
    tx = dict(to=MULTISEND, data=payload, value="0", operation=1, safeTxGas="0", baseGas="0", gasPrice="0",
              gasToken=ZERO, refundReceiver=ZERO, nonce=str(nonce))
    digest, = read(holder, HASH_TX, MULTISEND, 0, payload, 1, 0, 0, 0, ZERO, ZERO, nonce)
    if rpc("eth_getBlockByNumber", head["number"], False)["hash"] != head["hash"]:
        raise ValueError("Observed block changed while preparing the batch")
    return dict(chainId=chain, blockHash=head["hash"], safe=holder, terms=terms, initialAllowances=allowances,
                ordinaryGrant=dict(erc20ToPermit2Raw=str(allowances[1]), permit2ToRouterRaw=str(router_amount),
                                   expiry=router_expiry, nonce=str(router_nonce)),
                innerCalls=legs, safeTransaction=tx, safeTransactionHash=f"0x{digest:064x}", simulation=result["status"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--rpc", default=os.getenv("UHI_READ_RPC"))
    ap.add_argument("--block", default="latest", help="latest or a block hash")
    ap.add_argument("--holder", required=True)
    ap.add_argument("--hook", required=True)
    ap.add_argument("--series", type=int, required=True)
    action = ap.add_mutually_exclusive_group(required=True)
    action.add_argument("--bid-cap-raw", type=int)
    action.add_argument("--base-raw", type=int)
    ap.add_argument("--lens")
    ap.add_argument("--spot-pool-id")
    opt = ap.parse_args()
    if not opt.rpc or not opt.rpc.startswith(("http://", "https://")):
        ap.error("Provide an HTTP(S) read endpoint via --rpc or UHI_READ_RPC")
    try:
        plan = prepare(rpc_transport(opt.rpc), opt.holder, opt.hook, opt.series, opt.bid_cap_raw,
                       opt.base_raw, opt.lens, opt.spot_pool_id, opt.block)
    except (ValueError, RuntimeError) as exc:
        ap.exit(2, str(exc) + "\n")
    json.dump(plan, sys.stdout, indent=2)
    print()
