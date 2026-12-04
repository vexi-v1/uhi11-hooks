#!/usr/bin/env python3
"""Step 3b (post-hoc, descriptive; not pre-registered): split the stranded all-stock positions of 03_supply.py by how
far their near bound sits above the head price. A daily RangeCall term opens its strike 200-209 ticks (about 2%) above
the price, so ranges 20%+ above the price would rarely be exercised and would be hard to sell at the 20 bp reserve.
Output: results/03b-distance.json."""
import csv

import sr_common as S

BUCKETS = [(0, 300, "within ~3% (0-299 ticks)"), (300, 700, "3-7% (300-699 ticks)"),
           (700, 2000, "7-22% (700-1999 ticks)"), (2000, 10 ** 9, "over 22% (2000+ ticks)")]


def main():
    sup = S.read_json(S.RESULTS / "03-supply.json")
    out = {"head": sup["head"], "headUtc": sup["headUtc"], "pools": {}}
    for sym in sup["pools"]:
        rows = list(csv.DictReader(open(S.RESULTS / f"03-stranded-{sym}.csv")))
        res = []
        for lo, hi, label in BUCKETS:
            sel = [r for r in rows if lo <= int(r["nearDistanceTicks"]) < hi]
            fit = [r for r in sel if r["fitsGeometry"] == "True"]
            res.append({"bucket": label, "positions": len(sel), "owners": len({r["owner"] for r in sel}),
                        "stockAmount": sum(float(r["stockAmount"]) for r in sel), "usd": sum(float(r["usd"]) for r in sel),
                        "fitPositions": len(fit), "fitOwners": len({r["owner"] for r in fit}),
                        "fitUsd": sum(float(r["usd"]) for r in fit),
                        "fitPremiumUSDPerDayUpperBound": sum(float(r["premiumUSDPerDay"]) for r in fit)})
        out["pools"][sym] = res
        for x in res:
            print(sym, x)
    S.write_json(S.RESULTS / "03b-distance.json", out, indent=1)


if __name__ == "__main__":
    main()
