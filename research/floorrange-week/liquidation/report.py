"""Reconcile the four-week writer's USDC proceeds with the predeclared LP constraints."""

import argparse
import gzip
import json
import runpy
from bisect import bisect_left
from decimal import Decimal as D
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
WEEK = HERE.parent
source = runpy.run_path(str(WEEK / "compare.py"))
U = 10**6
VENUES = ("v4-500", "v3-100", "v3-500", "v3-3000", "v3-10000")


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def writer_fees(week, side, depth, pips):
    qty = int(week["lot"])
    active = int(week["activationLiquidity"])
    fees = [
        g * qty * active // (2**128 * (active + qty)) if depth else g * qty // 2**128
        for g in week["post"][side]
    ]
    return [a * pips // U for a in fees]


def one(week, term, case, label, pips, side, carry, seen):
    lp, raw_mark, _ = term["portfolio"](pips)
    existing = term["gas"] + term[carry]
    marked = raw_mark - existing
    if case is None:
        assert not week["signal"] and not term["exercise"]
        return {
            "date": week["date"],
            "lp": lp,
            "hold": marked,
            "gross": marked,
            "saleGas": D(0),
            "emptyWalletSaleGas": D(0),
            "firstApprovalGas": D(0),
            "eachApprovalGas": D(0),
            "minSaleGas": D(0),
            "sale": None,
        }
    rate = case["gas"]
    fee_quote, fee_base = writer_fees(week, side, label.startswith("fixedDepth."), pips)
    amount = week["exit"]["principal"][1] + fee_base
    allocation = case["labels"][label]
    assert allocation == {"amount": amount, "share": pips, "feeUSDC": fee_quote}
    expected = source["mark"]([fee_quote, amount], rate["sqrt"]) - term["floorPaid"] - existing
    assert abs(expected - marked) < D("1e-60")
    order, sale = case["orders"][str(amount)], case["sales"][str(amount)]
    # The global gross bound below uses monotonic single-pool proceeds; require all five
    # available for the largest prescribed input, and identical tick/parent state per row.
    assert set(order["venues"]) == set(VENUES) and order["amount"] == amount
    assert all(type(out) is int and out > 0 for out in order["venues"].values())
    best = max(VENUES, key=order["venues"].get)
    output = order["venues"][best]
    assert (
        sale["venue"] == best
        and sale["minimumUSDC"] == output
        and sale["before"] == [amount, 0]
        and sale["after"] == [0, output]
    )
    # The writer receives a positive USDC fee and often residual escrow at collection.
    # Keep the fresh zero-USDC receiver as a storage-cost control.
    empty_tx, tx = sale["sale"], sale["fundedSale"]
    assert fee_quote > 0 and sale["seedUSDC"] >= fee_quote
    assert sale["fundedAfter"] == [0, sale["seedUSDC"] + output] and empty_tx["data"] == tx["data"]
    for item in (empty_tx, tx):
        receipt = item["receipt"]
        assert int(receipt["gasUsed"], 16) == item["gasUsed"]
        assert int(receipt["effectiveGasPrice"], 16) == rate["base"] + rate["tip"]
        assert receipt["status"] == "0x1" and receipt["transactionHash"] == item["hash"]
    exact_cost = source["cost"](rate, tx["gasUsed"])
    initial_cost = D(0)
    all_cost = D(0)
    for approval in sale["approvals"]:
        # charge the actual standing WETH grant once per spender, in chronological order.
        data = bytes.fromhex(approval["data"][2:])
        assert (
            data[:4].hex() == "095ea7b3"
            and len(data) == 68
            and int.from_bytes(data[36:68], "big") == 2**256 - 1
        )
        key = (approval["receipt"]["to"].lower(), data[4:36].hex())
        approved = source["cost"](rate, approval["gasUsed"])
        all_cost += approved
        if key not in seen:
            initial_cost += approved
            seen.add(key)
    gross = D(fee_quote + output) / U - term["floorPaid"] - existing
    return {
        "date": week["date"],
        "lp": lp,
        "hold": marked,
        "gross": gross,
        "saleGas": exact_cost,
        "emptyWalletSaleGas": source["cost"](rate, empty_tx["gasUsed"]),
        "firstApprovalGas": initial_cost,
        "eachApprovalGas": all_cost,
        "minSaleGas": source["cost"](rate, 21000),
        "sale": {
            "venue": best,
            "inputWei": amount,
            "retainedUSDCAtoms": fee_quote,
            "receiptUSDCAtoms": output,
            "gasUsed": tx["gasUsed"],
            "emptyUSDCGasUsed": empty_tx["gasUsed"],
            "hash": tx["hash"],
        },
    }


def summarize(weeks, cases, phase, style, side, offer):
    label = ".".join([style, ("low", "high")[side], offer])
    delay = phase == "next"
    terms = [source["term"](w, side, True, style == "fixedDepth", delay) for w in weeks]
    carry = ("aaveHigh", "aaveLow")[side]
    lp_max = source["constraints"](terms, terms, carry)["lpMax"]
    ceiling = min(lp_max.values())
    pips = ceiling if offer == "ceiling" else weeks[0]["share"]
    assert all(w["share"] == weeks[0]["share"] for w in weeks)
    seen = set()
    rows = []
    for w, t in zip(weeks, terms):
        c = cases.get((w["date"], phase))
        if w["signal"]:
            assert c["gas"] == w["nextGas" if delay else "closeGas"]
        rows.append(one(w, t, c, label, pips, side, carry, seen))
    avg = lambda name: mean(x[name] for x in rows)
    gross, gas = avg("gross"), avg("saleGas")
    total = gross - gas
    lp_hurdles = {
        name + metric: fn(x["lp"] for x in rows) - fn(t[name] for t in terms)
        for name in ("cash", "plain")
        for metric, fn in (("Mean", mean), ("Worst", min))
    }
    margins = {
        "holdMark": avg("hold"),
        "grossSale": gross,
        "recurring": total,
        "emptyUSDCRecurring": gross - avg("emptyWalletSaleGas"),
        "firstUse": total - avg("firstApprovalGas"),
        "approvalEverySale": total - avg("eachApprovalGas"),
    }
    min_pips = None
    if offer == "ceiling":
        # All eight recorded input sizes per state are valid upper quotes for
        # smaller sales in the same monotone pools. Use the nearest larger one.
        def could_pay(candidate):
            values = []
            for w, t in zip(weeks, terms):
                fixed = t["gas"] + t[carry]
                if not w["signal"]:
                    values.append(t["portfolio"](candidate)[1] - fixed)
                    continue
                case = cases[w["date"], phase]
                fee_q, fee_b = writer_fees(w, side, style == "fixedDepth", candidate)
                exact_in = w["exit"]["principal"][1] + fee_b
                sizes = sorted(map(int, case["orders"]))
                quoted = case["orders"][str(sizes[bisect_left(sizes, exact_in)])]
                gross_bound = max(quoted["venues"].values()) + fee_q
                intrinsic = source["cost"](case["gas"], 21000)
                values.append(D(gross_bound) / U - t["floorPaid"] - fixed - intrinsic)
            return mean(values) >= 0

        if could_pay(ceiling):
            left, right = -1, ceiling
            while right - left > 1:
                mid = (left + right) // 2
                if could_pay(mid):
                    right = mid
                else:
                    left = mid
            min_pips = right
            assert could_pay(right) and (right == 0 or not could_pay(right - 1))
    return {
        "sharePips": pips,
        "lpMaxPips": lp_max,
        "lpMargins": lp_hurdles,
        "writerMeanMargins": margins,
        "jointAtTestedShare": {k: (v >= 0 and min(lp_hurdles.values()) >= 0) for k, v in margins.items()},
        "minIntrinsicMean": avg("minSaleGas"),
        "earliestShareNotExcludedByArchiveAndIntrinsicPips": min_pips,
        "allowedSaleCostFractionAtBreakEven": gross / gas if gas and gross > 0 else D(0),
        "validRecurringCeilingUpper": gross - avg("minSaleGas") if offer == "ceiling" else None,
        "allowableMeanSaleGasUSDC": gross,
        "observedMeanSaleGasUSDC": gas,
        "rows": rows,
    }


def calculate(samples):
    weeks = read(WEEK / "observations.json.gz")["weeks"][-4:]
    cases = {(c["date"], c["phase"]): c for c in samples}
    assert len(cases) == len(samples) == 6
    assert set(cases) == {(w["date"], p) for w in weeks if w["signal"] for p in ("exercise", "next")}
    return {
        phase: {
            style: {
                side: {offer: summarize(weeks, cases, phase, style, i, offer) for offer in ("dutch", "ceiling")}
                for i, side in enumerate(("low", "high"))
            }
            for style in ("fixedDepth", "marginal")
        }
        for phase in ("exercise", "next")
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sales", nargs="?", type=Path, default=HERE / "sales.json.gz")
    args = ap.parse_args()
    print(
        json.dumps(
            calculate(read(args.sales)), default=lambda d: format(d.quantize(D(".000000001")), "f"), indent=2
        )
    )
