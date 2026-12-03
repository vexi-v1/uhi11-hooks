"""Use each signed strategy's two state-contingent costs to solve its ex ante participation inequalities."""

from fractions import Fraction as F
import gzip
from itertools import product
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOTH = HERE.parent
CLOSE = BOTH.parent
FORK = CLOSE.parents[2]
USDC = 10**6
WETH = 10**18
CAP = 25 * USDC
LIFETIME = 2000 * USDC


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)


def pretty(x):
    return f"{float(x):.6f}"


def interval(conditions):
    """Intersect affine inequalities in p with [0, 1]. Each triple is (at 0, at 1, strict)."""
    low, high = F(0), F(1)
    for cancel, confirm, strict in conditions:
        if cancel == confirm:
            if cancel < 0 or (strict and cancel == 0):
                return None
            continue
        cross = -cancel / (confirm - cancel)
        if confirm > cancel:
            low = max(cross, low)
        else:
            high = min(cross, high)
    if low > high:
        return None

    def allowed(p):
        return all(
            ((1 - p) * a + p * b > 0 if strict else (1 - p) * a + p * b >= 0) for a, b, strict in conditions
        )

    if low == high and not allowed(low):
        return None
    return dict(low=str(low), high=str(high), lowIncluded=allowed(low), highIncluded=allowed(high))


def analyze():
    quotes = read(BOTH / "quotes.json")
    market = quotes["budgets"]["25"]
    early = read(BOTH / "morning.json.gz")["budgets"]["25"]
    late = read(BOTH / "evening.json.gz")
    wait = read(CLOSE / "receipts.json.gz")["samples"]["wait"]
    sales = read(HERE / "sales.json.gz")
    cancels = sales["cases"]
    rates = read(FORK / "fees/results.json")["blocks"]
    mark = F(quotes["lot"]["closingUSDCperWETH"])
    duration = rates["close"]["timestamp"] - rates["bid"]["timestamp"]
    carry = F(duration, 365 * 86400 * 20)
    quantity = quotes["target"]
    assert quantity == 750 * 10**15 and quotes["bidderFunding"] == LIFETIME

    def fee(phase, units):
        r = rates[phase]
        return F(units * (r["baseFeeWei"] + r["effectivePriorityWei"][1]), WETH) * F(r["priceUSDCperWETH"])

    def tokens(state):
        return state["tokens"] if isinstance(state, dict) else state

    def cost(final_wallet, entry_gas, exit_gas, target, initial=LIFETIME):
        assert final_wallet[0] == target
        return F(initial - final_wallet[1], USDC) + fee("bid", entry_gas) + fee("close", exit_gas)

    def deposit_and_redeem(reserve, receipt):
        s = late[reserve]
        ordinary = s["ordinary"]
        writer = receipt["writer"]
        setup = s["setups"]
        base_delta, quote_delta = [x - y for x, y in zip(writer["out"], ordinary["out"])]
        entry = setup["writer.deposit"]["gasUsed"] - setup["plain.deposit"]["gasUsed"]
        exit_delta = writer["tx"]["gasUsed"] - ordinary["tx"]["gasUsed"]
        return (
            F(base_delta, WETH) * mark + F(quote_delta, USDC) - fee("open", entry) - fee("child", exit_delta)
        )

    ordinary_late = late["20"]["rows"]["ordinary.25"]
    ordinary_sale = cancels["20"]["ordinary"]
    early_gas = early["20"]["ordinary"]["tx"]["gasUsed"]
    ordinary = dict(
        wait=dict(
            cancel=F(0),
            confirm=cost(wait["after"]["tokens"], 0, wait["tx"]["gasUsed"], quantity),
            entrySpend=0,
        ),
        buy25=dict(
            cancel=cost(tokens(ordinary_sale["walletAfter"]), early_gas, ordinary_sale["tx"]["gasUsed"], 0),
            confirm=cost(
                ordinary_late["after"]["tokens"], early_gas, ordinary_late["tx"]["gasUsed"], quantity
            ),
            entrySpend=CAP,
        ),
    )
    no_release = cancels["20"]["unfundedOrdinary"]
    ordinary["wait"]["unfundedCancel"] = F(0)
    ordinary["buy25"]["unfundedCancel"] = cost(
        tokens(no_release["walletAfter"]), early_gas, no_release["tx"]["gasUsed"], 0, CAP
    )
    points = {}
    for reserve, term in market["terms"].items():
        setup = late[reserve]["setups"]
        opening = fee("open", setup["series.open"]["gasUsed"])
        assert early[reserve]["premium"] == late[reserve]["premium"] == term["premium"]
        for allocation, entry in term["policies"].items():
            entry_spend = entry["morningSpend"]
            morning_gas = early[reserve]["bid"]["tx"]["gasUsed"]
            if allocation == "spend":
                morning_gas += early[reserve]["spend"]["tx"]["gasUsed"]
            modes = {}
            for mode in ("cash", "physical"):
                confirmed = late[reserve]["rows"]["25." + allocation][mode]
                cancelled = cancels[reserve]["rows"][allocation + "." + mode]
                before = tokens(cancelled["walletBefore"])
                after = tokens(cancelled["walletAfter"])
                leg = entry[mode]
                assert cancelled["saleInput"] == entry["morningWETH"] + leg["baseFromRange"]
                assert cancelled["claim"] == leg["claim"] and cancelled["strike"] == leg["strike"]
                assert (
                    before == confirmed["before"]["tokens"] == [entry["morningWETH"], LIFETIME - entry_spend]
                )
                assert after == [0, before[1] + leg["claim"] - leg["strike"] + cancelled["saleOutput"]]
                funding = max(0, leg["strike"] - leg["claim"])
                modes[mode] = dict(
                    cancel=cost(after, morning_gas, cancelled["tx"]["gasUsed"], 0),
                    confirm=cost(
                        confirmed["after"]["tokens"], morning_gas, confirmed["tx"]["gasUsed"], quantity
                    ),
                    writer=deposit_and_redeem(reserve, confirmed),
                    redemption=confirmed["writer"]["out"],
                    cancelAdditionalCash=max(0, funding - (CAP - entry_spend)),
                    cancelMinStartingCash=funding,
                    finalCancelSafe=after,
                    cancelOutput=cancelled["saleOutput"],
                    cancelSaleMarkedUSDC=F(cancelled["saleInput"], WETH) * mark,
                    cancelEveningGas=cancelled["tx"]["gasUsed"],
                    confirmEveningGas=confirmed["tx"]["gasUsed"],
                )
                if funding <= CAP - entry_spend:
                    unfunded = cancels[reserve]["rows"]["unfunded." + allocation + "." + mode]
                    wallet = tokens(unfunded["walletAfter"])
                    assert wallet[0] == 0 and wallet[1] + LIFETIME - CAP == after[1]
                    modes[mode]["unfundedCancel"] = cost(
                        wallet, morning_gas, unfunded["tx"]["gasUsed"], 0, CAP
                    )
                    modes[mode]["unfundedWalletAfter"] = wallet
                    modes[mode]["unfundedEveningGas"] = unfunded["tx"]["gasUsed"]
            points[(reserve, allocation)] = dict(
                modes=modes, spend=entry_spend, beneficiary=opening, morningGas=morning_gas
            )

    def scenarios(with_carry, release):
        summary = {}
        cancelled_key = "cancel" if release else "unfundedCancel"
        for reserve in market["terms"]:
            policies = {}
            for allocation in ("hold", "spend"):
                point = points[reserve, allocation]
                modes = point["modes"]
                possible = [k for k, v in modes.items() if release or not v["cancelAdditionalCash"]]
                first = min(possible, key=lambda k: modes[k][cancelled_key])
                second = min(modes, key=lambda k: modes[k]["confirm"])
                for a, b in product(possible, modes):
                    cot = F(point["spend"], USDC) * carry if with_carry else F(0)
                    endpoints = (modes[a][cancelled_key] + cot, modes[b]["confirm"] + cot)
                    # The hook escrows the bid. This writer redeemed its premium at the close.
                    # Its full one-WETH capital commitment is shared with the plain LP.
                    writer = (modes[a]["writer"], modes[b]["writer"])
                    buyer_rules = [
                        (
                            o[cancelled_key]
                            + (F(o["entrySpend"], USDC) * carry if with_carry else 0)
                            - endpoints[0],
                            o["confirm"]
                            + (F(o["entrySpend"], USDC) * carry if with_carry else 0)
                            - endpoints[1],
                            True,
                        )
                        for o in ordinary.values()
                    ]
                    policies[(allocation, a, b)] = dict(
                        endpoints=endpoints,
                        rational=(a == first and b == second),
                        buyerRules=buyer_rules,
                        writer=writer,
                        opening=point["beneficiary"],
                    )
            report = {}
            for (allocation, a, b), v in policies.items():
                if not v["rational"]:
                    continue
                rules = list(v["buyerRules"])
                # Fix the entry allocation before the customer's need is known.
                for (other, _, _), r in policies.items():
                    if r["rational"] and other != allocation:
                        rules.append(tuple(x - y for x, y in zip(r["endpoints"], v["endpoints"])) + (False,))
                writer = v["writer"]
                opening = v["opening"]
                report[allocation] = dict(
                    cancel=a,
                    confirm=b,
                    buyer=interval(rules),
                    writer=interval([(*writer, True)]),
                    joint=interval(rules + [(*writer, True)]),
                    jointIfWriterOpens=interval(rules + [(writer[0] - opening, writer[1] - opening, True)]),
                )
            commitments = {}
            for key, v in policies.items():
                eligible = interval(v["buyerRules"] + [(*v["writer"], True)])
                if eligible:
                    commitments[".".join(key)] = eligible
            summary[reserve] = dict(rationalChoices=report, jointIfCanPrecommit=commitments)
        return summary

    # A single atomic morning signature uses the displayed ask to allocate spot cash.
    # Its small USDC residual changes the closing transfer gas when no later funding arrives.
    atomic = read(BOTH / "entry-batch/receipts.json.gz")["20"]["branches"]["atomic"][0]
    sale = sales["atomic20"]["rows"]["unfunded.atomic.cash"]
    assert atomic["after"]["wallet"] == sale["walletBefore"]
    assert atomic["after"]["nonce"] == sale["nonceBefore"] == 2
    assert atomic["after"]["right"] == sale["beforeRight"] == 1
    assert sale["release"] == 0 and sale["physical"] == 0
    atomic_cancel = cost(sale["walletAfter"], atomic["tx"]["gasUsed"], sale["tx"]["gasUsed"], 0, CAP)
    return dict(
        atomic20NoRelease=dict(
            gas=[atomic["tx"]["gasUsed"], sale["tx"]["gasUsed"]],
            finalWallet=sale["walletAfter"],
            costUSDC=pretty(atomic_cancel),
            savingVsOrdinaryUSDC=pretty(ordinary["buy25"]["unfundedCancel"] - atomic_cancel),
        ),
        ordinary={
            k: {a: pretty(v[a]) for a in ("cancel", "confirm", "unfundedCancel")} for k, v in ordinary.items()
        },
        spot25DominatesAtBothEndpoints=all(
            ordinary["buy25"][s] < ordinary["wait"][s] for s in ("cancel", "confirm", "unfundedCancel")
        ),
        routes={
            ".".join((r, a)): dict(
                morningSpend=x["spend"],
                morningGas=x["morningGas"],
                curator=pretty(x["beneficiary"]),
                modes={
                    m: {k: pretty(v) if isinstance(v, F) else v for k, v in row.items()}
                    for m, row in x["modes"].items()
                },
            )
            for (r, a), x in points.items()
        },
        expected={
            k: scenarios(c, r)
            for k, c, r in (
                ("funded", False, True),
                ("fundedWithCarry", True, True),
                ("noCancellationRelease", False, False),
                ("noCancellationReleaseWithCarry", True, False),
            )
        },
    )


if __name__ == "__main__":
    print(json.dumps(analyze(), indent=2))
