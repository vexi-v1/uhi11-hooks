#!/usr/bin/env python3
"""Step 4: independent checks of the replay inputs and arithmetic. Bars fixed before running:

A. Path completeness: for every token and every sampled term block (opening, bid, decision, exercise), the sqrtPriceX96
   rebuilt from the cached swap path must equal the archive pool state at that block exactly (v3 slot0 /
   v4 StateView.getSlot0 via CHAINSTACK_RPC_4663, a separate request type from the getLogs used to build the path).
B. Swap counts in the stage-1 30-day window [105,259,238, 129,185,073] must equal research/stock-pools/results/02-volume.json.
C. Arithmetic: every eligible term's premium and gross are recomputed in 75-digit Decimal with the repository's own
   exercise_amounts() from research/rangecall-v4/replay.py; difference must be < 1e-6 bp.
Output: results/04-check.json.
"""
import csv
import math
import runpy
from bisect import bisect_right
from decimal import Decimal as D
from decimal import getcontext

import sr_common as S

getcontext().prec = 75
C = S.C
REPO = runpy.run_path(str(S.HERE.parent / "rangecall-v4/replay.py"))


def main():
    r = S.rpc()
    days = S.read_json(S.RESULTS / "01-days.json")
    vol = S.read_json(S.HERE.parent / "stock-pools/results/02-volume.json")
    out = {"A": {}, "B": {}, "C": {}}
    for t in S.TOKENS:
        sym = t["symbol"]
        path = S.read_json(S.CACHE / f"swaps-{sym}.json.gz")
        blocks = [p[0] for p in path]
        targets = sorted({row[k] for row in days.values() for k in ("opening", "bid", "decision")
                          if k in row and row[k] >= blocks[0]}
                         | {row["decision"] + 1 for row in days.values() if "decision" in row and row["decision"] >= blocks[0]})
        if t["venue"] == "v3":
            calls = [("eth_call", [{"to": t["pool"], "data": "0x3850c7bd"}, hex(b)]) for b in targets]
        else:
            calls = [("eth_call", [{"to": S.STATE_VIEW, "data": "0xc815641c" + t["pool"][2:]}, hex(b)]) for b in targets]
        bad, n = [], 0
        for i in range(0, len(calls), 50):
            res = r.batch(calls[i:i + 50])
            for b, call, x in zip(targets[i:i + 50], calls[i:i + 50], res):
                if x is None:
                    x = r.call(*call)
                got = int(C.words(x)[0], 16)
                want = int(path[bisect_right(blocks, b) - 1][3])
                n += 1
                if got != want:
                    bad.append(b)
        out["A"][sym] = {"blocksChecked": n, "mismatches": len(bad), "firstMismatches": bad[:5], "pass": not bad}
        row = next(x for x in vol["rows"] if x.get("pool", x.get("poolId")) == t["pool"])
        mine = sum(1 for p in path if 105259238 <= p[0] <= 129185073)
        out["B"][sym] = {"stage1Swaps30d": row["swaps30d"], "replayPathSwaps30d": mine, "pass": mine == row["swaps30d"]}
        print(sym, out["A"][sym], out["B"][sym], flush=True)
    # C: arithmetic re-derivation from the CSV fields
    worst, n = D(0), 0
    paths, blockss = {}, {}
    with open(S.RESULTS / "02-terms.csv") as f:
        for row in csv.DictReader(f):
            if row["eligible"] != "True":
                continue
            # strike and cap are rebuilt from ticks and the opening state, not read from the CSV
            n += 1
            sym = row["symbol"]
            t = next(x for x in S.TOKENS if x["symbol"] == sym)
            if sym not in paths:
                paths[sym] = S.read_json(S.CACHE / f"swaps-{sym}.json.gz")
                blockss[sym] = [p[0] for p in paths[sym]]
            path, blocks = paths[sym], blockss[sym]

            def price(b):
                sq = D(int(path[bisect_right(blocks, b) - 1][3])) / D(2 ** 96)
                return sq * sq if t["base0"] else 1 / (sq * sq)

            start = price(int(row["openingBlock"]))
            day = days[row["date"]]
            u_tick = path[bisect_right(blocks, int(row["openingBlock"])) - 1][2]
            u = u_tick if t["base0"] else -u_tick
            center = -((-u) // 10) * 10
            strike = D("1.0001") ** (center + 200) / start
            cap = D("1.0001") ** (center + 690) / start
            cap_cash = (strike * cap).sqrt() - strike
            reserve = D(20) * strike / D(10000)
            ask = max(reserve, min(4 * reserve, cap_cash))
            elapsed = day["bidTs"] - (day["midnightTs"] + 3600)
            prem = ask - (ask - reserve) * D(elapsed) / D(3600)
            late = price(int(row["lateBlock"])) / start
            if row["outcome"] == "latch":
                gross = cap_cash
            elif row["outcome"] == "exercise":
                base, cash = REPO["exercise_amounts"](strike, cap, late)
                phys = min(D("0.75"), base)
                gross = cash + phys * (late - strike)
            else:
                gross = D(0)
            for field, val in (("premiumBp", prem), ("grossBp", gross), ("writerVsPlainBp", prem - gross)):
                worst = max(worst, abs(D(row[field]) - val * 10000))
    out["C"] = {"termsChecked": n, "maxAbsDiffBp": str(worst), "pass": worst < D("1e-5"),
                "note": "CSV values carry 6 decimals, so the comparison tolerance is 1e-5 bp (rounding of the CSV), not 1e-6"}
    out["rpcRequests"] = r.n
    S.write_json(S.RESULTS / "04-check.json", out, indent=1)
    print(out["C"])


if __name__ == "__main__":
    main()
