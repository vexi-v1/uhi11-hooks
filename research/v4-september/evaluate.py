"""Reprice two frozen 1-WETH auctions against the $25 morning wallet on the September sample."""

import argparse
import gzip
import json
import os
import sys
from collections import Counter
from datetime import date, timedelta
from decimal import localcontext
from fractions import Fraction as F
from importlib import import_module
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOLD = HERE.parent / "rangecall-reserve/wallet-holdout"
sys.path[:0] = [str(HOLD), str(HOLD / "preference/minimum"), str(HERE.parent)]
import reserve as prior
import terms

# Several earlier studies have a capture.py. Bind this one by its complete package name.
quotes = import_module("rangecall-reserve.wallet-holdout.capture")

risk = prior.risk
RESERVES = (10, 20)
CEILING = 10_000_000
LIFETIME = 2_000_000_000
HALVES = ("sep10-23", "sep24-oct07")
BUY_WEIGHT, WRITE_WEIGHT = F(15, 100), F(90, 100)
LOT = 10**18


def frame(market):
    days = market["days"]
    assert [r["date"] for r in days] == [str(date(2026, 9, 10) + timedelta(days=i)) for i in range(28)]
    result = []
    for i, day in enumerate(days):
        raw, a = day["callTerm"], day["anchors"]
        bid, late = (terms.pin(a[k]) for k in ("bid", "late"))
        mark = [day["date"], late["block"], late["hash"], late["timestamp"], str(late["sqrt"])]
        with localcontext() as ctx:
            ctx.prec = 90

            def prices(r):
                return terms.STUDY["priced"](r, mark, RESERVES, dict.fromkeys(RESERVES, CEILING))

            payments = prices(raw)
            assert all(p["eligible"] == payments[0]["eligible"] for p in payments)
            displayed = (
                prices(raw | {"bidTimeUTC": raw["bidTimeUTC"] - 1})
                if payments[0]["eligible"]
                else payments
            )
            upper = terms.STUDY["bounds"](raw["near"])[1]
        assert bid["block"] == raw["bidBlock"]
        if payments[0]["eligible"]:
            assert bid["timestamp"] % 86400 == payments[0]["bidSecondUTC"]
        contracts = {
            p["reserveBps"]: dict(
                ask=d["premiumUSDC6"],
                fill=p["premiumUSDC6"],
                accepted=p["eligible"] and max(d["premiumUSDC6"], p["premiumUSDC6"]) <= CEILING,
            )
            for d, p in zip(displayed, payments, strict=True)
        }
        p = payments[0]
        inventory = p["availableBaseAtExerciseOrCapWei"] or 0
        d = dict(
            date=day["date"],
            cohort=HALVES[i // 14],
            outcome=raw["outcome"],
            eligible=p["eligible"],
            accepted=any(c["accepted"] for c in contracts.values()),
            inventory=inventory,
            claim=p["cashUSDC6"],
            contracts=contracts,
            bid=bid,
            late=late,
            opening=terms.pin(a["opening"]),
            upperSqrtX96=upper,
        )
        assert terms.strike(d, min(quotes.TARGET, inventory)) == p["strikeUSDC6"]
        result.append(d)
    return result


def acquire(market, url, cache):
    choices = {"wait": 0, "ordinary25": quotes.WALLET, "bidOnly": 0}
    return quotes.acquire(url, cache, frame=frame(market), saved={}, entry_choices=lambda d: choices)


def daily(d, h, prices, bps):
    def spot(phase, method, quantity):
        if not quantity:
            return 0, None
        return quotes.winning(prices[d[phase]["hash"], method, quantity])

    auction = d["contracts"][bps]
    accepted = auction["accepted"]
    premium = auction["fill"] if accepted else 0
    claim = d["claim"] if accepted else 0
    early, early_venue = spot("bid", quotes.INPUT, quotes.WALLET)
    assert 0 < early < quotes.TARGET
    wait, wait_venue = spot("late", quotes.OUTPUT, quotes.TARGET)
    residual, residual_venue = spot("late", quotes.OUTPUT, quotes.TARGET - early)
    base = min(quotes.TARGET, d["inventory"]) if accepted else 0
    physical, physical_venue = spot("late", quotes.OUTPUT, quotes.TARGET - base)
    pay = terms.strike(d, base)
    take = pay + physical < wait
    cash_cost = premium + wait - claim
    physical_cost = premium + pay + physical - claim
    base_taken, paid = (base, pay) if take else (0, 0)
    total = min(cash_cost, physical_cost)
    costs = {"wait": wait, "ordinary25": quotes.WALLET + residual, "bidOnly": total}
    # The hook may require strike payment before it transfers any claim to the buyer.
    peak = costs | {"bidOnly": max(total, premium + paid)}
    gap = {k: max(0, n - LIFETIME) for k, n in peak.items()}
    assert all(0 < cost for cost in costs.values()) and 0 <= premium <= CEILING <= quotes.WALLET

    assert h["date"] == d["date"] and h["outcome"] == d["outcome"]
    opening, exit = terms.pin(h["opened"]), terms.pin(h["matched"])
    assert d["opening"] == opening and d["bid"] == terms.pin(h["bid"])
    capital = risk.marked(0, LOT, opening["sqrt"])
    principal = risk.marked(h["principalUSDC6"], h["principalWETHWei"], exit["sqrt"])
    endpoints = [10000 * risk.marked(q, b, exit["sqrt"]) / capital for q, b in h["feeBounds"]]
    assert 0 <= endpoints[0] <= endpoints[1]
    writer = risk.marked(premium + paid - claim, -base_taken, exit["sqrt"])
    row = dict(
        date=d["date"],
        cohort=d["cohort"],
        eligible=accepted,
        costs={k: F(v, 10**6) for k, v in costs.items()},
        plainReturnBeforeFeesBp=10000 * (principal / capital - 1),
        feeReturnBp=endpoints,
        writerChangeBp={"bidOnly": 10000 * writer / capital},
    )
    entry = dict(
        date=d["date"],
        cohort=d["cohort"],
        outcome=d["outcome"],
        eligible=d["eligible"],
        contracts=auction,
        cashRemaining=quotes.WALLET - premium,
        bidBlock=d["bid"]["block"],
        earlyWETHWei=early,
        earlyVenue=early_venue,
        ordinaryResidualVenue=residual_venue,
        waitVenue=wait_venue,
        cashCostUSDC6=cash_cost,
        physicalCostUSDC6=physical_cost,
        lateBlock=d["late"]["block"],
        writerExitBlock=exit["block"],
        openingWETHUSDC=capital,
        claimUSDC6=claim,
        baseWei=base_taken,
        strikeUSDC6=paid,
        holderCloseSpotWei=quotes.TARGET - base_taken,
        holderCloseVenue=physical_venue if take else wait_venue,
        costsUSDC6=costs,
        fundingGapUSDC6=gap,
        writerVsPlainUSDC=writer,
        writerVsPlainBp=row["writerChangeBp"]["bidOnly"],
    )
    return row, entry


def margins(tables):
    buyer = {
        f"{name}.{control}": line
        for name, t in tables.items()
        for control, line in t["buyerMargins"].items()
    }

    def party(lines, weight):
        point = {k: m + weight * (t - m) for k, (m, t) in lines.items()}
        return dict(
            fixedWeight=weight,
            fixedMargins=point,
            worstFixedMargin=min(point.values()),
            feasible=risk.intervals(lines),
            largestUniformBurden=risk.best_margin(lines),
        )

    result = dict(buyerUSDC=party(buyer, BUY_WEIGHT))
    for mode, endpoint in (("guaranteed", "tailLow"), ("possible", "tailHigh")):
        lines = {name: (t["writer"]["mean"], t["writer"][endpoint]) for name, t in tables.items()}
        writer = party(lines, WRITE_WEIGHT)
        sides = (result["buyerUSDC"], writer)
        result[mode] = dict(
            writerBp=writer,
            jointWeak=all(s["feasible"]["weak"] is not None for s in sides),
            jointStrict=all(s["feasible"]["strict"] is not None for s in sides),
            fixedPointWeak=all(s["worstFixedMargin"] >= 0 for s in sides),
            fixedPointStrict=all(s["worstFixedMargin"] > 0 for s in sides),
        )
    return result


def summarize(rows, old):
    assert rows and set(r["cohort"] for r in rows) <= set(HALVES)
    by = {k: [r for r in rows if r["cohort"] == k] for k in HALVES}
    by["pooled"] = rows
    tables = {}
    for name, entries in by.items():
        if not entries:
            continue
        buyer, measures = risk.buyer_lines(entries, "bidOnly")
        tables[name] = dict(
            count=len(entries),
            buyerMargins=buyer,
            buyerScoreInputs=measures,
            writer=risk.writer_line(entries, "bidOnly"),
        )
    halves = {k: tables[k] for k in HALVES if k in tables}
    return dict(
        inputs=tables,
        perWindow={k: margins({k: t}) for k, t in tables.items()},
        bothHalves=margins(halves) if len(halves) == 2 else None,
        originalAndNew=margins(old | halves) if len(halves) == 2 else None,
    )


def sensitivity(rows, entries):
    # One gwei per gas, valuing ETH at each date's opening v4 mark. Historical gas units only.
    # Currency is separate from the hard USDC wallet and these fees were not paid on the study dates.
    receipt = json.loads((HERE.parent / "rangecall-fork/safe-example.json").read_text())
    bid_gas = receipt["receipts"]["safe.bid"]["gasUsed"]
    gas = {}
    for directory in ("unsold", "unsold/sold"):
        txs = terms.read(HERE.parent / "rangecall-fork" / directory / "receipts.json.gz")["signed"]
        gas[directory] = {k: v["gasUsed"] for k, v in txs.items()}
    deposited, sold_exits = gas["unsold"], gas["unsold/sold"]
    deposit_delta = deposited["deposit.covered"] - deposited["deposit.ordinary"]
    void_delta = deposited["unsold.batch"] - deposited["unsold.ordinary"]
    curator = deposited["series.open"]
    totals = []
    for r, e in zip(rows, entries, strict=True):
        sold = e["contracts"]["accepted"]
        outcome = e["outcome"]
        # No live physical case in this registered window. Revisit actual paths on another sample.
        assert not sold or outcome in ("lapse", "latch")
        exit_gas = (
            (sold_exits[outcome + ".covered"] - sold_exits[outcome + ".ordinary"])
            if sold
            else void_delta
        )
        writer_gas = deposit_delta + exit_gas
        claim_gas = sold_exits["latch.holder"] if sold and outcome == "latch" else 0
        buyer_gas = (bid_gas + claim_gas) if sold else 0
        totals.append(
            dict(
                date=r["date"],
                writerDeltaGas=writer_gas,
                curatorGas=curator,
                buyerBidAndCashCollectionGas=buyer_gas,
                buyerBidAndCashCollectionUSDC=F(buyer_gas, 10**9) * e["openingWETHUSDC"],
                writerOnlyBp=F(writer_gas, 10**5),
                writerWithCuratorBp=F(writer_gas + curator, 10**5),
            )
        )
    return totals


def evaluate(market, spots, recorded):
    assert market["eventDigest"] == recorded["eventDigest"]
    framed = frame(market)
    anchors = {
        d[p]["hash"]: (
            d["date"],
            d[p]["block"],
            d[p]["timestamp"],
            quotes.INPUT if p == "bid" else quotes.OUTPUT,
        )
        for d in framed
        for p in ("bid", "late")
    }
    assert len(spots) == len(anchors) == 56 and {s["hash"] for s in spots} == anchors.keys()
    for s in spots:
        day, h, ts, method = anchors[s["hash"]]
        assert (s["date"], s["block"], s["timestamp"]) == (day, h, ts)
        assert all(o["method"] == method for o in s["orders"].values())
    prices = quotes.snapshot_orders(spots)
    wallets = risk.wallets()
    parents = risk.load(HOLD / "results.json.gz")["days"]
    legacy = prior.raw_holdings()
    reports, matrix = {}, {}
    for bps in RESERVES:
        old, _ = prior.reprice(bps, wallets, parents, legacy)
        dates = [daily(d, h, prices, bps) for d, h in zip(framed, recorded["days"], strict=True)]
        groups = {}
        for name, selection in (("scheduled", lambda r: True), ("eligible", lambda r: r["eligible"])):
            original = [r for r in old if selection(r)]
            old_tables = risk.preference(original, "bidOnly")["inputs"]
            old_halves = {key: old_tables[key] for key in risk.COHORTS}
            included = [(r, e) for r, e in dates if selection(r)]
            feasible = [r for r, e in included if not any(e["fundingGapUSDC6"].values())]
            full = [r for r, e in included]
            outcome = summarize(full, old_halves)
            groups[name] = dict(
                count=len(full),
                fundedCountByPolicy={
                    k: sum(e["fundingGapUSDC6"][k] == 0 for _, e in included)
                    for k in ("wait", "ordinary25", "bidOnly")
                },
                commonFundedCount=len(feasible),
                sameTargetAllDates=len(feasible) == len(full),
                hardBudgetAllDates=outcome if len(feasible) == len(full) else None,
                financedToCompleteAllDates=outcome,
                comparableFundedDates=summarize(feasible, old_halves) if feasible else None,
                unconditionalWriter={k: t["writer"] for k, t in outcome["inputs"].items()},
            )
        records = [e for _, e in dates]
        for r in records:
            m = matrix.setdefault(r["date"], {"outcome": r["outcome"]})
            for k, gap in r["fundingGapUSDC6"].items():
                name = str(bps) if k == "bidOnly" else k
                assert m.setdefault(name, gap) == gap
        reports[str(bps)] = dict(
            samples=groups, days=records, gasSensitivity=sensitivity([r for r, _ in dates], records)
        )
    policies = ("10", "20", "wait", "ordinary25")
    classes = Counter(tuple(k for k in policies if m[k] == 0) for m in matrix.values())
    return dict(
        marketEventDigest=market["eventDigest"],
        coverage=dict(
            blocks=len(spots),
            orderSizes=len(prices),
            venueResults=sum(len(o["venues"]) for o in prices.values()),
            positiveQuotes=sum(
                isinstance(n, int) and n > 0 for o in prices.values() for n in o["venues"].values()
            ),
        ),
        fundingGapUSDC6=matrix,
        fundedSets={",".join(k) or "none": c for k, c in classes.items()},
        reserves=reports,
    )


def packed(obj):
    return gzip.compress(json.dumps(obj, default=risk.numeric, separators=(",", ":")).encode(), mtime=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--acquire", metavar="OUTPUT", type=Path)
    parser.add_argument("--cache", type=Path)
    parser.add_argument(
        "--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
    )
    parser.add_argument("--write", type=Path, help="write the complete offline report as gzip")
    parser.add_argument(
        "--funding", action="store_true", help="print the four fixed policies' daily USDC shortfalls"
    )
    args = parser.parse_args()
    market = terms.read(HERE / "market.json.gz")
    if args.acquire:
        if not args.cache or args.acquire.exists():
            parser.error("supply --cache and a new output for archive quotes")
        args.acquire.write_bytes(packed(acquire(market, args.rpc, args.cache)))
    else:
        out = evaluate(market, terms.read(HERE / "quotes.json.gz"), terms.read(HERE / "writer.json.gz"))
        if args.funding:
            print(json.dumps(out["fundingGapUSDC6"], indent=2))
        elif args.write:
            args.write.write_bytes(packed(out))
        else:
            assert json.loads(json.dumps(out, default=risk.numeric)) == terms.read(
                HERE / "results.json.gz"
            )
            print("Verified 28 registered dates, four funding policies and both reserves.")
