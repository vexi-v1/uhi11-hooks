"""One-day bounds for all exercise quantities at each of the two preselected reserves."""

import gzip
import json
import runpy
from fractions import Fraction as F
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOTH = HERE.parent
bounds = runpy.run_path(str(BOTH / "frontier/bound.py"))
FORK = bounds["FORK"]
MICRO = 10**6
Q = 2**96


def load(path):
    with gzip.open(path, "rt") if path.suffix == ".gz" else path.open() as stream:
        return json.load(stream)


def floor(value):
    return value.numerator // value.denominator


def ceiling(value):
    return -floor(-value)


def sale_price_cap(venue):
    # Selling WETH is one-for-zero. Moving to a higher sqrt price weakly lowers USDC per WETH.
    lp = venue["fee"]
    protocol = (venue["slot0"][2] >> 12) if venue["protocol"] == "v4" else 0
    fee = lp + protocol - (lp * protocol // MICRO)
    return F(Q**2 * (MICRO - fee), venue["slot0"][0] ** 2 * MICRO)


def calculate():
    q = load(BOTH / "quotes.json")
    markets = load(BOTH.parent / "market.json")
    buyer = load(BOTH / "morning.json.gz")["budgets"]["25"]["20"]
    end = load(BOTH / "evening.json.gz")["20"]
    wait = load(BOTH.parent / "receipts.json.gz")["samples"]["wait"]
    sales = load(HERE / "sales.json.gz")["cases"]
    fee_marks = load(FORK / "fees/results.json")["blocks"]

    def gas(when, receipt):
        r = fee_marks[when]
        return (
            F(receipt["gasUsed"] * (r["baseFeeWei"] + r["effectivePriorityWei"][1]))
            * F(r["priceUSDCperWETH"])
            / 10**12
        )

    def balance_cost(row):
        return row["before"]["tokens"][1] - row["after"]["tokens"][1]

    B, target = 25 * MICRO, q["target"]
    lot = q["lot"]
    inventory, cash = lot["inventory"], lot["cashClaim"]
    market = markets["venueStates"]
    bid_price = min(bounds["marginal"](v["slot0"][0], bounds["swap_fee"](v)) for v in market["bid"])
    ask_prices = [bounds["marginal"](v["slot0"][0], bounds["swap_fee"](v)) for v in market["close"]]
    sale_prices = [sale_price_cap(v) for v in market["close"]]
    mark = F(Q**2, q["anchors"]["close"]["slot0"][0] ** 2)
    K = F(Q**2, bounds["sqrt_tick"](lot["ticks"][1]) ** 2)
    # Include the writer mark in this envelope even though the buyer must actually finish with zero WETH.
    J = max(mark, *sale_prices)
    assert J >= mark and bounds["sqrt_tick"](lot["ticks"][1]) > Q
    # Independently check every available full-size quote at either reserve, including sales from the Safe.
    for case in sales.values():
        assert case["anchor"] == q["anchors"]["close"]
        extra = [case[k] for k in ("ordinary", "unfundedOrdinary") if k in case]
        for row in [*extra, *case["rows"].values()]:
            if row["saleInput"]:
                for proceeds, marginal_cap in zip(row["fiveQuotes"], sale_prices, strict=True):
                    assert 0 < proceeds <= row["saleInput"] * marginal_cap
    assert min(ask_prices) > max(K, mark, bid_price) and J > max(K, bid_price)
    assert target - B / bid_price > inventory and 0 < K < mark and lot["ordinaryWriter"][0] == inventory

    # Costs are USDC atoms; a negative cancellation cost is cash gained. Each control commits at entry.
    ordinary = buyer["ordinary"]
    early_base = ordinary["after"]["tokens"][0]
    assert ordinary["before"]["tokens"] == [0, B] and ordinary["after"]["tokens"] == [early_base, 0]
    signed_close = end["rows"]["ordinary.25"]
    assert signed_close["after"]["tokens"][0] == wait["after"]["tokens"][0] == target
    gas_bought = gas("bid", ordinary["tx"])
    control_costs = {}
    for key, label in (("ordinary", "comparisons"), ("unfundedOrdinary", "unfundedComparisons")):
        sale = sales["20"][key]
        assert sale["saleInput"] == early_base and 0 <= sale["saleOutput"] <= early_base * J
        control_costs[label] = [
            B - sale["saleOutput"] + gas_bought + gas("close", sale["tx"]),
            B + balance_cost(signed_close) + gas_bought + gas("close", signed_close["tx"]),
        ]
    delayed = [F(0), balance_cost(wait) + gas("close", wait["tx"])]
    # LP may avoid all option-side gas. Credit the entire authenticated ordinary deposit and withdrawal bill.
    lp_credit = gas("open", end["setups"]["plain.deposit"]) + gas("child", end["ordinary"]["tx"])
    dt = q["anchors"]["close"]["timestamp"] - q["anchors"]["bid"]["timestamp"]
    carry = F(dt, 365 * 86400 * 20)
    result = {}
    for reserve in ("20", "134"):
        offer = q["budgets"]["25"]["terms"][reserve]
        P = offer["premium"]
        assert offer["eligible"] and P <= offer["ask"] <= B
        a = B - P
        early_cap = a / bid_price
        short = target - inventory - early_cap
        assert short > 0
        # The minimum of the five buy lower bounds also slopes at least min(ask_prices).
        # Thus both endpoint costs are minimized at the full cheap early spend and maximum delivery.
        buy_lower = min(bounds["closing_lower_bound"](v, short) for v in market["close"])
        raw = [
            B + K * inventory - cash - J * (early_cap + inventory),
            B + K * inventory - cash + buy_lower,
        ]
        # RangeCall charges two upward-rounded divisions. For positive q, Kq <= strike(q) < Kq+2 atoms.
        # For both demand outcomes every admissible exercise also pays the same cash claim, including q=0.
        writer_ceiling = P - cash + 2 + lp_credit
        # Premium/strike/claim cancel in buyer+writer payoff; where a check is inconclusive retain the bound.
        joint_cost = [a + mark * inventory - J * (early_cap + inventory), a + mark * inventory + buy_lower]
        sensitivity = {}
        for funding_case, early in control_costs.items():
            tests = {}
            for label, carry_on_early in (("datedGas", F(0)), ("datedGasAndFivePercentCarry", carry)):
                early_cost = [v + B * carry_on_early for v in early]
                cross = {F(0), F(1)}
                diffs = [v - c for v, c in zip(delayed, early_cost)]
                if diffs[1] != diffs[0]:
                    crossing = -diffs[0] / (diffs[1] - diffs[0])
                    if 0 < crossing < 1:
                        cross.add(crossing)

                def interpolate(pair, prob):
                    return (1 - prob) * pair[0] + prob * pair[1]

                def control(prob, entry_cost):
                    return min(interpolate(entry_cost, prob), interpolate(delayed, prob))

                # The difference from the cheaper feasible ex-ante policy is piecewise linear.
                # All extrema are at endpoints or at a true switch between the two entry policies.
                loss = min(interpolate(raw, p) - control(p, early_cost) for p in cross)
                writer_bound = writer_ceiling + P * carry_on_early
                joint = max(
                    control(p, early_cost) + lp_credit + P * carry_on_early - interpolate(joint_cost, p)
                    for p in cross
                )
                tests[label] = {
                    "ordinarySpend25CostCeilAtoms": list(map(ceiling, early_cost)),
                    "ordinaryWaitCostCeilAtoms": list(map(ceiling, delayed)),
                    "ordinaryDecisionSwitches": [str(p) for p in sorted(cross) if p not in (0, 1)],
                    "buyerLossVsBestOrdinaryFloorAtoms": floor(loss),
                    "buyerLossVsSpend25FloorAtoms": [floor(s - o) for s, o in zip(raw, early_cost)],
                    "writerGainCeilAtoms": ceiling(writer_bound),
                    "aggregateGainCeilAtoms": ceiling(joint),
                    "excludedBy": [
                        name
                        for name, excluded in (("buyer", loss > 0), ("writer", writer_bound < 0))
                        if excluded
                    ],
                }
            sensitivity[funding_case] = tests
        result[reserve] = dict(premium=P, buyerCostFloorAtoms=list(map(floor, raw)), **sensitivity)
    assert all(
        row["excludedBy"] for term in result.values() for key in control_costs for row in term[key].values()
    )
    return {
        "branchOrder": ["cancelled", "confirmed"],
        "units": "USDC atoms, WETH wei",
        "fundingCases": {
            "comparisons": "1,975 USDC released at close",
            "unfundedComparisons": "zero release on cancellation",
        },
        "carrySensitivity": "Charge the ordinary buyer simple carry on 25 USDC. Grant the option buyer free financing and the writer hypothetical carry on the whole premium, although it was redeemed at close.",
        "target": target,
        "inventory": inventory,
        "cashClaim": cash,
        "budget": B,
        "writerOrdinaryGasCreditCeilAtoms": ceiling(lp_credit),
        "morningCostFloorAtomsPerWei": str(bid_price),
        "closingSellCeilingAtomsPerWei": str(J),
        "strikeFloorAtomsPerWei": str(K),
        "writerMarkAtomsPerWei": str(mark),
        "reserves": result,
    }


if __name__ == "__main__":
    print(json.dumps(calculate(), indent=2))
