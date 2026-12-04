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
POOLS_SLOT = 6
POSITIONS_OFFSET = 6
UINT128_MASK = 2**128 - 1
WORD_MASK = 2**256 - 1
# The last argument is floorBps; 0 keeps a series without an escrowed floor.
HOOK_CONSTRUCTOR = "address,address,address,uint24,int24,uint160,bool,address,uint256,uint16"
LENS_RECEIPT = "receipt(address,uint256)"
SERIES_SLOTS = "seriesSlots(uint256)"
RECEIPT_WORDS = 22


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


def _bits(value, offset, width):
    return (value >> offset) & ((1 << width) - 1)


def _int24_word(value):
    return (value - (1 << 24) if value >> 23 else value) & WORD_MASK


def receipt_from_slots(slots, base_is_currency0=None):
    """Decode the hook's seriesSlots(id) into the 22 ABI words of RangeCallExerciseLens.receipt(hook, id).

    Mirrors RangeCallReceipts.read. base_is_currency0 is a bool or a zero-argument callable; it is only
    needed, and a callable is only invoked, when the series bought base (lpVsPlain prices that base).
    """
    if len(slots) != 14:
        raise ValueError("Expected the 14 raw series slots")
    s0, s1, s2 = slots[:3]
    bought, strike, premium, claim_funded = slots[6], slots[7], slots[4], slots[5]
    value = 0
    if bought:
        base0 = base_is_currency0() if callable(base_is_currency0) else base_is_currency0
        if base0 is None:
            raise ValueError("baseIsCurrency0 is needed to value bought base")
        price = _bits(slots[12], 0, 160)
        value = bought * price // Q96 * price // Q96 if base0 else bought * Q96 // price * Q96 // price
    return [
        _bits(s1, 96, 8),  # status
        _bits(s0, 0, 160),  # curator
        _int24_word(_bits(s0, 160, 24)),  # tickLower
        _int24_word(_bits(s0, 184, 24)),  # tickUpper
        _bits(s1, 40, 40),  # expiry
        _bits(s2, 0, 128),  # liquidity
        s2 >> 128,  # base0
        slots[3],  # notionalQuote
        premium,
        claim_funded,
        int(_bits(s1, 104, 8) != 0),  # claimPaid
        bought,
        strike,
        _bits(slots[8], 0, 128),  # lpBase
        slots[9],  # lpQuote
        _bits(slots[10], 0, 128),  # feeBase
        slots[10] >> 128,  # feeQuote
        _bits(slots[12], 0, 160),  # closeSqrtPriceX96
        _bits(slots[12], 160, 40),  # closedAt
        (premium - claim_funded - (value - strike)) & WORD_MASK,  # lpVsPlain
        _bits(slots[13], 0, 128),  # escrow
        _bits(slots[13], 128, 128),  # floorLiquidity
    ]


def read_receipt(read, hook, series):
    """Read a series receipt off a hook without a lens. read(to, signature, *args) returns ABI words."""
    return receipt_from_slots(read(hook, SERIES_SLOTS, series), lambda: read(hook, "baseIsCurrency0()") == [1])


def slots_from_receipt(receipt, unpaid_base=0, unpaid_quote=0):
    """Pack receipt words back into raw series slots, for offline mocks. Fields a receipt omits are zero."""
    if len(receipt) != RECEIPT_WORDS:
        raise ValueError("Expected a 22-word receipt")
    tick = [w & ((1 << 24) - 1) for w in receipt[2:4]]
    return [
        receipt[1] | tick[0] << 160 | tick[1] << 184,
        receipt[4] << 40 | receipt[0] << 96 | receipt[10] << 104,
        receipt[5] | receipt[6] << 128,
        *receipt[7:10],
        *receipt[11:13],
        receipt[13] | unpaid_base << 128,
        receipt[14],
        receipt[15] | receipt[16] << 128,
        unpaid_quote,
        receipt[17] | receipt[18] << 160,
        receipt[20] | receipt[21] << 128,
    ]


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
    artifact = ROOT / (os.environ.get("FOUNDRY_OUT") or "out/all") / (name + ".sol") / (name + ".json")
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
    code = initcode("RangeCallHook", HOOK_CONSTRUCTOR, manager, base, quote, 500, 10, Q96, "true", admin, 10**6, 0)
    mined = cast("create2", "--no-random", "--threads", 1, "--deployer", FACTORY,
                 "--ends-with", "2040", "--init-code-hash", cast("keccak", code))
    hook = re.search(r"Address:\s*(0x[0-9a-fA-F]{40})", mined).group(1)
    salt = re.search(r"Salt:\s*(0x[0-9a-fA-F]{64})", mined).group(1)
    check(n.rpc("eth_getCode", FACTORY, "latest") != "0x", "Local CREATE2 factory is missing")
    hook_deploy = n.tx(admin, salt + code[2:], FACTORY)
    runtime = n.rpc("eth_getCode", hook, "latest")
    runtime_bytes = len(bytes.fromhex(runtime[2:]))
    initcode_bytes = len(bytes.fromhex(code[2:]))
    check(0 < runtime_bytes <= 24_576 and initcode_bytes <= 49_152, "Invalid deployed hook size")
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
    deposit_tx = n.send(writer, hook, "deposit(uint256,uint128,uint256)", 1, liquidity, MAX)
    position(control, twin, 200, 690, liquidity)
    deposit = lp_start[0] - balances(writer)[0]
    check(deposit == control_start[0] - balances(control)[0], "Initial base deposits diverged")
    check(lp_start[1] == balances(writer)[1] and control_start[1] == balances(control)[1], "Unexpected quote deposit")

    # Match v4 Position.calculatePositionKey and StateLibrary.getPositionLiquidity on the pinned core.
    pool_id = cast("keccak", cast("abi-encode", f"pool({KEY})", key))
    position_id = cast("keccak", cast("abi-encode", "--packed", "position(address,int24,int24,bytes32)",
                                      hook, 200, 690, f"0x{1:064x}"))
    pool_slot = int(cast("index", "bytes32", pool_id, POOLS_SLOT), 16)
    position_slot = cast("index", "bytes32", position_id, pool_slot + POSITIONS_OFFSET)

    def range_liquidity():
        return words(n.call(writer, manager, "extsload(bytes32)", position_slot))[0] & UINT128_MASK

    amount, minimum = 100 * UNIT, 100 * UNIT
    target = Q96 * 102 // 100
    swap_topic = cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
    spot_call = calldata(SWAP, twin, f"(false,{amount},{MAX_SQRT_PRICE_MINUS_ONE})", "(false,false)", "0x")

    def swap_amounts(receipt):
        log = next(e for e in receipt["logs"] if e["topics"][0] == swap_topic and e["address"].lower() == manager.lower())
        return words(log["data"])

    def advance(pool):
        tx = n.send(trader, swaps, SWAP, pool, f"(false,{-10**26},{target})", "(false,false)", "0x")
        return tx["transactionHash"], swap_amounts(tx)

    def holder_right():
        return words(n.call(holder, hook, "balanceOf(address,uint256)", holder, 1))[0]

    # Branch before the auction decision. An empty block occupies the bid's time on the no-bid route.
    pre_bid = n.rpc("eth_getBlockByNumber", "latest", False)
    pre_bid_nonce = n.rpc("eth_getTransactionCount", holder, "latest")
    buyer_start = balances(holder)

    def restore_pre_bid(snapshot):
        check(n.rpc("evm_revert", snapshot) and
              n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == pre_bid["hash"] and
              n.rpc("eth_getTransactionCount", holder, "latest") == pre_bid_nonce and
              balances(holder) == buyer_start and holder_right() == 0,
              "Could not restore the shared pre-bid portfolio")

    # A buyer with a known obligation and cash on hand can buy the entire amount at bid time.
    early_snapshot = n.rpc("evm_snapshot")
    n.timestamp = start + 1800 - 1
    early_tx = n.tx(holder, spot_call, swaps)
    early_block = n.rpc("eth_getBlockByHash", early_tx["blockHash"], False)
    early_after = balances(holder)
    early_paid = buyer_start[1] - early_after[1]
    check(early_block["parentHash"] == pre_bid["hash"] and early_after[0] == buyer_start[0] + amount and
          holder_right() == 0 and swap_amounts(early_tx)[:2] == [amount, 2**256 - early_paid],
          "The pre-bid buyer must pay the observed spot cost for the exact quantity")
    # Advance the early buyer's pool to the common later mark. Its own earlier order changes trader input.
    _, early_move = advance(twin)
    check(early_move[2] == target and balances(holder) == early_after, "Early buyer did not hold through the move")
    restore_pre_bid(early_snapshot)

    no_bid_snapshot = n.rpc("evm_snapshot")
    n.timestamp = start + 1800
    n.rpc("evm_setNextBlockTimestamp", n.timestamp)
    n.rpc("evm_mine")
    quoted_premium = words(n.call(holder, hook, "quote(uint256)", 1))[0]
    _, no_bid_hook_move = advance(key)
    _, no_bid_plain_move = advance(twin)
    no_bid_before = balances(holder)
    no_bid_right_before = holder_right()
    no_bid_tx = n.tx(holder, spot_call, swaps)
    no_bid_signed = n.rpc("eth_getTransactionByHash", no_bid_tx["transactionHash"])
    no_bid_block = n.rpc("eth_getBlockByHash", no_bid_tx["blockHash"], False)
    no_bid_end = balances(holder)
    no_bid_right_after = holder_right()
    no_bid_paid = no_bid_before[1] - no_bid_end[1]
    check(early_tx["transactionHash"] == no_bid_tx["transactionHash"] and early_tx["blockHash"] != no_bid_tx["blockHash"],
          "The identical spot order should have distinct early and late execution blocks")
    check(no_bid_before == buyer_start and no_bid_right_before == no_bid_right_after == 0,
          "The spot-only buyer must retain the premium and hold no right")
    check(no_bid_signed["from"].lower() == holder.lower() and no_bid_signed["to"].lower() == swaps.lower() and
          no_bid_signed["nonce"] == pre_bid_nonce and no_bid_signed["input"] == spot_call,
          "The skipped bid must leave the wallet's original nonce for its spot purchase")
    check(no_bid_end[0] - no_bid_before[0] == amount and no_bid_paid > 0 and
          swap_amounts(no_bid_tx)[:2] == [amount, 2**256 - no_bid_paid], "No-bid wallet and v4 swap disagree")
    restore_pre_bid(no_bid_snapshot)

    # Spend the same opening cash as the auction buyer on spot and complete the order at the close.
    split_snapshot = n.rpc("evm_snapshot")
    n.timestamp = start + 1800 - 1
    def spot_order(specified):
        return n.send(holder, swaps, SWAP, twin, f"(false,{specified},{MAX_SQRT_PRICE_MINUS_ONE})", "(false,false)", "0x")

    split_first = spot_order(-quoted_premium)
    split_open = balances(holder)
    base_held = split_open[0] - buyer_start[0]
    check(0 < base_held < amount and buyer_start[1] - split_open[1] == quoted_premium and
          swap_amounts(split_first)[:2] == [base_held, 2**256 - quoted_premium],
          "First ordinary purchase must use exactly the auction budget")
    advance(key)
    _, split_move = advance(twin)
    split_last = spot_order(amount - base_held)
    split_end = balances(holder)
    split_close_debit = split_open[1] - split_end[1]
    check(split_move[2] == target and split_end[0] == buyer_start[0] + amount and holder_right() == 0 and
          swap_amounts(split_last)[:2] == [amount - base_held, 2**256 - split_close_debit],
          "Second ordinary purchase must complete the 100 BASE order at the common closing mark")
    split_blocks = [n.rpc("eth_getBlockByHash", tx["blockHash"], False) for tx in (split_first, split_last)]
    split_control = dict(firstSpotReceipt=split_first, finalSpotReceipt=split_last, walletBefore=buyer_start,
                         walletAfterFirst=split_open, walletAfterFinal=split_end, upfrontQuote=quoted_premium,
                         finalSpotQuote=split_close_debit, totalQuote=buyer_start[1] - split_end[1])
    restore_pre_bid(split_snapshot)

    n.timestamp = start + 1800 - 1
    liquidity_before_bid = range_liquidity()
    bid = n.send(holder, hook, "bid(uint256,uint256,address)", 1, MAX, holder)
    liquidity_after_bid = range_liquidity()
    bid_block = n.rpc("eth_getBlockByHash", bid["blockHash"], False)
    check(early_block["timestamp"] == bid_block["timestamp"] and bid_block["parentHash"] == pre_bid["hash"],
          "The early spot fill and auction purchase must share a decision state and timestamp")
    premium = buyer_start[1] - balances(holder)[1]
    check(premium == quoted_premium and split_blocks[0]["parentHash"] == pre_bid["hash"] and
          split_blocks[0]["timestamp"] == bid_block["timestamp"], "Unequal first purchase time or budget")
    hooked_swap, spot = advance(key)
    plain_swap, plain_spot = advance(twin)
    check(spot == plain_spot == no_bid_hook_move == no_bid_plain_move and spot[2] == target,
          "Swap paths, liquidity or final prices diverged between the purchased and skipped rights")
    liquidity_after_swap = range_liquidity()
    check(liquidity_before_bid == liquidity_after_bid == liquidity_after_swap == liquidity and spot[3] == 11 * liquidity,
          "The same sell range must stay deposited and contribute to active liquidity after the auction")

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
    spot_tx = n.tx(holder, spot_call, swaps)
    spot_signed = n.rpc("eth_getTransactionByHash", spot_tx["transactionHash"])
    check(spot_signed["from"].lower() == holder.lower() and spot_signed["to"].lower() == swaps.lower() and
          spot_signed["input"] == spot_call and all(int(spot_signed[k], 16) for k in ("r", "s")),
          "Spot signature, signer or calldata mismatch")
    spot_after = balances(holder)
    spot_cost = before[1] - spot_after[1]
    check(spot_after[0] - before[0] == amount and spot_cost > 0, "Spot did not deliver exactly the requested base")
    spot_delta = swap_amounts(spot_tx)
    check(spot_delta[0] == amount and spot_delta[1] == 2**256 - spot_cost, "Spot event and wallet differ")
    check(spot_delta[2] > target and spot_delta[5] == 500, "Expected the matched spot price impact and fee")
    spot_block = n.rpc("eth_getBlockByHash", spot_tx["blockHash"], False)
    check(spot_block["parentHash"] == parent["hash"], "Incorrect spot comparison parent")
    check(no_bid_block["timestamp"] == spot_block["timestamp"] and swap_amounts(no_bid_tx) == spot_delta and
          no_bid_paid == spot_cost and no_bid_tx["gasUsed"] == spot_tx["gasUsed"],
          "The true no-bid purchase must match the spot control's execution time, amounts and gas")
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
                    seriesReceipt=words(n.call(holder, lens, LENS_RECEIPT, hook, 1)),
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
    failed_envelope = n.rpc("eth_getRawTransactionByHash", failed["transactionHash"])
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
        input("Press Enter to mine the successful guarded exercise on the restored branch. ")
    exercise = n.tx(holder, call, hook)
    signed = n.rpc("eth_getTransactionByHash", exercise["transactionHash"])
    signed_envelope = n.rpc("eth_getRawTransactionByHash", exercise["transactionHash"])
    check(signed_envelope == failed_envelope and cast("keccak", signed_envelope) == exercise["transactionHash"],
          "Signed exercise bytes must be identical on both branches and hash to the receipt")
    check(signed["from"].lower() == holder.lower() and signed["to"].lower() == hook.lower() and
          signed["input"] == call and all(int(signed[k], 16) != 0 for k in ("r", "s")),
          "Exercise signature, signer or calldata mismatch")
    check(signed_failed["hash"] == signed["hash"] and signed_failed["input"] == call and
          failed["blockHash"] != exercise["blockHash"], "Expected the identical signed exercise on two different branches")
    ex_block = n.rpc("eth_getBlockByHash", exercise["blockHash"], False)
    check(split_blocks[1]["timestamp"] == ex_block["timestamp"], "Unequal order completion time")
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
    liquidity_after_exercise = range_liquidity()
    fee_base, fee_quote = words(n.call(writer, lens, LENS_RECEIPT, hook, 1))[15:17]
    # A zero-liquidity change on the plain twin collects only fees. eth_call leaves its withdrawal intact.
    plain_fee_delta = words(n.call(control, router, MODIFY, twin, f"(200,690,0,{ZERO_WORD})", "0x"))[0]
    plain_fee_base, plain_fee_quote = plain_fee_delta >> 128, plain_fee_delta & UINT128_MASK
    check(liquidity_after_exercise == 0 and fee_base == plain_fee_base == 0 and fee_quote == plain_fee_quote > 0,
          "Exercise must release the position and credit the same post-bid trading fees as the plain range")
    working_range = dict(poolId=pool_id, positionId=position_id, poolManagerPositionSlot=position_slot,
                         depositTx=deposit_tx["transactionHash"], beforeBid=liquidity_before_bid,
                         afterBid=liquidity_after_bid, afterSwap=liquidity_after_swap,
                         afterExercise=liquidity_after_exercise, activeLiquidityAfterSwap=spot[3],
                         writerFeeBase=fee_base, writerFeeQuote=fee_quote,
                         plainFeeBase=plain_fee_base, plainFeeQuote=plain_fee_quote)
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
    check(after[0] == early_after[0] and early_after[1] - after[1] == range_cost - early_paid,
          "Buying at the auction time must reconcile to the final holder portfolio")
    early_control = dict(walletBefore=buyer_start, walletAfter=early_after, quotePaid=early_paid,
                         commonPreBidBlockHash=pre_bid["hash"], fillTimestamp=int(early_block["timestamp"], 16),
                         secondsUntilPhysicalDecision=int(ex_block["timestamp"], 16) - int(early_block["timestamp"], 16),
                         spotReceipt=early_tx, actualGas=int(early_tx["gasUsed"], 16),
                         upfrontQuoteAbovePremium=early_paid - premium, rangeCostMinusEarlySpot=range_cost - early_paid)
    edge = no_bid_paid - range_cost
    check(holder_right() == 0 and after[0] == no_bid_end[0] and after[1] - no_bid_end[1] == edge,
          "The two full buyer portfolios must finish with equal base and no right")
    no_bid_control = dict(commonPreBidBlockHash=pre_bid["hash"], buyerNonceBeforeBid=int(pre_bid_nonce, 16),
                          executionTimestamp=int(no_bid_block["timestamp"], 16), walletBefore=no_bid_before,
                          walletAfter=no_bid_end, rightBefore=no_bid_right_before, rightAfter=no_bid_right_after,
                          quotePaid=no_bid_paid, spotReceipt=no_bid_tx, spotSignedTransaction=no_bid_signed)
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
        ("approveSpotRouter", spot_approval), ("spotSwap", no_bid_tx))}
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
                      preTradeSqrtPriceX96=target, spotPostSwapSqrtPriceX96=spot_delta[2], poolFeePips=spot_delta[5],
                      markValueAtPreTradePriceRoundedDown=amount * target**2 // Q96**2,
                      spotReceipt=spot_tx, spotSignedTransaction=spot_signed, bidReceipt=bid,
                      approvalReceipts={"hook": hook_approval, "spotRouter": spot_approval},
                      noBidControl=no_bid_control, earlySpotControl=early_control,
                      equalUpfrontSpotControl=split_control, existingHolderComparison=holder_control,
                      gasUsed=gas, additionalRangeGas=gas_deltas, breakEven=thresholds,
                      spotMinusRangeQuoteAt1GweiAnd3000QuotePerNative=illustrative_difference)
    return dict(chainId=31337, buyerComparison=comparison, staleFillControl=stale_control, tokenDecimals=18, baseToken=base, quoteToken=quote,
                hook=hook, deployTx=hook_deploy["transactionHash"], poolManager=manager, quoteLens=lens,
                runtimeBytes=runtime_bytes, initcodeBytes=initcode_bytes,
                roles=dict(holder=holder, lp=writer, plainLP=control),
                range=dict(lowerTick=200, upperTick=690, liquidity=liquidity, baseDeposited=deposit),
                workingRange=working_range,
                bidTx=bid["transactionHash"], premium=premium, lpClaimablePremiumBefore=claimable_premium,
                hookSwapTx=hooked_swap, plainSwapTx=plain_swap,
                finalSqrtPriceX96=target, block=int(exercise["blockNumber"],16), exerciseTx=exercise["transactionHash"],
                receiptStatus=int(exercise["status"],16), gasUsed=int(exercise["gasUsed"],16),
                transactionReceipt=exercise, signedExercise=signed, signedExerciseBytes=signed_envelope,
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
    skipped = c["noBidControl"]
    print(f"Skipped auction wallet ends with {pair(skipped['walletAfter'])} and zero rights.")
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
    args.add_argument("--present", action="store_true", help="wait for Enter before mining the successful local exercise")
    args.add_argument("--evidence", type=Path, help="save this run's signed bytes, receipts and balances to a new JSON file")
    options = args.parse_args()
    if options.present and options.json:
        args.error("--present is interactive; use --json separately for machine-readable output")
    if options.evidence and (options.evidence.exists() or not options.evidence.parent.is_dir()):
        args.error("--evidence needs a new file in an existing directory")
    # Include the real core test routers and mock tokens supplied by the project's existing vendored dependencies.
    subprocess.run(["forge", "build", "--offline", "--quiet"], cwd=ROOT, env={**os.environ, "FOUNDRY_PROFILE": "default"},
                   check=True, stdout=subprocess.DEVNULL)
    with fresh_node() as node:
        result = exercise_demo(node, present=options.present)
    if options.evidence:
        with options.evidence.open("x") as evidence:
            json.dump(result, evidence, indent=2)
            evidence.write("\n")
    if options.json:
        print(json.dumps(result, indent=2))
    else:
        show(result)


if __name__ == "__main__":
    main()
