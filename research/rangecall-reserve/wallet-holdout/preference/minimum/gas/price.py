"""Price the frozen 15%/90% decision using dated fees and explicit receipt-meter scenarios."""

import json
import runpy
import sys
from fractions import Fraction as F
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import reserve

risk = reserve.risk
HOLD = reserve.HOLD
R = risk.RESEARCH
WRITER = R / "rangecall-fork/unsold"
BWEIGHT, WWEIGHT = F(15, 100), F(90, 100)
COHORTS = ("october", "november")
POLICIES = ("bidOnly", "wait", "ordinary25")


def rate(row):
    return F((row["baseWei"] + row["p50TipWei"]) * 2**192, int(row["sqrtPriceX96"]) ** 2 * 10**6)


def writer_units():
    void = risk.load(WRITER / "receipts.json.gz")
    sold = risk.load(WRITER / "sold/receipts.json.gz")
    selected = {}

    def units(record, label):
        row = record["signed"][label]
        receipt = row["receipt"]
        assert (
            row["chainId"] == 31337
            and row["hash"] == receipt["transactionHash"]
            and receipt["status"] == "0x1"
        )
        assert int(receipt["gasUsed"], 16) == row["gasUsed"]
        return row["gasUsed"]

    for label in ("series.open", "deposit.covered", "deposit.ordinary"):
        observed = [units(r, label) for r in (void, sold)]
        selected[label] = [min(observed), max(observed)]
    for source, prefix, role in (
        (sold, "lapse", "lapse"),
        (sold, "latch", "latch"),
        (sold, "exercise", "exercise"),
        (void, "unsold", "entered before bid"),
    ):
        for party in ("covered", "ordinary"):
            label = prefix + "." + ("batch" if prefix == "unsold" and party == "covered" else party)
            n = units(source, label)
            selected[role + "." + party] = [n, n]
    selected["swapper.capExtra"] = units(sold, "latch.move.hook") - units(sold, "latch.move.plain")
    return selected


def bound_candidates(book, date, shape, amount, paid, physical, bps):
    matches = [r for r in book if r["shape"] == shape and (shape != "bid" or r["reserve"] == bps)]
    if not matches:
        return {"shape": shape, "level": "missing", "low": 0, "high": 0, "meters": []}

    def same(r):
        return (amount is None or r["sizeWETHWei"] == amount) and (
            physical is None or r["physicalWei"] == physical
        )

    def exact(r):
        return same(r) and r["date"] == date and (paid is None or r["netUSDC6"] == paid)

    def equal_size(r):
        if shape == "bid" or shape == "capClaim":
            return r["netUSDC6"] == paid
        if shape.startswith("in/"):
            return r["netUSDC6"] == paid
        return same(r)

    precise = [r for r in matches if exact(r)]
    equivalent = [r for r in matches if equal_size(r)]
    rows = precise or equivalent or matches
    level = "sameDateAndSize" if precise else ("sameSize" if equivalent else "sameForm")
    return {
        "shape": shape,
        "level": level,
        "low": min(r["gas"] for r in rows),
        "high": max(r["gas"] for r in rows),
        "meters": sorted({r["hash"] + ":" + r["blockHash"] for r in rows}),
    }


def buyer_legs(day, policy, bps, offer, book):
    route = day["routes"][policy]
    is_holder = policy == "bidOnly" and day["eligible"]
    parts = []

    def add(phase, shape, amount=None, paid=None, physical=None):
        parts.append(
            dict(phase=phase, **bound_candidates(book, day["date"], shape, amount, paid, physical, bps))
        )

    if is_holder:
        add("bid", "bid", 0, offer["nextBlockPaymentUSDC6"])
    if route["earlyWETH"]:
        add("bid", "in/" + route["earlyVenue"], route["earlyWETH"], route["earlySpot"])
    spot = route["closeSpotWETH"]
    if is_holder and day["outcome"] == "latch":
        # Two separate Safe calls at the late mark, first collect cash, then buy WETH on the selected venue.
        assert route["claim"] > 0 and not route["base"]
        add("late", "capClaim", 0, -route["claim"])
    elif is_holder and day["outcome"] == "exercise":
        assert route["base"] > 0
        name = "exercise" + ("+out/" + route["closeVenue"] if spot else "")
        add(
            "late",
            name,
            route["base"] + spot,
            route["strike"] - route["claim"] + route["closeSpotUSDC"],
            route["base"],
        )
        return parts
    if spot:
        add("late", "out/" + route["closeVenue"], spot, route["closeSpotUSDC"])
    return parts


def book_and_dates():
    dates = runpy.run_path(str(HOLD / "terms.py"))["days"]()
    gas = risk.load(HERE / "buyer-blocks.json.gz")
    assert len(gas) == 110
    for d in dates:
        for role in ("bid", "late"):
            pin = d[role]
            r = gas[str(pin["block"])]
            assert [r[k] for k in ("hash", "timestamp", "sqrtPriceX96")] == [
                pin[k] for k in ("hash", "timestamp", "sqrt")
            ]
            assert min(r["baseWei"], r["p50TipWei"]) >= 0
    archive = risk.load(WRITER / "dated/observations.json.gz")
    dated, blocks = runpy.run_path(str(WRITER / "dated/study.py"))["checked_inputs"](archive)
    return dates, gas, dated, blocks


def ledger():
    refs = risk.load(HERE.parent / "results.json.gz")
    wallet_data = risk.wallets()
    routes = risk.load(HOLD / "results.json.gz")["days"]
    sources = reserve.raw_holdings()
    dates, gas, dated, blocks = book_and_dates()
    book = risk.load(HERE / "buyer-meters.json.gz")
    units = writer_units()
    ledgers = {}
    for bps in (10, 20):
        wallets, offers = reserve.reprice(bps, wallet_data, routes, sources)
        ledger = []
        for w, offer, d, day in zip(wallets, offers, dates, routes, strict=True):
            ident = d["date"]
            height = dated[ident]["roles"]
            out = d["outcome"]
            assert w["date"] == offer["date"] == day["date"] == ident and w["eligible"] == d["eligible"]
            assert offer["offer"] == next(x["offer"] for x in refs[str(bps)]["offers"] if x["date"] == ident)
            legs = {policy: buyer_legs(day, policy, bps, offer["offer"], book) for policy in POLICIES}

            def dollars(leg, ep, daily_pins):
                return rate(gas[str(daily_pins[leg["phase"]]["block"])]) * leg[ep]

            buyer = {
                p: [sum(dollars(leg, ep, d) for leg in ls) for ep in ("low", "high")]
                for p, ls in legs.items()
            }
            open_rate = rate(blocks[str(height["open"])])
            close_height = height["soldExit" if d["eligible"] else "unsold"]
            exit_rate = rate(blocks[str(close_height)])

            matched_height = close_height
            if not d["eligible"]:
                # The original valuation keeps the LP through its dated terminal mark after an early void.
                end = sources[ident]["matched"]
                matched_height = end["block"]
                assert blocks[str(matched_height)]["hash"] == end["hash"]
            matched_rate = rate(blocks[str(matched_height)])

            def writer(party, execution_rate, deposit_rate, outcome):
                return [
                    units["deposit." + party][i] * deposit_rate
                    + units[outcome + "." + party][i] * execution_rate
                    for i in (0, 1)
                ]

            ledger.append(
                {
                    "date": ident,
                    "group": day["cohort"],
                    "eligible": w["eligible"],
                    "state": out,
                    "legs": legs,
                    "buyerCostsUSDC": buyer,
                    "openBlock": height["open"],
                    "exitFeeBlock": close_height,
                    "curatorUSDC": [x * open_rate for x in units["series.open"]],
                    "matchingVoidHorizonFeeBlock": matched_height,
                    "ordinaryUSDC": writer("ordinary", exit_rate, open_rate, out),
                    "coveredUSDC": writer("covered", exit_rate, open_rate, out),
                    "ordinaryAtHorizonUSDC": writer("ordinary", matched_rate, open_rate, out),
                    "coveredAtHorizonUSDC": writer("covered", matched_rate, open_rate, out),
                    "original": w,
                }
            )
        ledgers[bps] = ledger
    return ledgers, units


def buyer_score(series):
    return (1 - BWEIGHT) * mean(series) + BWEIGHT * risk.own_tail(series, True)


def buyer_margin(rows, ordinary, mode, chosen=0, control=0):
    def scores(policy, ep):
        return [
            r["original"]["costs"][policy] + (r["buyerCostsUSDC"][policy][ep] if mode else 0) for r in rows
        ]

    return buyer_score(scores(ordinary, control)) - buyer_score(scores("bidOnly", chosen))


def score(rows):
    results = {}
    for ordinary in ("wait", "ordinary25"):
        holes = {
            p: [r["date"] for r in rows if any(l["level"] == "missing" for l in r["legs"][p])]
            for p in (ordinary, "bidOnly")
        }
        results[ordinary] = {
            "gross": buyer_margin(rows, ordinary, False),
            "lower": buyer_margin(rows, ordinary, True, 1, 0) if not holes["bidOnly"] else None,
            "highIfMissingFree": buyer_margin(rows, ordinary, True, 0, 1),
            "upper": buyer_margin(rows, ordinary, True, 0, 1) if not holes[ordinary] else None,
            "missing": holes,
        }

    def writer_result(mode, low):
        changes = []
        for r in rows:
            w = r["original"]
            wi, pi = (1, 0) if low else (0, 1)
            cost_covered = r["coveredAtHorizonUSDC" if "AtHorizon" in mode else "coveredUSDC"][wi] + (
                r["curatorUSDC"][wi] if mode.startswith("writerPaysOpening") else 0
            )
            cost_plain = r["ordinaryAtHorizonUSDC" if "AtHorizon" in mode else "ordinaryUSDC"][pi]
            factor = F(10000) / w["openingOneWETHValueUSDC"]
            if mode == "gross":
                cost_plain = cost_covered = 0
            changes.append(
                w
                | {
                    "plainReturnBeforeFeesBp": w["plainReturnBeforeFeesBp"] - factor * cost_plain,
                    "writerChangeBp": {
                        "bidOnly": w["writerChangeBp"]["bidOnly"] - factor * (cost_covered - cost_plain)
                    },
                }
            )
        metrics = risk.writer_line(changes, "bidOnly")
        tail = metrics["tailLow" if low else "tailHigh"]
        return {
            "margin": (1 - WWEIGHT) * metrics["mean"] + WWEIGHT * tail,
            "mean": metrics["mean"],
            "tail": tail,
            "feeRanksCertified": metrics["rankCertified"],
        }

    wr = {
        m: {ep: writer_result(m, ep == "low") for ep in ("low", "high")}
        for m in (
            "gross",
            "writerOnly",
            "writerPaysOpening",
            "writerOnlyAtHorizon",
            "writerPaysOpeningAtHorizon",
        )
    }
    curators = [r["curatorUSDC"][1] for r in rows]
    return {
        "count": len(rows),
        "buyer": results,
        "writer": wr,
        "curatorUSDC": {"mean": mean(curators), "maximum": max(curators)},
    }


def report():
    tables, units = ledger()
    output = {"writerMeters": units, "reserves": {}}
    for bps, rows in tables.items():
        scoring = {}
        for sample in ("scheduled", "eligible"):
            filtered = rows if sample == "scheduled" else [r for r in rows if r["eligible"]]
            assert len(filtered) == (55 if sample == "scheduled" else 53)
            scoring[sample] = {g: score([r for r in filtered if r["group"] == g]) for g in COHORTS}
            cohorts = scoring[sample]
            buyer_limits = [(c, p, cohorts[c]["buyer"][p]) for c in COHORTS for p in ("wait", "ordinary25")]

            def buyer_limit(key, buyer_limits):
                limits = [(values[key], c, p) for c, p, values in buyer_limits if values[key] is not None]
                if not limits or (key == "lower" and len(limits) != 4):
                    return None
                value, c, p = min(limits)
                return {"marginUSDC": value, "cohort": c, "comparator": p}

            limits = {}
            for m in cohorts["october"]["writer"]:
                v, c = min((cohorts[c]["writer"][m]["low"]["margin"], c) for c in COHORTS)
                limits[m] = {"conservativeMarginBp": v, "cohort": c}
            cohorts["bothCohorts"] = {
                "buyer": {k: buyer_limit(k, buyer_limits) for k in ("gross", "lower", "upper")},
                "writer": limits,
            }
        # Do not duplicate the source portfolios; each record retains the role, dates and chosen meters.
        output["reserves"][str(bps)] = {
            "scores": scoring,
            "legs": [{k: v for k, v in r.items() if k != "original"} for r in rows],
        }
    return output


if __name__ == "__main__":
    print(json.dumps(report(), default=risk.numeric, indent=2))
