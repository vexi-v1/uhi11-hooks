"""Quote curator terms that protect an accepted writer deposit's gross premium at any sale second."""

import argparse
import gzip
import json
import os
import runpy
from decimal import ROUND_CEILING, ROUND_FLOOR
from pathlib import Path

HERE = Path(__file__).resolve().parent
R = runpy.run_path(str(HERE.parent / "rangecall-existing-ranges/replay.py"))
Q = 2**96
U128 = 2**128 - 1


def ceil(n, d):
    return -(-n // d)


def lot(lower, upper, base0, shares):
    if not (-887272 <= lower < upper <= 887272 and 480 <= upper - lower <= 960 and 0 < shares <= U128):
        raise ValueError("invalid ticks, series width or writer liquidity")
    a, b = map(R["sqrt_tick"], (lower, upper))
    rate_num, rate_den = (Q * (b - a), a * b) if base0 else (b - a, Q)
    base = shares * rate_num // rate_den
    if not 0 < base <= U128:
        raise ValueError("dedicated BASE cap out of range")
    total = min(U128, ceil((base + 1) * rate_den, rate_num) - 1)
    assert shares <= total and total * rate_num // rate_den == base
    if total < U128:
        assert (total + 1) * rate_num // rate_den > base
    if base0:
        notional = ceil(ceil(base * a, Q) * a, Q)
        cash_cap = (base * a // Q) * (b - a) // Q
    else:
        notional = ceil(ceil(base * Q, b) * Q, b)
        cash_cap = (base * Q // b) * Q // a * (b - a) // b
    return {
        "writerShares": shares,
        "maxBase": base,
        "writerDeposit": ceil(shares * rate_num, rate_den),
        "maxTotalLiquidity": total,
        "maxOtherShares": total - shares,
        "strikeNotional": notional,
        "cashCap": cash_cap,
    }


def round_terms(position, bps, start, end, observations):
    reserve = ceil(position["strikeNotional"] * bps, 10000)
    opening = max(reserve, min(4 * reserve, position["cashCap"]))

    def ask(t):
        return opening - (opening - reserve) * (t - start) // (end - start)

    last = ask(end - 1)
    return {
        "reserveBps": bps,
        "reserve": reserve,
        "openingAsk": opening,
        "lastAsk": last,
        "minWriterOnSale": last * position["writerShares"] // position["maxTotalLiquidity"],
        "asksAtInputSeconds": [[t, ask(t)] for t in observations],
    }


def plan(lower, upper, base0, shares, start, end, writer_min, buyer_max, min_lot, slots, gas_budget=0):
    if not (
        start > 0
        and end > start
        and 600 <= end - start <= 7200
        and min(writer_min, buyer_max, gas_budget) >= 0
        and min_lot >= 10**6
    ):
        raise ValueError("invalid auction, token limits or minLotQuote")
    if any(t < start or t >= end for t in slots):
        raise ValueError("all proposed observation seconds must be inside the auction")
    pos = lot(lower, upper, base0, shares)
    required = writer_min + gas_budget
    old = round_terms(pos, 20, start, end, slots)
    result = {
        "lot": pos,
        "writerFloorRaw": writer_min,
        "gasBudgetRaw": gas_budget,
        "buyerMaxRaw": buyer_max,
        "minLotQuote": min_lot,
        "reference20bps": old,
        "allowedRates": [],
        "recommendation": None,
    }
    if pos["strikeNotional"] < min_lot:
        result["reason"] = "dedicated lot below the hook minimum"
        return result
    for bps in range(10, 201):
        terms = round_terms(pos, bps, start, end, slots)
        matched = [t for t, price in terms["asksAtInputSeconds"] if price <= buyer_max]
        if terms["minWriterOnSale"] >= required and matched:
            result["allowedRates"].append(bps)
            if result["recommendation"] is None:
                result["recommendation"] = {**terms, "affordableInputSeconds": matched}
    if not result["allowedRates"]:
        cheapest = round_terms(pos, 10, start, end, slots)
        result["reason"] = (
            "buyer cannot afford even the cheapest legal second at 10 bps"
            if cheapest["lastAsk"] > buyer_max
            else "no allowed reserve meets both the gross writer target and the buyer ceiling at an input second"
        )
    return result


def cases():
    market = json.loads((HERE.parent / "rangecall-new-v3-ranges/first-offer/market.json").read_text())
    fork = json.loads((HERE.parent / "rangecall-fork/example.json").read_text())
    joint = HERE.parent / "rangecall-fork/joint"
    assess = runpy.run_path(str(joint / "assess.py"))["assess"]
    fees = json.loads((HERE.parent / "rangecall-fork/fees/results.json").read_text())["blocks"]
    bounds = assess(json.loads((joint / "original.json").read_text()), fees)["combined"]
    w, b = (
        int((v * 10**6).to_integral_value(rounding=r)) for v, r in zip(bounds, (ROUND_CEILING, ROUND_FLOOR))
    )
    mid = (market["mint"]["lower"] + market["mint"]["upper"]) // 2
    l = ceil(int(market["buyerWethWei"]) * Q, R["sqrt_tick"](mid) - R["sqrt_tick"](market["mint"]["lower"]))
    receipts = json.loads(
        gzip.decompress((HERE.parent / "rangecall-new-v3-ranges/first-offer/partial.json.gz").read_bytes())
    )
    target = receipts["sizes"]["midpoint"]["bidQuote"][0]
    assert l == receipts["sizes"]["midpoint"]["size"]["units"]
    m = market["mint"]
    return {
        "nov15": (
            *fork["lotTicks"],
            False,
            fork["lotLiquidity"],
            1794704400,
            1794708000,
            w,
            b,
            10**6,
            [1794707951, 1794707999],
        ),
        "nov6Whole": (
            m["lower"],
            m["upper"],
            False,
            int(m["units"]),
            market["auctionStart"],
            market["auctionStart"] + 3600,
            target,
            market["buyerMaxPremiumUsdcAtoms"],
            10**6,
            [1793930351, 1793930399],
        ),
        "nov6Mid": (
            m["lower"],
            m["upper"],
            False,
            l,
            market["auctionStart"],
            market["auctionStart"] + 3600,
            target,
            market["buyerMaxPremiumUsdcAtoms"],
            10**6,
            [1793930351, 1793930399],
        ),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="mode", required=True)
    sub.add_parser("examples")
    cmd = sub.add_parser("quote")
    cmd.add_argument("--ticks", type=int, nargs=2, required=True)
    cmd.add_argument("--base-index", type=int, choices=(0, 1), required=True)
    cmd.add_argument("--writer-shares", type=int, required=True)
    cmd.add_argument("--auction", type=int, nargs=2, required=True, metavar=("START", "EXCLUSIVE_END"))
    cmd.add_argument("--writer-min", type=int, required=True)
    cmd.add_argument("--buyer-max", type=int, required=True)
    cmd.add_argument("--min-lot-quote", type=int, required=True)
    observations = cmd.add_mutually_exclusive_group(required=True)
    observations.add_argument(
        "--seconds",
        type=int,
        nargs="+",
        help="hypothetical timestamps; no block production is assumed",
    )
    cmd.add_argument(
        "--gas-budget",
        type=int,
        default=0,
        help="additional user-specified raw QUOTE to cover expected writer gas",
    )
    observations.add_argument(
        "--blocks",
        type=int,
        nargs="+",
        help="verify finalized Ethereum mainnet block heights and use their timestamps",
    )
    a = p.parse_args()
    if a.mode == "examples":
        result = {k: plan(*v) for k, v in cases().items()}
    else:
        headers = []
        if a.blocks:
            rpc = runpy.run_path(str(HERE.parent / "rangecall-fork/fees/fees.py"))["rpc"]
            url = os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
            if int(rpc(url, "eth_chainId"), 16) != 1:
                raise ValueError("Ethereum mainnet headers required")
            finalized = int(rpc(url, "eth_getBlockByNumber", "finalized", False)["number"], 16)
            for height in a.blocks:
                if not (15537394 <= height <= finalized):
                    raise ValueError("expected a finalized Ethereum post-Merge block")
                item = rpc(url, "eth_getBlockByNumber", hex(height), False)
                if not item or int(item["number"], 16) != height:
                    raise ValueError("wrong block number")
                headers.append(
                    {"height": height, "timestamp": int(item["timestamp"], 16), "hash": item["hash"]}
                )
        result = plan(
            *a.ticks,
            a.base_index == 0,
            a.writer_shares,
            *a.auction,
            a.writer_min,
            a.buyer_max,
            a.min_lot_quote,
            [row["timestamp"] for row in headers] if headers else a.seconds,
            a.gas_budget,
        )
        result["verifiedEthereumBlocks"] = headers if a.blocks else None
    print(json.dumps(result, indent=2))
