#!/usr/bin/env python3
"""Verifier: build run.py-format path files from the verifier's own archive reads (check/cache/raw-DAY.json),
so a re-run does not use the builder's cache. usage: python3 check/makepath.py OUTDIR DAY [DAY ...]"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
out = sys.argv[1]
os.makedirs(out, exist_ok=True)
for day in sys.argv[2:]:
    raw = json.load(open(os.path.join(HERE, "cache", f"raw-{day}.json")))
    bd = raw["bounds"]
    op, bid, dec = bd["opening"], bd["bid"], bd["decision"]
    sw = [s for s in raw["swaps"] if op < s[0] <= dec]
    p = {"asset": "ETH", "day": day, "baseIsCurrency0": False, "decimalsBase": 18, "decimalsQuote": 6,
         "bounds": {"dayStart": bd["D"], "opening": op, "openingTs": bd["openingTs"], "bid": bid, "bidTs": bd["bidTs"],
                    "decision": dec, "decisionTs": bd["decisionTs"], "expiry": bd["D"] + 86400},
         "opening": {"sqrtPriceX96": raw["slot0"]["opening"]["sqrtPriceX96"], "tick": raw["slot0"]["opening"]["tick"],
                     "liquidity": str(int(raw["pool"]["liquidity"], 16))},
         "bidSlot0": raw["slot0"]["bid"], "decisionSlot0": raw["slot0"]["decision"],
         "checks": {"source": "verifier check/rawclass.py"},
         "swaps": [{"block": s[0], "logIndex": s[1], "amount0": s[4], "amount1": s[5], "sqrtPriceX96": s[2], "tick": s[3]} for s in sw]}
    json.dump(p, open(os.path.join(out, f"path-ETH-{day}.json"), "w"))
    print(day, len(sw))
