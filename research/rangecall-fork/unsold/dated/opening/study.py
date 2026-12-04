"""Apply the predeclared opening rule to the existing dated writer and buyer accounting."""

from datetime import date
from decimal import Decimal as D
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
DATED = runpy.run_path(str(HERE.parent / "study.py"))
E = DATED["E"]
read = E["read"]
PHYSICAL = runpy.run_path(str(E["RESEARCH"] / "rangecall-reserve/physical-entitlement/replay.py"))
PRICE_NUMERATOR = 10**12 * 2**192
MICRO = D(10**6)


def anchor(d, h, block):
    return dict(
        date=d,
        block=h,
        hash=block["hash"],
        timestamp=block["timestamp"],
        sqrtPriceX96=str(block["sqrtPriceX96"]),
    )


def changes(previous, current):
    # USDC per WETH = numerator / sqrtPriceX96², with USDC as currency0 and WETH as currency1.
    old, new = int(previous["sqrtPriceX96"]), int(current["sqrtPriceX96"])
    assert min(old, new) > 0
    delta = PRICE_NUMERATOR * old**2 - PRICE_NUMERATOR * new**2
    return "up" if delta > 0 else "down" if delta < 0 else "flat"


def days():
    gas = DATED["recoveries"](read(HERE.parents[1] / "receipts.json.gz"))
    exit_gas = DATED["sold_differences"](HERE.parents[1] / "sold/receipts.json.gz")
    archive = read(HERE.parent / "observations.json.gz")
    market, blocks = DATED["checked_inputs"](archive)
    physical = PHYSICAL["study"](read(PHYSICAL["HERE"] / "pilot.json"))
    offers = {r["date"]: r for r in physical["days"]}
    groups = E["daily_rows"]()
    calendar = sorted(groups["octAll"] + groups["novAllExFit"] + groups["pilotOnly"])
    assert len(offers) == len(calendar) == 56 and len(set(offers)) == 56
    prior = read(HERE / "previous.json")
    boundary = prior["child"]
    assert prior["date"] == "2026-10-07" and prior["chainId"] == 1
    assert prior["pool"] == archive["pool"] and prior["stateView"] == archive["stateView"]
    assert boundary["block"] == prior["block"] + 1 and boundary["parentHash"] == prior["hash"]
    midnight = (date.fromisoformat(prior["date"]) - date(1970, 1, 1)).days * 86400
    assert prior["timestamp"] < midnight <= boundary["timestamp"]
    previous = anchor(prior["date"], prior["block"], prior)
    rows = []
    for dt, outcome, eligible, gross in calendar:
        day = market[dt]
        roles = day["roles"]
        opening = anchor(dt, roles["open"], blocks[str(roles["open"])])
        midnight += 86400
        assert (date.fromisoformat(dt) - date.fromisoformat(previous["date"])).days == 1
        assert previous["timestamp"] < midnight - 86400 <= opening["timestamp"] < midnight
        assert previous["block"] < opening["block"] < roles["unsold"] and previous["hash"] != opening["hash"]
        prices = {k: DATED["price"](blocks[str(v)]) for k, v in roles.items()}
        fixed = prices["open"] * gas["fixed"]
        recovery = prices["unsold"] * gas["batch"]
        sold = prices["soldExit"] * exit_gas[outcome] if eligible else None
        buyer = offers[dt]
        assert buyer["funded"] == eligible == day["eligible"] and buyer["outcome"] == outcome
        assert abs(D(buyer["physicalWriterVsPlainUSDC"]) - gross) < D("0.000000001")
        buyer_save = D(buyer["allSpotUSDC6"] - buyer["physicalTotalUSDC6"]) / MICRO
        assert eligible or buyer_save == 0
        rows.append(
            dict(
                date=dt,
                change=changes(previous, opening),
                previous=previous,
                opening=opening,
                earliestListingHeight=opening["block"] + 1,
                eligible=eligible,
                outcome=outcome,
                grossIfSold=gross,
                listingCost=fixed,
                unsoldExitCost=recovery,
                soldExitCost=sold,
                writerUnsold=-fixed - recovery,
                writerFilled=gross - fixed - sold if eligible else None,
                buyerWaitUSDC6=buyer["allSpotUSDC6"],
                buyerRightUSDC6=buyer["physicalTotalUSDC6"],
                buyerSaving=buyer_save,
                closeBlock=buyer["block"],
                closeHash=buyer["blockHash"],
                fullSpotVenue=buyer["allSpotVenue"],
                residualSpotVenue=buyer["topupVenue"],
            )
        )
        previous = opening
    return rows


def summary(calendar, rule):
    allowed = {"all": {"up", "flat", "down"}, "flatDown": {"flat", "down"}, "up": {"up"}, "never": set()}[
        rule
    ]
    r = [d for d in calendar if d["change"] in allowed]
    matched = [d for d in r if d["eligible"]]
    n = len(calendar)
    zero = sum((d["writerUnsold"] for d in r), D(0)) / n
    full = sum((d["writerFilled"] if d["eligible"] else d["writerUnsold"] for d in r), D(0)) / n
    buyer = sum((d["buyerSaving"] for d in matched), D(0))
    return dict(
        calendar=n,
        listed=len(r),
        eligible=len(matched),
        ineligible=len(r) - len(matched),
        writerZero=zero,
        writerHalf=(zero + full) / 2,
        writerFull=full,
        nonnegativeFillProbability=E["nonnegative_region"](zero, full) if matched else None,
        finiteBuyerQuotes=len(matched),
        buyerPositive=sum(d["buyerSaving"] > 0 for d in matched),
        buyerZero=sum(d["buyerSaving"] == 0 for d in matched),
        buyerNegative=sum(d["buyerSaving"] < 0 for d in matched),
        bothPositiveFull=sum(d["buyerSaving"] > 0 and d["writerFilled"] > 0 for d in matched),
        buyerMeanPerMatched=buyer / len(matched) if matched else None,
        buyerCalendarFull=buyer / n,
        buyerCalendarHalf=buyer / (2 * n),
    )


def study():
    rows = days()
    fit = E["FIT"]
    nonfit = [r for r in rows if r["date"] != fit]
    windows = dict(
        octEarly=rows[:14],
        octLate=rows[14:28],
        octAll=rows[:28],
        novEarlyExFit=nonfit[28:41],
        novLate=rows[42:],
        novAllExFit=nonfit[28:],
        pilotOnly=[r for r in rows if r["date"] == fit],
        novEarlyIncludingFit=rows[28:42],
        novAllIncludingFit=rows[28:],
        allExFit=nonfit,
    )
    summary_by_window = {}
    for name, group in windows.items():
        obj = {s: summary(group, s) for s in ("all", "flatDown", "up", "never")}
        for k in ("listed", "eligible", "writerHalf", "writerFull", "buyerCalendarFull"):
            assert abs(obj["all"][k] - obj["flatDown"][k] - obj["up"][k]) < D("1e-68")
        summary_by_window[name] = obj
    # Reconcile every original always-list window against its published datedMeasured implementation.
    archive = read(HERE.parent / "observations.json.gz")
    signed = read(HERE.parents[1] / "receipts.json.gz")
    sold_units = DATED["sold_differences"](HERE.parents[1] / "sold/receipts.json.gz")
    benchmarks = DATED["study"](archive, signed, sold_units)["cases"]["datedMeasured"]
    for name, ref in benchmarks.items():
        current = summary_by_window[name]["all"]
        assert current["eligible"] == ref["eligible"] and current["listed"] == ref["listings"]
        for k, field in [("writerFull", "allEligibleFilled"), ("writerZero", "allUnsold")]:
            assert abs(current[k] - ref[field]) < D("1e-68")
        root = current["nonnegativeFillProbability"]
        published = ref["uniformBreakEvenEligible"]
        assert (root is None and published is None) or (
            root is not None
            and published is not None
            and all(abs(a - b) < D("1e-68") for a, b in zip(root, published, strict=True))
        )
    return dict(windows=summary_by_window, days=rows)


if __name__ == "__main__":
    print(json.dumps(study(), default=E["json_value"], indent=2))
