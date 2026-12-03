#!/usr/bin/env python3
"""Mine a guarded RangeCall exercise and compare the LP with a matched plain v4 range."""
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

    def tx(self, sender, data, to=None):
        self.timestamp += 1
        self.rpc("evm_setNextBlockTimestamp", self.timestamp)
        tx = {"from": sender, "data": data, "gas": hex(20_000_000)}
        if to is not None:
            tx["to"] = to
        txid = self.rpc("eth_sendTransaction", tx)
        for _ in range(100):
            receipt = self.rpc("eth_getTransactionReceipt", txid)
            if receipt:
                break
            time.sleep(0.02)
        check(receipt is not None, f"Missing mined receipt: {txid}")
        check(int(receipt["status"], 16) == 1, f"Transaction reverted: {txid} (gas {int(receipt['gasUsed'], 16)})")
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


def exercise_demo(n):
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
            n.send(who, token, "approve(address,uint256)", spender, MAX)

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
    exercise = n.tx(holder, call, hook)
    signed = n.rpc("eth_getTransactionByHash", exercise["transactionHash"])
    check(signed["from"].lower() == holder.lower() and signed["to"].lower() == hook.lower() and
          signed["input"] == call and all(int(signed[k], 16) != 0 for k in ("r", "s")),
          "Exercise signature, signer or calldata mismatch")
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

    return dict(chainId=31337, tokenDecimals=18, baseToken=base, quoteToken=quote,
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
    options = args.parse_args()
    # Include the real core test routers and mock tokens supplied by the project's existing vendored dependencies.
    subprocess.run(["forge", "build", "--offline", "--quiet"], cwd=ROOT, env={**os.environ, "FOUNDRY_PROFILE": "default"},
                   check=True, stdout=subprocess.DEVNULL)
    with fresh_node() as node:
        result = exercise_demo(node)
    if options.json:
        print(json.dumps(result, indent=2))
    else:
        show(result)


if __name__ == "__main__":
    main()
