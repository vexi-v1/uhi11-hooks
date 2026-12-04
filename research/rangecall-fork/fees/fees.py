#!/usr/bin/env python3
"""Reprice archived local fork gas with the Ethereum blocks selected in PROTOCOL.md."""

import argparse
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, getcontext
from pathlib import Path
from urllib.request import Request, urlopen

getcontext().prec = 58
D = Decimal
QUANTILES = [25, 50, 75]
SCENARIOS = ["fixed1", "base", "p25", "p50", "p75"]
STATE_VIEW_GET_SLOT0 = "0xc815641c"
GWEI = 10**9
ETH = 10**18


def require(condition, message):
    if not condition:
        raise ValueError(message)


def rpc(url, method, *params):
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    req = Request(url, data=payload, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=45) as response:
        message = json.load(response)
    if "error" in message:
        raise ValueError(f"{method} failed with RPC code {message['error'].get('code')}")
    return message["result"]


def observe(example, endpoint, height):
    tag = hex(height)
    header = rpc(endpoint, "eth_getBlockByNumber", tag, False)
    block_hash = header["hash"]
    require(int(header["number"], 16) == height, "Unexpected block height")
    receipts = rpc(endpoint, "eth_getBlockReceipts", tag)
    fees = rpc(endpoint, "eth_feeHistory", "0x1", tag, QUANTILES)
    calldata = STATE_VIEW_GET_SLOT0 + example["historicalPoolId"][2:]
    raw = rpc(
        endpoint,
        "eth_call",
        {"to": example["contracts"]["stateView"]["address"], "data": calldata},
        {"blockHash": block_hash, "requireCanonical": True},
    )
    require(len(raw) == 2 + 4 * 64, "Unexpected StateView tuple")
    sqrt = int(raw[2:66], 16)
    base = int(header["baseFeePerGas"], 16)
    require([r["transactionHash"] for r in receipts] == header["transactions"], "Unmatched transaction list")
    total = 0
    normalized = []
    for i, tx in enumerate(receipts):
        gas = int(tx["gasUsed"], 16)
        effective = int(tx["effectiveGasPrice"], 16)
        total += gas
        require(
            tx["blockHash"] == block_hash
            and int(tx["blockNumber"], 16) == height
            and int(tx["transactionIndex"], 16) == i
            and int(tx["cumulativeGasUsed"], 16) == total
            and effective >= base,
            "Receipt, gas or hash mismatch",
        )
        normalized.append([tx["transactionHash"], gas, effective])
    require(total == int(header["gasUsed"], 16), "Receipts do not cover all gas")
    require(
        int(fees["oldestBlock"], 16) == height and int(fees["baseFeePerGas"][0], 16) == base,
        "Fee history does not match the selected block",
    )
    require(
        rpc(endpoint, "eth_getBlockByNumber", tag, False)["hash"] == block_hash, "Observed reorganization"
    )
    return dict(
        height=height,
        hash=block_hash,
        parentHash=header["parentHash"],
        timestamp=int(header["timestamp"], 16),
        baseFeeWei=base,
        gasUsed=total,
        stateViewSqrtPriceX96=str(sqrt),
        feeHistoryRewardWei=[int(v, 16) for v in fees["reward"][0]],
        receipts=normalized,
    )


def observations(example, endpoint):
    require(int(rpc(endpoint, "eth_chainId"), 16) == 1, "Expected Ethereum mainnet")
    roles = list(example["anchors"]) + ["child"]
    heights = [example["anchors"][role]["block"] for role in roles[:-1]] + [
        example["anchors"]["close"]["block"] + 1
    ]
    with ThreadPoolExecutor(max_workers=4) as workers:
        return dict(zip(roles, workers.map(lambda height: observe(example, endpoint, height), heights)))


def weight_tips(block):
    prices = sorted((price - block["baseFeeWei"], gas) for _, gas, price in block["receipts"])
    require(sum(gas for _, gas in prices) == block["gasUsed"], "Incomplete gas weights")
    result = []
    for pct in QUANTILES:
        threshold = block["gasUsed"] * pct // 100
        count = 0
        for price, gas in prices:
            count += gas
            if count >= threshold:
                result.append(price)
                break
    require(result == block["feeHistoryRewardWei"], "Gas-weighted rewards disagree with eth_feeHistory")
    return result


ROUTES = {
    "holderPhysical": [("close", "buyer.exercise")],
    "holderCashSpot": [("close", "holder.cashOnly"), ("child", "holder.spotAfterCash")],
    "buyRight": [("bid", "buyer.bid"), ("close", "buyer.exercise")],
    "twinSpot": [("close", "control.twinSpot")],
    "historicalSpot": [("close", "control.spot")],
    "coveredWriter": [("open", "writer.deposit"), ("child", "writer.redeem")],
    "plainWriter": [("open", "plain.deposit"), ("child", "plain.withdraw")],
    "coveredWriterClose": [("open", "writer.deposit"), ("close", "writer.redeem")],
    "plainWriterClose": [("open", "plain.deposit"), ("close", "plain.withdraw")],
    "curator": [("open", "series.open")],
    "hookTrader": [("bid", "path.bid.hook"), ("close", "path.close.hook")],
    "ordinaryTrader": [("bid", "path.bid.plain"), ("close", "path.close.plain")],
    "firstBuyerHookApproval": [("bid", "approval.buyerHook")],
    "firstBuyerSpotApproval": [("close", "approval.buyerSpot")],
    "firstHolderSpotApproval": [("close", "approval.buyerSpot")],
    "firstWriterHookApproval": [("open", "approval.writer")],
    "firstWriterPlainApproval": [("open", "approval.plainLP")],
}


def quant(value):
    return str(value.quantize(D("0.000000001")))


def calculate(ex, observed):
    require(ex["chainId"] == 31337, "Expected local fork example")
    marks, prices, blocks = {}, {}, {}
    for name, block in observed.items():
        if name == "child":
            require(
                block["parentHash"] == ex["anchors"]["close"]["hash"]
                and block["height"] == ex["anchors"]["close"]["block"] + 1,
                "Wrong closing child",
            )
        else:
            anchor = ex["anchors"][name]
            require(
                (block["hash"], block["height"], block["timestamp"], int(block["stateViewSqrtPriceX96"]))
                == (anchor["hash"], anchor["block"], anchor["timestamp"], anchor["slot0"][0]),
                "Anchor mismatch",
            )
        mark = D(10) ** 12 * (D(2**96) / D(block["stateViewSqrtPriceX96"])) ** 2
        marks[name] = mark
        tips = weight_tips(block)
        base = block["baseFeeWei"]
        prices[name] = dict(zip(SCENARIOS, [GWEI, base, *[base + tip for tip in tips]]))
        digest = hashlib.sha256(json.dumps(block["receipts"], separators=(",", ":")).encode()).hexdigest()
        blocks[name] = dict(
            height=block["height"],
            hash=block["hash"],
            timestamp=block["timestamp"],
            gasUsed=block["gasUsed"],
            txCount=len(block["receipts"]),
            receiptTupleSHA256=digest,
            baseFeeWei=base,
            effectivePriorityWei=tips,
            priceUSDCperWETH=quant(mark),
        )
    holder, buyer = ex["existingHolder"], ex["buyer"]
    covered, ordinary = ex["writer"]["hookOutputWETH_USDC"], ex["writer"]["plainOutputWETH_USDC"]
    writer_delta = D(covered[0] - ordinary[0]) / ETH * marks["close"] + D(covered[1] - ordinary[1]) / 10**6
    comparisons = {
        "holderPhysicalVsCashSpot": (
            "holderPhysical",
            "holderCashSpot",
            D(holder["physicalTokenSavingUSDC"]) / 10**6,
        ),
        "bidExerciseVsTwinSpot": (
            "buyRight",
            "twinSpot",
            D(buyer["twinSpotPaidUSDC"] - buyer["bidAndExerciseUSDC"]) / 10**6,
        ),
        "bidExerciseVsHistoricalSpot": (
            "buyRight",
            "historicalSpot",
            D(buyer["spotPaidUSDC"] - buyer["bidAndExerciseUSDC"]) / 10**6,
        ),
        "coveredWriterVsPlain": ("coveredWriter", "plainWriter", writer_delta),
        "coveredWriterVsPlainSameCloseExit": ("coveredWriterClose", "plainWriterClose", writer_delta),
        "hookTraderVsOrdinary": ("hookTrader", "ordinaryTrader", D(0)),
    }
    terms, delta = {}, {}
    for scenario in SCENARIOS:
        terms[scenario] = {}
        exact = {}
        for name, legs in ROUTES.items():
            wei, usdc = 0, D(0)
            for point, label in legs:
                cost = ex["receipts"][label]["gasUsed"] * prices[point][scenario]
                mark = marks["close"] if scenario == "fixed1" else marks[point]
                wei += cost
                usdc += D(cost) / ETH * mark
            terms[scenario][name] = dict(wei=str(wei), usdc=quant(usdc))
            exact[name] = usdc
        delta[scenario] = {}
        for name, (proposal, alternative, token_saving) in comparisons.items():
            fee_saving = exact[alternative] - exact[proposal]
            delta[scenario][name] = dict(
                tokenSavingUSDC=quant(token_saving),
                feeSavingUSDC=quant(fee_saving),
                netSavingUSDC=quant(token_saving + fee_saving),
            )
        delta[scenario]["firstUseBidVsStandaloneExtraApprovalCostUSDC"] = quant(
            exact["firstBuyerHookApproval"] - exact["firstBuyerSpotApproval"]
        )
    return dict(blocks=blocks, gasUSDCByRoute=terms, advantage=delta)


def main():
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "example",
        type=Path,
        nargs="?",
        default=here.parent / "example.json",
        help="research/rangecall-fork/example.json from the public checkout",
    )
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--fetch", type=Path, help="download and store compact receipt observations here")
    options.add_argument(
        "--offline",
        type=Path,
        default=here / "observations.json",
        help="verify the stored public receipt observations",
    )
    args = parser.parse_args()
    ex = json.loads(args.example.read_text())
    if args.fetch:
        obs = observations(ex, os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"))
        result = calculate(ex, obs)
        args.fetch.write_text(json.dumps(obs, separators=(",", ":")) + "\n")
    else:
        result = calculate(ex, json.loads(args.offline.read_text()))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
