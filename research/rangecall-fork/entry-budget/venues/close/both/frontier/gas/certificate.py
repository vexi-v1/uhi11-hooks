"""Bound buyer net saving when the fixed first-term writer breaks even, at every affordable reserve."""

from fractions import Fraction
import json
import runpy

from deposit import BOTH, FORK, affordable
from slots import BID_FIELDS, CLOSE_FIELDS, HERE

bounds = runpy.run_path(str(HERE.parent / "bound.py"))
load = bounds["load"]


def floor_gas(new_words):
    # A transaction starts with the 21,000 gas base charge. A distinct originally zero
    # storage word ending positive must incur at least one 20,000 gas SSTORE. Allow the
    # largest refund even on these charges; omit calldata, opcodes and cold-access surcharges.
    gross = 21000 + 20000 * new_words
    return gross - gross // 5


def calculate():
    d = load(HERE / "deposits.json.gz")
    refs = load(BOTH / "evening.json.gz")["20"]
    signed = load(BOTH / "morning.json.gz")["budgets"]["25"]["20"]
    q = load(BOTH / "quotes.json")
    venues = load(BOTH.parent / "market.json")["venueStates"]
    rates = load(FORK / "fees/results.json")["blocks"]

    def gas(phase, units):
        b = rates[phase]
        return (
            Fraction(units * (b["baseFeeWei"] + b["effectivePriorityWei"][1]))
            * Fraction(b["priceUSDCperWETH"])
            / 10**12
        )

    offered = affordable()
    assert [br["reserve"] for br in d["branches"]] == offered
    writer_deposit = min(br["deposit"]["gasUsed"] for br in d["branches"])
    plain_deposit = d["ordinary"]["gasUsed"]
    assert plain_deposit == refs["setups"]["plain.deposit"]["gasUsed"]
    assert signed["ordinary"]["after"]["tokens"] == [q["budgets"]["25"]["ordinary"]["morningWETH"], 0]
    buyer_gas = gas("bid", signed["ordinary"]["tx"]["gasUsed"]) + gas(
        "close", refs["rows"]["ordinary.25"]["tx"]["gasUsed"]
    )
    buyer_plain = q["budgets"]["25"]["ordinary"]["spot"]["totalUSDC"] + buyer_gas
    ordinary_exit = refs["ordinary"]["tx"]["gasUsed"]
    writer_credit = gas("open", plain_deposit - writer_deposit) + gas("child", ordinary_exit - floor_gas(0))
    marginal = bounds["marginal"]
    fee = bounds["swap_fee"]
    M = min(marginal(v["slot0"][0], fee(v)) for v in venues["bid"])
    lo = q["lot"]
    K = Fraction(2**192, bounds["sqrt_tick"](lo["ticks"][1]) ** 2)
    mark = Fraction(2**192, venues["close"][0]["slot0"][0] ** 2)
    W = lo["inventory"]
    A = bounds["BUDGET"]
    T = q["target"]
    C = lo["cashClaim"]
    assert (
        mark > K
        and T - A / M > W
        and all(marginal(v["slot0"][0], fee(v)) > max(K, M) for v in venues["close"])
    )
    bps_curve = runpy.run_path(str(FORK / "joint/assess.py"))
    at = bps_curve["ELAPSED"]
    result = {}
    for mode in ("zero", "partial", "full"):
        rows = []
        for bps in offered:
            p = bps_curve["curve"](bps, at)
            # The exact strike is 0 when q=0. For q>0 the two ceilings add less
            # than two micro-USDC. Relax the integer delivery to its real-valued upper bound.
            qcap = (p - C + writer_credit + (0 if mode == "zero" else 2)) / (mark - K)
            if mode == "zero":
                if qcap < 0:
                    continue
                amount = Fraction(0)
            elif mode == "full":
                if qcap < W:
                    continue
                amount = Fraction(W)
            else:
                if qcap < 1:
                    continue
                amount = min(qcap, Fraction(W - 1))
            residual = T - (A - p) / M - amount
            market = min(bounds["closing_lower_bound"](v, residual) for v in venues["close"])
            tokens = A + amount * K - C + market
            exercise = floor_gas(len(CLOSE_FIELDS) if mode != "zero" else 0)
            fees = gas("bid", floor_gas(len(BID_FIELDS))) + gas("close", exercise)
            rows.append((buyer_plain - tokens - fees, bps))
        margin, best = max(rows)
        result[mode] = dict(
            reserves=len(offered),
            writerFeasibleAtUpperBound=len(rows),
            highestCeilingReserveBps=best,
            highestBuyerSavingAtomsCeil=-(-margin // 1),
            nonexcluded=[b for g, b in rows if g >= 0],
        )
    return dict(
        measuredWriterDeposit=writer_deposit,
        measuredPlainDeposit=plain_deposit,
        measuredPlainExit=ordinary_exit,
        measuredPlainBuyer=[
            signed["ordinary"]["tx"]["gasUsed"],
            refs["rows"]["ordinary.25"]["tx"]["gasUsed"],
        ],
        minimumUnits=dict(
            bid=floor_gas(len(BID_FIELDS)),
            cashExercise=floor_gas(0),
            positiveExercise=floor_gas(len(CLOSE_FIELDS)),
            redemption=floor_gas(0),
        ),
        outcomes=result,
    )


if __name__ == "__main__":
    print(json.dumps(calculate(), indent=2))
