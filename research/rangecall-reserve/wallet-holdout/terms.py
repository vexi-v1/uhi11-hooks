"""Frozen one-WETH term, two distinct market times and reusable USDC→WETH quotes for the wallet holdout."""

import gzip
import json
import runpy
from datetime import date, timedelta
from decimal import localcontext
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
R = HERE.parents[1]
STUDY = runpy.run_path(str(HERE.parent / "replay.py"))
Q96, TARGET = STUDY["Q96"], STUDY["TARGET"]
INPUT, OUTPUT = "quoteExactInputSingle", "quoteExactOutputSingle"
VENUES = {"v4-500", "v3-100", "v3-500", "v3-3000", "v3-10000"}


def read(path):
    with gzip.open(path, "rt") if path.suffix == ".gz" else path.open() as stream:
        return json.load(stream)


def pin(point):
    keys = ("block", "hash", "timestamp", "tick", "capPoolEventIndex", "logIndex", "transactionHash")
    return {k: point[k] for k in keys if k in point} | {
        "sqrt": int(point["sqrt"] if "sqrt" in point else point["sqrtPriceX96"])
    }


def strike(day, quantity):
    """Integer USDC atoms paid at strike for this much WETH wei, rounded up twice by the hook."""
    assert isinstance(quantity, int) and quantity >= 0
    upper = day["upperSqrtX96"]
    up = STUDY["ceil_div"]
    return up(up(quantity * Q96, upper) * Q96, upper)


def marked_base(day, quantity):
    """Unrounded ordinary LP opportunity cost in USDC atoms at the matched closing event."""
    if quantity == 0:
        return Fraction(0)
    assert quantity > 0 and day["close"] is not None
    return Fraction(quantity * Q96**2, day["close"]["sqrt"] ** 2)


def term(raw, anchors, writer, cohort, half):
    day = raw["date"]
    bid, late = pin(anchors["bid"]), pin(anchors["late"])
    assert day == writer["date"] and bid == pin(writer["bid"]) and bid["block"] == raw["bidBlock"]
    opening = pin(writer["opened"])
    assert opening == pin(anchors["opening"] if "opening" in anchors else anchors["open"])
    assert opening["block"] == raw["openingBlock"]
    old_mark = [day, late["block"], late["hash"], late["timestamp"], str(late["sqrt"])]
    with localcontext() as ctx:
        ctx.prec = 90
        priced = STUDY["priced"](raw, old_mark)[0]
        eligible = priced["eligible"]
        ask = 0
        if eligible:
            assert raw["bidTimeUTC"] == bid["timestamp"] % 86400 and raw["bidTimeUTC"] > 3600
            displayed = dict(raw, bidTimeUTC=raw["bidTimeUTC"] - 1)
            ask = STUDY["priced"](displayed, old_mark)[0]["premiumUSDC6"]
        upper = STUDY["bounds"](raw["near"])[1]
    premium = priced["premiumUSDC6"]
    accepted = eligible and max(premium, ask) <= 10_000_000
    close = pin(writer["matched"]) if eligible else None
    inventory = priced["availableBaseAtExerciseOrCapWei"] or 0  # deliverable inventory, zero after lapse
    if eligible:
        assert 0 < premium <= ask and close["block"] == raw["closeBlock"]
        if raw["outcome"] == "latch":
            # The triggering swap mark can differ from the end of the same block.
            assert "capPoolEventIndex" in close and close["tick"] < raw["far"] and inventory == 0
        elif raw["outcome"] == "exercise":
            assert close == late and inventory > 0
        else:
            assert raw["outcome"] == "lapse" and close == pin(anchors["end"])
    row = dict(date=day, cohort=cohort, half=half, outcome=raw["outcome"], eligible=eligible,
               accepted=accepted, opening=opening, bid=bid, late=late, close=close, premium=premium, ask=ask,
               inventory=inventory, claim=priced["cashUSDC6"], upperSqrtX96=upper,
               ticks=writer["ticks"], liquidity=writer["liquidity"])
    assert row["ticks"] == [raw["far"], raw["near"]] and min(TARGET, inventory) == priced["baseWei"]
    assert strike(row, min(TARGET, inventory)) == priced["strikeUSDC6"]
    assert writer["sold"] == priced["insideFittedBidCeiling"]
    if writer["sold"]:
        assert (premium, row["claim"], priced["baseWei"], priced["strikeUSDC6"]) == (
            writer["cash"], writer["cashClaim"], writer["physical"], writer["strike"]
        )
    return row


def days():
    oct_market = read(R / "v4-october/market.json.gz")["days"]
    oct_writer = read(R / "v4-october/writer/observations.json.gz")["days"]
    nov_market = read(R / "rangecall-distance/market.json")["days"]
    nov_writer = read(HERE.parent / "writer-buffer/observations.json.gz")["days"]
    original_nov = STUDY["offer_rows"]()
    oct_rows = ((d["callTerm"], d["anchors"], w) for d, w in zip(oct_market, oct_writer, strict=True))
    nov_rows = zip(original_nov, nov_market, nov_writer, strict=True)
    rows = [
        term(raw, anchors, writer, cohort, 1 + i // 14)
        for cohort, listings in [("october", oct_rows), ("november", nov_rows)]
        for i, (raw, anchors, writer) in enumerate(listings)
        if raw["date"] != STUDY["FIT"]
    ]
    calendar = [str(date(2026, 10, 8) + timedelta(days=i)) for i in range(56)]
    assert [r["date"] for r in rows] == [d for d in calendar if d != STUDY["FIT"]]
    assert sum(r["eligible"] for r in rows) == 53
    return rows


def seed_quotes():
    """Five-venue order records indexed by exact (block hash, method, amount), only USDC→WETH."""
    seeds = {}
    known = {r["date"]: r for r in days()}

    def add(key, order):
        assert set(order["venues"]) == VENUES and order["method"] in (INPUT, OUTPUT) and order["amount"] > 0
        assert seeds.setdefault((key, order["method"], order["amount"]), order) == order

    for path in [R / "v4-october/call/quotes.json.gz", R / "rangecall-procurement-risk/quotes.json"]:
        for pair in read(path):
            for phase in ("bid", "late"):
                sample = pair[phase]
                anchor = known[sample["date"]][phase]
                assert all(sample[k] == anchor[k] for k in ("block", "hash", "timestamp"))
                for order in sample["orders"].values():
                    add(anchor["hash"], order)
    for sample in read(HERE.parent / "finite/quotes.json"):
        anchor = known[sample["date"]]["late"]
        assert all(sample[k] == anchor[k] for k in ("block", "hash", "timestamp"))
        assert anchor["sqrt"] == int(sample["sqrtPriceX96"])
        for amount, venues in sample["quotes"].items():
            add(anchor["hash"], {"method": OUTPUT, "amount": int(amount), "venues": venues})
    return seeds
