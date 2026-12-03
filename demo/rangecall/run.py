#!/usr/bin/env python3
"""Compare a mined RangeCall exercise with a same-block spot purchase and a matched plain LP exit."""
import argparse
from contextlib import contextmanager
from decimal import Decimal, getcontext
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
UNIT, Q96 = 10**18, 2**96
ZERO, ZERO_WORD = "0x" + "00" * 20, "0x" + "00" * 32
FACTORY = "0x4e59b44847b379578588920ca78fbf26c0b4956c"
KEY = "(address,address,uint24,int24,address)"
MODIFY = f"modifyLiquidity({KEY},(int24,int24,int256,bytes32),bytes)"
SWAP = f"swap({KEY},(bool,int256,uint160),(bool,bool),bytes)"
MAX = 2**256 - 1
GENESIS = 1800000000
MAX_SQRT_PRICE_MINUS_ONE = 1461446703485210103287273052203988822378723970341


def cast(*args):
    return subprocess.check_output(["cast", *map(str, args)], cwd=ROOT, text=True).strip()


def calldata(signature, *args):
    return cast("calldata", signature, *args)


def words(raw):
    data = bytes.fromhex(raw.removeprefix("0x"))
    if len(data) % 32:
        raise ValueError("Invalid ABI word length")
    return [int.from_bytes(data[i:i + 32], "big") for i in range(0, len(data), 32)]


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


class Node:
    def __init__(self, path):
        self.path = str(path)
        self.timestamp = GENESIS

    def rpc(self, method, *params):
        payload = json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=list(params))).encode()
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(20)
            sock.connect(self.path)
            sock.sendall(payload + b"\n")
            data = bytearray()
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    raise RuntimeError(f"{method} received an empty response")
                data.extend(chunk)
                try:
                    reply = json.loads(data)
                    break
                except json.JSONDecodeError:
                    continue
        if "error" in reply:
            raise RuntimeError(f"{method}: {reply['error']}")
        return reply["result"]

    def tx(self, sender, data, to=None, expected_status=1):
        self.timestamp += 1
        self.rpc("evm_setNextBlockTimestamp", self.timestamp)
        tx = {"from": sender, "data": data, "gas": hex(20_000_000), "gasPrice": hex(10**9)}
        if to is not None:
            tx["to"] = to
        txid = self.rpc("eth_sendTransaction", tx)
        for _ in range(100):
            receipt = self.rpc("eth_getTransactionReceipt", txid)
            if receipt:
                break
            time.sleep(0.02)
        check(receipt is not None, f"Missing mined receipt: {txid}")
        check(int(receipt["status"], 16) == expected_status,
              f"Transaction {txid} has status {receipt['status']}, expected {expected_status}")
        return receipt

    def call(self, sender, to, signature, *args):
        tx = {"from": sender, "to": to, "data": calldata(signature, *args)}
        return self.rpc("eth_call", tx, "latest")

    def send(self, sender, to, signature, *args):
        return self.tx(sender, calldata(signature, *args), to)


@contextmanager
def fresh_node():
    with tempfile.TemporaryDirectory(prefix="range-demo-", dir="/tmp") as folder:
        path = Path(folder) / "node.ipc"
        proc = subprocess.Popen(
            ["anvil", "--port", "0", "--host", "127.0.0.1", "--ipc", str(path), "--chain-id", "31337",
             "--hardfork", "cancun", "--timestamp", str(GENESIS), "--quiet"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            for _ in range(100):
                if proc.poll() is not None:
                    raise RuntimeError("Could not start Anvil")
                if path.exists():
                    break
                time.sleep(0.05)
            else:
                raise RuntimeError("Anvil IPC socket did not become available")
            yield Node(path)
        finally:
            proc.terminate()
            proc.wait(timeout=10)


def initcode(name, signature, *args):
    artifact = ROOT / "out/all" / (name + ".sol") / (name + ".json")
    creation = json.loads(artifact.read_text())["bytecode"]["object"]
    return creation + cast("abi-encode", "ctor(" + signature + ")", *args)[2:]


def exercise_demo(n, present=False):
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
    mined = cast("create2", "--no-random", "--threads", 1, "--deployer", FACTORY,
                 "--ends-with", "2040", "--init-code-hash", cast("keccak", code))
    hook = re.search(r"Address:\s*(0x[0-9a-fA-F]{40})", mined).group(1)
    salt = re.search(r"Salt:\s*(0x[0-9a-fA-F]{64})", mined).group(1)
    check(n.rpc("eth_getCode", FACTORY, "latest") != "0x", "Local CREATE2 factory is missing")
    hook_deploy = n.tx(admin, salt + code[2:], FACTORY)
    runtime = n.rpc("eth_getCode", hook, "latest")
    check(0 < (len(runtime) - 2) // 2 <= 24_576, "Invalid deployed hook")
    key = f"({base},{quote},500,10,{hook})"
    twin = f"({base},{quote},500,10,{ZERO})"
    n.send(admin, manager, f"initialize({KEY},uint160)", twin, Q96)

    def balances(account):
        return [words(n.call(account, token, "balanceOf(address)", account))[0] for token in (base, quote)]

    for token in (base, quote):
        for who, spender in ((admin, router), (trader, swaps), (control, router), (writer, hook), (holder, hook)):
            if who in (admin, trader):
                funding = 10**9
            elif token == base and who in (control, writer):
                funding = 2_000
            elif token == quote and who == holder:
                funding = 250
            else:
                continue
            n.send(admin, token, "mint(address,uint256)", who, funding * UNIT)
            approval = n.send(who, token, "approve(address,uint256)", spender, MAX)
            if who == holder:
                hook_approval = approval
    # Each alternative needs one ERC-20 allowance. Both are in place before the decision block.
    spot_approval = n.send(holder, quote, "approve(address,uint256)", swaps, MAX)

    def position(owner, pool, lo, hi, liquidity):
        return n.send(owner, router, MODIFY, pool, f"({lo},{hi},{liquidity},{ZERO_WORD})", "0x")

    liquidity = 50_000 * UNIT
    for pool in (key, twin):
        position(admin, pool, -6000, 6000, 10 * liquidity)
    start = n.timestamp + 3_600
    n.send(admin, hook, "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)",
           200, 690, start, start + 3600, start + 86400, 20, 10_000 * UNIT)
    lp_start = balances(writer)
    control_start = balances(control)
    n.send(writer, hook, "deposit(uint256,uint128,uint256)", 1, liquidity, MAX)
    position(control, twin, 200, 690, liquidity)
    deposit = lp_start[0] - balances(writer)[0]
    check(deposit == control_start[0] - balances(control)[0], "Initial base deposits diverged")
    check(lp_start[1] == balances(writer)[1] and control_start[1] == balances(control)[1], "Unexpected quote deposit")

    n.timestamp = start + 1800 - 1
    buyer_start = balances(holder)
    bid = n.send(holder, hook, "bid(uint256,uint256,address)", 1, MAX, holder)
    premium = buyer_start[1] - balances(holder)[1]

    target = Q96 * 102 // 100
    swap_topic = cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
    def advance(pool):
        tx = n.send(trader, swaps, SWAP, pool, f"(false,{-10**26},{target})", "(false,false)", "0x")
        log = next(e for e in tx["logs"] if e["topics"][0] == swap_topic and e["address"].lower() == manager.lower())
        return tx["transactionHash"], words(log["data"])
    hooked_swap, spot = advance(key)
    plain_swap, plain_spot = advance(twin)
    check(spot == plain_spot and spot[2] == target, "Swap paths, liquidity or final prices diverged")

    amount, minimum = 100 * UNIT, 100 * UNIT
    lens_result = n.call(holder, lens, "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)",
                         hook, 1, amount, minimum, 0, "0x")
    values = words(lens_result)
    # ExerciseQuote has seven static words; the next is the ABI offset to the executable bytes.
    encoded = bytes.fromhex(lens_result[2:])
    offset = values[7]
    length = int.from_bytes(encoded[offset:offset + 32], "big")
    call = "0x" + encoded[offset + 32:offset + 32 + length].hex()
    check(values[0] == amount and values[5:7] == [values[1], values[2]], "Unexpected guarded lens quote")

    before, lp_before = balances(holder), balances(writer)
    claimable_premium = words(n.call(writer, hook, "claimPremium(uint256)", 1))[0]
    check(claimable_premium == premium, "The sole LP must be entitled to the whole auction premium")
    # Mine the immediate spot alternative, then return to its exact parent block for the guarded exercise.
    parent = n.rpc("eth_getBlockByNumber", "latest", False)
    saved_timestamp = n.timestamp
    saved_nonces = {account: n.rpc("eth_getTransactionCount", account, "latest") for account in (holder, trader)}
    snapshot = n.rpc("evm_snapshot")
    spot_call = calldata(SWAP, twin, f"(false,{amount},{MAX_SQRT_PRICE_MINUS_ONE})", "(false,false)", "0x")
    spot_tx = n.tx(holder, spot_call, swaps)
    spot_signed = n.rpc("eth_getTransactionByHash", spot_tx["transactionHash"])
    check(spot_signed["from"].lower() == holder.lower() and spot_signed["to"].lower() == swaps.lower() and
          spot_signed["input"] == spot_call and all(int(spot_signed[k], 16) for k in ("r", "s")),
          "Spot signature, signer or calldata mismatch")
    spot_after = balances(holder)
    spot_cost = before[1] - spot_after[1]
    check(spot_after[0] - before[0] == amount and spot_cost > 0, "Spot did not deliver exactly the requested base")
    spot_log = next(e for e in spot_tx["logs"] if e["topics"][0] == swap_topic and e["address"].lower() == manager.lower())
    swap_amounts = words(spot_log["data"])
    check(swap_amounts[0] == amount and swap_amounts[1] == 2**256 - spot_cost, "Spot event and wallet differ")
    check(swap_amounts[2] > target and swap_amounts[5] == 500, "Expected the matched spot price impact and fee")
    spot_block = n.rpc("eth_getBlockByHash", spot_tx["blockHash"], False)
    check(spot_block["parentHash"] == parent["hash"], "Incorrect spot comparison parent")
    def restore_parent(branch):
        check(n.rpc("evm_revert", branch), "Could not restore comparison branch")
        n.timestamp = saved_timestamp
        n.rpc("anvil_setNextBlockBaseFeePerGas", spot_block["baseFeePerGas"])
        check(all(n.rpc("eth_getTransactionCount", account, "latest") == nonce for account, nonce in saved_nonces.items()),
              "Restored holder or trader nonce differs from the parent")
        check(n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent["hash"] and balances(holder) == before,
              "Restored branch does not match the pre-exercise state")

    restore_parent(snapshot)
    # An existing holder can preserve the cash claim by taking it separately, then buying the base on spot.
    holder_snapshot = n.rpc("evm_snapshot")
    cash_only = n.send(holder, hook, "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)",
                       1, 0, 0, values[1], 0, "0x")
    cash_after = balances(holder)
    check(cash_after == [before[0], before[1] + values[1]], "Cash-only exercise did not deliver the identical claim")
    cash_block = n.rpc("eth_getBlockByHash", cash_only["blockHash"], False)
    check(cash_block["parentHash"] == parent["hash"] and cash_block["timestamp"] == spot_block["timestamp"] and
          cash_block["baseFeePerGas"] == spot_block["baseFeePerGas"],
          "Cash-only exercise did not start at the matched decision block")
    holder_spot = n.tx(holder, spot_call, swaps)
    holder_end = balances(holder)
    check(holder_end == [before[0] + amount, cash_after[1] - spot_cost], "Spot fill after cash-only exercise changed")
    check(words(n.call(holder, hook, "balanceOf(address,uint256)", holder, 1))[0] == 0,
          "Cash-only exercise must consume the right")
    restore_parent(holder_snapshot)
    # The same signed exercise can also reach a later block where another trader has used some inventory.
    stale_snapshot = n.rpc("evm_snapshot")
    remaining_at_quote = words(n.call(holder, hook, "quote(uint256)", 1))[2]
    # Tick +690 has sqrt price ceil(1.0001^345 * 2^96). For currency0 base the remaining
    # principal is floor(L * 2^96 * (upper - price) / (upper * price)). Find the first
    # representable price that leaves less than the requested minimum.
    numerator, denominator = Q96 * 10001**345, 10000**345
    upper = (numerator + denominator - 1) // denominator
    liquidity_x96 = liquidity * Q96
    stale_target = liquidity_x96 * upper // (liquidity_x96 + minimum * upper) + 1
    competing_swap = n.send(trader, swaps, SWAP, key, f"(false,{-10**26},{stale_target})", "(false,false)", "0x")
    moved = next(log for log in competing_swap["logs"] if log["address"].lower() == manager.lower()
                 and log["topics"][0] == swap_topic)
    move_delta = words(moved["data"])
    check(move_delta[0] > 0 and move_delta[2] == stale_target and move_delta[4] < 690,
          "The intervening swap must buy base without reaching the cap")

    def live_state():
        return dict(holderWallet=balances(holder), writerWallet=balances(writer),
                    phase=words(n.call(holder, hook, "phase(uint256)", 1))[0],
                    holderRight=words(n.call(holder, hook, "balanceOf(address,uint256)", holder, 1))[0],
                    writerSharesAndPremiumClaimed=words(n.call(writer, hook, "sharesOf(uint256,address)", 1, writer)),
                    writerClaimablePremium=words(n.call(writer, hook, "claimPremium(uint256)", 1))[0],
                    seriesReceipt=words(n.call(holder, hook, "receipt(uint256)", 1)),
                    liveQuote=words(n.call(holder, hook, "quote(uint256)", 1)))

    pre_failure = live_state()
    _, new_claim, remaining, new_strike_for_all, _ = pre_failure["liveQuote"]
    check(pre_failure["phase"] == 4 and pre_failure["holderRight"] == 1 and
          remaining == minimum - 1 and minimum <= remaining_at_quote, "The live range must miss the minimum by one wei")
    check(new_claim >= values[5] and new_strike_for_all <= values[6], "A cash guard would fail before the base guard")
    native_before = int(n.rpc("eth_getBalance", holder, "latest"), 16)
    failed = n.tx(holder, call, hook, expected_status=0)
    failed_block = n.rpc("eth_getBlockByHash", failed["blockHash"], False)
    check(failed_block["parentHash"] == competing_swap["blockHash"], "Expected the failed exercise immediately after the swap")
    signed_failed = n.rpc("eth_getTransactionByHash", failed["transactionHash"])
    trace = n.rpc("debug_traceTransaction", failed["transactionHash"], {"tracer": "callTracer",
                                                                     "tracerConfig": {"onlyTopCall": True}})
    error_selector = cast("sig", "BaseBelowMin()")
    check(trace.get("output") == error_selector and failed["logs"] == [], "Unexpected failure reason or event logs")
    check(live_state() == pre_failure, "The failed exercise changed wallets, the right, the range or LP entitlements")
    native_after = int(n.rpc("eth_getBalance", holder, "latest"), 16)
    gas_cost = int(failed["gasUsed"], 16) * int(failed["effectiveGasPrice"], 16)
    check(native_before - native_after == gas_cost, "Failed exercise native currency debit differs from receipt")
    stale_control = dict(commonParentBlockHash=parent["hash"], interveningSwapTx=competing_swap["transactionHash"],
                         interveningSwapBlockHash=competing_swap["blockHash"], postSwapSqrtPriceX96=move_delta[2],
                         postSwapTick=move_delta[4], requestedMinimumBase=minimum, originalBaseAvailable=remaining_at_quote,
                         remainingBase=remaining, originalMinClaim=values[5], originalMaxStrike=values[6],
                         claimAfterSwap=new_claim, strikeForRemainingBase=new_strike_for_all, failedReceipt=failed,
                         revertError="BaseBelowMin()", revertData=error_selector, identicalStateBeforeAndAfter=pre_failure,
                         holderNativeBeforeWei=native_before, holderNativeAfterWei=native_after, gasCostWei=gas_cost)
    restore_parent(stale_snapshot)
    if present:
        price = Decimal(target) ** 2 / Q96 ** 2
        print(f"Auction paid: {Decimal(premium)/UNIT:.6f} QUOTE. Pool price: {price:.4f} QUOTE/BASE.", flush=True)
        print(f"Spot bought 100 BASE for {Decimal(spot_cost)/UNIT:.6f} QUOTE on the comparison branch.", flush=True)
        print(f"Guarded exercise will buy 100 BASE for {Decimal(values[2]-values[1])/UNIT:.6f} QUOTE now.", flush=True)
        input("Press Enter to sign and mine the guarded exercise on the local chain. ")
    exercise = n.tx(holder, call, hook)
    signed = n.rpc("eth_getTransactionByHash", exercise["transactionHash"])
    check(signed["from"].lower() == holder.lower() and signed["to"].lower() == hook.lower() and
          signed["input"] == call and all(int(signed[k], 16) != 0 for k in ("r", "s")),
          "Exercise signature, signer or calldata mismatch")
    check(signed_failed["hash"] == signed["hash"] and signed_failed["input"] == call and
          failed["blockHash"] != exercise["blockHash"], "Expected the identical signed exercise on two different branches")
    ex_block = n.rpc("eth_getBlockByHash", exercise["blockHash"], False)
    check(ex_block["parentHash"] == parent["hash"] and ex_block["timestamp"] == spot_block["timestamp"] and
          ex_block["baseFeePerGas"] == spot_block["baseFeePerGas"] and signed["nonce"] == spot_signed["nonce"],
          "The alternative purchases must start from the same block and execute at the same timestamp")
    after, lp_after = balances(holder), balances(writer)
    ex_topic = cast("keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)")
    event = next(e for e in exercise["logs"] if e["address"].lower() == hook.lower() and e["topics"][0] == ex_topic)
    bought, strike, claim, close_price = words(event["data"])
    check(int(event["topics"][1],16) == 1 and int(event["topics"][2],16) == int(holder,16), "Unexpected series or holder")
    check((bought, strike, claim, close_price) == (amount, values[2], values[1], target), "Exercise event disagrees with quote")
    check(after == [before[0] + bought, before[1] + claim - strike], "Holder settlement mismatch")
    check(lp_after == lp_before, "The LP's wallet changed before redemption")
    redeemable = words(n.call(writer, hook, "redeem(uint256)", 1))
    redeem = n.send(writer, hook, "redeem(uint256)", 1)
    lp_final = balances(writer)
    check(lp_final == [lp_after[i] + redeemable[i] for i in range(2)], "LP redemption mismatch")
    plain_before = balances(control)
    unwind = position(control, twin, 200, 690, -liquidity)
    plain_end = balances(control)
    plain = [plain_end[i] - plain_before[i] for i in range(2)]
    check(redeemable == [plain[0] - bought, plain[1] + premium + strike - claim], "Matched LP economics diverged")

    range_cost = premium + strike - claim
    check(range_cost == buyer_start[1] - after[1], "Premium-inclusive RangeCall cost does not match wallet")
    edge = spot_cost - range_cost
    holder_option_cost = before[1] - holder_end[1]
    physical_saving = holder_option_cost - (strike - claim)
    check(physical_saving == spot_cost - strike, "Existing-holder comparison did not preserve the same cash claim")
    holder_control = dict(cashOnlyReceipt=cash_only, spotAfterCashOnlyReceipt=holder_spot,
                          cashClaim=values[1], cashOnlyThenSpotNetQuotePaid=holder_option_cost,
                          physicalExerciseNetQuotePaid=strike-claim, extraQuoteForCashOnlyThenSpot=physical_saving,
                          walletAfterCashOnly=cash_after, walletAfterSpot=holder_end,
                          gasUsedCashOnly=int(cash_only["gasUsed"], 16), gasUsedSpot=int(holder_spot["gasUsed"], 16))
    gas = {name: int(receipt["gasUsed"], 16) for name, receipt in (
        ("approveHook", hook_approval), ("bid", bid), ("exercise", exercise),
        ("approveSpotRouter", spot_approval), ("spotSwap", spot_tx))}
    route_gas = gas["bid"] + gas["exercise"]
    gas_deltas = {
        "allowancesAlreadySet": route_gas - gas["spotSwap"],
        "oneNewAllowancePerRoute": route_gas + gas["approveHook"] - gas["spotSwap"] - gas["approveSpotRouter"],
    }
    thresholds = {}
    illustrative_difference = {}
    for case, extra_gas in gas_deltas.items():
        # One gwei times 3,000 quote per native token, expressed in 18-decimal quote units.
        illustrative_difference[case] = edge - extra_gas * 10**9 * 3000
        if extra_gas > 0 and edge > 0:
            quote_per_gas = Decimal(edge) / UNIT / extra_gas
            thresholds[case] = dict(quotePerGas=str(quote_per_gas),
                                    gweiAt3000QuotePerNative=str(quote_per_gas * 10**9 / 3000),
                                    quotePerNativeAt1Gwei=str(quote_per_gas * 10**9))
    comparison = dict(parentBlockHash=parent["hash"], executionTimestamp=int(ex_block["timestamp"], 16),
                      spotBlockHash=spot_tx["blockHash"], exerciseBlockHash=exercise["blockHash"],
                      baseBoughtOnBothRoutes=amount, spotQuotePaid=spot_cost, premiumIncludedRangeQuotePaid=range_cost,
                      extraSpotQuoteBeforeGas=edge, spotWalletBefore=before, spotWalletAfter=spot_after,
                      preTradeSqrtPriceX96=target, spotPostSwapSqrtPriceX96=swap_amounts[2], poolFeePips=swap_amounts[5],
                      markValueAtPreTradePriceRoundedDown=amount * target**2 // Q96**2,
                      spotReceipt=spot_tx, spotSignedTransaction=spot_signed, bidReceipt=bid,
                      approvalReceipts={"hook": hook_approval, "spotRouter": spot_approval},
                      existingHolderComparison=holder_control,
                      gasUsed=gas, additionalRangeGas=gas_deltas, breakEven=thresholds,
                      spotMinusRangeQuoteAt1GweiAnd3000QuotePerNative=illustrative_difference)
    return dict(chainId=31337, buyerComparison=comparison, staleFillControl=stale_control, tokenDecimals=18, baseToken=base, quoteToken=quote,
                hook=hook, deployTx=hook_deploy["transactionHash"], poolManager=manager, quoteLens=lens,
                roles=dict(holder=holder, lp=writer, plainLP=control),
                range=dict(lowerTick=200, upperTick=690, liquidity=liquidity, baseDeposited=deposit),
                bidTx=bid["transactionHash"], premium=premium, lpClaimablePremiumBefore=claimable_premium,
                hookSwapTx=hooked_swap, plainSwapTx=plain_swap,
                finalSqrtPriceX96=target, block=int(exercise["blockNumber"],16), exerciseTx=exercise["transactionHash"],
                receiptStatus=int(exercise["status"],16), gasUsed=int(exercise["gasUsed"],16),
                transactionReceipt=exercise, signedExercise=signed,
                minimumBase=minimum, bought=bought, strike=strike, cashClaim=claim,
                holderWalletBefore=before, holderWalletAfter=after,
                lpWalletBefore=lp_before, lpWalletAfter=lp_after, lpRedeemable=redeemable, lpWalletAfterRedemption=lp_final,
                plainWalletBeforeWithdrawal=plain_before, plainWalletAfterWithdrawal=plain_end, plainWithdrawal=plain,
                redemptionTx=redeem["transactionHash"], plainWithdrawalTx=unwind["transactionHash"])


def show(r):
    getcontext().prec = 65
    def units(v):
        return format(Decimal(v) / UNIT, "f")
    def pair(v):
        return f"{units(v[0])} base, {units(v[1])} quote"
    print(f"RangeCall | isolated Anvil chain {r['chainId']} | exercise block {r['block']}")
    print(f"Transaction {r['exerciseTx']} | status {r['receiptStatus']} | gas {r['gasUsed']:,}")
    print(f"Holder bought {units(r['bought'])} base (minimum {units(r['minimumBase'])}). "
          f"Gross strike {units(r['strike'])} quote, cash claim {units(r['cashClaim'])} quote.")
    print(f"Holder wallet before  {pair(r['holderWalletBefore'])}\nHolder wallet after   {pair(r['holderWalletAfter'])}")
    c = r["buyerComparison"]
    g = c["gasUsed"]
    print(f"Buyer cost for the same 100 base: spot {units(c['spotQuotePaid'])} quote incl. fee and impact; "
          f"RangeCall {units(c['premiumIncludedRangeQuotePaid'])} quote incl. the earlier premium.")
    print(f"Spot minus RangeCall before gas: {units(c['extraSpotQuoteBeforeGas'])} quote.")
    print(f"Measured gas: bid {g['bid']:,} + exercise {g['exercise']:,}; spot swap {g['spotSwap']:,}. "
          f"First approval: hook {g['approveHook']:,}, spot router {g['approveSpotRouter']:,}.")
    for case, description in (("allowancesAlreadySet", "Existing allowances"), ("oneNewAllowancePerRoute", "First use")):
        extra_gas = c["additionalRangeGas"][case]
        example = c["spotMinusRangeQuoteAt1GweiAnd3000QuotePerNative"][case]
        print(f"{description}: RangeCall uses {extra_gas:,} additional gas. "
              f"At 1 gwei and 3,000 quote/native, spot minus RangeCall is {units(example)} quote all-in.")
        if case in c["breakEven"]:
            threshold = c["breakEven"][case]
            print(f"  Break-even {Decimal(threshold['gweiAt3000QuotePerNative']):.4f} gwei at 3,000 quote/native, "
                  f"or {Decimal(threshold['quotePerNativeAt1Gwei']):.2f} quote/native at 1 gwei.")
    h = c["existingHolderComparison"]
    print(f"Already own the right? Cash-only exercise plus 100 base on spot costs {units(h['cashOnlyThenSpotNetQuotePaid'])} "
          f"quote net; physical exercise costs {units(h['physicalExerciseNetQuotePaid'])} quote net. "
          f"Same claim, physical delivery saves {units(h['extraQuoteForCashOnlyThenSpot'])} quote before gas.")
    print(f"Cash-only exercise uses {h['gasUsedCashOnly']:,} gas plus {h['gasUsedSpot']:,} gas for the spot purchase.")
    print(f"LP wallet before      {pair(r['lpWalletBefore'])}\nLP wallet after       {pair(r['lpWalletAfter'])}")
    print(f"LP premium claimable before exercise: {units(r['lpClaimablePremiumBefore'])} quote.")
    print(f"LP proceeds redeemed  {pair(r['lpRedeemable'])}, including the premium.")
    print(f"Plain LP withdrew     {pair(r['plainWithdrawal'])} from the matched hookless range.")
    print(f"Identical initial deposit: {units(r['range']['baseDeposited'])} base per LP.")
    diff = [r['lpRedeemable'][i] - r['plainWithdrawal'][i] for i in range(2)]
    print(f"RangeCall LP minus plain LP: {pair(diff)}.")
    price = Decimal(r["finalSqrtPriceX96"]) ** 2 / Q96 ** 2
    value = (Decimal(diff[1]) + Decimal(diff[0]) * price) / UNIT
    print(f"At the demo closing price of {price:.4f} quote/base, the difference is {value:.6f} quote.")


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--json", action="store_true", help="print receipts, balances and transaction IDs in raw units")
    args.add_argument("--present", action="store_true", help="wait for Enter immediately before signing the local exercise")
    options = args.parse_args()
    if options.present and options.json:
        args.error("--present is interactive; use --json separately for machine-readable output")
    # Include the real core test routers and mock tokens supplied by the project's existing vendored dependencies.
    subprocess.run(["forge", "build", "--offline", "--quiet"], cwd=ROOT, env={**os.environ, "FOUNDRY_PROFILE": "default"},
                   check=True, stdout=subprocess.DEVNULL)
    with fresh_node() as node:
        result = exercise_demo(node, present=options.present)
    if options.json:
        print(json.dumps(result, indent=2))
    else:
        show(result)


if __name__ == "__main__":
    main()
