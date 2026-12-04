"""Price the frozen morning-budget alternatives and the associated writer redemptions."""

import argparse
from decimal import Decimal as D, localcontext
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
prices = runpy.run_path(str(HERE.parent / "market.py"))
FORK, TARGET = prices["FORK"], prices["TARGET"]
BUDGETS = (10, 25, 100, 500)
GAS_SCOPE = (
    "Preview only. All writer gas estimates here reuse earlier November 15 receipts by redemption token count. "
    "Use the evening signed writer redemptions for the measured comparison."
)
USDC, WETH, Q96 = 10**6, 10**18, 2**96


def load(root, name):
    return json.loads((root / name).read_text())


def ceil_div(a, b):
    return (a + b - 1) // b


def gas_usdc(prices, leg, units):
    row = prices[leg]
    rate = row["baseFeeWei"] + row["effectivePriorityWei"][1]
    return D(units * rate) * D(row["priceUSDCperWETH"]) / WETH


def capture():
    with localcontext() as ctx:
        ctx.prec = 60
        return calculate()


def calculate():
    previous = load(HERE.parent, "market.json")
    snapshots = previous["anchors"]
    bid, close = [prices["pinned"](snapshots[k]) for k in ("bid", "close")]
    venues = dict(
        bid=prices["states"](bid, snapshots["bid"]), close=prices["states"](close, snapshots["close"])
    )
    assert venues == previous["venueStates"]
    original = load(FORK, "example.json")
    terms = {20: load(FORK, "v3/original.json"), 134: load(FORK, "v3/repriced.json")}
    curve = runpy.run_path(str(FORK / "joint/assess.py"))
    sqrt_tick = runpy.run_path(str(FORK.parents[1] / "tools/rangecall-holder/tick_math.py"))["sqrt_tick"]
    low, high = map(sqrt_tick, original["lotTicks"])
    L, root = original["lotLiquidity"], snapshots["close"]["slot0"][0]
    assert low < root < high and int(prices["f"].USDC, 16) < int(prices["f"].WETH, 16)

    def strike(quantity):
        return ceil_div(ceil_div(quantity * Q96, high) * Q96, high)

    base0, inventory = L * (high - low) // Q96, L * (root - low) // Q96
    principal = L * Q96 * (high - root) // high // root
    cap = base0 * Q96 // high * Q96 // low * (high - low) // high
    assert (strike(base0), cap) == (curve["NOTIONAL"], curve["CAP"])
    claim = min(cap, max(0, principal - strike(base0 - inventory)))
    ordinary = original["writer"]["plainOutputWETH_USDC"]
    fees = [ordinary[0] - inventory, ordinary[1] - principal]
    assert all(i >= 0 for i in fees)
    rates = load(FORK, "fees/results.json")["blocks"]
    mark = D(10**12) * Q96**2 / D(root) ** 2
    ask_paid = {}
    for bps, t in terms.items():
        assert t["ordinaryLP"] == ordinary and (claim, strike(inventory)) == (t["claim"], t["strike"])
        assert t["writer"] == [
            ordinary[0] - inventory,
            ordinary[1] + t["premium"] + strike(inventory) - claim,
        ]
        ask = curve["curve"](bps, curve["ELAPSED"] - 1)
        assert curve["curve"](bps, curve["ELAPSED"]) == t["premium"]
        ask_paid[bps] = (ask, t["premium"])
    assert ask_paid[20][0] == prices["morning"]["ASK"]
    amounts = {b * USDC for b in BUDGETS}
    amounts.update(
        b * USDC - premium
        for b in BUDGETS
        for ask, premium in ask_paid.values()
        if max(ask, premium) <= b * USDC
    )
    bids = prices["price"](bid, venues["bid"], amounts, exact_input=True)

    def start(spot_spend, premium=0):
        got, venue = (
            prices["best"](venues["bid"], bids[spot_spend], exact_input=True) if spot_spend else (0, None)
        )
        return dict(
            morningSpend=premium + spot_spend,
            spotSpend=spot_spend,
            morningWETH=got,
            remaining=TARGET - got,
            morningWinner=venue,
        )

    budgets = {}
    needed = set()
    for b in BUDGETS:
        plain = start(b * USDC)
        need = plain["remaining"]
        assert need > 0
        needed.add(need)
        offers = {}
        for bps, (ask, premium) in ask_paid.items():
            term = dict(eligible=max(ask, premium) <= b * USDC, ask=ask, premium=premium, policies={})
            offers[str(bps)] = term
            if term["eligible"]:
                for label, spot in (("hold", 0), ("spend", b * USDC - premium)):
                    policy = start(spot, premium)
                    term["policies"][label] = policy
                    needed.add(policy["remaining"])
                    if policy["remaining"] > inventory:
                        needed.add(policy["remaining"] - inventory)
        budgets[str(b)] = dict(ordinary=plain, terms=offers)
    closing = prices["price"](close, venues["close"], needed, exact_input=False)
    proof = terms[20]["sellerProof"]
    open_gas = proof["writer.deposit"]["gasUsed"] - proof["plain.deposit"]["gasUsed"]
    plain_exit = proof["v3.ordinaryWithdraw"]["gasUsed"]
    exit_one = proof["writer.redeem.v3"]["gasUsed"]
    exit_two = original["receipts"]["writer.redeem"]["gasUsed"]
    assert plain_exit == original["receipts"]["plain.withdraw"]["gasUsed"]
    curator_gas = load(FORK, "v3/hybrid-repriced.json")["seriesOpen"]["gasUsed"]
    curator_cost = gas_usdc(rates, "open", curator_gas)
    for group in budgets.values():

        def close_leg(policy, bought, premium=None):
            residual = policy["remaining"] - bought
            cost, venue = prices["best"](venues["close"], closing[residual]) if residual else (0, None)
            paid, credit = (strike(bought), claim) if premium is not None else (0, 0)
            net = cost + paid - credit
            leg = dict(
                baseFromRange=bought,
                spotWETH=residual,
                strike=paid,
                claim=credit,
                spotCost=cost,
                winner=venue,
                netUSDC=net,
                totalUSDC=policy["morningSpend"] + net,
            )
            if premium is not None:
                dq = premium + paid - credit
                delta = D(dq) / USDC - D(bought) * mark / WETH
                # Additional BASE transfer when inventory remains, observed in the same November 15 partial exercise.
                txgas = exit_two if ordinary[0] > bought else exit_one
                gas_delta = gas_usdc(rates, "open", open_gas) + gas_usdc(rates, "child", txgas - plain_exit)
                leg.update(
                    writerDeltaWETH=-bought,
                    writerDeltaUSDC=dq,
                    writerMarkedUSDC=str(delta),
                    writerRedemption=[ordinary[0] - bought, ordinary[1] + dq],
                    writerExitGasProxy=txgas,
                    writerGasDeltaUSDC=str(gas_delta),
                    writerAfterGasUSDC=str(delta - gas_delta),
                    writerAfterOpeningUSDC=str(delta - gas_delta - curator_cost),
                )
            return leg

        ordinary_policy = group["ordinary"]
        ordinary_policy["spot"] = close_leg(ordinary_policy, 0)
        for term in group["terms"].values():
            for policy in term["policies"].values():
                policy["physical"] = close_leg(policy, min(inventory, policy["remaining"]), term["premium"])
                policy["cash"] = close_leg(policy, 0, term["premium"])
                policy["best"] = min(("physical", "cash"), key=lambda k: policy[k]["totalUSDC"])
                for kind in ("physical", "cash"):
                    leg = policy[kind]
                    leg["buyerSavingBeforeGasUSDC"] = ordinary_policy["spot"]["totalUSDC"] - leg["totalUSDC"]
    return dict(
        anchors=snapshots,
        venueOrder=[{k: s[k] for k in ("protocol", "fee", "pool")} for s in venues["close"]],
        target=TARGET,
        bidderFunding=2_000 * USDC,
        lot=dict(
            ticks=original["lotTicks"],
            liquidity=L,
            soldBASE=base0,
            inventory=inventory,
            closePrincipalUSDC=principal,
            cashClaim=claim,
            ordinaryWriter=ordinary,
            accruedFees=fees,
            closingUSDCperWETH=str(mark),
        ),
        gas=dict(
            scope=GAS_SCOPE,
            writerDepositDeltaUnits=open_gas,
            writerRedemptionSingleTokenUnits=exit_one,
            writerRedemptionTwoTokensProxyUnits=exit_two,
            ordinaryWithdrawUnits=plain_exit,
            openingUnits=curator_gas,
            openingUSDC=str(curator_cost),
        ),
        budgets=budgets,
        morningExactInputQuotes={str(k): bids[k] for k in sorted(bids)},
        eveningExactOutputQuotes={str(k): closing[k] for k in sorted(closing)},
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    path = parser.parse_args().output
    if path.exists():
        parser.error("Supply a new path.")
    result = capture()
    with path.open("x") as file:
        print(json.dumps(result, indent=2), file=file)
