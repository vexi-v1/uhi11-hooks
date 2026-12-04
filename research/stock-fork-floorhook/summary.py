#!/usr/bin/env python3
"""Side-by-side numbers of a floorBps 0 run and a floorBps 2500 run of this folder (same fork block, same path).

  python3 research/stock-fork-floorhook/summary.py research/stock-fork-floorhook/evidence/floor0-run1 \
      research/stock-fork-floorhook/evidence/floor2500-run1 research/stock-fork-floorhook/evidence/summary.json

Raw units: stock 18 decimals, USDG 6 decimals. Human strings are exact decimal conversions of the raw integers.
"""
from decimal import Decimal, getcontext
import json
import sys
from pathlib import Path

getcontext().prec = 60


def h(v, dec):
    return str(Decimal(v) / Decimal(10) ** dec)


def side(r):
    p, f, c, w, hc = r["port"], r["focal"], r["cashClaimPlusAllSpot"], r["writerVsPlainLP"], r["holderComparison"]
    sp = p["focal"]["split"]
    return dict(
        floorBps=p["floorBps"], hook=r["contracts"]["hook"], hookSuffix=r["contracts"]["hook"][-4:],
        hookRuntimeBytes=r["contracts"]["hookRuntimeBytes"], hookRuntimeKeccak=p["hookRuntimeKeccak"],
        hookRuntimeMatchesArtifactOutsideImmutables=r["contracts"]["hookRuntimeMatchesArtifactOutsideImmutables"],
        premiumUSDG=h(r["auction"]["premiumPaid"], 6), premiumBpsOfNotional=r["auction"]["premiumBpsOfNotional"][:10],
        floorEscrowed=h(p["floorEscrowed"], 18),
        focal=dict(tx=f["transaction"]["hash"], gasUsed=f["transaction"]["gasUsed"],
                   rangeStock=h(sp["rangeBase"], 18), floorStock=h(sp["floorBase"], 18), spotStock=h(sp["spotBase"], 18),
                   totalStock=h(sp["total"], 18), strikeTotalUSDG=h(sp["strikeTotal"], 6),
                   strikeRangePartUSDG=h(sp["strikeRangePartLensQuote"], 6), strikeFloorPartUSDG=h(sp["strikeFloorPart"], 6),
                   claimUSDG=h(sp["claim"], 6), spotUSDGIn=h(sp["spotUSDGIn"], 6), netUSDGPaid=h(f["netUSDGPaid"], 6),
                   lensQuoteEqualsExecution=p["focal"]["quoteEqualsExecution"],
                   v4QuoterEqualsExecution=p["focal"]["topUpQuoteEqualsExecution"],
                   conservation={k: dict(sumOfDeltas=v["sumOfDeltas"], deltasMatchTransferLogs=v["deltasMatchTransferLogs"],
                                         outside=v["addressesOutsideParties"]) for k, v in f["conservation"].items()}),
        cashPlusSpot=dict(tx=c["transaction"]["hash"], gasUsed=c["transaction"]["gasUsed"], netUSDGPaid=h(c["netUSDGPaid"], 6),
                          conservation={k: v["sumOfDeltas"] for k, v in c["conservation"].items()}),
        holder=dict(focalSavesUSDG=hc["focalSavesUSDGHuman"],
                    focalSavesMinusPremiumUSDG=h(hc["focalSavesUSDG"] - r["auction"]["premiumPaid"], 6),
                    focalPlusPremiumVsAllSpotAtDecisionUSDG=hc["focalPlusPremiumVsAllSpotAtDecisionUSDG"],
                    gasFocalMinusCash=-hc["gasSaved"]),
        writer=dict(redeemed=[h(w["writerRedeemedStockUSDG"][0], 18), h(w["writerRedeemedStockUSDG"][1], 6)],
                    plainWithdrew=[h(w["plainWithdrewStockUSDG"][0], 18), h(w["plainWithdrewStockUSDG"][1], 6)],
                    floorIn=h(p["writer"]["floorIn"], 18), closingMarkUSDG=w["closingMarkUSDG"],
                    writerMinusPlainLPPlusHeldFloorAtMarkUSDG=w["writerMinusPlainAtMarkUSDG"], identity=w["identity"],
                    identityHolds=w["identityHolds"]),
        failing={k: dict(status=v["status"], gasUsed=v["gasUsed"], stateUnchanged=v["stateUnchanged"])
                 for k, v in r["failing"].items()},
        lifecycleConservation=dict(blocks=r["lifecycleConservation"]["blocks"],
                                   transferLogs=r["lifecycleConservation"]["transferLogs"],
                                   **{k: dict(sumOfDeltas=r["lifecycleConservation"][k]["sumOfDeltas"],
                                              deltasMatchTransferLogs=r["lifecycleConservation"][k]["deltasMatchTransferLogs"],
                                              outside=r["lifecycleConservation"][k]["addressesOutsideParties"])
                                      for k in ("stock", "USDG")}))


def main(zero, floor, out):
    res = {}
    for sym in ("NVDA", "SPCX"):
        a = json.loads((Path(zero) / f"{sym}.json").read_text())
        b = json.loads((Path(floor) / f"{sym}.json").read_text())
        za, fb = side(a), side(b)
        da = a["focal"]["topUp"]["v4QuoterAmountIn"] - b["focal"]["topUp"]["v4QuoterAmountIn"]
        floor_strike = b["port"]["focal"]["split"]["strikeFloorPart"]
        dprem = b["auction"]["premiumPaid"] - a["auction"]["premiumPaid"]
        dsave = b["holderComparison"]["focalSavesUSDG"] - a["holderComparison"]["focalSavesUSDG"]
        wa, wb = Decimal(a["writerVsPlainLP"]["writerMinusPlainAtMarkUSDG"]), Decimal(b["writerVsPlainLP"]["writerMinusPlainAtMarkUSDG"])
        e = b["port"]["floorEscrowed"]
        sq = Decimal(b["focal"]["exercise"]["executed"]["closeSqrtPriceX96"]) / 2**96
        mark = sq * sq * 10**12 if b["stockIsCurrency0"] else Decimal(10**12) / (sq * sq)  # exact, not the 6 dp string
        res[sym] = dict(
            floorBps0=za, floorBps2500=fb,
            sameInBoth=dict(
                cashPlusSpotNetUSDG=a["cashClaimPlusAllSpot"]["netUSDGPaid"] == b["cashClaimPlusAllSpot"]["netUSDGPaid"],
                claim=a["focal"]["exercise"]["executed"]["claim"] == b["focal"]["exercise"]["executed"]["claim"],
                rangeRemainder=a["focal"]["exercise"]["executed"]["baseBought"] == b["port"]["focal"]["split"]["rangeBase"],
                strikeOfRangePart=a["focal"]["exercise"]["executed"]["strike"] == b["port"]["focal"]["split"]["strikeRangePartLensQuote"],
                lotBase0=a["auction"]["lotBase0"] == b["auction"]["lotBase0"],
                wantStock=a["decision"]["wantStock"] == b["decision"]["wantStock"]),
            floorEffect=dict(
                spotStockReplacedByFloor=h(e, 18),
                spotUSDGAvoided=h(da, 6), floorStrikeUSDG=h(floor_strike, 6),
                floorStrikePerStockUSDG=str(round(Decimal(floor_strike) / 10**6 / (Decimal(e) / 10**18), 6)),
                avoidedSpotPerStockUSDG=str(round(Decimal(da) / 10**6 / (Decimal(e) / 10**18), 6)),
                closingMarkUSDG=str(round(mark, 6)),
                holderSavingChangeUSDG=h(dsave, 6), savingChangeEqualsSpotAvoidedMinusFloorStrike=dsave == da - floor_strike,
                extraPremiumUSDG=h(dprem, 6), holderChangeAfterExtraPremiumUSDG=h(dsave - dprem, 6),
                writerVsPlainChangeUSDG=str(wb - wa),
                writerChangeCheck=dict(
                    formula="extra premium + floor strike - floor value at the exact closing mark (the writer figures are rounded to 6 dp each)",
                    valueUSDG=str(round(Decimal(dprem) / 10**6 + Decimal(floor_strike) / 10**6 - Decimal(e) / 10**18 * mark, 6))),
                note="The holder's extra saving is the spot it no longer buys (price impact included) minus the strike "
                     "paid for the floor; the writer's change is the floor sold at the strike instead of held, "
                     "plus the extra premium. The gap between the two is the twin pool's price impact the top-up no "
                     "longer pays (it falls on the twin's background LP, which is outside this comparison)."))
    Path(out).write_text(json.dumps(res, indent=2) + "\n")
    print(json.dumps({s: v["floorEffect"] for s, v in res.items()}, indent=2))


if __name__ == "__main__":
    main(*sys.argv[1:4])
