#!/usr/bin/env python3
"""Measure two guarded one-transaction choices from the same funded holder wallet."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
from common import (
    HERE,
    ROOT,
    build_project,
    demo,
    exact_strike,
    gas_summary,
    setup,
    signed_receipt,
    snapshot,
    spot_quote,
)

CASES = ("stress600", "staleAtom", "original")
FILL = "fill(uint128,uint256,uint256,uint256)"


def fixture_bytecode():
    with TemporaryDirectory(prefix="rangecall-topup-wallet-") as temp:
        artifacts = Path(temp) / "out"
        subprocess.run(
            [
                "forge",
                "build",
                "--offline",
                "--quiet",
                "--out",
                str(artifacts),
                "--cache-path",
                str(Path(temp) / "cache"),
                str(HERE / "TopupWallet.sol"),
            ],
            cwd=ROOT,
            check=True,
            env={**os.environ, "FOUNDRY_PROFILE": "default"},
        )
        artifact = artifacts / "TopupWallet.sol" / "TopupWallet.json"
        return json.loads(artifact.read_text())["bytecode"]["object"]


def wallet_setup(env, bytecode):
    node, owner = env.node, env.buyer
    ctor = demo.cast(
        "abi-encode", "ctor(address,address,address,address)", env.base, env.quote, env.hook, env.swaps
    )
    deploy = node.tx(owner, bytecode + ctor[2:])
    wallet = deploy["contractAddress"]
    funding = node.send(owner, env.quote, "transfer(address,uint256)", wallet, env.wallet(owner)[1])
    right = node.send(owner, env.hook, "transfer(address,uint256,uint256)", wallet, 1, 1)
    hook_approval = node.send(owner, wallet, "approveHook()")
    spot_approval = node.send(owner, wallet, "approveRouter()")
    receipts = {
        "deploy": deploy,
        "fund": funding,
        "moveRight": right,
        "approveHook": hook_approval,
        "approveSpot": spot_approval,
    }
    return wallet, {name: int(receipt["gasUsed"], 16) for name, receipt in receipts.items()}


def compare(env, case, bytecode):
    node, owner = env.node, env.buyer
    wallet, setup_gas = wallet_setup(env, bytecode)
    exercise_topic = demo.cast("keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)")
    swap_topic = demo.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
    ordinary_id = demo.cast("keccak", demo.cast("abi-encode", f"pool({demo.KEY})", env.plain))

    def wallet_state():
        right = demo.words(node.call(owner, env.hook, "balanceOf(address,uint256)", wallet, 1))[0]
        return {"tokens": env.wallet(wallet), "right": right}

    def aggregate_tokens():
        balances = [env.wallet(account) for account in (wallet, owner, env.manager, env.hook, env.swaps)]
        return [sum(column) for column in zip(*balances)]

    def owner_native():
        return int(node.rpc("eth_getBalance", owner, "latest"), 16)

    initial = wallet_state()
    demo.check(
        initial["right"] == 1 and initial["tokens"][0] == 0,
        "Expected a funded wallet with the live right and no BASE",
    )
    initial_native = owner_native()
    conserved = aggregate_tokens()
    parent = node.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    eligible = min(env.inventory, env.request)
    result = {
        "case": case,
        "wallet": wallet,
        "owner": owner,
        "commonParent": parent,
        "initial": initial,
        "inventory": env.inventory,
        "requested": env.request,
        "closingSqrtX96": env.closing_sqrt,
        "setupGas": setup_gas,
    }

    for route, physical in (("split", eligible), ("cashAndSpot", 0)):
        spot_base = env.request - physical
        strike = exact_strike(env, physical, holder=wallet) if physical else 0
        spot = spot_quote(env, spot_base) if spot_base else 0
        if route == "split":
            calldata = demo.calldata(FILL, physical, env.claim, strike, spot)
        else:
            calldata = demo.calldata("exercise(bool,uint256,uint256)", "false", env.claim, spot)
        with snapshot(node):
            raw = node.tx(owner, calldata, wallet)
            receipt = signed_receipt(node, raw)
            exercised = [
                log
                for log in raw["logs"]
                if log["address"].lower() == env.hook.lower() and log["topics"][0] == exercise_topic
            ]
            demo.check(
                len(exercised) == 1 and int(exercised[0]["topics"][2], 16) == int(wallet, 16),
                "Missing exercise for the holder wallet",
            )
            demo.check(
                demo.words(exercised[0]["data"]) == [physical, strike, env.claim, env.closing_sqrt],
                "Exercise event differs from the quoted amounts and price",
            )
            swaps = [
                log
                for log in raw["logs"]
                if log["address"].lower() == env.manager.lower()
                and log["topics"][0] == swap_topic
                and log["topics"][1] == ordinary_id
            ]
            demo.check(
                len(swaps) == int(spot_base > 0),
                "Expected a single ordinary spot fill only when a gap remains",
            )
            if swaps:
                demo.check(
                    demo.words(swaps[0]["data"])[:2] == [spot_base, 2**256 - spot],
                    "Ordinary pool swap differs from quoted fill",
                )
            after = wallet_state()
            debit = initial["tokens"][1] - after["tokens"][1]
            native = initial_native - owner_native()
            demo.check(
                after["right"] == 0
                and after["tokens"][0] == env.request
                and debit == strike - env.claim + spot,
                "Wallet delivery, claim or final debit differs",
            )
            demo.check(
                aggregate_tokens() == conserved and native == receipt["gas"] * receipt["gasPriceWei"],
                "Token or native gas accounting differs",
            )
            demo.check(
                receipt["parentHash"] == parent and receipt["signer"].lower() == owner.lower(),
                "Wrong decision parent or wallet signer",
            )
            result[route] = {
                "physical": physical,
                "spotBase": spot_base,
                "strike": strike,
                "claim": env.claim,
                "spotQuote": spot,
                "netDebit": debit,
                "nativeDebitWei": native,
                "after": after,
                "receipt": receipt,
            }

    split, cash = result["split"], result["cashAndSpot"]
    for field in ("timestamp", "baseFeeWei", "nonce", "chainId"):
        demo.check(split["receipt"][field] == cash["receipt"][field], "Signed choices differ in " + field)
    result["comparison"] = gas_summary(
        split["receipt"]["gas"], cash["receipt"]["gas"], cash["netDebit"] - split["netDebit"]
    )
    if case == "stress600":
        # A price ceiling one QUOTE atom below the observed spot payment rejects the whole order.
        with snapshot(node):
            calldata = demo.calldata(FILL, eligible, env.claim, split["strike"], split["spotQuote"] - 1)
            raw = node.tx(owner, calldata, wallet, expected_status=0)
            receipt = signed_receipt(node, raw)
            trace = node.rpc(
                "debug_traceTransaction",
                receipt["hash"],
                {"tracer": "callTracer", "tracerConfig": {"onlyTopCall": True}},
            )
            demo.check(
                trace["output"] == demo.calldata("Error(string)", "spot limit"),
                "Expected the spot price ceiling to reject the order",
            )
            demo.check(
                receipt["parentHash"] == parent and not raw["logs"] and wallet_state() == initial,
                "Rejected order altered wallet, right or logs",
            )
            native = initial_native - owner_native()
            demo.check(
                aggregate_tokens() == conserved and native == receipt["gas"] * receipt["gasPriceWei"],
                "Token or native gas accounting differs",
            )
            result["spotLimitFailure"] = {
                "receipt": receipt,
                "nativeDebitWei": native,
                "after": wallet_state(),
                "logCount": len(raw["logs"]),
                "reason": "spot limit",
            }
    return result


def main():
    build_project()
    bytecode = fixture_bytecode()
    rows = [setup(case, lambda env: compare(env, case, bytecode)) for case in CASES]
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
