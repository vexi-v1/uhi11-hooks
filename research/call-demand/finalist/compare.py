"""Choose the archived ETH call before examining either two-hour trade window."""

import argparse
import gzip
import json
import runpy
import sys
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from collect import ARCHIVE, get, trades, utc

RESEARCH = HERE.parents[1]
TICKS = runpy.run_path(str(RESEARCH / "rangecall-existing-ranges/replay.py"))
ORDER = D(".75")
BUDGET = D(10)
FLAGS = ("combo_id", "combo_trade_id", "block_trade_id", "block_rfq_id", "liquidation")


def cases():
    finalist = json.loads((RESEARCH / "rangecall-fork/example.json").read_text())
    seller = json.loads((RESEARCH / "rangecall-new-v3-ranges/first-offer/market.json").read_text())
    a = finalist["anchors"]
    b = seller["blockStates"]
    return [
        ("2026-11-15", a["bid"]["timestamp"], a["close"]["timestamp"], finalist["lotTicks"][1]),
        ("2026-11-06", b["bid"]["timestamp"], b["scheduledFill"]["timestamp"], seller["mint"]["upper"]),
    ]


def catalogue(cache):
    if cache and cache.exists():
        with gzip.open(cache, "rt") as src:
            return json.load(src)
    rows = get("get_instruments", {"currency": "ETH", "kind": "option", "expired": "true"}, ARCHIVE)
    if cache:
        with gzip.open(cache, "xt") as file:
            json.dump(rows, file, separators=(",", ":"))
    return rows


def choose(rows, bid, close, strike):
    eligible = [
        r
        for r in rows
        if r["kind"] == "option"
        and r["option_type"] == "call"
        and r["settlement_currency"] == r["quote_currency"] == r["base_currency"] == "ETH"
        and r["price_index"] == "eth_usd"
        and r["creation_timestamp"] <= bid < close < r["expiration_timestamp"]
    ]
    expiry = min(r["expiration_timestamp"] for r in eligible)
    strikes = sorted(
        (r for r in eligible if r["expiration_timestamp"] == expiry), key=lambda r: D(str(r["strike"]))
    )
    assert len({r["instrument_name"] for r in strikes}) == len(strikes)
    closest = min(strikes, key=lambda r: (abs(D(str(r["strike"])) - strike), r["strike"]))
    direct = get("get_instrument", {"instrument_name": closest["instrument_name"]})
    fields = (
        "instrument_name",
        "instrument_id",
        "creation_timestamp",
        "expiration_timestamp",
        "settlement_currency",
        "quote_currency",
        "price_index",
        "strike",
        "option_type",
        "contract_size",
        "min_trade_amount",
        "tick_size",
        "tick_size_steps",
        "taker_commission",
    )
    assert all(direct[k] == closest[k] for k in fields)
    return {k: direct[k] for k in fields}, [[r["strike"], r["creation_timestamp"]] for r in strikes]


def tape(meta, end, side):
    start = end - 7200000
    name = meta["instrument_name"]
    rows = trades(start, end)
    raw = get(
        "get_last_trades_by_instrument_and_time",
        {
            "instrument_name": name,
            "start_timestamp": start,
            "end_timestamp": end - 1,
            "count": 1000,
            "sorting": "asc",
            "include_old": "true",
        },
    )
    assert not raw["has_more"]
    selected = sorted(raw["trades"], key=lambda t: (t["timestamp"], t["trade_seq"]))
    assert selected == sorted(
        [t for t in rows if t["instrument_name"] == name], key=lambda t: (t["timestamp"], t["trade_seq"])
    )
    assert len({x["trade_id"] for x in rows}) == len(rows)
    outright = [t for t in selected if not any(t.get(k) for k in FLAGS)]
    target = [t for t in outright if t["direction"] == side]
    min_size = D(str(meta["min_trade_amount"]))
    rate = D(str(meta["taker_commission"]))
    assert min_size == D(str(meta["contract_size"])) == 1

    def money(t):
        price = D(str(t["price"]))
        index = D(str(t["index_price"]))
        fee = min(rate, D(".125") * price)
        return {
            "tradeID": t["trade_id"],
            "utc": utc(t["timestamp"]),
            "ageSeconds": D(end - t["timestamp"]) / 1000,
            "tradeSizeETH": t["amount"],
            "premiumETHPerContract": price,
            "premiumUSDForOne": price * index,
            "standardFeeUSDForOne": fee * index,
            "totalDebitOrNetCreditUSDForOne": (price + (fee if side == "buy" else -fee)) * index,
        }

    amounts = [money(t) for t in target]
    control = [x for x in rows if not any(x.get(k) for k in FLAGS)]
    assert all(D(str(x["amount"])) == D(str(x["amount"])).to_integral_value() for x in control)
    return {
        "startUTC": utc(start),
        "cutoffExclusiveUTC": utc(end),
        "allETHOptionPrints": len(rows),
        "allETHOptionTradeIdDigest": sha256(
            "\n".join(sorted(t["trade_id"] for t in rows)).encode()
        ).hexdigest(),
        "plainAllETHPrints": len(control),
        "oneETHPlainPrintsAllETH": sum(x["amount"] == 1 for x in control),
        "selectedRawPrints": len(selected),
        "selectedExcludedPrints": len(selected) - len(outright),
        "buyPrints": sum(t["direction"] == "buy" for t in outright),
        "sellPrints": sum(t["direction"] == "sell" for t in outright),
        "requiredSide": side,
        "requiredSideSizeETH": sum(t["amount"] for t in target),
        "lastMatchingPrint": amounts[-1] if amounts else None,
        "matchingBuyPrintsWithinBudgetBeforeFees": sum(a["premiumUSDForOne"] <= BUDGET for a in amounts)
        if side == "buy"
        else None,
        "matchingBuyPrintsWithinBudgetWithFee": sum(
            a["totalDebitOrNetCreditUSDForOne"] <= BUDGET for a in amounts
        )
        if side == "buy"
        else None,
        "plainPrints": outright,
    }


def result(cache):
    rows = catalogue(cache)
    out = {}
    for date, bid_s, close_s, upper in cases():
        bid, close = bid_s * 1000, close_s * 1000
        upper_sqrt = TICKS["sqrt_tick"](upper)
        strike = D(10**12) * D(2**192) / D(upper_sqrt) ** 2
        exact_raw = TICKS["ceiling"](
            TICKS["ceiling"](int(ORDER * 10**18) * 2**96, upper_sqrt) * 2**96, upper_sqrt
        )
        meta, candidates = choose(rows, bid, close, strike)
        out[date] = {
            "rangeCallBid": utc(bid),
            "rangeCallClose": utc(close),
            "rangeCallStrikeUSDperETH": format(strike, ".9f"),
            "grossStrikeUSDCFor075": format(D(exact_raw) / 10**6, ".6f"),
            "selected": meta,
            "sameExpiryListedCallStrikesAndCreationMs": candidates,
            "secondsRemainingAtDecision": (meta["expiration_timestamp"] - close) // 1000,
            "entry": tape(meta, bid, "buy"),
            "unwind": tape(meta, close, "sell"),
        }
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--catalogue-cache", type=Path)
    print(json.dumps(result(p.parse_args().catalogue_cache), indent=2, default=lambda x: format(x, "f")))
