"""Bound every FloorRange fee share using the observed direct pool flow."""

import argparse
import json
from collections import Counter
from datetime import date
from decimal import Decimal as D
from decimal import getcontext
from pathlib import Path
from statistics import mean

from capture import DAY, DONATE, HERE, MODIFY, OLD, POOL, SWAP

getcontext().prec = 60
Q96, TICK = D(2**96), D("1.0001")
PIPS = 1_000_000
SIZE = D(1000)
RESEARCH = HERE.parents[1]


def gas(rate, receipt, height):
    assert rate[0] == height
    eth_mark = (Q96 / D(rate[4])) ** 2 * 10**12
    return D(receipt["gas_used"]) * (rate[2] + rate[3]) * eth_mark / 10**18


def upper_atoms(gross, fee_pips, rounding_allowance):
    return min(gross, (gross * fee_pips + PIPS - 1) // PIPS + rounding_allowance)


def calc(obs):
    assert obs["pool"] == POOL
    cash = D(json.loads((RESEARCH / "floorrange-cash/results.json").read_text())["cashShare"])
    units = json.loads((RESEARCH / "v4-term-replay/atomic-writer-gas.json").read_text())
    log_counts = Counter(l[3] for l in obs["logs"])
    assert log_counts[DONATE] == 0 and set(log_counts) <= {SWAP, MODIFY}
    assert len(obs["daily"]) == 28 and sorted(obs["logs"], key=lambda l: (l[0], l[2])) == obs["logs"]
    previous = obs["first"]
    rows = []
    for r in obs["daily"]:
        assert r["opening"] == previous and r["opening"] < r["funded"] <= r["exit"] <= r["terminal"]
        previous = r["terminal"]
        center = r["openingTick"] // 60 * 60
        lo, hi = (TICK ** (D(t) / 2) for t in (center - 840, center + 840))
        sp = D(r["openSqrt"]) / Q96
        end = D(r["exitSqrt"]) / Q96
        assert lo < sp < hi
        start_price = 1 / sp**2
        end_price = 1 / end**2
        deposit = 1 / sp - 1 / hi + (sp - lo) * start_price
        collateral = SIZE * (hi - lo) / hi**2 / deposit
        transfer = SIZE * (hi - lo) * (1 / hi**2 - end_price) / deposit if r["exercised"] else D(0)
        assert transfer >= 0
        removed = min(hi, max(lo, end))
        principal = SIZE * (1 / removed - 1 / hi + (removed - lo) * end_price) / deposit
        midnight = (date.fromisoformat(r["day"]) - date(1970, 1, 1)).days * DAY
        carry = collateral * D("0.05") * (r["exitTime"] - midnight - 93 * 60) / (365 * DAY)

        gas_cost = gas(r["fundRate"], units["guarded_funding"], r["funded"] + 1)
        path = "full_exercise" if r["exercised"] else "no_exercise"
        gas_cost += gas(r["closeRate"], units["closes"][path]["combined"], r["exit"] + 1)
        if r["approvalRate"] is not None:
            gas_cost += gas(r["approvalRate"], units["approval"], r["funded"])

        pre = post = whole = stress = absolute_stress = 0
        tick = r["openingTick"]
        count = 0
        turnover = [0, 0]
        for h, _, _, kind, data in obs["logs"]:
            if kind != SWAP or not r["opening"] < h <= r["terminal"]:
                continue
            a0, a1, _, _, next_tick, combined = OLD["WORDS"](data)
            signed = [v - 2**256 if v >= 2**255 else v for v in (a0, a1)]
            input_index = 0 if signed[0] < 0 else 1
            gross = -signed[input_index]
            assert gross > 0 and signed[1 - input_index] > 0 and combined == 3499
            # All intermediate step endpoints are spacing-aligned ticks/bitmap edges,
            # apart from the initial and final partial step; allow three extra.
            steps = abs(next_tick // 60 - tick // 60) + 3
            tick = next_tick

            mark = D(1) / 10**6 if input_index == 0 else end_price / D(10**6)
            fee = mark * upper_atoms(gross, 3000, 2 * steps)
            all_in = mark * upper_atoms(gross, combined, steps)  # even assign the protocol fee to the LP
            whole += fee
            stress += max(all_in, fee)
            # More than the entire number of usable spacing-60 ticks in v4, per swap.
            absolute_stress += mark * upper_atoms(gross, combined, 30_000)
            if h <= r["funded"]:
                pre += fee
            elif h <= r["exit"]:
                post += fee
            turnover[input_index] += gross
            count += 1
        rows.append(
            {
                "day": r["day"],
                "trigger": r["exercised"],
                "count": count,
                "turnover": turnover,
                "collateral": collateral,
                "principal": principal,
                "transfer": transfer,
                "carry": carry,
                "gas": gas_cost,
                "cost": carry + gas_cost,
                "capPost": post,
                "capPre": pre,
                "capWhole": whole,
                "stress": stress,
                "absoluteStress": absolute_stress,
                "cash": cash,
                "observedDepthUSDC": r["depth"] * deposit / D(10**6),
            }
        )
    assert previous == obs["last"] and sum(r["count"] for r in rows) == log_counts[SWAP]
    return rows


def summarize(rows):
    mean_of = lambda k: mean(D(r[k]) for r in rows)

    def tail(lst):
        return mean(sorted(lst)[: 3 * len(rows) // 14])

    k = rows[0]["cash"]
    plain = [r["principal"] for r in rows]
    plain_hi = [v + r["capPre"] + r["capPost"] for v, r in zip(plain, rows)]
    cash_lo = [SIZE * k + (1 - k) * v for v in plain]
    cash_hi = [SIZE * k + (1 - k) * v for v in plain_hi]
    protected_lo = [v + r["transfer"] for v, r in zip(plain, rows)]

    def tail_gap(share):
        protected_hi = [v + r["capPre"] + (1 - share) * r["capPost"] for v, r in zip(protected_lo, rows)]
        return {
            "covered": [tail(protected_lo), tail(protected_hi)],
            "minusPlain": [tail(protected_lo) - tail(plain_hi), tail(protected_hi) - tail(plain)],
            "minusCash": [tail(protected_lo) - tail(cash_hi), tail(protected_hi) - tail(cash_lo)],
        }

    fee, transfer, cost = mean_of("capPost"), mean_of("transfer"), mean_of("cost")
    upper = fee / 2 - transfer - cost
    stress = mean_of("stress") / 2 - transfer - cost
    assert upper <= stress < 0
    no_claim_or_gas = mean_of("absoluteStress") / 2 - mean_of("carry")
    assert no_claim_or_gas < 0
    at_zero, at_cap = tail_gap(0), tail_gap(D(".5"))
    if min(at_cap["minusCash"][0], at_cap["minusPlain"][0]) >= 0:
        lp_interval = [0, 500_000]
    elif min(at_zero["minusCash"][1], at_zero["minusPlain"][1]) < 0:
        lp_interval = []
    else:
        lp_interval = None  # The conservative fee bounds alone would not fix this threshold.
    return {
        "n": len(rows),
        "swaps": sum(r["count"] for r in rows),
        "daysWithSwap": sum(r["count"] > 0 for r in rows),
        "transfers": sum(r["trigger"] for r in rows),
        "grossInputUSDC": D(sum(r["turnover"][0] for r in rows)) / 10**6,
        "grossInputWETH": D(sum(r["turnover"][1] for r in rows)) / 10**18,
        "capPost": fee,
        "capWhole": mean_of("capWhole"),
        "wholeAllFeeStress": mean_of("stress"),
        "meanCollateral": mean_of("collateral"),
        "meanProtection": transfer,
        "meanCarry": mean_of("carry"),
        "meanGas": mean_of("gas"),
        "writerUpperAt50": upper,
        "writerUpperAt50WithWholeDayAllFees": stress,
        "absoluteStressCarryOnlyAt50": no_claim_or_gas,
        "writerUpperNoGasCarryAt50": fee / 2 - transfer,
        "requiredShareLowerBoundPct": 100 * (cost + transfer) / fee if fee else None,
        "jointSharePips": [],
        "writerSharePipsPassingLPTail": lp_interval,
        "plainTail": [tail(plain), tail(plain_hi)],
        "cashTail": [tail(cash_lo), tail(cash_hi)],
        "atZero": at_zero,
        "at50": at_cap,
        "depthRange": [
            min(r["observedDepthUSDC"] for r in rows),
            max(r["observedDepthUSDC"] for r in rows),
        ],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--json", action="store_true")
    p.add_argument("--input", type=Path, default=HERE / "observations.json")
    a = p.parse_args()
    rows = calc(json.loads(a.input.read_text()))
    reports = {k: summarize(g) for k, g in [("early", rows[:14]), ("late", rows[14:]), ("pooled", rows)]}
    if a.json:
        print(json.dumps({"windows": reports, "daily": rows}, indent=2, default=str))
    else:
        for k, x in reports.items():
            print(
                f"{k}: {x['swaps']} swaps, {x['transfers']} exercises, mean collateral {x['meanCollateral']:.4f} USDC; "
                f"writer at 50% <= {x['writerUpperAt50']:.6f} USDC per term; LP worst-tail vs cash at 50% "
                f"{x['at50']['minusCash'][0]:+.6f} to {x['at50']['minusCash'][1]:+.6f}; joint interval empty."
            )
