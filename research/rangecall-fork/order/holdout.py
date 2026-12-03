"""Check how the 27 fixed reserve offers perform if the final order is cancelled."""

import argparse
from decimal import Decimal as D
import json
from pathlib import Path
import runpy
from statistics import mean

HERE = Path(__file__).resolve().parent
FINITE = HERE.parents[1] / "rangecall-reserve/finite"
quotes = runpy.run_path(str(FINITE / "quote.py"))
study = quotes["STUDY"]
VENUES = quotes["VENUES"]
read, unit = study["read"], D(10**6)


def capture(rows, path, rpc):
    tiers = read(HERE.parent / "v3/quotes.json")["tiers"]
    addresses = {fee: data["address"] for fee, data in tiers.items()}
    out = []
    for mark, policies in rows:
        plan = policies[0]
        if plan["outcome"] == "exercise":
            amount = plan["availableBaseAtExerciseOrCapWei"]
            out.append(quotes["fetch"](rpc, mark, 0, addresses, sell_amount=amount))
    assert len(out) == 2
    with path.open("x") as target:
        json.dump(out, target, indent=2)
        target.write("\n")
    return out


def calculate(rows, sales):
    finite = quotes["reconcile"](rows, read(FINITE / "quotes.json"), VENUES)
    confirmed = {(row["date"], row["bps"]): row["savingUSDC"] for row in finite}
    sell_quotes = {s["date"]: s for s in sales}
    assert len(sales) == len(sell_quotes) == 2
    farrows = {r["date"]: r for r in study["offer_rows"]()}
    out = []
    for mark, policies in rows:
        for p in policies:
            assert p["eligible"]
            day, action = p["date"], p["outcome"]
            surplus = sold = strike = value = 0
            venue = None
            if action == "exercise":
                raw = sell_quotes[day]
                assert list(mark) == [raw[k] for k in ("date", "block", "hash", "timestamp", "sqrtPriceX96")]
                sold = p["availableBaseAtExerciseOrCapWei"]
                assert set(map(int, raw["quotes"])) == {sold}
                candidates = raw["quotes"][str(sold)]
                assert set(candidates) == set(VENUES)
                usable = [(v, -i, name) for i, name in enumerate(VENUES)
                          if isinstance((v := candidates[name]), int) and v > 0]
                value, _, venue = max(usable)
                _, upper = study["bounds"](farrows[day]["near"])
                ceil = study["ceil_div"]
                strike = ceil(ceil(sold * study["Q96"], upper) * study["Q96"], upper)
                if sold == p["baseWei"]:
                    assert strike == p["strikeUSDC6"]
                # The holder can choose cash only if selling the whole deliverable lot loses money.
                surplus = max(0, value - strike)
            else:
                assert action in ("latch", "lapse") and day not in sell_quotes
            cash = p["cashUSDC6"] - p["premiumUSDC6"]
            out.append(dict(date=day, bps=p["reserveBps"], outcome=action, deliverableWei=sold,
                            exitVenue=venue, saleUSDC6=value, fullStrikeUSDC6=strike,
                            cancelledSavingUSDC=D(cash + surplus)/unit,
                            confirmedSavingUSDC=confirmed[day, p["reserveBps"]]))
    return out


def summarize(rows):
    periods = [("First 13", rows[:26]), ("Next 14", rows[26:]), ("All 27", rows)]
    for period, selected in periods:
        for bps in (20, 134):
            group = [r for r in selected if r["bps"] == bps]
            pairs = [(r["cancelledSavingUSDC"], r["confirmedSavingUSDC"]) for r in group]
            vals = [mean(a for a,b in pairs), mean(b for a,b in pairs),
                    mean(min(pair) for pair in pairs), mean(max(pair) for pair in pairs)]
            print(f"{period}, {bps} bps: " + " / ".join(f"{v:+.6f}" for v in vals)
                  + " USDC per offer (all cancel / all confirm / any-pattern low / high)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", type=Path, metavar="NEW_FILE")
    parser.add_argument("--rpc", default=quotes["URL"])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    rows = quotes["terms"]()
    if args.refresh and args.refresh.exists():
        parser.error("choose a new quote capture path")
    sales = capture(rows, args.refresh, args.rpc) if args.refresh else read(HERE / "sell-quotes.json")
    result = calculate(rows, sales)
    if args.json:
        print(json.dumps(result, default=str, indent=2))
    else:
        summarize(result)
