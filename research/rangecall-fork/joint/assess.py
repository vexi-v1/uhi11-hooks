"""Reprice each measured leg and intersect both true no-bid orderings."""

import argparse, json
from pathlib import Path
from decimal import Decimal as D
import subprocess

BASE = D(10**18)
USDC = D(10**6)
PHASES = ["zero", "fixed1", "base", "p25", "p50", "p75"]
NOTIONAL = 1_806_285_308
CAP = 44_798_288
ELAPSED = 3551


def curve(bps, offset):
    floor = (NOTIONAL * bps + 9999) // 10000
    start = max(floor, min(4 * floor, CAP))
    return start - (start - floor) * offset // 3600


def assess(d, blocks):
    mark = D(d["closingUSDCperWETH"])
    prices = {t: D(b["priceUSDCperWETH"]) for t, b in blocks.items()}
    x = d["outcomes"]["safe.twin.split"]
    take = x["writer"]["redeemable"]
    premium = D(d["premiumUSDC"]) / USDC
    token_value = lambda v: D(v[0]) * mark / BASE + D(v[1]) / USDC
    r = d["receipts"]
    rows = {}
    for order, ctl in d["joint"]["rows"].items():
        price_max = D(ctl["quoted"] - x["netUSDC"]) / USDC
        price_min = token_value(ctl["ordinary"]["proceeds"]) - token_value(take) + premium
        close_spot, close_writer = ("close", "child") if order == "buyerFirst" else ("child", "close")

        def cost(path, model):
            total = D(0)
            for label, t in path:
                b = blocks[t]
                if model == "zero":
                    rate = D(0)
                elif model == "fixed1":
                    rate = D(10**9) * mark
                else:
                    tip = (
                        0
                        if model == "base"
                        else b["effectivePriorityWei"][["p25", "p50", "p75"].index(model)]
                    )
                    rate = D(b["baseFeeWei"] + tip) * prices[t]
                total += r[label]["gasUsed"] * rate / BASE
            return total

        option_buyer = [("safe.bid", "bid"), ("safe.twin.split", "close")]
        plain_buyer = [("joint." + order + ".spot", close_spot)]
        option_writer = [("writer.deposit", "open"), ("writer.redeem.twin", "child")]
        plain_writer = [("plain.deposit", "open"), ("joint." + order + ".withdraw", close_writer)]
        rows[order] = {}
        for m in PHASES:
            low = price_min + cost(option_writer, m) - cost(plain_writer, m)
            high = price_max - cost(option_buyer, m) + cost(plain_buyer, m)
            buyer_new = (
                high - cost([("safe.approvals", "open")], m) + cost([("joint.approveSpot", "open")], m)
            )
            writer_new = (
                low + cost([("approval.writer", "open")], m) - cost([("approval.plainLP", "open")], m)
            )
            rows[order][m] = dict(
                low=low,
                high=high,
                width=high - low,
                sellerAtPaid=premium - low,
                buyerAtPaid=high - premium,
                firstUseLow=writer_new,
                firstUseHigh=buyer_new,
            )
    bounds = [cases[m] for cases in rows.values() for m in ("zero", "fixed1", "p50")]
    low = max(q["low"] for q in bounds)
    high = min(q["high"] for q in bounds)
    bps = None
    if low < high:
        midpoint = (low + high) / 2
        bps = min(range(10, 201), key=lambda b: (abs(D(curve(b, ELAPSED)) / USDC - midpoint), b))
        assert low < D(curve(bps, ELAPSED)) / USDC < high
    opt_external = token_value(x["independentOrdinaryLP"]["proceeds"]) - token_value(
        d["plainWriterControl"]["proceeds"]
    )
    terms = {}
    for basis in sorted({d["joint"]["reserveBps"], bps} - {None}):
        seconds = [s for s in range(3600) if low <= D(curve(basis, s)) / USDC <= high]
        terms[basis] = dict(
            startAtoms=curve(basis, 0),
            reserveAtoms=curve(basis, 3600),
            lastLegalAtoms=curve(basis, 3599),
            firstJointSecond=seconds[0] if seconds else None,
            lastJointSecond=seconds[-1] if seconds else None,
        )
    return dict(
        auctions=terms,
        rows=rows,
        combined=[low, high],
        chosenBps=bps,
        candidateUSDC=D(curve(bps, ELAPSED)) / USDC if bps else None,
        optionIndependentLPGain=opt_external,
        actualPremium=premium,
    )


def check_receipts(sample):
    rs = sample["receipts"]
    safe = sample["safe"].lower()
    transfer = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
    tokens = ["0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2", "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"]

    def net(label, party):
        tx = rs[label]
        out = [0, 0]
        for log in tx["receipt"]["logs"]:
            topic = log["topics"]
            token = log["address"].lower()
            if len(topic) == 3 and topic[0] == transfer and token in tokens:
                from_, to = [int(t, 16) == int(party, 16) for t in topic[1:]]
                out[tokens.index(token)] += (int(to) - int(from_)) * int(log["data"], 16)
        return out

    for tx in rs.values():
        if "rawSigned" not in tx:
            continue

        def cast(*args):
            return subprocess.check_output(["cast", *args], text=True).strip()

        raw = tx["rawSigned"]
        decoded = json.loads(cast("decode-transaction", "--json", raw))
        receipt = tx["receipt"]
        assert cast("keccak", raw) == decoded["hash"] == tx["hash"] == receipt["transactionHash"]
        assert decoded["signer"].lower() == tx["signer"].lower() == receipt["from"].lower()
        assert int(decoded["chainId"], 16) == 31337 and receipt["status"] == "0x1"
        assert int(receipt["gasUsed"], 16) == tx["gasUsed"] and receipt["blockHash"] == tx["blockHash"]
    option = sample["outcomes"]["safe.twin.split"]
    assert net("safe.bid", safe) == [0, -sample["premiumUSDC"]]
    assert net("safe.twin.split", safe) == [sample["target"], -option["netUSDC"]]
    assert net("writer.redeem.twin", rs["writer.redeem.twin"]["signer"]) == option["writer"]["redeemable"]
    for order, rec in sample["joint"]["rows"].items():
        spot = "joint." + order + ".spot"
        exit_ = "joint." + order + ".withdraw"
        assert net(spot, safe) == [sample["target"], -rec["quoted"]]
        assert net(exit_, rs[exit_]["signer"]) == rec["ordinary"]["proceeds"]
        first, second = (spot, exit_) if order == "buyerFirst" else (exit_, spot)
        assert rs[first]["parentHash"] == sample["joint"]["decisionParent"]
        assert rs[second]["parentHash"] == rs[first]["blockHash"]
    assert curve(sample["joint"]["reserveBps"], ELAPSED) == sample["premiumUSDC"]
    assert sample["joint"]["soldNotional"] == NOTIONAL
    sold = sample["joint"]["soldBase"]
    # Exact v4 Q96 boundaries for the fixed positive even lower/upper ticks, and RangeCallMath's two down-roundings.
    q96 = 2**96

    def sqrt_ratio(tick):
        k = tick // 2
        return -(-(q96 * 10001**k) // 10000**k)

    lower, upper = map(sqrt_ratio, [200840, 201330])
    assert sold * q96 // upper * q96 // lower * (upper - lower) // upper == CAP


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("sample", type=Path)
    p.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[3])
    p.add_argument("--verify", action="store_true")
    a = p.parse_args()
    sample = json.loads(a.sample.read_text())
    if a.verify:
        check_receipts(sample)
    out = assess(
        sample, json.loads((a.repo / "research/rangecall-fork/fees/results.json").read_text())["blocks"]
    )
    print(json.dumps(out, default=str, indent=2))
