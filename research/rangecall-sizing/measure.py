#!/usr/bin/env python3
"""Compare three sale allocations using signed transactions on fresh local Anvil chains."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "demo" / "rangecall"))
from run import (FACTORY, KEY, MAX, MAX_SQRT_PRICE_MINUS_ONE, MODIFY, Q96, SWAP, UNIT,
                 ZERO, ZERO_WORD, cast, check, fresh_node, initcode, words)

TOTAL_LIQUIDITY = 50_000 * UNIT
REQUEST = 100 * UNIT
PATHS = ("original", "stress600", "lapse")


def difference(after, before):
    return [a - b for a, b in zip(after, before)]


def sqrt_at_even_tick(tick):
    numerator = Q96 * 10_001 ** (tick // 2)
    denominator = 10_000 ** (tick // 2)
    return (numerator + denominator - 1) // denominator


def principal(liquidity, price):
    """v4 withdrawal principal at an in-range sqrt price, rounded down in both tokens."""
    lower, upper = sqrt_at_even_tick(200), sqrt_at_even_tick(690)
    check(lower < price < upper, "Expected an in-range closing price")
    return [(liquidity * Q96) * (upper - price) // upper // price, liquidity * (price - lower) // Q96]


def run_case(n, divisor, path, before_bid=None, scale=1):
    total_liquidity = TOTAL_LIQUIDITY * scale
    request = REQUEST * scale
    admin, writer, holder, control, trader = n.rpc("eth_accounts")[:5]

    def deploy(name, signature, *args):
        return n.tx(admin, initcode(name, signature, *args))["contractAddress"]

    manager = deploy("PoolManager", "address", admin)
    router = deploy("PoolModifyLiquidityTest", "address", manager)
    swaps = deploy("PoolSwapTest", "address", manager)
    tokens = [deploy("MockERC20", "string,string,uint8", name, name, 18) for name in ("AssetA", "AssetB")]
    base, quote = sorted(tokens, key=str.lower)
    lens = deploy("RangeCallExerciseLens", "")
    code = initcode("RangeCallHook", "address,address,address,uint24,int24,uint160,bool,address,uint256",
                    manager, base, quote, 500, 10, Q96, "true", admin, 10**6)
    mined = cast("create2", "--no-random", "--threads", 1, "--deployer", FACTORY, "--ends-with", "2040",
                 "--init-code-hash", cast("keccak", code))
    hook = re.search(r"Address:\s*(0x[0-9a-fA-F]{40})", mined).group(1)
    salt = re.search(r"Salt:\s*(0x[0-9a-fA-F]{64})", mined).group(1)
    n.tx(admin, salt + code[2:], FACTORY)
    hooked = f"({base},{quote},500,10,{hook})"
    plain = f"({base},{quote},500,10,{ZERO})"
    n.send(admin, manager, f"initialize({KEY},uint160)", plain, Q96)

    def wallet(account):
        return [words(n.call(account, token, "balanceOf(address)", account))[0] for token in (base, quote)]

    transactions = {}
    def record(label, receipt):
        tx = n.rpc("eth_getTransactionByHash", receipt["transactionHash"])
        check(all(int(tx[k], 16) for k in ("r", "s")), "Missing transaction signature")
        transactions[label] = dict(hash=tx["hash"], gas=int(receipt["gasUsed"], 16), status=int(receipt["status"], 16))
        return receipt

    def position(owner, pool, lo, hi, amount):
        return n.send(owner, router, MODIFY, pool, f"({lo},{hi},{amount},{ZERO_WORD})", "0x")

    # Match the signed demo's initial balances, nonce order, two allowances for the holder and common clock.
    for token in (base, quote):
        actors = [(admin, router, 10**9), (trader, swaps, 10**9)]
        actors += [(control, router, 2000), (writer, hook, 2000)] if token == base else [(holder, hook, 250)]
        for who, spender, funding in actors:
            n.send(admin, token, "mint(address,uint256)", who, funding * UNIT * scale)
            approval = n.send(who, token, "approve(address,uint256)", spender, MAX)
            if who in (writer, control, holder):
                label = {writer: "writerApproveHook", control: "controlApproveRouter", holder: "buyerApproveHook"}[who]
                record(label, approval)
    record("buyerApproveSpot", n.send(holder, quote, "approve(address,uint256)", swaps, MAX))

    sale = total_liquidity // divisor
    ordinary = total_liquidity - sale
    for pool in (hooked, plain):
        position(admin, pool, -6000, 6000, 10 * total_liquidity)
    start = n.timestamp + 3600
    opened = n.send(admin, hook, "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)",
           200, 690, start, start + 3600, start + 86400, 20, 10_000 * UNIT * scale)
    writer_start, control_start = wallet(writer), wallet(control)
    record("writerDepositHook", n.send(writer, hook, "deposit(uint256,uint128,uint256)", 1, sale, MAX))
    hook_deposit = difference(writer_start, wallet(writer))
    if ordinary:
        record("writerApproveRouter", n.send(writer, base, "approve(address,uint256)", router, MAX))
        record("writerAddPlain", position(writer, hooked, 200, 690, ordinary))
    writer_deposit = difference(writer_start, wallet(writer))
    record("controlDeposit", position(control, plain, 200, 690, total_liquidity))
    control_deposit = difference(control_start, wallet(control))
    check(0 <= writer_deposit[0] - control_deposit[0] <= 1 and writer_deposit[1] == control_deposit[1] == 0,
          "Opening allocations differ by more than v4's separate round-up")

    swap_topic = cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")

    def advance_both(target, receipts=None):
        moves = []
        for pool in (hooked, plain):
            tx = n.send(trader, swaps, SWAP, pool, f"(false,{-10**26 * scale},{target})", "(false,false)", "0x")
            if receipts is not None:
                receipts.append(tx)
            event = next(log for log in tx["logs"] if log["address"].lower() == manager.lower()
                         and log["topics"][0] == swap_topic)
            moves.append(words(event["data"]))
        check(moves[0] == moves[1] and moves[0][2] == target, "Trader's two Swap events differ")
        return moves[0]

    bid_second = 1800
    canonical_moves = []
    if before_bid is not None:
        selected = before_bid(SimpleNamespace(node=n, start=start, buyer=holder, writer=writer, control=control,
                                   hook=hook, plain=plain, swaps=swaps, wallet=wallet, position=position,
                                   advance=advance_both, opened=opened, canonical_moves=canonical_moves,
                                   initial_writer=writer_start, initial_control=control_start, request=request,
                                   total_liquidity=total_liquidity))
        if selected is not None:
            bid_second = selected
    check(0 <= bid_second <= 1800, "Bid cannot occur after the fixed original market moves")
    n.timestamp = start + bid_second - 1
    buyer_start = wallet(holder)
    record("bid", n.send(holder, hook, "bid(uint256,uint256,address)", 1, MAX, holder))
    premium = buyer_start[1] - wallet(holder)[1]
    bid_time = n.timestamp
    n.timestamp = start + 1800  # Preserve the demo's market and exercise times even for an earlier bid.
    price = Q96 * 102 // 100
    first_move = last_move = advance_both(price, canonical_moves if before_bid is not None else None)
    quote_result = n.call(holder, lens, "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)",
                          hook, 1, request, request, 0, "0x")
    raw, quoted = bytes.fromhex(quote_result[2:]), words(quote_result)
    offset = quoted[7]
    length = int.from_bytes(raw[offset:offset+32], "big")
    order = "0x" + raw[offset+32:offset+32+length].hex()
    check(quoted[0] == request, "Original quote cannot fill the request")
    if path == "stress600":
        price = sqrt_at_even_tick(600)
        last_move = advance_both(price)
    _, available_claim, remaining, _, _ = words(n.call(holder, hook, "quote(uint256)", 1))

    # Mine executable spot, then restore the state so the independent plain LP can withdraw at the original close.
    parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    snap, stamp, before = n.rpc("evm_snapshot"), n.timestamp, wallet(holder)
    record("spot", n.send(holder, swaps, SWAP, plain, f"(false,{request},{MAX_SQRT_PRICE_MINUS_ONE})", "(false,false)", "0x"))
    spot_delta = difference(wallet(holder), before)
    check(spot_delta[0] == request and n.rpc("evm_revert", snap), "Spot fill or branch restore failed")
    n.timestamp = stamp
    check(n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent and wallet(holder) == before,
          "Spot comparison changed the decision state")

    exercised = False
    net_exercise = failure = None
    if path != "lapse":
        fills = remaining >= request
        check(fills == (path == "original" or divisor in (1, 2)), "Unexpected 100 BASE inventory result")
        tx = record("exercise" if fills else "failedExercise", n.tx(holder, order, hook, expected_status=int(fills)))
        if fills:
            acquired, quote_change = difference(wallet(holder), before)
            check(acquired == request, "Incomplete guarded fill")
            net_exercise, exercised = -quote_change, True
        else:
            trace = n.rpc("debug_traceTransaction", tx["transactionHash"], {"tracer": "callTracer",
                                                                           "tracerConfig": {"onlyTopCall": True}})
            failure = trace["output"]
            check(failure == cast("sig", "BaseBelowMin()") and wallet(holder) == before and not tx["logs"],
                  "Expected the unfilled order to revert at its minimum")
    if not exercised:
        n.timestamp = start + 86400 - 1
        record("close", n.send(admin, hook, "close(uint256)", 1))
    receipt = words(n.call(holder, hook, "receipt(uint256)", 1))
    claim, bought, strike = receipt[9], receipt[11], receipt[12]
    writer_before = wallet(writer)
    record("writerRedeem", n.send(writer, hook, "redeem(uint256)", 1))
    hook_out = difference(wallet(writer), writer_before)
    if ordinary:
        record("writerRemovePlain", position(writer, hooked, 200, 690, -ordinary))
    combined_out = difference(wallet(writer), writer_before)
    plain_before = wallet(control)
    record("controlRemove", position(control, plain, 200, 690, -total_liquidity))
    plain_out = difference(wallet(control), plain_before)
    ordinary_out = difference(combined_out, hook_out)
    fee_base, fee_quote = receipt[15:17]
    base_principal, quote_principal = principal(sale, price)
    check(receipt[13] == base_principal + fee_base - bought and receipt[14] == quote_principal + fee_quote + strike - claim,
          "Series receipt differs from principal, fees and exercise")
    ordinary_fees = difference(ordinary_out, principal(ordinary, price))
    relative = difference(combined_out, plain_out)
    rounding = difference(relative, [-bought, premium + strike - claim])
    check(min(ordinary_fees) >= 0 and max(abs(v) for v in rounding) <= 3, "Unexpected fee or split-position rounding")
    lifecycle = buyer_start[1] - wallet(holder)[1]
    check(lifecycle == premium + strike - claim, "Buyer wallet debit does not reconcile")

    return dict(divisor=divisor, path=path, saleLiquidity=sale, ordinaryLiquidity=ordinary, auctionStart=start,
                bidTimestamp=bid_time, expiry=start+86400, firstSwap=first_move, lastSwap=last_move,
                hookBaseDeposited=hook_deposit[0], ordinaryBaseDeposited=writer_deposit[0]-hook_deposit[0],
                combinedBaseDeposited=writer_deposit[0], plainBaseDeposited=control_deposit[0],
                remainingBase=remaining, premium=premium, availableClaim=available_claim, actualClaim=claim, bought=bought,
                strike=strike, exerciseNetQuote=net_exercise, buyerLifecycleQuote=lifecycle, exactOutputSpotQuote=-spot_delta[1],
                hookFees=[fee_base, fee_quote], ordinaryFees=ordinary_fees, plainFees=difference(plain_out, principal(total_liquidity, price)),
                hookWithdrawal=hook_out, ordinaryWithdrawal=ordinary_out, writerCombined=combined_out, plainWithdrawal=plain_out,
                writerMinusPlain=relative, closingRounding=rounding, seriesStatus=receipt[0], revertData=failure, transactions=transactions)


def main():
    subprocess.run(["forge", "build", "--quiet", "--offline"], cwd=ROOT, env={**os.environ, "FOUNDRY_PROFILE": "default"}, check=True)
    rows = []
    for divisor in (1, 6, 2):
        for path in PATHS:
            with fresh_node() as node:
                row = run_case(node, divisor, path)
            if divisor != 1:
                reference = next(r for r in rows if r["divisor"] == 1 and r["path"] == path)
                for key in ("firstSwap", "lastSwap", "auctionStart", "bidTimestamp", "expiry", "plainBaseDeposited",
                            "plainWithdrawal", "plainFees", "exactOutputSpotQuote"):
                    check(row[key] == reference[key], f"Scenario control differs in {key}")
            rows.append(row)
    reference = json.loads((ROOT / "demo/rangecall/example-receipt.json").read_text())
    full = rows[0]
    check(full["transactions"]["exercise"]["hash"] == reference["exerciseTx"] and
          full["writerCombined"] == reference["lpRedeemable"] and
          full["buyerLifecycleQuote"] == reference["buyerComparison"]["premiumIncludedRangeQuotePaid"],
          "Whole-right row differs from the published signed demo")
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
