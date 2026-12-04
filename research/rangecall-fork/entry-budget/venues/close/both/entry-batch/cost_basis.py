"""Check the wallet's standalone spot cost against the two already signed full Safe transactions."""

import gzip
import json
import runpy
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
fixture = runpy.run_path(str(HERE / "witness.py"))
wallet = runpy.run_path(str(fixture["CLI"]))
rows = json.loads(gzip.decompress((HERE / "receipts.json.gz").read_bytes()))
rate = fixture["RATE"]
entry_mark = Fraction(fixture["FEES"]["bid"]["priceUSDCperWETH"])


def rate_in(result):
    return Fraction(int(result["numerator"]), int(result["denominator"]))


for reserve, case in rows.items():
    route = case["decision"]["spotWithBidChange"]
    spend, bought = map(int, (route["quoteSpendRaw"], route["baseReceivedRaw"]))
    branches = case["branches"]
    atomic, bid = branches["atomic"][0], branches["bid"][0]
    base = atomic["after"]["wallet"][0] - bid["after"]["wallet"][0]
    quote = bid["after"]["wallet"][1] - atomic["after"]["wallet"][1]
    assert (spend, bought) == (quote, base) and route["swapKind"] == "exactInput"
    assert atomic["after"]["right"] == bid["after"]["right"] == 1
    gas_units = atomic["tx"]["gasUsed"] - bid["tx"]["gasUsed"]
    assert (
        atomic["ownerWei"][0] - atomic["ownerWei"][1] - (bid["ownerWei"][0] - bid["ownerWei"][1])
        == gas_units * rate
    )
    actual_fee = Fraction(gas_units * rate, 10**12) * entry_mark
    cap = -(-actual_fee // 1)
    assert cap == {"20": 123_263, "134": 123_239}[reserve]
    price = wallet["standalone_spot_cost"](spend, bought, 18, 6, cap)
    before = rate_in(price["beforeGas"]["quotePerBase"])
    after = rate_in(price["withGas"]["quotePerBase"])
    assert before * bought == spend * 10**12
    assert after * bought == (spend + cap) * 10**12
    # Adjacent integer price ticks (one micro-USDC per WETH) straddle the exact break-even.
    tick = (after * 10**6) // 1
    assert Fraction(tick, 10**6) * bought < (spend + cap) * 10**12 < Fraction(tick + 1, 10**6) * bought
    assert set(wallet["standalone_spot_cost"](spend, bought, None, 6, cap)["withGas"]) == {
        "quoteAtoms",
        "baseAtoms",
    }
    print(
        f"{reserve} bps: {gas_units} incremental gas, {cap} QUOTE atoms; "
        f"before gas {float(before):.6f}, supplied cap {float(after):.6f} USDC/WETH."
    )
