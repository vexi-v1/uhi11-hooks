"""Reconcile signed morning and evening wallets and compare actual buyer, writer and curator costs."""

import json
from decimal import Decimal as D

from evening import HERE, TARGET, PRICES
from execute import FEES, gas_usdc, load


def outcomes():
    market = load(PRICES)
    morning = load(HERE / "morning.json.gz")["budgets"]
    evening = load(HERE / "evening.json.gz")
    marks = load(FEES)["blocks"]
    results = {}
    for budget, bucket in market["budgets"].items():
        cases = {}
        for reserve, term in bucket["terms"].items():
            if not term["eligible"]:
                assert max(term["ask"], term["premium"]) > int(budget) * 10**6
                cases[reserve] = {"eligible": False}
                continue
            first, last = morning[budget][reserve], evening[reserve]
            assert first["initial"]["tokens"] == [0, int(budget) * 10**6]
            assert first["ask"] == term["ask"] and first["premium"] == last["premium"] == term["premium"]
            control = evening["20"]["rows"]["ordinary." + budget]
            early = first["ordinary"]
            ordinary_tokens = bucket["ordinary"]["spot"]["totalUSDC"]
            assert early["after"]["tokens"][0] == control["before"]["tokens"][0]
            assert control["after"]["tokens"] == [TARGET, market["bidderFunding"] - ordinary_tokens]
            ordinary_cost = (
                D(ordinary_tokens) / 10**6
                + gas_usdc(marks["bid"], early["tx"]["gasUsed"])
                + gas_usdc(marks["close"], control["tx"]["gasUsed"])
            )
            setup = last["setups"]
            curator = gas_usdc(marks["open"], setup["series.open"]["gasUsed"])
            writer_entry = gas_usdc(
                marks["open"], setup["writer.deposit"]["gasUsed"] - setup["plain.deposit"]["gasUsed"]
            )
            routes = {}
            for allocation, policy in term["policies"].items():
                morning_end = first["spend" if allocation == "spend" else "bid"]["after"]
                assert (
                    morning_end["tokens"]
                    == [policy["morningWETH"], int(budget) * 10**6 - policy["morningSpend"]]
                    and morning_end["right"] == 1
                )
                early_gas = first["bid"]["tx"]["gasUsed"] + (
                    first["spend"]["tx"]["gasUsed"] if allocation == "spend" else 0
                )
                for mode in ("physical", "cash"):
                    end = last["rows"][budget + "." + allocation][mode]
                    leg = policy[mode]
                    writer = end["writer"]
                    assert end["before"]["tokens"] == [
                        morning_end["tokens"][0],
                        morning_end["tokens"][1] + market["bidderFunding"] - int(budget) * 10**6,
                    ]
                    assert (
                        end["before"]["nonce"] == morning_end["nonce"]
                        and end["before"]["right"] == morning_end["right"]
                    )
                    assert end["after"]["tokens"] == [TARGET, market["bidderFunding"] - leg["totalUSDC"]]
                    cost = (
                        D(leg["totalUSDC"]) / 10**6
                        + gas_usdc(marks["bid"], early_gas)
                        + gas_usdc(marks["close"], end["tx"]["gasUsed"])
                    )
                    writer_delta = [a - b for a, b in zip(writer["out"], last["ordinary"]["out"])]
                    assert writer_delta == [leg["writerDeltaWETH"], leg["writerDeltaUSDC"]]
                    writer_mark = (
                        D(writer_delta[0]) * D(market["lot"]["closingUSDCperWETH"]) / 10**18
                        + D(writer_delta[1]) / 10**6
                    )
                    writer_gas = writer_entry + gas_usdc(
                        marks["child"], writer["tx"]["gasUsed"] - last["ordinary"]["tx"]["gasUsed"]
                    )
                    w, b = writer_mark - writer_gas, ordinary_cost - cost
                    routes[allocation + "." + mode] = dict(
                        tokenCostUSDC=leg["totalUSDC"],
                        morningGas=early_gas,
                        eveningGas=end["tx"]["gasUsed"],
                        buyerCost=cost,
                        buyerSaving=b,
                        writerGain=w,
                        openingCost=curator,
                        writerPaysOpening=w - curator,
                        buyerPaysOpening=b - curator,
                        bothCoverOwnGas=min(w, b) >= 0,
                        canShareOpening=min(w, b) >= 0 and w + b >= curator,
                    )
            selected = min(routes, key=lambda k: routes[k]["buyerCost"])
            cases[reserve] = dict(
                eligible=True,
                ordinaryCost=ordinary_cost,
                ordinaryMorningGas=early["tx"]["gasUsed"],
                ordinaryEveningGas=control["tx"]["gasUsed"],
                bestForBuyer=selected,
                routes=routes,
            )
        results[budget] = cases
    return results


if __name__ == "__main__":
    print(json.dumps(outcomes(), default=str, indent=2))
