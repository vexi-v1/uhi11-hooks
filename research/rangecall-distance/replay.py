#!/usr/bin/env python3
"""Compare two fixed RangeCall opening distances over the same 28 documented pool paths."""
import argparse
from collections import Counter
from decimal import Decimal as D
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
BASELINE = runpy.run_path(str(HERE.parent / "rangecall-reserve/replay.py"))
Q96, WETH, USDC, TARGET = (BASELINE[name] for name in ("Q96", "WETH", "USDC", "TARGET"))
DISTANCES = (200, 100)
WIDTH = 490
BID_LIMIT = 10 * USDC


def crossed(lows, tick):
    return next((height for height, raw_tick in lows if raw_tick < tick), None)


def principal(liquidity, lower, upper, sqrt):
    # WETH is currency1. Clamp the price before calculating principal returned by a full removal.
    price = min(upper, max(lower, sqrt))
    return liquidity * (price - lower) // Q96, liquidity * Q96 * (upper - price) // upper // price


def classify(day, near, far):
    entered = crossed(day["preBidLows"], near)
    capped = crossed(day["postBidLows"], far)
    if day["bid"]["timestamp"] % 86400 >= 7200:
        return "auction ended", None
    if entered is not None:
        return "entered before bid", entered
    if day["bid"]["tick"] - near < 50:
        return "too close", None
    if capped is not None and capped <= day["late"]["block"]:
        return "latch", capped
    upper = BASELINE["bounds"](near)[1]
    if max(int(day["previous"]["sqrt"]), int(day["late"]["sqrt"])) < upper:
        return "exercise", day["late"]["block"]
    return ("latch", capped) if capped is not None else ("lapse", day["end"]["block"])


def evaluate(day, distance, baseline, mark):
    opening_tick = day["open"]["tick"]
    near = opening_tick // 10 * 10 - distance
    far = near - WIDTH
    assert opening_tick - near >= 100 and far > 0
    outcome, close_block = classify(day, near, far)
    row = dict(date=day["date"], near=near, far=far, outcome=outcome, closeBlock=close_block,
               openingBlock=day["open"]["block"], bidBlock=day["bid"]["block"],
               bidTimeUTC=day["bid"]["timestamp"] % 86400)
    assert [day["date"], day["late"]["block"], day["late"]["timestamp"], int(day["late"]["sqrt"])] == [
        mark[0], mark[1], mark[3], int(mark[4])]
    if distance == 200:
        assert (outcome, near, far) == (baseline["outcome"], baseline["near"], baseline["far"])
        assert row["bidBlock"] == baseline["bidBlock"] and row["openingBlock"] == baseline["openingBlock"]
        if "closeBlock" in baseline:
            assert close_block == baseline["closeBlock"] and row["bidTimeUTC"] == baseline["bidTimeUTC"]
    priced = BASELINE["priced"](row, mark)[0]
    if distance == 200:
        old = BASELINE["priced"](baseline, mark)[0]
        assert priced["buyerUSDC"] == old["buyerUSDC"] and priced["baseWei"] == old["baseWei"]
    assert priced["reserveBps"] == 20
    eligible = priced["eligible"]
    sold = eligible and priced["premiumUSDC6"] <= BID_LIMIT
    if eligible and not sold:
        outcome = "above bid ceiling"
    premium = priced["premiumUSDC6"] if sold else 0
    buyer = priced["buyerUSDC"] if sold else D(0)
    writer = priced["writerVsPlainUSDC"] if sold else D(0)
    issued = priced["baseWei"] if sold else 0
    claim = priced["cashUSDC6"] if sold else 0
    lower_ideal, lower = BASELINE["bounds"](far)
    upper_ideal, upper = BASELINE["bounds"](near)
    liquidity = WETH * Q96 // (upper_ideal - lower_ideal)
    deposit = BASELINE["ceil_div"](liquidity * (upper - lower), Q96)
    opening_base = liquidity * (upper - lower) // Q96
    assert 0 <= WETH-deposit <= BASELINE["ceil_div"](upper-lower, Q96) and deposit-opening_base in (0, 1)
    late_sqrt = int(day["late"]["sqrt"])
    plain_base, plain_quote = principal(liquidity, lower, upper, late_sqrt)
    plain_marked = D(plain_base) / WETH * priced["lateUSDCperWETH"] + D(plain_quote) / USDC
    assert abs(buyer + writer) < D("1e-70")
    first_entry = crossed(day["preBidLows"], near) or crossed(day["postBidLows"], near)
    lapsed_after_entry = outcome == "lapse" and first_entry is not None and first_entry <= day["late"]["block"]
    return dict(date=day["date"], distance=distance, width=WIDTH, near=near, far=far,
                actualGap=opening_tick-near, liquidity=liquidity, depositedWETHWei=deposit,
                openingDeliverableWei=opening_base, eligible=eligible, sold=sold, outcome=outcome,
                outcomeBlock=close_block, crossedBeforeBidBlock=crossed(day["preBidLows"], near),
                capAfterBidBlock=crossed(day["postBidLows"], far),
                firstRangeEntryBlock=first_entry, lapsedDespiteEarlierRangeEntry=lapsed_after_entry,
                premiumUSDC6=premium, cashUSDC6=claim, strikePaidUSDC6=priced["strikeUSDC6"] if sold else 0,
                physicalWei=issued, residualSpotWei=TARGET-issued, lateUSDCperWETH=priced["lateUSDCperWETH"],
                targetAtLateSpotUSDC=priced["fullSpotUSDC"], buyerSavingUSDC=buyer, writerVsPlainUSDC=writer,
                acquisitionUSDC=priced["fullSpotUSDC"]-buyer,
                writerOptionValueGivenUpUSDC=D(premium)/USDC-writer,
                plainPrincipalAtLateMarkWETHWei=plain_base, plainPrincipalAtLateMarkUSDC6=plain_quote,
                plainPrincipalMarkedUSDC=plain_marked)


def summary(rows):
    return dict(offers=len(rows), eligible=sum(r["eligible"] for r in rows), sold=sum(r["sold"] for r in rows),
                outcomes=dict(Counter(r["outcome"] for r in rows)),
                positivePhysical=sum(r["physicalWei"]>0 for r in rows), fullPhysical=sum(r["physicalWei"]==TARGET for r in rows),
                physicalWETH=D(sum(r["physicalWei"] for r in rows))/WETH,
                cashUSDC=D(sum(r["cashUSDC6"] for r in rows))/USDC,
                premiumUSDC=D(sum(r["premiumUSDC6"] for r in rows))/USDC,
                buyerPerOffer=sum(r["buyerSavingUSDC"] for r in rows)/len(rows),
                writerPerOffer=sum(r["writerVsPlainUSDC"] for r in rows)/len(rows),
                writerGrossGivenUpUSDC=sum(r["writerOptionValueGivenUpUSDC"] for r in rows),
                ordinaryTouched=sum(r["firstRangeEntryBlock"] is not None for r in rows),
                lapsedDespiteEarlierRangeEntry=sum(r["lapsedDespiteEarlierRangeEntry"] for r in rows),
                plainWETHAtClose=D(sum(r["plainPrincipalAtLateMarkWETHWei"] for r in rows))/WETH,
                plainUSDCHeldAtClose=D(sum(r["plainPrincipalAtLateMarkUSDC6"] for r in rows))/USDC,
                plainMarkedAtCloseUSDC=sum(r["plainPrincipalMarkedUSDC"] for r in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="include per-offer quantities and money in unrounded units")
    args = parser.parse_args()
    market = json.loads((HERE/"market.json").read_text())["days"]
    original = BASELINE["offer_rows"]()
    marks = BASELINE["read"](HERE.parent/"rangecall-reserve/marks.json")
    assert len(market) == len(original) == len(marks) == 28
    rows = [evaluate(day, distance, original[i], marks[i]) for i, day in enumerate(market) for distance in DISTANCES]
    finalist = next(r for r in rows if r["date"] == "2026-11-15" and r["distance"] == 200)
    signed = BASELINE["read"](HERE.parent/"rangecall-fork/safe-example.json")
    actual = signed["outcomes"]["safe.twin.split"]
    assert [finalist[k] for k in ("physicalWei", "residualSpotWei", "cashUSDC6", "strikePaidUSDC6", "premiumUSDC6")] == [
        actual["baseFromRange"], actual["baseFromSpot"], actual["claim"], actual["strike"], signed["premiumUSDC"]]
    windows = {}
    for window, selected in [("Nov05-18", rows[:28]), ("Nov19-Dec02", rows[28:]), ("All28", rows)]:
        windows[window] = {d: summary([r for r in selected if r["distance"] == d]) for d in DISTANCES}
    first, second, all_ = windows.values()
    better = all(all_[100][k] > all_[200][k] for k in ("positivePhysical", "physicalWETH"))
    for window in (first, second):
        better &= all(window[100][k] >= window[200][k] for k in ("positivePhysical", "physicalWETH"))
    promote = better and all(window[100][k] >= window[200][k] for window in (first, second)
                             for k in ("eligible","sold","buyerPerOffer","writerPerOffer"))
    ex_fit = {d: summary([r for r in rows if r["distance"] == d and r["date"] != "2026-11-15"])
              for d in DISTANCES}
    result = dict(windows=windows, excludingFinalistDate=ex_fit, deliveryImproved=better, replaceDefault=promote)
    if args.json:
        result["days"] = rows
        print(json.dumps(result, indent=2, default=str))
        return
    print("Window       Gap   Sold / offered   Physical / full   WETH delivered   Buyer USDC/offer   LP USDC/offer")
    for window, groups in windows.items():
        for distance, stats in groups.items():
            print(f"{window:12} {distance:3d}   {stats['sold']:3d} / {stats['offers']:<3d}"
                  f"          {stats['positivePhysical']:2d} / {stats['fullPhysical']:<2d}"
                  f"          {stats['physicalWETH']:8.6f}          {stats['buyerPerOffer']:+8.6f}"
                  f"        {stats['writerPerOffer']:+8.6f}")
            print("   ", stats["outcomes"])
    print("Delivery improvement:", better, "Default replacement:", promote)


if __name__ == "__main__":
    main()
