"""Value permission to take physical WETH, holding the cash entitlement and late decision fixed."""

import argparse
import json
import os
import runpy
from collections import Counter
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).resolve().parent
R = HERE.parents[1]
Q = runpy.run_path(str(HERE.parent / "finite/quote.py"))
B = Q["STUDY"]
O = runpy.run_path(str(R / "v4-october/call/replay.py"))
FULL = Q["FULL"]
UNIT = D(10**6)


def nov_terms():
    marks = B["read"](HERE.parent / "marks.json")
    for row, mark in zip(B["offer_rows"](), marks, strict=True):
        yield mark, B["priced"](row, mark)[0]


def pilot_capture(url):
    mark, p = next((m, p) for m, p in nov_terms() if p["date"] == B["FIT"])
    tiers = B["read"](R / "rangecall-fork/v3/quotes.json")["tiers"]
    addresses = {k: v["address"] for k, v in tiers.items()}
    return Q["fetch"](url, mark, p["spotWei"], addresses)


def record(p, late, all_spot, topup):
    sold = p["insideFittedBidCeiling"]
    x = p["baseWei"] if sold else 0
    premium = p["premiumUSDC6"] if sold else 0
    claim = p["cashUSDC6"] if sold else 0
    strike = p["strikeUSDC6"] if sold else 0
    assert 0 <= x <= FULL
    if p["outcome"] != "exercise":
        assert x == strike == 0 and topup == all_spot
    full, full_venue = all_spot
    rest, rest_venue = topup
    cash_cost = premium - claim + full
    physical_cost = premium + strike - claim + rest
    benefit = D(cash_cost - physical_cost) / UNIT
    mark = p["lateUSDCperWETH"]
    writer = D(strike) / UNIT - D(x) * mark / 10**18
    cash_writer = D(premium - claim) / UNIT
    assert abs((cash_writer + writer) - (p["writerVsPlainUSDC"] if sold else 0)) < D(
        "1e-72"
    )
    joint = benefit + writer
    assert abs(joint - (D(full - rest) / UNIT - D(x) * mark / 10**18)) < D("1e-72")
    prefer = (
        "identical"
        if not x
        else "inventory"
        if benefit > 0
        else "cash"
        if benefit < 0
        else "tie"
    )
    return {
        "date": p["date"],
        "outcome": p["outcome"],
        "funded": sold,
        "block": late["block"],
        "blockHash": late["hash"],
        "v4MarkUSDCperWETH": mark,
        "premiumUSDC6": premium,
        "sameCashClaimUSDC6": claim,
        "strikeUSDC6": strike,
        "physicalWei": x,
        "residualWei": FULL - x,
        "allSpotUSDC6": full,
        "allSpotVenue": full_venue,
        "topupUSDC6": rest,
        "topupVenue": rest_venue,
        "cashOnlyTotalUSDC6": cash_cost,
        "physicalTotalUSDC6": physical_cost,
        "physicalBuyerIncrementUSDC": benefit,
        "physicalWriterIncrementUSDC": writer,
        "buyerPlusWriterUSDC": joint,
        "cashWriterVsPlainUSDC": cash_writer,
        "physicalWriterVsPlainUSDC": cash_writer + writer,
        "preferredEndpoint": prefer,
        "chooserBuyerIncrementUSDC": max(D(0), benefit),
        "chooserWriterIncrementUSDC": writer if prefer == "inventory" else D(0),
    }


def verify_pilot(pilot):
    # The archived finalist branch gives actual v4 fills; four independent v3
    # tier quotes also bind the quantities for the bid study's selected pilot.
    routes = B["read"](R / "rangecall-fork/safe-example.json")["outcomes"]
    v3 = B["read"](R / "rangecall-fork/v3/quotes.json")["tiers"]
    for name, leg in (("full", "cashSpot"), ("tail", "split")):
        route = routes[f"safe.historical.{leg}"]
        qty = str(route["baseFromSpot"])
        assert pilot["quotes"][qty]["v4-500"] == route["officialQuoteUSDC"]
        for tier, venue in v3.items():
            assert pilot["quotes"][qty][f"v3-{tier}"] == venue["quotes"][name]["usdc"]


def study(pilot):
    verify_pilot(pilot)
    october = O["read_archive"](R / "v4-october/market.json.gz")["days"]
    quotes = O["read_archive"](R / "v4-october/call/quotes.json.gz")
    published = B["read"](R / "v4-october/call/results.json")["days"]
    rows = []
    for d, s, known in zip(october, quotes, published, strict=True):
        p = O["policy"](d)
        late = s["late"]
        a = d["anchors"]["late"]
        assert p["date"] == late["date"] == known["date"] and all(
            late[k] == a[k] for k in ("block", "hash", "timestamp")
        )
        cost = O["winner"](late, "full", O["OUTPUT"], FULL)
        qty = p["spotWei"] if p["insideFittedBidCeiling"] else FULL
        tail = (
            cost
            if qty == FULL
            else (0, "no fill")
            if not qty
            else O["winner"](late, "rangeTail", O["OUTPUT"], qty)
        )
        row = record(p, late, cost, tail)
        assert (
            row["physicalTotalUSDC6"] == known["costUSDC6"]["right"]
            and row["allSpotUSDC6"] == known["costUSDC6"]["wait"]
        )
        rows.append(row)
    november = B["read"](HERE.parent / "finite/quotes.json")
    costs = {
        r["date"]: r
        for r in Q["reconcile"](Q["terms"](), november, Q["VENUES"])
        if r["bps"] == 20
    }
    late_by_date = {r["date"]: r for r in [*november, pilot]}
    for mark, p in nov_terms():
        late = late_by_date[p["date"]]
        assert list(mark) == [
            late[k] for k in ("date", "block", "hash", "timestamp", "sqrtPriceX96")
        ]
        cost = Q["best"](FULL, late)
        tail = Q["best"](p["spotWei"], late)
        row = record(p, late, cost, tail)
        if p["date"] != B["FIT"]:
            known = costs[p["date"]]
            assert (
                row["physicalTotalUSDC6"] == known["optionTotalUSDC6"]
                and row["allSpotUSDC6"] == known["lateSpotUSDC6"]
            )
        rows.append(row)
    assert len(rows) == len({r["date"] for r in rows}) == 56
    nonfit = [r for r in rows if r["date"] != B["FIT"]]
    groups = {
        "octEarly": rows[:14],
        "octLate": rows[14:28],
        "octAll": rows[:28],
        "novEarlyExFit": [r for r in rows[28:42] if r["date"] != B["FIT"]],
        "novLate": rows[42:],
        "novAllExFit": nonfit[28:],
        "pilotOnly": [r for r in rows if r["date"] == B["FIT"]],
        "all55ExFit": nonfit,
        "all56": rows,
    }

    def summary(group):
        available = sum(r["funded"] for r in group)
        outcome = Counter(r["outcome"] for r in group)
        selectors = Counter(r["preferredEndpoint"] for r in group)
        n = len(group)
        cols = (
            "physicalBuyerIncrementUSDC",
            "physicalWriterIncrementUSDC",
            "buyerPlusWriterUSDC",
            "chooserBuyerIncrementUSDC",
            "chooserWriterIncrementUSDC",
        )
        totals = {k: sum(r[k] for r in group) for k in cols}
        return {
            "listings": n,
            "funded": available,
            "outcomes": dict(outcome),
            "endpointCounts": dict(selectors),
            "physicalWei": sum(r["physicalWei"] for r in group),
            "cashOnlyTotalUSDC6": sum(r["cashOnlyTotalUSDC6"] for r in group),
            "physicalTotalUSDC6": sum(r["physicalTotalUSDC6"] for r in group),
            "sum": totals,
            "meanPerListing": {k: v / n for k, v in totals.items()},
            "meanPerFundedRight": {k: v / available for k, v in totals.items()},
        }

    return {"summary": {k: summary(g) for k, g in groups.items()}, "days": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", type=Path, default=HERE / "pilot.json")
    parser.add_argument("--fetch-pilot", type=Path)
    args = parser.parse_args()
    if args.fetch_pilot:
        raw = pilot_capture(os.getenv("UHI_ARCHIVE_RPC", Q["URL"]))
        with args.fetch_pilot.open("x") as out:
            out.write(json.dumps(raw, indent=2) + "\n")
    else:
        print(
            json.dumps(
                study(B["read"](args.pilot)),
                default=lambda d: format(d.quantize(D("0.000000001")), "f"),
                separators=(",", ":"),
            )
        )
