"""Compare pilot gas extrapolation and actual dated role prices on the fixed listing windows."""

import argparse
import json
import runpy
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
E = runpy.run_path(str(PARENT / "economics.py"))
F = E["FEES"]
ZERO = D(0)
OUTCOMES = ("lapse", "latch", "exercise")


def price(row):
    wei = row["baseWei"] + row["p50TipWei"]
    mark = D(10**12 * 2**192) / D(row["sqrtPriceX96"]) ** 2
    return wei * mark / D(10**18)


def checked_inputs(archive):
    days = {d["date"]: d for d in archive["days"]}
    blocks = archive["blocks"]
    market = runpy.run_path(str(HERE / "capture.py"))
    terms = market["schema"]()
    assert (
        len(days) == len(archive["days"]) == len(terms) == 56
        and archive["chainId"] == 1
    )
    assert (
        archive["pool"] == market["V"]["POOL"]
        and archive["stateView"] == market["V"]["STATE"]
    )
    assert set(blocks) == {str(h) for d in days.values() for h in d["roles"].values()}
    for term in terms:
        d = days[term["date"]]
        r = d["roles"]
        day = term["midnight"]
        assert (d["eligible"], d["outcome"]) == (term["eligible"], term["outcome"])
        assert (
            r["open"] == term["open"]
            and blocks[str(r["open"])]["hash"] == term["openHash"]
        )
        unsold = blocks[str(r["unsold"])]
        assert unsold["parentTimestamp"] < day + 7200 <= unsold["timestamp"]
        if term["eligible"]:
            assert set(r) == {"open", "unsold", "soldExit"}
            sold = blocks[str(r["soldExit"])]
            if term["outcome"] == "lapse":
                assert (
                    r["soldExit"] == term["last"] + 1
                    and sold["parentHash"] == term["lastHash"]
                )
                assert sold["parentTimestamp"] < day + 86400 <= sold["timestamp"]
            else:
                assert (
                    r["soldExit"] == term["trigger"] + 1
                    and sold["parentHash"] == term["triggerHash"]
                )
        else:
            assert set(r) == {"open", "unsold", "earlyVoidExit"}
            early = archive["earlyEntries"][term["date"]]
            assert (
                early["tick"] < term["near"]
                and r["earlyVoidExit"] == early["firstEntry"] + 1
            )
            assert blocks[str(r["earlyVoidExit"])]["parentHash"] == early["hash"]
    assert all(
        b["baseWei"] >= 0
        and b["p50TipWei"] >= 0
        and int(b["sqrtPriceX96"]) > 0
        and len(b["hash"]) == 66
        for b in blocks.values()
    )
    expected = {
        str(days[terms[i]["date"]]["roles"]["unsold" if i % 28 == 0 else "soldExit"])
        for i in (0, 14, 28, 42)
    }
    assert set(archive["receiptChecks"]) == expected
    for h, s in archive["receiptChecks"].items():
        b = blocks[h]
        running = 0
        weighted = s["tipsByGas"]
        assert (
            len(s["receiptDigest"]) == 64
            and sum(w for _, w in weighted) == s["totalGas"]
        )
        for tip, w in sorted(weighted):
            running += w
            if running >= s["totalGas"] * 50 // 100:
                assert tip == b["p50TipWei"]
                break
    return days, blocks


def recoveries(unfilled):
    signed = unfilled["signed"]

    def gas(label):
        x = signed[label]
        assert (
            x["status"] == 1
            and x["chainId"] == 31337
            and x["gasUsed"] == int(x["receipt"]["gasUsed"], 16)
        )
        return x["gasUsed"]

    return {
        "fixed": gas("series.open") + gas("deposit.covered") - gas("deposit.ordinary"),
        "batch": gas("unsold.batch") - gas("unsold.ordinary"),
        "separate": gas("unsold.close") + gas("unsold.redeem") - gas("unsold.ordinary"),
    }


def summarize(rows):
    # Each row supplies [date, eligible, always-paid startup, unsold differential, transfer, sold differential].
    n = len(rows)
    initial = -sum(f + u for _, _, f, u, _, _ in rows)
    inc = sorted((gross + u - c, date) for date, ok, _, u, gross, c in rows if ok)
    m = len(inc)
    total = sum(z for z, _ in inc)
    fractions = E["nonnegative_region"](initial, initial + total)
    bounds = []
    for k in range(m + 1):
        a = (initial + sum(z for z, _ in inc[:k])) / n
        b = (initial + sum(z for z, _ in inc[m - k :])) / n
        expected = (initial + total * k / m) / n
        assert a - D("1e-75") <= expected <= b + D("1e-75")
        bounds.append({"fills": k, "worst": a, "mean": expected, "best": b})
    return {
        "listings": n,
        "eligible": m,
        "allUnsold": initial / n,
        "allEligibleFilled": (initial + total) / n,
        "uniformBreakEvenEligible": fractions,
        "uniformBreakEvenListings": None
        if fractions is None
        else [z * m / n for z in fractions],
        "meanUnfilledRecoveryCost": sum(row[3] for row in rows) / n,
        "meanAlwaysPaidCost": sum(row[2] for row in rows) / n,
        "meanSoldExitCostIfAllEligibleFill": sum(row[5] for row in rows if row[1]) / m,
        "rankedDatesLowToHigh": [date for _, date in inc],
        "byFillCount": bounds,
    }


def study(archive, unfilled, sold_units):
    days, blocks = checked_inputs(archive)
    gas = recoveries(unfilled)
    # The previously published pilot prices opening/unsold from its two own blocks.
    # There was no pilot cap or lapse. Use the sole realized pilot settlement horizon,
    # its physical close's direct child, as the common sold fee in the repriced control.
    pc = E["read"](PARENT.parent / "fees/observations.json")["child"]
    pclose = {
        "baseWei": pc["baseFeeWei"],
        "p50TipWei": F["weight_tips"](pc)[1],
        "sqrtPriceX96": pc["stateViewSqrtPriceX96"],
    }
    pilot = days[E["FIT"]]["roles"]
    assert blocks[str(pilot["soldExit"])]["hash"] == pc["hash"] and price(
        pclose
    ) == price(blocks[str(pilot["soldExit"])])
    group = E["daily_rows"]()
    nov = sorted(group["novAllExFit"] + group["pilotOnly"])
    group |= {"novEarlyIncludingFit": nov[:14], "novAllIncludingFit": nov}
    modes = [
        ("pilotZero", "pilot", False, "batch", "normal"),
        ("datedZero", "dated", False, "batch", "normal"),
        ("pilotMeasured", "pilot", True, "batch", "normal"),
        ("datedMeasured", "dated", True, "batch", "normal"),
        ("datedSeparateUnfilled", "dated", True, "separate", "normal"),
        ("datedEarlyVoid", "dated", True, "batch", "early"),
        ("datedVoidZero", "dated", True, "batch", "zero"),
    ]
    result = {}
    full_rows = group["octAll"] + group["novAllIncludingFit"]
    for name, when, charge, refund, void in modes:
        data = {}
        for date, out, ok, gross in full_rows:
            day = days[date]
            r = day["roles"]
            assert (ok, out) == (day["eligible"], day["outcome"])
            ref = r if when == "dated" else pilot
            rate = {role: price(blocks[str(h)]) for role, h in ref.items()}
            f = rate["open"] * gas["fixed"]
            u = rate["unsold"] * gas[refund]
            if not ok and void == "early":
                u = rate["earlyVoidExit"] * gas[refund]
            if not ok and void == "zero":
                u = ZERO
            c = ZERO
            if ok and charge:
                c = (
                    rate["soldExit"] if when == "dated" else price(pclose)
                ) * sold_units[out]
            data[date] = [date, ok, f, u, gross, c]
        result[name] = {
            k: summarize([data[r[0]] for r in rows]) for k, rows in group.items()
        }
    return {"unfilledGas": gas, "soldGasDifferences": sold_units, "cases": result}


def sold_differences(path):
    # Role-specific Safe receipt labels are supplied by the companion sold-exit study.
    j = E["read"](path)
    units = {}
    for outcome in OUTCOMES:
        gas = {}
        for role in ("covered", "ordinary"):
            tx = j["signed"][f"{outcome}.{role}"]
            receipt = tx["receipt"]
            assert (
                tx["chainId"] == 31337
                and int(receipt["status"], 16) == tx["status"] == 1
            )
            assert receipt["transactionHash"] == tx["hash"]
            assert int(receipt["gasUsed"], 16) == tx["gasUsed"] > 0
            gas[role] = tx["gasUsed"]
        units[outcome] = gas["covered"] - gas["ordinary"]
    return units


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive", type=Path, default=HERE / "observations.json.gz")
    p.add_argument("--unfilled", type=Path, default=PARENT / "receipts.json.gz")
    p.add_argument("--sold", type=Path, default=PARENT / "sold/receipts.json.gz")
    a = p.parse_args()
    result = study(
        E["read"](a.archive), E["read"](a.unfilled), sold_differences(a.sold)
    )
    print(json.dumps(result, default=E["json_value"], separators=(",", ":")))
