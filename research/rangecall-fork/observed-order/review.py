"""Verify a real CoW sell order and compare a separate Safe buying the same WETH or spending the same USDC."""

import argparse
import gzip
import json
import os
import runpy
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
COW = runpy.run_path(str(HERE.parents[1] / "call-demand/cow-buyers/capture.py"))
PUBLIC = HERE.parents[1] / "call-demand/cow-buyers/results.json"


def inspect_public(chain):
    study = json.loads(PUBLIC.read_text())["2026-11-15"]
    (picked,) = study["rows"]
    assert chain.rpc("eth_chainId", []) == "0x1"
    receipt = chain.rpc("eth_getTransactionReceipt", [picked["tx"]])
    (trade,) = [
        COW["unpack"](event)
        for event in receipt["logs"]
        if event["address"].lower() == COW["COW"]
        and event["topics"][:1] == [COW["TRADE"]]
    ]
    verified = COW["prove"](chain, study["bid"], study["close"], trade)
    assert verified == picked
    return verified


USDC, WETH = Decimal(10**6), Decimal(10**18)


def wallet_amounts(weth, usdc):
    return f"{Decimal(weth) / WETH} WETH + {Decimal(usdc) / USDC} USDC"


def show_public(public):
    before, after = (public["balances"][key] for key in ("before", "after"))
    actual_usdc = before["usdc"] - after["usdc"]
    actual_weth = int(after["weth"]) - int(before["weth"])
    assert public["sold"] == actual_usdc and public["bought"] == actual_weth
    print("Ethereum mainnet · customer's signed CoW sell order")
    print(f"Receipt                 {public['tx']}")
    print(
        f"Minimum signed          {Decimal(public['orderbook']['buyAmount']) / WETH} WETH"
    )
    print(
        f"Actually settled        {Decimal(actual_usdc) / USDC} USDC for {Decimal(actual_weth) / WETH} WETH"
    )
    print(f"Customer before         {wallet_amounts(before['weth'], before['usdc'])}")
    print(f"Customer after          {wallet_amounts(after['weth'], after['usdc'])}")
    print()


def show_sell_budget(public, reference, sample, matched_lp):
    parent = public["block"] - 1
    historical = sample["markets"][str(parent)]
    assert historical["hash"] == public["balances"]["before"]["hash"]
    assert sample["markets"][str(parent + 1)]["hash"] == public["blockHash"]
    assert (
        reference["orderUid"] == public["uid"]
        and reference["cowTransaction"] == public["tx"]
    )
    assert (
        public["orderbook"]["kind"] == "sell"
        and not public["orderbook"]["partiallyFillable"]
    )
    signed = sample["signed"]
    assert signed["chainId"] == 31337 and signed["anchors"]["close"]["block"] == parent
    assert signed["anchors"]["close"]["hash"] == historical["hash"]
    ordinary, holder = (signed["cases"][k] for k in ("ordinary", "fullDay"))
    bid = signed["bid"]
    budget = public["sold"]
    assert int(public["orderbook"]["sellAmount"]) == budget
    assert bid["before"]["wallet"] == ordinary["before"]["wallet"] == [0, budget]
    assert bid["after"]["wallet"] == holder["before"]["wallet"]
    premium = budget - holder["before"]["wallet"][1]
    assert premium == reference["paidPremium"]
    min_weth = int(public["orderbook"]["buyAmount"])
    baseline, acquired = (v["after"]["wallet"][0] for v in (ordinary, holder))
    for key, total, route in (
        ("ordinary", baseline, ordinary),
        ("fullDay", acquired, holder),
    ):
        assert route["after"]["wallet"] == [total, 0]
        assert total == historical["rows"][key]["total"] and total >= min_weth
    assert matched_lp["historical"]["close"]["hash"] == historical["hash"]
    assert matched_lp["inventory"] == historical["rows"]["fullDay"]["inventory"]
    assert (
        matched_lp["strike"] == historical["strike"]
        and matched_lp["claim"] == historical["claim"]
    )
    assert matched_lp["premium"] == premium
    extra_gas = (
        bid["tx"]["gasUsed"] + holder["tx"]["gasUsed"] - ordinary["tx"]["gasUsed"]
    )
    print(f"Private Anvil 31337 · fixed full-day budget at Ethereum block {parent:,}")
    print(f"Before bidding          0 WETH + {Decimal(budget) / USDC} USDC")
    print(f"Premium                 {Decimal(premium) / USDC} USDC")
    print(
        f"Before exercise         0 WETH + {Decimal(holder['before']['wallet'][1]) / USDC} USDC"
    )
    print(f"Exercise + spot receipt {holder['tx']['hash']}")
    print(f"After exercise + spot   {Decimal(acquired) / WETH} WETH + 0 USDC")
    print(f"Ordinary spot receipt   {ordinary['tx']['hash']}")
    print(f"After ordinary spot     {Decimal(baseline) / WETH} WETH + 0 USDC")
    print(f"Additional WETH         {Decimal(acquired - baseline) / WETH} before gas")
    print(f"Extra buyer gas         {extra_gas:,} across entry and close")
    print()
    print("Matched LP redemptions on an independently signed fork at the same mark")
    print(
        f"Writer proceeds         {wallet_amounts(*matched_lp['writer']['proceeds'])}"
    )
    print(
        f"Ordinary LP proceeds    {wallet_amounts(*matched_lp['ordinaryLP']['proceeds'])}"
    )
    print(
        f"Writer vs ordinary LP   {Decimal(matched_lp['economics']['writerMinusOrdinaryUSDC']):.6f} USDC"
    )
    print(
        "The original customer held zero USDC at the auction. The local Safe was funded."
    )


def show_order(public, market, private):
    state = market["states"][str(public["block"] - 1)]
    before, after = (public["balances"][key] for key in ("before", "after"))
    actual_weth = int(after["weth"]) - int(before["weth"])
    actual_usdc = before["usdc"] - after["usdc"]
    route = private["inventoryRoute"]
    assert (
        public["tx"] == market["cowTransaction"] and public["uid"] == market["orderUid"]
    )
    assert (
        public["blockHash"] == private["historicalSettlement"]["hash"] == after["hash"]
    )
    assert before["hash"] == state["hash"] == private["historical"]["close"]["hash"]
    assert (
        actual_weth
        == public["bought"]
        == private["target"]
        == int(market["cowWethWei"])
    )
    assert (
        actual_usdc == public["sold"] == private["budgetUSDC"] == market["cowUsdcAtoms"]
    )
    assert route["after"]["wallet"] == [
        actual_weth,
        actual_usdc - state["allInCostBeforeGas"],
    ]
    assert private["economics"]["directUSDC6"] == state["fullUsdc"]
    assert int(state["deliverableForOrder"]) == private["inventory"]
    assert int(state["topUpWeth"]) == private["tail"]
    cash = Decimal(10**6)
    eth = Decimal(10**18)
    print(f"Private Anvil · independent Safe at Ethereum block {public['block'] - 1:,}")
    print(f"Receipt                 {route['signed']['hash']}")
    print(
        f"Before exercise         0 WETH + {Decimal(private['beforeClose']['wallet'][1]) / cash} USDC"
    )
    print(
        f"After exercise + spot   {Decimal(actual_weth) / eth} WETH + {Decimal(route['after']['wallet'][1]) / cash} USDC"
    )
    print(f"Cost including premium  {Decimal(state['allInCostBeforeGas']) / cash} USDC")
    print(f"Same-quantity spot      {Decimal(state['fullUsdc']) / cash} USDC")
    print(
        f"Writer vs ordinary LP   {Decimal(private['economics']['writerMinusOrdinaryUSDC']):.6f} USDC"
    )
    print(
        f"Extra buyer gas         {private['exPostPremiumBounds']['buyerExtraGas']:,} across entry and close"
    )
    print(
        "The historical customer bought WETH. The earlier premium came from the independent local Safe. Token costs precede gas."
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--cache",
        type=Path,
        required=True,
        help="directory for public Ethereum and CoW reads",
    )
    p.add_argument(
        "--rpc",
        default=os.getenv(
            "UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"
        ),
    )
    p.add_argument(
        "--sell-budget",
        action="store_true",
        help="hold the signed full-day USDC spend fixed and compare WETH received",
    )
    files = p.add_mutually_exclusive_group()
    files.add_argument(
        "--receipt",
        type=Path,
        help="private fork receipt to verify",
    )
    files.add_argument(
        "--mine",
        type=Path,
        help="execute the private Safe replay and write new receipts",
    )
    args = p.parse_args()
    if args.mine and args.mine.exists():
        p.error("Choose a new receipt output path")
    customer = inspect_public(COW["V4"]["Chain"](args.rpc, args.cache))
    reference = json.loads((HERE / "market.json").read_text())
    source = "sell-budget" if args.sell_budget else "signed"
    path = args.mine or args.receipt or HERE / (source + ".json.gz")
    action = ("--mine" if args.sell_budget else "--out") if args.mine else "--verify"
    command = [sys.executable, str(HERE / (source + ".py")), action, str(path)]
    if args.sell_budget:
        command.extend(["--expected-minimum", str(customer["orderbook"]["buyAmount"])])
        if args.mine:
            command.extend(["--cache", str(args.cache)])
    subprocess.run(
        command,
        check=True,
        env={**os.environ, "UHI_ARCHIVE_RPC": args.rpc},
        stdout=subprocess.DEVNULL,
    )
    proof = json.loads(gzip.decompress(path.read_bytes()))
    show_public(customer)
    if args.sell_budget:
        lp_path = HERE / "signed.json.gz"
        subprocess.run(
            [sys.executable, str(HERE / "signed.py"), "--verify", str(lp_path)],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        show_sell_budget(
            customer,
            reference,
            proof,
            json.loads(gzip.decompress(lp_path.read_bytes())),
        )
    else:
        show_order(customer, reference, proof)
