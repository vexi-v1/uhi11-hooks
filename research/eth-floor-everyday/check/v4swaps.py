#!/usr/bin/env python3
"""Verifier: from raw local receipts, compare the PoolManager Swap events (amount0, amount1, sqrtPriceX96) of pool A,
twin B and the plain pool, swap by swap, and check that every replay swap of a day appears.
usage: python3 check/v4swaps.py RUNDIR RCPTDIR    writes check/v4swaps.json"""
import json, os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); BASE = os.path.dirname(HERE)
RUN, RC = sys.argv[1], sys.argv[2]
PM = "0x000000000004444c5dc75cb358380d2e3de08a90"
TOPIC = subprocess.check_output(["cast", "keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)"], text=True).strip()
USDC, WETH = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48", "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
def pid(sp, hook):
    e = subprocess.check_output(["cast", "abi-encode", "f(address,address,uint24,int24,address)", USDC, WETH, "500", str(sp), hook], text=True).strip()
    return subprocess.check_output(["cast", "keccak", e], text=True).strip()
def s(h):
    v = int(h, 16); return v - (1 << 256) if v >> 255 else v
out = {}
for f in sorted(os.listdir(RUN)):
    run = json.load(open(os.path.join(RUN, f))); day = run["day"]; sp = run["tickSpacing"]
    ids = {"A": pid(sp, run["addresses"]["hookA"]), "B": pid(sp, run["addresses"]["hookB"]), "P": pid(sp, "0x" + "0" * 40)}
    inv = {v: k for k, v in ids.items()}
    seq = {"A": [], "B": [], "P": []}
    rc = json.load(open(os.path.join(RC, f"rcpt-{day}.json")))
    for blk in rc["blocks"]:
        for r in blk["receipts"]:
            for l in r["logs"]:
                if l["address"].lower() == PM and l["topics"][0] == TOPIC and l["topics"][1] in inv:
                    d = l["data"][2:]; w = [d[i:i + 64] for i in range(0, len(d), 64)]
                    seq[inv[l["topics"][1]]].append((s(w[0]), s(w[1]), int(w[2], 16)))
    nA = len(seq["A"]); moves = run["replayedMoves"]["preBid"] + run["replayedMoves"]["postBid"]
    eqAB = sum(1 for x, y in zip(seq["A"], seq["B"]) if x == y)
    eqAP = sum(1 for x, y in zip(seq["A"], seq["P"]) if x == y)
    firstAP = next((i + 1 for i, (x, y) in enumerate(zip(seq["A"], seq["P"])) if x != y), None)
    out[day] = {"outcome": run["outcome"], "swapsA": nA, "swapsB": len(seq["B"]), "swapsP": len(seq["P"]), "replayedMoves": moves,
                "equalAB": eqAB, "equalAP": eqAP, "firstDiffAP_1based": firstAP,
                "recorded": {"mismatchAB": run["replayCounters"]["mismatchAB"], "mismatchAP": run["replayCounters"]["mismatchAP"],
                             "firstMismatchAP": run["replayCounters"].get("firstMismatchAP")}}
    print(day, out[day])
json.dump(out, open(os.path.join(HERE, "v4swaps.json"), "w"), indent=1)
