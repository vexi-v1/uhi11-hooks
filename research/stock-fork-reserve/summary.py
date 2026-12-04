#!/usr/bin/env python3
"""Tables of the reserve study from the evidence directories (run1 of each cell; run2 is checked by compare.py).

  python3 research/stock-fork-reserve/summary.py   # writes evidence/summary.json and prints the tables

Every number is read from evidence JSON written by run.py. The only derived numbers are differences and the
UP-path writer breakeven, which uses the exact relation checked here: on one path, writer - comparator - premium is
the same for every reserve (the reserve changes nothing but the premium).
"""
from decimal import Decimal
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
EV = HERE / "evidence"
GRID = (20, 35, 50, 70)
TOKENS = ("NVDA", "SPCX")
MAX_RESERVE_BPS, START_MULTIPLE = 200, 4  # RangeCallHook.sol MAX_RESERVE_BPS, AUCTION_START_MULTIPLE


def load(path, r, sym, run=1):
    return json.loads((EV / f"{path}-r{r}-run{run}" / f"{sym}.json").read_text())


def D(x):
    return Decimal(str(x))


def main():
    out = dict(cells={}, upWriterBreakeven={}, twoBids={})
    for sym in TOKENS:
        for path in ("up", "down"):
            for r in GRID:
                e = load(path, r, sym)
                c = e["reserveStudy"]["cell"]
                q = e["reserveStudy"]["auctionQuotes"]
                row = dict(c, auctionPriceAtStartUSDG=str(D(q["atAuctionStart"]) / 10**6),
                           auctionPriceAtLastSecondUSDG=str(D(q["atLastSecond"]) / 10**6),
                           markUSDG=e["reserveStudy"]["decision"]["markUSDG"],
                           strikePerTokenUSDG=e["reserveStudy"]["decision"]["strikePerTokenUSDG"],
                           branch=e["reserveStudy"]["decision"]["branch"],
                           window=f"h{e['pricePath']['startHour']}-h{e['pricePath']['peakHour']}",
                           lifecycleBlocks=e["lifecycleConservation"]["blocks"],
                           transferLogs=e["lifecycleConservation"]["transferLogs"])
                if path == "down":
                    b = e["belowStrikeExerciseBranch"]
                    row["belowStrikeExerciseCostVsSpotUSDG"] = b["costVsSpotSameQuantityUSDG"]
                out["cells"][f"{sym}.{path}.r{r}"] = row

        # UP-path breakeven: writer - comparator = k + premium with k fixed across reserves.
        ks = {r: D(out["cells"][f"{sym}.up.r{r}"]["writerMinusComparatorUSDG"]) - D(out["cells"][f"{sym}.up.r{r}"]["premiumUSDG"])
              for r in GRID}
        k = ks[GRID[0]]
        e = load("up", 20, sym)
        notional = D(e["auction"]["lotNotionalUSDG"]) / 10**6
        floor_strike = D(e["port"]["decision"]["strikeOfFloorPart"]) / 10**6
        saving = D(out["cells"][f"{sym}.up.r20"]["holderNetVsAlternativeUSDG"])
        # Bid-time price at the committed time T0+1860 for a reserve R (start below the cap): S - (S - R) * 1800/3600
        # with S = 4R, i.e. 2.5 R; R = (notional + strikeQuote(escrow)) * bps / 10000. Arithmetic, not executed.
        per_bp = D(out["cells"][f"{sym}.up.r20"]["premiumUSDG"]) / 20
        breakeven_premium = -k
        # The start price is capped at capQuote(base0 + escrow) = (base0 + escrow) * (sqrt(K1 K2) - K1).
        rng = e["range"]
        b0 = e["stockIsCurrency0"]
        pr = (lambda t: Decimal(1.0001) ** t * 10**12) if b0 else (lambda t: Decimal(10**12) / Decimal(1.0001) ** t)
        k1, k2 = sorted((pr(rng["tickLower"]), pr(rng["tickUpper"])))
        lot = D(e["auction"]["lotBase0"]) / 10**18 + D(e["port"]["floorEscrowed"]) / 10**18
        cap = lot * ((k1 * k2).sqrt() - k1)
        r200 = (notional + floor_strike) * MAX_RESERVE_BPS / 10000
        s200 = min(cap, START_MULTIPLE * r200)
        at_bid_200 = s200 - (s200 - r200) * 1800 / 3600
        out["upWriterBreakeven"][sym] = dict(
            writerMinusComparatorMinusPremiumByReserve={str(r): str(v) for r, v in ks.items()},
            constantAcrossReserves=len(set(ks.values())) == 1,
            breakevenPremiumUSDG=str(breakeven_premium),
            breakevenReserveBpsIfLinear=str(round(breakeven_premium / per_bp, 1)),
            holderNetAfterPremiumAtBreakevenUSDG=str(saving - breakeven_premium),
            capOfStartPriceUSDGApprox=str(round(cap, 2)),
            priceAtCommittedBidTimeAtMaxReserve200USDGApprox=str(round(at_bid_200, 2)),
            note="approx values use float tick math (not executed); the grid values are executed")
    for run in (1, 2):
        p = EV / f"twobids-up-r20-nvda-run{run}" / "NVDA.json"
        if p.exists():
            e = json.loads(p.read_text())
            t = e["reserveStudy"]["twoBids"]
            out["twoBids"][f"run{run}"] = dict(
                bidderAPremiumUSDG=str(D(t["bidderA"]["premiumPaid"]) / 10**6),
                bidderABpsOfRangeNotional=str(round(D(t["bidderA"]["premiumPaid"]) * 10000 / e["auction"]["lotNotionalUSDG"], 4)),
                bidderATx=t["bidderA"]["tx"]["hash"], bidderAGas=t["bidderA"]["tx"]["gasUsed"],
                bidderBStatus=t["bidderB"]["tx"]["status"], bidderBTx=t["bidderB"]["tx"]["hash"],
                bidderBGas=t["bidderB"]["tx"]["gasUsed"], bidderBMaxPriceUSDG=str(D(t["bidderB"]["maxPrice"]) / 10**6),
                lastSecondQuoteUSDG=str(D(t["reserveQuoteAtLastSecond"]) / 10**6),
                cell=e["reserveStudy"]["cell"])
    (EV / "summary.json").write_text(json.dumps(out, indent=2) + "\n")
    for key, c in out["cells"].items():
        print(f"{key:15} prem {c['premiumUSDG']:>11} ({c['premiumBpsOfRangeNotional']:>8} bp) holder {c['holderNetVsAlternativeUSDG']:>11}"
              f" afterPrem {c['holderNetAfterOwnPremiumUSDG']:>12} writer-comp {c['writerMinusComparatorUSDG']:>12}"
              f" q=e {c['quoteEqualsExecution']} cons {c['conservationHolds']} gas {c['focalGas']} {c['focalTx'][:12]}"
              + (f" belowStrikeExerciseCost {c['belowStrikeExerciseCostVsSpotUSDG']}" if 'belowStrikeExerciseCostVsSpotUSDG' in c else ""))
    print(json.dumps(out["upWriterBreakeven"], indent=1))
    print(json.dumps(out["twoBids"], indent=1))


if __name__ == "__main__":
    main()
