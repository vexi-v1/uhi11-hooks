#!/usr/bin/env python3
"""Mark the signed RangeCall fixture against fixed-size calls at the same pool price."""

import argparse
import json
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

Q96 = 1 << 96
UNIT = 10**18
RECEIPT = Path(__file__).resolve().parents[2] / "demo/rangecall/example-receipt.json"
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"


def ceil_div(n, d):
    return -(-n // d)


def sqrt_at_tick(tick):
    # Both fixture ticks are nonnegative and even, so the square root is rational.
    assert tick >= 0 and tick % 2 == 0
    ratio = Fraction(10001, 10000) ** (tick // 2)
    return ceil_div(Q96 * ratio.numerator, ratio.denominator)


def transfer_total(logs, token, sender, recipient):
    topics = [TRANSFER, *(f"0x{int(address, 16):064x}" for address in (sender, recipient))]
    return sum(
        int(log["data"], 16)
        for log in logs
        if log["address"].lower() == token.lower() and log["topics"] == topics
    )


def compare(r):
    params = r["range"]
    lower, upper = (sqrt_at_tick(params[k]) for k in ("lowerTick", "upperTick"))
    spot, liquidity = r["finalSqrtPriceX96"], params["liquidity"]
    assert lower < spot < upper and int(r["baseToken"], 16) < int(r["quoteToken"], 16)
    assert r["tokenDecimals"] == 18
    price = Fraction(spot**2, Q96**2)

    def remaining_base(sqrt_price):
        return ((liquidity << 96) * (upper - sqrt_price) // upper) // sqrt_price

    def strike(quantity):
        return ceil_div(ceil_div(quantity * lower, Q96) * lower, Q96)

    original = remaining_base(lower)
    available = remaining_base(spot)
    quote = liquidity * (spot - lower) // Q96
    cap = (original * lower // Q96) * (upper - lower) // Q96
    cash = min(cap, max(0, quote - strike(original - available)))
    bought, premium = r["bought"], r["premium"]
    due = strike(bought) - cash
    assert (
        original + 1 == params["baseDeposited"]
        and r["minimumBase"] == bought == 100 * UNIT < available
    )
    assert (strike(bought), cash) == (r["strike"], r["cashClaim"])
    signed, receipt = r["signedExercise"], r["transactionReceipt"]
    assert (
        int(receipt["status"], 16) == 1
        and signed["hash"] == receipt["transactionHash"] == r["exerciseTx"]
    )
    assert int(signed["r"], 16) > 0 and int(signed["s"], 16) > 0
    # exerciseWithMinBase(1, baseToBuy, minBaseBought, minClaim, maxStrike, bytes(""))
    words = (1, bought, r["minimumBase"], cash, strike(bought), 192, 0)
    assert signed["input"] == "0x4a395768" + "".join(f"{word:064x}" for word in words)
    holder, manager = r["roles"]["holder"], r["poolManager"]
    assert signed["from"].lower() == holder.lower() and signed["to"].lower() == r["hook"].lower()
    assert transfer_total(receipt["logs"], r["baseToken"], manager, holder) == bought
    assert transfer_total(receipt["logs"], r["quoteToken"], holder, manager) == due
    fees = r["workingRange"]
    assert (fees["plainFeeBase"], fees["plainFeeQuote"]) == (
        fees["writerFeeBase"],
        fees["writerFeeQuote"],
    )
    assert r["plainWithdrawal"] == [available + fees["plainFeeBase"], quote + fees["plainFeeQuote"]]
    assert r["lpRedeemable"] == [
        available - bought + fees["writerFeeBase"],
        quote + due + premium + fees["writerFeeQuote"],
    ]

    full_range = cash + available * price - strike(available)
    full_vanilla = original * price - strike(original)
    seller_full = quote - cash + strike(available)
    assert seller_full == strike(original) + 1  # One raw quote atom in this fixture.
    cap_cash = min(cap, max(0, liquidity * (upper - lower) // Q96 - strike(original)))
    rows = [
        ("100 BASE vanilla intrinsic", bought * price - strike(bought), "2.019968"),
        (
            "Signed 100 BASE RangeCall gross mark",
            cash + bought * price - strike(bought),
            "6.873361",
        ),
        ("Full remaining RangeCall gross mark", full_range, "19.298337"),
        ("Original whole-lot vanilla intrinsic", full_vanilla, "24.199543"),
        ("All-in signed 100 BASE cost, including premium", premium + due, "103.277721"),
        ("Cash locked on a first cap fill, calculated", cap_cash, "30.312600"),
    ]
    for name, atoms, published in rows:
        value = Fraction(atoms, UNIT)
        displayed = f"{Decimal(value.numerator) / Decimal(value.denominator):.6f}"
        assert displayed == published, (name, displayed, published)
        print(f"{name}: {displayed} QUOTE")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--receipt", type=Path, default=RECEIPT, help="override the committed demo receipt"
    )
    compare(json.loads(parser.parse_args().receipt.read_text()))
