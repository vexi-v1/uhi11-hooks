"""Price fixed early choices over the frozen non-calibration series, with matched ordinary buyers and LP."""

import argparse
import gzip
import json
import runpy
from collections import Counter
from decimal import Decimal
from fractions import Fraction as F
from pathlib import Path

from capture import (
    HERE,
    INPUT,
    OUTPUT,
    TARGET,
    WALLET,
    allocations,
    inventory_choices,
    snapshot_orders,
    winning,
)
from terms import days, marked_base, seed_quotes, strike

LIFETIME = 2_000 * 10**6
HOLDERS = ("bidOnly", "bidAndSpot")
PLAIN = ("wait", "ordinary25")


def usd(raw):
    raw = F(raw)
    return format(Decimal(raw.numerator) / (10**6 * Decimal(raw.denominator)), ".6f")


def run(extra):
    frame = days()
    pins = {
        d[phase]["hash"]: (d["date"], d[phase]["block"], d[phase]["timestamp"], method)
        for d in frame
        for phase, method in (("bid", INPUT), ("late", OUTPUT))
    }
    for observed in extra:
        date, block, stamp, method = pins[observed["hash"]]
        assert (observed["date"], observed["block"], observed["timestamp"]) == (date, block, stamp)
        assert all(row["method"] == method for row in observed["orders"].values())
    known = seed_quotes()
    captured = snapshot_orders(extra)
    assert not set(known) & set(captured)
    books = {**known, **captured}
    used = set()

    def quote(anchor, direction, amount):
        if not amount:
            return 0, None
        key = (anchor["hash"], direction, amount)
        used.add(key)
        return winning(books[key])

    records = []
    for day in frame:
        routes = {}
        for label, spot in allocations(day).items():
            holder = label in HOLDERS and day["accepted"]
            premium = day["premium"] if holder else 0
            claim = day["claim"] if holder else 0
            bought, early_venue = quote(day["bid"], INPUT, spot)
            remaining = TARGET - bought
            minimum = inventory_choices(day, bought) if holder else 0
            modes = {}
            for mode, base in (("cash", 0), ("physical", minimum)):
                pay = strike(day, base) if base else 0
                market, venue = quote(day["late"], OUTPUT, remaining - base)
                receipt_cost = spot + premium + pay - claim + market
                writer = premium + pay - claim - (marked_base(day, base) if base else 0)
                modes[mode] = {
                    "base": base,
                    "strike": pay,
                    "spotCost": market,
                    "venue": venue,
                    "cost": receipt_cost,
                    "writer": writer,
                }
            winner = min(modes, key=lambda n: modes[n]["cost"])
            leg = modes[winner]
            assert premium + spot <= WALLET and 0 <= leg["base"] <= remaining <= TARGET
            assert modes["cash"]["cost"] >= leg["cost"] and modes["physical"]["cost"] >= leg["cost"]
            gap = max(leg["cost"] - LIFETIME, 0)
            routes[label] = {
                "earlySpot": spot,
                "earlyWETH": bought,
                "earlyVenue": early_venue,
                "retained": WALLET - premium - spot,
                "mode": winner if minimum else "same",
                "closeSpotWETH": remaining - leg["base"],
                "base": leg["base"],
                "strike": leg["strike"],
                "claim": claim,
                "closeSpotUSDC": leg["spotCost"],
                "closeVenue": leg["venue"],
                "tokenCost": leg["cost"],
                "writer": F(leg["writer"]),
                "cashCostUSDC6": modes["cash"]["cost"],
                "inventoryCostUSDC6": modes["physical"]["cost"],
                "extraLifetimeCash": gap,
            }
        same = []
        attainable = all(x["extraLifetimeCash"] == 0 for x in routes.values())
        for policy in HOLDERS:
            leg = routes[policy]
            for other in PLAIN:
                leg["vs" + other.title()] = routes[other]["tokenCost"] - leg["tokenCost"]
            leg["vsBoth"] = min(leg["vsWait"], leg["vsOrdinary25"])
            leg["jointToken"] = day["accepted"] and leg["vsBoth"] > 0 and leg["writer"] > 0
            leg["fitsControls"] = not leg["extraLifetimeCash"] and all(
                not routes[k]["extraLifetimeCash"] for k in PLAIN
            )
            if leg["jointToken"] and leg["fitsControls"]:
                same.append(policy)
        records.append(
            {
                "date": day["date"],
                "cohort": day["cohort"],
                "half": day["half"],
                "eligible": day["eligible"],
                "funded": day["accepted"],
                "outcome": day["outcome"],
                "ask": day["ask"],
                "premium": day["premium"],
                "bidBlock": day["bid"]["block"],
                "lateBlock": day["late"]["block"],
                "close": day["close"],
                "allFit": attainable,
                "qualifying": same,
                "routes": routes,
            }
        )
    assert captured.keys() <= used
    return records, {
        "publicBlocks": len({key[0] for key in used}),
        "requiredSizes": len(used),
        "reusedSizes": len(used & known.keys()),
        "newSizes": len(captured),
        "newVenueQuotes": sum(len(o["venues"]) for o in captured.values()),
        "newPositiveQuotes": sum(
            isinstance(v, int) and v > 0 for o in captured.values() for v in o["venues"].values()
        ),
    }


def summarize(rows):
    result = {}
    for policy in HOLDERS:
        v = [r["routes"][policy] for r in rows]
        funded = [r["routes"][policy] for r in rows if r["funded"]]

        def stats(s):
            if not s:
                return None
            return {
                "count": len(s),
                "meanVsWait": usd(F(sum(x["vsWait"] for x in s), len(s))),
                "meanVs25": usd(F(sum(x["vsOrdinary25"] for x in s), len(s))),
                "meanWriter": usd(sum(x["writer"] for x in s) / len(s)),
                "jointCount": sum(x["jointToken"] for x in s),
                "jointWithFunding": sum(x["jointToken"] and x["fitsControls"] for x in s),
                "buyerBeatsBoth": sum(x["vsBoth"] > 0 for x in s),
                "writerBeatsPlain": sum(x["writer"] > 0 for x in s),
                "allComparedWalletsFit": sum(x["fitsControls"] for x in s),
            }

        accepted = [r for r in rows if r["funded"] and r["routes"][policy]["fitsControls"]]
        nearest = max(
            accepted,
            key=lambda r: min(r["routes"][policy]["vsBoth"], r["routes"][policy]["writer"]),
            default=None,
        )
        result[policy] = {
            "scheduled": stats(v),
            "eligible": stats(funded),
            "closestDate": None
            if nearest is None
            else {
                "date": nearest["date"],
                "buyerVsBoth": usd(nearest["routes"][policy]["vsBoth"]),
                "writerVsPlain": usd(nearest["routes"][policy]["writer"]),
            },
            "eligibleAndAllComparedRoutesFit": stats([x for x in funded if x["fitsControls"]]),
            "jointlyPositive": [r["date"] for r in rows if r["routes"][policy]["jointToken"]],
            "jointlyPositiveAndFundable": [r["date"] for r in rows if policy in r["qualifying"]],
        }
    return {
        "scheduled": len(rows),
        "funded": sum(r["funded"] for r in rows),
        "outcomes": dict(Counter(r["outcome"] for r in rows)),
        "policies": result,
    }


def analyze(extra):
    rows, coverage = run(extra)
    assert len(rows) == 55 and sum(d["funded"] for d in rows) == 53
    original = HERE.parent / "physical-entitlement"
    older = runpy.run_path(str(original / "replay.py"))
    previous = {
        x["date"]: x for x in older["study"](json.loads((original / "pilot.json").read_text()))["days"]
    }
    for row in rows:
        old = previous[row["date"]]
        hold = row["routes"]["bidOnly"]
        assert row["routes"]["wait"]["tokenCost"] == old["allSpotUSDC6"]
        assert hold["tokenCost"] == min(old["cashOnlyTotalUSDC6"], old["physicalTotalUSDC6"])
        assert hold["claim"] == old["sameCashClaimUSDC6"] and row["funded"] == old["funded"]
        old_writer = old["cashWriterVsPlainUSDC"] + old["chooserWriterIncrementUSDC"]
        assert abs(hold["writer"] / 10**6 - F(old_writer)) < F(1, 10**18)
    groups = {"all": rows}
    for cohort in ("october", "november"):
        g = [d for d in rows if d["cohort"] == cohort]
        groups[cohort] = g
        for half in (1, 2):
            groups[cohort + str(half)] = [d for d in g if d["half"] == half]
    groups["liveExercise"] = [d for d in rows if d["outcome"] == "exercise"]
    assert len(groups["liveExercise"]) == 3
    selected = next((r for r in rows if r["qualifying"] and r["allFit"]), None)
    if selected:
        label = "first positive"
        policy = "bidAndSpot" if "bidAndSpot" in selected["qualifying"] else "bidOnly"
    else:
        selected = next((r for r in groups["liveExercise"] if r["allFit"]), None)
        label = "first physical counterexample"
        policy = "bidAndSpot"
    return {
        "quoteCoverage": coverage,
        "groups": {k: summarize(g) for k, g in groups.items()},
        "selected": {"date": selected["date"], "reason": label, "policy": policy} if selected else None,
        "days": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quotes", type=Path, default=HERE / "quotes.json.gz")
    args = parser.parse_args()
    quotes = json.loads(gzip.decompress(args.quotes.read_bytes()))
    print(json.dumps(analyze(quotes), default=lambda n: usd(n) if isinstance(n, F) else str(n), indent=2))
