#!/usr/bin/env python3
"""Compare same-budget standing v4 buy liquidity with FloorRange underwriting over 28 observed paths."""

import argparse
import json
import subprocess
import sys
from decimal import Decimal as D
from decimal import getcontext
from pathlib import Path

sys.dont_write_bytecode = True
from capture import boundary

getcontext().prec = 75
HERE = Path(__file__).resolve().parent
STUDIES = HERE.parent
Q, UNIT, ETH, SIZE = 2**96, 10**6, 10**18, 1000


def read(path):
    return json.loads(path.read_text(), parse_float=D)


def up(a, b):
    return (a + b - 1) // b


def analyze(t, obs, reference, units, rates, new_rates):
    lo, floor = (boundary(i) for i in t["range"])
    end = boundary(t["range"][1] + 10)
    opening, activation, expiry = (int(obs[k]) for k in ("openSqrt", "fundedSqrt", "endSqrt"))
    assert lo < opening < floor and activation <= floor
    mark = D(UNIT) ** -1 * ETH * (D(Q) / expiry) ** 2
    opening_price = (D(Q) / opening) ** 2
    broad_per_unit = D(Q) / opening - D(Q) / floor + D(opening - lo) / Q * opening_price
    broad = int(SIZE * UNIT / broad_per_unit)
    price_x96 = 2**288 // floor // floor
    collateral = up(up(broad * (floor - lo), Q) * price_x96, Q)
    assert abs(D(collateral) / UNIT - SIZE * t["escrow_deposit"]) < D("0.000002")
    delivered = broad * (floor - lo) // Q if t["trigger"] else 0
    writer_cash = collateral - delivered * price_x96 // Q
    # Same dilution assumption as the preceding 1,000 USDC writer study.
    depth = t["active_liquidity_equivalent_usdc"]
    dilution = depth / (depth + SIZE)
    writer_fees = [
        [D(growth) * broad / 2**128 * D("0.265") for growth in side] for side in obs["broadFeeGrowthX128"]
    ]
    for amounts, ref in zip(writer_fees, reference["writerFeeUSDC"]):
        assert abs(
            (amounts[0] + amounts[1] * (D(Q) / int(obs["exitSqrt"])) ** 2) * dilution / UNIT - ref
        ) < D("1e-9")

    # Maximum liquidity whose rounded-up currency0 deposit fits the funded USDC budget.
    narrow = collateral * floor * end // (Q * (end - floor))
    paid = up(narrow * Q * (end - floor), floor * end)
    assert paid <= collateral < up((narrow + 1) * Q * (end - floor), floor * end)
    ends = [(height, int(price)) for height, price in obs["ordinaryBlockEnds"]]
    first = next((height for height, price in ends if price >= end), None)
    removed = min(t["terminal"], first + 1) if first is not None else t["terminal"]
    if first is None:
        removal_price = expiry
    else:
        removal_price = next(p for h, p in ends if h == first)
        removal_price = next((p for h, p in ends if h == removed), removal_price)
    spot = max(floor, min(end, removal_price))
    cash = collateral - paid + narrow * Q * (end - spot) // end // spot
    weth = narrow * (spot - floor) // Q
    outcome = "full" if spot == end else "partial" if spot > floor else "quote"
    # Fixed-price flow sensitivity. Single-spacing band, continuous amounts before core rounding.
    bid_fees = [D(0), D(0)]
    added_usdc = D(0)
    observed_usdc = D(0)
    touches = 0
    touched_to_end = bool(obs["touchedSwaps"])
    for h, before, after, gross, combined in obs["touchedSwaps"]:
        if h > removed:
            break
        a, b = (max(floor, min(end, int(p))) for p in (before, after))
        i = int(b > a)
        assert a != b and combined == 625  # 500 LP + 125 directional protocol pips
        net = D(narrow) * (b - a) / Q if i else D(narrow) * Q * (a - b) / (a * b)
        new_gross = net * 1_000_000 / (1_000_000 - combined)
        bid_fees[i] += new_gross * (combined - 125) / 1_000_000
        currency_price = mark / ETH if i else D(1) / UNIT
        added_usdc += new_gross * currency_price
        observed_usdc += D(gross) * currency_price
        touches += 1

    writer_principal = D(writer_cash) / UNIT + D(delivered) / ETH * mark
    bid_principal = D(cash) / UNIT + D(weth) / ETH * mark
    fee = lambda amounts: amounts[0] / UNIT + amounts[1] / ETH * mark
    bid_mark = bid_principal + fee(bid_fees)
    writer_marks = [writer_principal + fee(f) for f in writer_fees]
    writer_diluted = [writer_principal + fee(f) * dilution for f in writer_fees]

    def metered(label):
        return int(label["receipt"]["gasUsed"], 16)

    common, cases = units["common"], units["cases"]
    funded = metered(common["writer.fund"]), metered(common["bid.add"])
    approved = [
        metered(common[k]) if t["day"] in ("2026-11-05", "2026-11-19") else 0
        for k in ("writer.approve", "bid.approve")
    ]
    closed = metered(cases["drop" if t["trigger"] else "flat"]["transactions"]["writer.close"])
    ordinary_case = {"full": "drop", "partial": "pending-reversal", "quote": "flat"}[outcome]
    removed_units = metered(cases[ordinary_case]["transactions"]["bid.remove"])
    mixed_units = metered(cases["pending-reversal"]["transactions"]["bid.remove"])
    # Where the ordinary order did trade before returning to all quote, also price the measured mixed exit.
    standing_cases = [removed_units, mixed_units if outcome == "quote" and touches else removed_units]

    def hist_rate(block):
        return (block["base_wei"] + block["median_tip_wei"]) * block["eth_usdc"] / ETH

    bid_rate = rates["settlement"]
    if first is not None:
        r = new_rates[t["day"]]
        assert r["height"] == removed and int(r["sqrt"]) == removal_price
        bid_rate = dict(**r, eth_usdc=D(ETH) / UNIT * (D(Q) / removal_price) ** 2)
    else:
        assert rates["settlement"]["height"] == t["terminal"] + 1
    assert rates["funding"]["height"] == t["funded"] + 1 and rates["settlement"]["height"] == t["exit"] + 1
    writer_gas = (
        approved[0] * hist_rate(rates["approval"])
        + funded[0] * hist_rate(rates["funding"])
        + closed * hist_rate(rates["settlement"])
    )
    bid_gas = [
        approved[1] * hist_rate(rates["approval"])
        + funded[1] * hist_rate(rates["funding"])
        + g * hist_rate(bid_rate)
        for g in standing_cases
    ]
    one_gwei = [
        mark * (approved[0] + funded[0] + closed - approved[1] - funded[1] - g) / 10**9
        for g in standing_cases
    ]
    return {
        "day": t["day"],
        "collateralUSDC": D(collateral) / UNIT,
        "closeUSDCperWETH": mark,
        "exercised": t["trigger"],
        "committedRange": t["range"],
        "ordinaryRange": [t["range"][1], t["range"][1] + 10],
        "firstFullBlock": first,
        "removalBlock": removed,
        "protectedExitBlock": t["exit"],
        "expiryBlock": t["terminal"],
        "ordinaryOutcome": outcome,
        "ordinaryTouched": touched_to_end,
        "narrowSwaps": touches,
        "standingBase": D(weth) / ETH,
        "standingQuote": D(cash) / UNIT,
        "writerBase": D(delivered) / ETH,
        "writerQuote": D(writer_cash) / UNIT,
        "standingFeeUSDC": fee(bid_fees),
        "writerFeeUSDC": [fee(f) for f in writer_fees],
        "standingWealth": bid_mark,
        "writerWealth": writer_marks,
        "writerMinusStanding": [m - bid_mark for m in writer_marks],
        "dilutedWriterMinusStanding": [m - bid_mark for m in writer_diluted],
        "writerGas": writer_gas,
        "standingGas": bid_gas,
        "differenceWithMedianGas": [m - bid_mark - writer_gas + g for m, g in zip(writer_marks, bid_gas)],
        "differenceAt1Gwei": [m - bid_mark - g for m, g in zip(writer_marks, one_gwei)],
        "writerMinusFeeFreeStanding": [m - bid_principal for m in writer_marks],
        "writerMinusStandingPrincipal": writer_principal - bid_principal,
        "extraInputUSDC": added_usdc,
        "observedInputUSDC": observed_usdc,
        "fullHorizonCarry": D(collateral) / UNIT * D("0.05") * (86400 - 93 * 60) / (86400 * 365),
        "originalWriterGasUSDC": reference["fundAndCloseGasUSDC"] + reference["standingApprovalUSDC"],
    }


def load():
    a = read(STUDIES / "v4-holdout/results.json")
    b = read(STUDIES / "v4-term-replay/results.json")
    observed = read(HERE / "observations.json")
    assert observed["digests"] == [a["eventDigest"], b["event_digest"]]
    refs = json.loads(
        subprocess.check_output([sys.executable, str(STUDIES / "floorrange-entry/replay.py"), "--json"]),
        parse_float=D,
    )["daily"]
    terms = [r["floor"] for r in a["daily"]] + b["daily"]
    gas_marks = [r["writerRates"] for r in a["daily"]] + read(STUDIES / "v4-term-replay/gas-marks.json")[
        "daily"
    ]
    units = read(HERE / "local/receipts.json")
    new_rates = {r["day"]: r for r in read(HERE / "withdrawal-rates.json")}
    rows = []
    assert len(terms) == len(refs) == len(observed["daily"]) == 28
    for t, o, ref, g in zip(terms, observed["daily"], refs, gas_marks):
        assert t["day"] == o["day"] == ref["day"] and (t["funded"], t["terminal"]) == (
            o["funded"],
            o["terminal"],
        )
        rows.append(analyze(t, o, ref, units, g, new_rates))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    rows = load()
    if args.json:
        print(json.dumps(rows, default=str, indent=2))
        return
    for label, selected in (("early", rows[:14]), ("late", rows[14:]), ("all", rows)):
        principal = sum(r["writerMinusStandingPrincipal"] for r in selected) / len(selected)
        diff = [sum(r["writerMinusStanding"][i] for r in selected) / len(selected) for i in (0, 1)]
        after = [sum(r["differenceWithMedianGas"][i] for r in selected) / len(selected) for i in (0, 1)]
        counts = {k: sum(r["ordinaryOutcome"] == k for r in selected) for k in ("full", "partial", "quote")}
        print(
            f"{label}: {counts}; covered exercises {sum(r['exercised'] for r in selected)}; "
            f"writer vs standing {diff[0]:+.6f} to {diff[1]:+.6f} USDC/term; "
            f"after median gas {after[0]:+.6f} to {after[1]:+.6f}; principal {principal:+.6f}; "
            f"WETH bought {sum(r['writerBase'] for r in selected):.8f} vs {sum(r['standingBase'] for r in selected):.8f}"
        )
    for r in rows:
        if r["ordinaryTouched"] or r["exercised"]:
            print(
                r["day"],
                r["ordinaryOutcome"],
                "floor" if r["exercised"] else "no exercise",
                f"writer minus bid {r['writerMinusStanding'][0]:+.6f} to {r['writerMinusStanding'][1]:+.6f}; "
                f"incremental / historical crossing input mark {r['extraInputUSDC']:.2f} / {r['observedInputUSDC']:.2f}",
            )


if __name__ == "__main__":
    main()
