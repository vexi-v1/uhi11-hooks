"""Shared setup for the two local RangeCall inventory top-up comparisons."""

from contextlib import contextmanager
from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "research/rangecall-sizing"))
import measure as sizing  # Also loads the signed demo primitives used below.
import run as demo

CASES = {"stress600": 6, "staleAtom": 1, "original": 1, "lastAtom": 1}
EXERCISE = "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)"
QUOTE_PER_NATIVE = 3_000
RECEIPT = json.loads((ROOT / "demo/rangecall/example-receipt.json").read_text())


def build_project():
    subprocess.run(
        ["forge", "build", "--quiet"], cwd=ROOT, check=True, env={**os.environ, "FOUNDRY_PROFILE": "default"}
    )


def signed_receipt(node, raw):
    tx_hash = raw["transactionHash"]
    envelope = node.rpc("eth_getRawTransactionByHash", tx_hash)
    decoded = json.loads(demo.cast("decode-transaction", "--json", envelope))
    block = node.rpc("eth_getBlockByHash", raw["blockHash"], False)
    demo.check(
        decoded["signer"].lower() == raw["from"].lower()
        and int(decoded["chainId"], 16) == 31337
        and demo.cast("keccak", envelope) == tx_hash
        and block["transactions"] == [tx_hash],
        "Mined transaction, local signature and receipt disagree",
    )
    return dict(
        hash=tx_hash,
        rawSigned=envelope,
        signer=raw["from"],
        nonce=int(decoded["nonce"], 16),
        chainId=31337,
        gas=int(raw["gasUsed"], 16),
        status=int(raw["status"], 16),
        gasPriceWei=int(raw["effectiveGasPrice"], 16),
        baseFeeWei=int(block["baseFeePerGas"], 16),
        block=int(block["number"], 16),
        blockHash=block["hash"],
        parentHash=block["parentHash"],
        timestamp=int(block["timestamp"], 16),
    )


@contextmanager
def snapshot(node):
    parent = node.rpc("eth_getBlockByNumber", "latest", False)
    next_base_fee = node.rpc("eth_getBlockByNumber", "pending", False)["baseFeePerGas"]
    previous_time = node.timestamp
    snap = node.rpc("evm_snapshot")
    try:
        yield parent
    finally:
        demo.check(node.rpc("evm_revert", snap), "Could not restore the decision snapshot")
        node.timestamp = previous_time
        node.rpc("anvil_setNextBlockBaseFeePerGas", next_base_fee)
        demo.check(
            node.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent["hash"],
            "Comparison branch returned to a different parent",
        )


def spot_quote(env, amount):
    if amount == 0:
        return 0
    call = f"quoteExactOutputSingle(({demo.KEY},bool,uint128,bytes))"
    return demo.words(env.node.call(env.buyer, env.quoter, call, f"({env.plain},false,{amount},0x)"))[0]


def exact_strike(env, quantity, holder=None):
    if quantity == 0:
        return 0
    if quantity == env.inventory:
        return env.full_strike
    value = env.node.call(
        holder or env.buyer, env.hook, EXERCISE, 1, quantity, quantity, env.claim, demo.MAX, "0x"
    )
    bought, strike, claim = demo.words(value)
    demo.check(
        bought == quantity and claim == env.claim, "Partial strike preview disagrees with the series quote"
    )
    return strike


def gas_summary(split_gas, cash_gas, saving_raw):
    saving = Decimal(saving_raw) / demo.UNIT
    extra_gas = split_gas - cash_gas
    extra_cost = Decimal(extra_gas) * QUOTE_PER_NATIVE / 10**9
    return dict(
        savingBeforeGasRaw=saving_raw,
        extraSplitGas=extra_gas,
        savingAt1Gwei3000Quote=str(saving - extra_cost),
        breakEvenGweiAt3000Quote=str(saving / extra_cost) if saving > 0 and extra_cost > 0 else None,
    )


def advance_market(env, case):
    initial_mark = demo.Q96 * 102 // 100
    env.advance(initial_mark)
    if case == "original":
        return initial_mark
    if case == "stress600":
        target = sizing.sqrt_at_even_tick(600)
    else:
        upper = sizing.sqrt_at_even_tick(690)
        liquidity_x96 = env.total_liquidity * demo.Q96
        target_base = env.request if case == "staleAtom" else 1
        # The last Q96 price with at least target_base available. For the stale order move one more unit.
        target = liquidity_x96 * upper // (liquidity_x96 + target_base * upper)
        if case == "staleAtom":
            target += 1
            demo.check(
                target == RECEIPT["staleFillControl"]["postSwapSqrtPriceX96"], "Stale-fill anchor differs"
            )
    env.advance(target)
    return target


class _Measured(Exception):
    """End the sizing fixture at its pre-bid callback after measuring the separate experiment."""


def setup(case, callback):
    def at_bid(env):
        env.case = case
        node = env.node
        admin = node.rpc("eth_accounts")[0]
        env.base, env.quote = env.plain.strip("()").split(",")[:2]
        env.manager = "0x" + node.call(env.buyer, env.hook, "poolManager()")[-40:]
        env.quoter = node.tx(admin, demo.initcode("V4Quoter", "address", env.manager))["contractAddress"]
        env.opening_buyer_wallet = env.wallet(env.buyer)
        node.timestamp = env.start + 1800 - 1
        env.bid = node.send(env.buyer, env.hook, "bid(uint256,uint256,address)", 1, demo.MAX, env.buyer)
        env.premium = env.opening_buyer_wallet[1] - env.wallet(env.buyer)[1]
        env.closing_sqrt = advance_market(env, case)
        _, env.claim, env.inventory, env.full_strike, _ = demo.words(
            node.call(env.buyer, env.hook, "quote(uint256)", 1)
        )
        expected = {
            "stress600": 36_308_192_013_666_189_792,
            "staleAtom": env.request - 1,
            "original": RECEIPT["staleFillControl"]["originalBaseAvailable"],
            "lastAtom": 1,
        }
        demo.check(
            env.inventory == expected[case] and env.claim > 0,
            "Fixture has unexpected inventory or cash claim",
        )
        raise _Measured(callback(env))

    with demo.fresh_node() as node:
        demo.check(node.rpc("eth_chainId") == "0x7a69", "Expected disposable local chain")
        try:
            sizing.run_case(node, CASES[case], "original", before_bid=at_bid)
        except _Measured as result:
            return result.args[0]
        raise RuntimeError("Sizing fixture did not reach the decision callback")
