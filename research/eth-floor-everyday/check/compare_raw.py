#!/usr/bin/env python3
"""Verifier: compare check/rawclass-DAY.json (own archive classification) with evidence/run1 and terms.csv."""
import csv, glob, json, os
HERE = os.path.dirname(os.path.abspath(__file__)); BASE = os.path.dirname(HERE); ROOT = os.path.abspath(os.path.join(BASE, "..", ".."))
model = {r["date"]: r for r in csv.DictReader(open(os.path.join(ROOT, "research/floor-curator/results/terms.csv"))) if r["asset"] == "ETH"}
rows, bad = [], []
for p in sorted(glob.glob(os.path.join(HERE, "rawclass-*.json"))):
    c = json.load(open(p)); d = c["day"]; e = json.load(open(os.path.join(BASE, "evidence/run1", f"ETH-{d}.json"))); m = model[d]
    mo = {"exercise": "liveExercise"}.get(m["outcome"], m["outcome"])
    chk = {
        "outcome==fork": c["outcome"] == e["outcome"], "outcome==model": c["outcome"] == mo,
        "opening": c["opening"] == e["bounds"]["opening"], "bid": c["bid"] == e["bounds"]["bid"], "decision": c["decision"] == e["bounds"]["decision"],
        "bidTs": c["bidTs"] == e["bounds"]["bidTs"], "decisionTs": c["decisionTs"] == e["bounds"]["decisionTs"],
        "boundaryRule": c["openingTs"] < c["D"] <= c["openingNextTs"] and c["bidPrevTs"] < c["D"] + 7140 <= c["bidTs"] and c["decisionTs"] < c["D"] + 86340 <= c["decisionNextTs"],
        "swaps==realSwaps": c["swapsTerm"] == e["realSwaps"],
        "moves==replayed": c["priceMoves"] == e["replayedMoves"]["preBid"] + e["replayedMoves"]["postBid"],
        "preBidMoves": c["swapsPreBid"] == e["replayedMoves"]["preBid"] or "n/a",
        "range": (c["tickUpper"], c["tickLower"]) == (e["range"]["tickUpper"], e["range"]["tickLower"]),
        "capBlock==model": (str(c["capSwapBlock"]) if c["outcome"] == "knockOut" else "") == (m["capSwapBlock"] or ""),
        "decSqrt==fork": c["sqrtAtDecision"] == e["decisionMark"]["realSqrtPriceX96"],
        "bidSqrt==fork": c["sqrtAtBid"] == e["bidMark"]["realSqrtPriceX96"],
        "slot0==lastSwap": c["slot0BidEqualsLastSwap"] and c["slot0DecEqualsLastSwap"],
        "swapsToExpiry==model.swapsInTerm": c["swapsOpeningToExpiry"] == int(m["swapsInTerm"]),
        "token0USDC": c["pool"]["token0"][-40:] == "a0b86991c6218b36c1d19d4a2e9eb0ce3606eb48",
        "token1WETH": c["pool"]["token1"][-40:] == "c02aaa39b223fe8d0a0e5c4f27ead9083c756cc2",
        "fee500": int(c["pool"]["fee"], 16) == 500,
        "bgLiquidity": str(int(c["pool"]["liquidity"], 16)) == e["background"]["liquidity"],
    }
    f = [k for k, v in chk.items() if v is not True and v != "n/a"]
    rows.append({"day": d, "raw": c["outcome"], "fork": e["outcome"], "model": mo, "swaps": c["swapsTerm"], "moves": c["priceMoves"],
                 "capSwapBlock": c["capSwapBlock"] if c["outcome"] == "knockOut" else None, "distAtBid": c["distAtBid"],
                 "minTickPostBid_minus_tickLower": (c["minTickPostBid"] - c["tickLower"]) if c["minTickPostBid"] is not None else None,
                 "decisionAboveStrike": c["decisionAboveStrike"], "failedChecks": f})
    if f: bad.append((d, f))
json.dump({"days": rows, "failures": bad}, open(os.path.join(HERE, "compare_raw.json"), "w"), indent=1)
for r in rows: print(r)
print("failures", bad)
