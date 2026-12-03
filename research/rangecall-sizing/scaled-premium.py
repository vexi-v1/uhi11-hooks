#!/usr/bin/env python3
"""Check the same two participants, trade paths and costs at three fixed token sizes."""

import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from decimal import Decimal as D

sys.dont_write_bytecode = True
import measure as m
from run import calldata

joint = runpy.run_path(str(Path(__file__).with_name("joint-premium.py")))
GAS_QUOTE = joint["QUOTE_PER_GAS_AT_1_GWEI"]


def intersection(row):
    bounds = [v["intervals"]["1"] for v in row["noBidControls"].values()]
    return max(D(b["writerMinimum"]) for b in bounds), min(D(b["buyerMaximum"]) for b in bounds)


def schedule(env, floor, ceiling):
    """Find the actual Dutch seconds inside the interval and the price nearest its midpoint."""
    n = env.node
    lower, upper = floor * m.UNIT, ceiling * m.UNIT
    midpoint = (lower + upper) / 2
    query = {"from": env.buyer, "to": env.hook, "data": calldata("quote(uint256)", 1)}
    prices = {}

    def ask(second):
        if second not in prices:
            snap = n.rpc("evm_snapshot")
            n.rpc("evm_setNextBlockTimestamp", env.start + second)
            n.rpc("evm_mine")
            prices[second] = m.words(n.rpc("eth_call", query, "latest"))[0]
            m.check(n.rpc("evm_revert", snap), "Could not restore auction state")
        return prices[second]

    def first(predicate):
        # The contract's Dutch ask is nonincreasing over seconds 0 through 3599.
        left, right = 0, 3600
        while left < right:
            middle = (left + right) // 2
            if predicate(ask(middle)):
                right = middle
            else:
                left = middle + 1
        return left

    beginning, end = first(lambda price: price <= upper), first(lambda price: price < lower) - 1
    if beginning > end or beginning == 3600 or end < 0:
        return None
    seconds = range(beginning, end + 1)
    m.check(all(lower <= ask(s) <= upper for s in seconds), "Dutch quote outside the joint interval")
    m.check((beginning == 0 or ask(beginning - 1) > upper) and (end == 3599 or ask(end + 1) < lower),
            "Quoted boundary was not the first or last qualifying second")
    chosen = min(seconds, key=lambda s: (abs(D(ask(s)) - midpoint), s))
    return dict(first=beginning, last=end, count=len(seconds), chosen=chosen,
                midpointQuote=str(midpoint / m.UNIT), chosenPrice=ask(chosen), firstPrice=ask(beginning), lastPrice=ask(end))


def compact(row):
    right = row["right"]
    controls = {}
    for name, side in row["noBidControls"].items():
        controls[name] = dict(interval=side["intervals"]["1"], spotPaid=side["spotQuote"],
                              buyerExtraGas=side["extraBuyerGas"], writerExtraGas=side["extraWriterGas"],
                              buy=side["operations"]["spot"], withdraw=side["operations"]["withdraw"],
                              buyerFinal=side["buyerFinal"], plainWriterFinal=side["writerFinal"],
                              noBidTraderGas=[r["gas"] for r in side["externalTrader"]])
    floor, ceiling = intersection(row)
    opening = row["opening"]["gas"]
    hook_move, plain_move = (t["gas"] for t in right["externalTrader"])
    return dict(intersection=dict(writerMin=str(floor), buyerMax=str(ceiling), width=str(ceiling - floor)),
                capital=row["capital"], buyerFunding=row["initialBuyerWallet"], writerFunding=row["initialWriterWallet"],
                paidPremium=right["premium"], buyerFinal=right["buyerFinal"], enrolledWriterFinal=right["writerFinal"],
                buyerGas=right["buyerGas"], writerGas=right["writerGas"], bid=right["bid"], exercise=right["exercise"],
                redeem=right["redeem"], curatorGas=opening, curatorCostQuote=str(opening * GAS_QUOTE),
                commonTraderGas=[hook_move, plain_move], incrementalTraderCostQuote=str((hook_move - plain_move) * GAS_QUOTE),
                controls=controls)


def main():
    subprocess.run(["forge", "build", "--quiet", "--offline"], cwd=m.ROOT,
                   env={**os.environ, "FOUNDRY_PROFILE": "default"}, check=True)
    results = {}
    original_times = None
    for scale in (1, 10, 100):
        baseline = joint["run"](scale=scale, audit_capital=True)
        floor, ceiling = intersection(baseline)
        details = dict(calibration=compact(baseline), qualifiedSchedule=None)
        times = baseline["capital"]["traderTimestamps"] + [baseline["capital"]["exerciseTimestamp"]]
        if original_times is None:
            original_times = times
        m.check(times == original_times and baseline["capital"]["bought"] == m.REQUEST * scale,
                "The market clock or normalized order size changed")
        if floor <= ceiling:
            def choose(env):
                details["qualifiedSchedule"] = schedule(env, floor, ceiling)
                return details["qualifiedSchedule"]["chosen"] if details["qualifiedSchedule"] else 1800

            replay = joint["run"](scale=scale, choose_second=choose, audit_capital=True)
            if details["qualifiedSchedule"]:
                window = details["qualifiedSchedule"]
                m.check(replay["right"]["premium"] == window["chosenPrice"] and
                        replay["capital"]["bidTimestamp"] == replay["capital"]["auctionStart"] + window["chosen"],
                        "Bid time or actual paid premium disagrees with selected ask")
                m.check(replay["capital"]["traderTimestamps"] + [replay["capital"]["exerciseTimestamp"]] == times,
                        "Changing the bid time changed the market or exit clock")
                for name, side in replay["noBidControls"].items():
                    gains = side["intervals"]["1"]
                    m.check(D(gains["writerAtActualPremium"]) >= 0 and D(gains["buyerAtActualPremium"]) >= 0 and
                            side["moveEvent"] == baseline["noBidControls"][name]["moveEvent"],
                            "Selected premium failed a signed participant or changed the price path")
                details["signedSelected"] = compact(replay)
        results[scale] = details
    m.check([s for s, case in results.items() if case["qualifiedSchedule"]] == [100],
            "The two negative controls or qualified scale changed")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
