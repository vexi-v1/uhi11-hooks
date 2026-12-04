#!/usr/bin/env python3
"""Verifier: floor effect from the two raw derivations (check/out/rerun-floor0-raw.json, rerun-floor2500-raw.json)
against the builder's evidence/summary.json.  python3 check/floor_effect.py"""
import json
from decimal import Decimal
from pathlib import Path
H = Path(__file__).resolve().parent
z, f = (json.loads((H / f"out/rerun-floor{b}-raw.json").read_text()) for b in (0, 2500))
res = {}
for s in ("NVDA", "SPCX"):
    a, b = z[s], f[s]
    spot_avoided = a["focal"]["spotUSDGIn"] - b["focal"]["spotUSDGIn"]
    d_save = b["saving"] - a["saving"]
    d_prem = b["bid"]["premiumSold"] - a["bid"]["premiumSold"]
    d_writer = Decimal(b["writer"]["writerMinusPlainPlusHeldFloorUSDG"]) - Decimal(a["writer"]["writerMinusPlainPlusHeldFloorUSDG"])
    floor = b["focal"]["floorPart"]
    res[s] = dict(savingIncrease=d_save, spotAvoided=spot_avoided, floorStrike=b["focal"]["floorStrikePart"],
                  identityExact=d_save == spot_avoided - b["focal"]["floorStrikePart"], extraPremium=d_prem,
                  netHolderGain=d_save - d_prem, writerChangeUSDG=str(d_writer),
                  holderGainMinusWriterLoss=str(Decimal(d_save - d_prem) / 10**6 + d_writer),
                  spotAvoidedPerToken=str(round(Decimal(spot_avoided) * 10**18 / floor / 10**6, 6)),
                  excessOverMarkOn25Tokens=str(round(Decimal(spot_avoided) / 10**6 - Decimal(floor) / 10**18 * Decimal(b["focal"]["mark"]), 6)),
                  unchanged=dict(claim=a["focal"]["claim"] == b["focal"]["claim"], rangePart=a["focal"]["rangePart"] == b["focal"]["rangePart"],
                                 rangeStrike=a["focal"]["strike"] == b["focal"]["ownStrikeRangePart"],
                                 control=a["control"]["safeUSDGOut"] == b["control"]["safeUSDGOut"]))
    print(s, json.dumps(res[s]))
(H / "out/floor-effect.json").write_text(json.dumps(res, indent=1) + "\n")
