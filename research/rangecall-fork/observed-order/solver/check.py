"""Resolve the real CoW competition and the costs of delivering buyer plus fee WETH."""

import argparse
import gzip
import json
import os
import runpy
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
from pathlib import Path
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
OBS = HERE.parent
FORK = OBS.parent
RESEARCH = FORK.parent
FINITE = runpy.run_path(str(RESEARCH / "rangecall-reserve/finite/quote.py"))
F, V3, VENUES = (FINITE[k] for k in ("F", "V3", "VENUES"))
CHAIN = runpy.run_path(str(RESEARCH / "v4-term-replay/replay.py"))["Chain"]
SETTLE = "0x9008d19f58aabd9ed0d60971565aa8510560ab41"
AUTH = "0x2c4c28ddbdac9c5e7055b4c863b72ea0149d8afe"
TOPIC = "0x40338ce1a7c49204f0099533b1e9a7ee0a3d261f84974ab7af36105b8c4e9db4"
API = "https://api.cow.fi/mainnet/api/"
MILLION, ETHER = D(10**6), D(10**18)


def get(endpoint):
    with urlopen(Request(API + endpoint, headers={"User-Agent": "UHI11-research"}), timeout=40) as r:
        return json.load(r)


def capture(chain, market):
    uid, tx = market["orderUid"], market["cowTransaction"]
    parent = market["states"][str(market["observations"]["lastBlockBeforeSettlement"])]
    pin = {"blockHash": parent["hash"], "requireCanonical": True}
    assert chain.block(parent["block"]) == (parent["timestamp"], parent["hash"])
    assert int(chain.rpc("eth_chainId", []), 16) == 1

    def read(to, sig, *args):
        data = F.demo.calldata(sig, *args)
        return F.demo.words(chain.rpc("eth_call", [{"to": to, "data": data}, pin]))

    with ThreadPoolExecutor(3) as pool:
        a, trades, order = pool.map(
            get,
            [
                f"v2/solver_competition/by_tx_hash/{tx}",
                f"v2/trades?orderUid={uid}",
                f"v1/orders/{uid}",
            ],
        )
    (t,) = trades
    assert t["txHash"] == tx and order["settlementContract"].lower() == SETTLE
    assert order["receiver"] == order["owner"] == t["owner"] and t["orderUid"] == uid
    assert t["blockNumber"] == parent["block"] + 1 == a["auctionDeadlineBlock"]
    assert a["auctionStartBlock"] == parent["block"] and uid in a["auction"]["orders"]
    target, budget = int(t["buyAmount"]), int(t["sellAmount"])
    assert target == int(market["cowWethWei"]) and budget == market["cowUsdcAtoms"]
    solutions = a["solutions"]
    competing = [
        {
            "solver": s["solverAddress"],
            "scoreWei": int(s["score"]),
            "filtered": s["filteredOut"],
            "orders": len(s["orders"]),
            "winner": s["isWinner"],
            "buyWei": int(o["buyAmount"]),
        }
        for s in solutions
        for o in s["orders"]
        if o["id"] == uid and int(o["sellAmount"]) == budget
    ]
    assert len(competing) == sum(o["id"] == uid for s in solutions for o in s["orders"])
    winners = [s for s in solutions if s["isWinner"]]
    (won,) = [s for s in winners if s["txHash"] == tx]
    actor = won["solverAddress"]
    assert len(won["orders"]) == 1 and int(won["orders"][0]["buyAmount"]) == target
    assert read(SETTLE, "authenticator()") == [int(AUTH, 16)]
    actual_receipts = [chain.rpc("eth_getTransactionReceipt", [s["txHash"]]) for s in winners]
    assert sorted(s["txHash"] for s in winners) == sorted(a["transactionHashes"])
    assert all(
        r["status"] == "0x1" and int(r["blockNumber"], 16) <= a["auctionDeadlineBlock"]
        for r in actual_receipts
    )
    (r,) = [r for r in actual_receipts if r["transactionHash"] == tx]
    assert r["blockHash"] == market["states"][str(t["blockNumber"])]["hash"]
    (settled,) = [e for e in r["logs"] if e["address"].lower() == SETTLE and e["topics"][0] == TOPIC]
    assert "0x" + settled["topics"][1][-40:] == actor
    # Only retain token/price arrays and token indices from the historic settle ABI.
    envelope = chain.rpc("eth_getTransactionByHash", [tx])
    assert envelope["blockHash"] == r["blockHash"] and envelope["to"] == actor
    outer = bytes.fromhex(envelope["input"][2:])[4:]

    def word(buf, offset):
        return int.from_bytes(buf[offset : offset + 32], "big")

    start = word(outer, 32)
    inner = outer[start + 32 : start + 32 + word(outer, start)]
    assert inner[:4].hex() == "13d79a0b" and word(outer, 0) == int(SETTLE, 16)
    body = inner[4:]

    def array(offset):
        pos = word(body, offset)
        return [word(body, pos + 32 + 32 * i) for i in range(word(body, pos))]

    tokens, prices = array(0), array(32)
    assert tokens == [int(F.USDC, 16), int(F.WETH, 16)] * 2
    orders = word(body, 64)
    assert word(body, orders) == 1
    trade_at = orders + 32 + word(body, orders + 32)
    assert [word(body, trade_at + i * 32) for i in (0, 1, 7, 8, 9)] == [
        2,
        3,
        0,
        0,
        budget,
    ]
    assert prices[1] == prices[3] == budget and prices[2] == target
    roles = {
        "settlementCaller": actor,
        "txSigner": r["from"],
        "priceQuoteSolver": order["quote"]["solver"],
    }
    admitted = {role: bool(read(AUTH, "isSolver(address)", addr)[0]) for role, addr in roles.items()}
    assert admitted["settlementCaller"]
    fees = t["executedProtocolFees"]
    assert all(f["token"].lower() == F.WETH.lower() for f in fees)
    paid_wei = sum(int(f["amount"]) for f in fees)
    inv = int(parent["deliverableForOrder"])
    assert target > inv
    sizes = {
        "buyFullWithFee": target + paid_wei,
        "buyTailWithFee": target + paid_wei - inv,
        "sellInventory": inv,
    }

    def quote(task):
        name, v = task
        amt = sizes[name]
        sell = name == "sellInventory"
        method = "quoteExactInputSingle" if sell else "quoteExactOutputSingle"
        if v == "v4-500":
            key = F.key(10, F.demo.ZERO)
            assert F.pool_id(key) == F.HISTORICAL_POOL_ID
            sig = f"{method}(({F.demo.KEY},bool,uint128,bytes))"
            args = f"({key},{'false' if sell else 'true'},{amt},0x)"
            addr = F.QUOTER
        else:
            tier = int(v.split("-")[1])
            src, dest = (F.WETH, F.USDC) if sell else (F.USDC, F.WETH)
            sig = f"{method}((address,address,uint256,uint24,uint160))"
            args, addr = f"({src},{dest},{amt},{tier},0)", V3["QUOTER"]
        value, *_ = read(addr, sig, args)
        assert value > 0
        return name, v, value

    qs = {name: {} for name in sizes}
    with ThreadPoolExecutor(4) as pool:
        for name, venue, value in pool.map(quote, [(n, v) for n in sizes for v in VENUES]):
            qs[name][venue] = value
    anchors = json.loads((FORK / "example.json").read_text())["anchors"]
    gas_mark = {}
    for k, height, block_hash, sqrt in [
        (k, anchors[k]["block"], anchors[k]["hash"], anchors[k]["slot0"][0]) for k in ("open", "bid")
    ] + [("settle", t["blockNumber"], r["blockHash"], int(parent["sqrtPriceX96"]))]:
        assert chain.block(height)[1] == block_hash
        base = chain.rpc("eth_getBlockByHash", [block_hash, False])["baseFeePerGas"]
        hist = chain.rpc("eth_feeHistory", ["0x1", hex(height), [50]])
        assert int(hist["oldestBlock"], 16) == height and int(hist["baseFeePerGas"][0], 16) == int(base, 16)
        gas_mark[k] = {
            "height": height,
            "hash": block_hash,
            "baseFee": int(base, 16),
            "medianTip": int(hist["reward"][0][0], 16),
            "v4MarkUSDCPerETH": str((D(2**96) / D(sqrt)) ** 2 * 10**12),
        }
    return {
        "gasMarketAtAnchors": gas_mark,
        "auctionId": a["auctionId"],
        "parentHash": pin["blockHash"],
        "startBlock": a["auctionStartBlock"],
        "deadlineBlock": a["auctionDeadlineBlock"],
        "fastPath": a["fastPath"],
        "auctionOrderCount": len(a["auction"]["orders"]),
        "solutionCount": len(solutions),
        "distinctSolvers": len({s["solverAddress"] for s in solutions}),
        "competingForOrder": competing,
        "winningSolutionCount": len(winners),
        "winnerAddresses": sorted({s["solverAddress"] for s in winners}),
        "allWinningScoreWei": sum(int(s["score"]) for s in winners),
        "winnerAddressReferenceScoreWei": int(a["referenceScores"][actor]),
        "winnerSolutionsForAddress": sum(s["solverAddress"] == actor for s in winners),
        "allWinnersSettledOnTime": True,
        "historicClearingPrices": prices,
        "txHash": tx,
        "uid": uid,
        "roles": roles,
        "isSolverAtParent": admitted,
        "authenticator": AUTH,
        "gasUsed": int(r["gasUsed"], 16),
        "gasPriceWei": int(r["effectiveGasPrice"], 16),
        "orderbookGasCostNativeWei": int(t["gasCost"]),
        "penaltyCapNativeWei": int(t["penaltyCapNative"]),
        "priceImprovementAndVolumeFees": fees,
        "protocolFeeWethWei": paid_wei,
        "orderbookExecutedFeeUSDC6": int(order["executedFee"]),
        "feeDenomination": order["executedFeeToken"],
        "signedBuyMinimum": int(order["buyAmount"]),
        "filledWethWei": target,
        "spentUsdc6": budget,
        "quoteSizeWei": sizes,
        "quoteUsdc6": qs,
    }


def cost(data, market, signed):
    height = str(data["startBlock"])
    p = market["states"][height]
    assert p["claim"] == signed["claim"] and p["grossStrike"] == signed["strike"]
    assert market["paidPremium"] == signed["premium"] == 3_760_085
    mark = D(signed["economics"]["markUSDCperWETH"])
    premium = D(signed["premium"]) / MILLION
    writer = premium - D(signed["economics"]["writerMinusOrdinaryUSDC"])
    strike = p["grossStrike"] - p["claim"]
    qs = data["quoteUsdc6"]
    full, tail = [min(qs[k].values()) for k in ("buyFullWithFee", "buyTailWithFee")]
    upper_budget = D(data["spentUsdc6"] - strike - tail) / MILLION
    upper_route = D(full - strike - tail) / MILLION
    no_order = D(max(qs["sellInventory"].values()) - strike) / MILLION
    scheduled = json.loads((FORK / "order/planned-weth.json").read_text())
    initial = scheduled["initial"]["wallet"][1]
    payouts = {
        k: (v["after"]["wallet"][1] - initial)
        for k, v in scheduled["results"].items()
        if k in ("directCash", "exerciseAndSell")
    }
    with gzip.open(HERE / "settlement.json.gz") as file:
        proof = json.load(file)
    gas = {
        "entry": proof["right"]["signedBid"]["gasUsed"],
        **{k: v["solverReceipt"]["gasUsed"] for k, v in proof.items()},
        "depositDifference": signed["setup"]["writer.deposit"]["gasUsed"]
        - signed["setup"]["plain.deposit"]["gasUsed"],
        "withdrawDifference": signed["writer"]["signed"]["gasUsed"]
        - signed["ordinaryLP"]["signed"]["gasUsed"],
        "open": signed["setup"]["series.open"]["gasUsed"],
    }
    absolute_gas = (
        gas["entry"] + gas["right"] + gas["depositDifference"] + gas["withdrawDifference"] + gas["open"]
    )
    comparison_gas = absolute_gas - gas["spot"]
    real = data["gasMarketAtAnchors"]
    actual = {k: (D(v["baseFee"] + v["medianTip"]), D(v["v4MarkUSDCPerETH"])) for k, v in real.items()}
    actual["settle"] = (D(data["gasPriceWei"]), actual["settle"][1])
    rows = {}
    for label, costs in [
        ("zero", {k: (D(0), mark) for k in real}),
        ("historicalByStage", actual),
        (
            "actualSettlementRateEveryStage",
            {k: (D(data["gasPriceWei"]), mark) for k in real},
        ),
        ("oneGwei", {k: (D(10**9), mark) for k in real}),
    ]:
        unit = {k: wei * m / ETHER for k, (wei, m) in costs.items()}
        lp_floor = (
            writer
            + (gas["depositDifference"] + gas["open"]) * unit["open"]
            + gas["withdrawDifference"] * unit["settle"]
        )
        entry = gas["entry"] * unit["bid"]
        solver_full = upper_budget - entry - gas["right"] * unit["settle"]
        solver_increment = upper_route - entry - (gas["right"] - gas["spot"]) * unit["settle"]
        standalone_profit = no_order - premium - entry - gas["noOrder"] * unit["settle"]
        rows[label] = {
            "lpPlusCuratorMinimum": str(lp_floor),
            "solverMaximumVsGross1400": str(solver_full),
            "jointVsGross1400": str(solver_full - lp_floor),
            "solverMaximumVsFullSpotWithFee": str(solver_increment),
            "jointVsFullSpotWithFee": str(solver_increment - lp_floor),
            "entryGasUSDC": str(entry),
            "solverAfterOriginalPremiumVsGross1400": str(solver_full - premium),
            "solverStandaloneAfterPremiumUSDC": str(standalone_profit),
            "winningFillVsImmediateStandaloneUSDC": str(solver_full - premium - standalone_profit),
        }
    return {
        "feeInclusiveFullUsdc6": full,
        "feeInclusiveTailUsdc6": tail,
        "feeInclusiveStrikeNetPlusTailUsdc6": strike + tail,
        "writerBaseMinimumUSDC": str(writer),
        "currentStandaloneLiquidationBeforePremiumUSDC": str(no_order),
        "historicalGrossFillLessStandaloneBeforeGasUSDC": str(upper_budget - no_order),
        "scheduledIndependentRecoveryBeforePremiumUsdc6": payouts,
        "signedGPv2AndLPGasUnits": gas,
        "absoluteGasUnitsIncludingLPAndCurator": absolute_gas,
        "incrementalGasUnitsIncludingLPAndCurator": comparison_gas,
        "maximumAbsoluteCommonGwei": str((upper_budget - writer) * 10**9 / mark / absolute_gas),
        "maximumIncrementalCommonGwei": str((upper_route - writer) * 10**9 / mark / comparison_gas),
        "markUSDCPerETH": str(mark),
        "sensitivity": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--rpc",
        default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"),
    )
    parser.add_argument("--cache", type=Path, default=Path("/tmp/uhi-cow-solver-evidence"))
    parser.add_argument("--offline", action="store_true")
    a = parser.parse_args()
    market = json.loads((OBS / "market.json").read_text())
    with gzip.open(OBS / "signed.json.gz") as file:
        signed = json.load(file)
    if a.offline:
        saved = json.loads((HERE / "results.json").read_text())
        data = saved["market"]
        assert saved["priceTest"] == cost(data, market, signed)
    else:
        data = capture(CHAIN(a.rpc, a.cache), market)
    print(json.dumps({"market": data, "priceTest": cost(data, market, signed)}, indent=2))


if __name__ == "__main__":
    main()
