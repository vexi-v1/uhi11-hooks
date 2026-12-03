"""Connect the real CoW receipt to a separately signed RangeCall order for the same WETH."""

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
    print("Ethereum mainnet · customer's signed CoW sell order")
    print(f"Receipt                 {public['tx']}")
    print(
        f"Minimum signed          {Decimal(public['orderbook']['buyAmount']) / eth} WETH"
    )
    print(
        f"Actually settled        {Decimal(actual_usdc) / cash} USDC for {Decimal(actual_weth) / eth} WETH"
    )
    print()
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
        "Both participants' original reservations are unknown. Token costs above precede gas."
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
    files = p.add_mutually_exclusive_group()
    files.add_argument(
        "--receipt",
        type=Path,
        default=HERE / "signed.json.gz",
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
    path = args.mine or args.receipt
    subprocess.run(
        [
            sys.executable,
            str(HERE / "signed.py"),
            "--out" if args.mine else "--verify",
            str(path),
        ],
        check=True,
        env={**os.environ, "UHI_ARCHIVE_RPC": args.rpc},
        stdout=subprocess.DEVNULL,
    )
    show_order(
        customer,
        json.loads((HERE / "market.json").read_text()),
        json.loads(gzip.decompress(path.read_bytes())),
    )
