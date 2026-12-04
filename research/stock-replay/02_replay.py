#!/usr/bin/env python3
"""Step 2: replay every daily RangeCall term on each stock pool's own swap path (offline, no RPC).

Model replay at marginal size, like research/annual-replay: the pool's real swap prices and block times drive the
term; every spot purchase is marked at the marginal pool price (no slippage); the writer is compared with a plain LP at
identical ticks and liquidity removed at the same moment, so ordinary range fees cancel. Term rule and bars:
PREREG.json. Units: bp of the opening value of a one-unit stock deposit, before gas.
Outputs: results/02-terms.csv, results/02-summary.json.
"""
import csv
import math
from bisect import bisect_right
from datetime import date, timedelta
from statistics import mean, median

import sr_common as S

BPS = 1e4
TARGET = 0.75
TICK = 1.0001
Q96 = 2 ** 96


def stock_price(sqrt, base0):
    x = int(sqrt) / Q96
    return x * x if base0 else 1 / (x * x)


class Path:
    def __init__(self, rows, base0):
        self.b = [r[0] for r in rows]
        self.u = [r[2] if base0 else -r[2] for r in rows]
        self.sq = [r[3] for r in rows]
        self.base0 = base0

    def idx(self, block):
        return bisect_right(self.b, block) - 1

    def price(self, block):
        i = self.idx(block)
        return stock_price(self.sq[i], self.base0), self.u[i]


def premium_at(reserve_bps, strike, cap_cash, elapsed):
    reserve = reserve_bps / BPS * strike
    ask = max(reserve, min(4 * reserve, cap_cash))
    return ask - (ask - reserve) * elapsed / 3600


def term(p, day, row, end, fee):
    """One daily term. Returns a dict (all money fields in bp of opening deposit value)."""
    base0 = p.base0
    opening, bid = row["opening"], row["bid"]
    mid = row["midnightTs"]
    start, u_open = p.price(opening)
    center = math.ceil(u_open / 10) * 10
    near, far = center + 200, center + 690
    strike = TICK ** near / start
    cap = TICK ** far / start
    entered = (lambda u: u >= near) if base0 else (lambda u: u > near)
    capped = (lambda u: u >= far) if base0 else (lambda u: u > far)
    i0, ib, ie = p.idx(opening), p.idx(bid), p.idx(end)
    out = {"date": day, "weekday": date.fromisoformat(day).strftime("%a"), "openingBlock": opening, "bidBlock": bid,
           "endBlock": end, "openPriceUSDG": start * 1e12, "nearU": near, "farU": far, "strikeRatio": strike, "capRatio": cap,
           "swapsInTerm": ie - i0}
    if row["bidTs"] >= mid + 7200:
        return {**out, "outcome": "auction ended"}
    if any(entered(p.u[j]) for j in range(i0 + 1, ib + 1)):
        return {**out, "outcome": "entered before bid"}
    s_bid, u_bid = p.price(bid)
    if near - u_bid < 50:
        return {**out, "outcome": "too close"}
    s_bid /= start
    cap_cash = math.sqrt(strike * cap) - strike
    elapsed = row["bidTs"] - (mid + 3600)
    prem = premium_at(20, strike, cap_cash, elapsed)
    first_cap = next((p.b[j] for j in range(ib + 1, ie + 1) if capped(p.u[j])), None)
    decision = row["decision"]
    ex = decision + 1
    late = p.price(ex)[0] / start
    gross, phys, outcome, close = 0.0, 0.0, "lapse", end
    if first_cap is not None:
        gross, outcome, close = cap_cash, "latch", first_cap
    if ex <= end and (first_cap is None or first_cap > ex):
        observed = p.price(decision)[0] / start
        if min(observed, late) > strike:
            assert late <= cap * (1 + 1e-12), (day, late, cap)
            liq = 1 / (1 / math.sqrt(strike) - 1 / math.sqrt(cap))
            base = liq * (1 / math.sqrt(late) - 1 / math.sqrt(cap))
            quote = liq * (math.sqrt(late) - math.sqrt(strike))
            cash = max(0.0, min(cap_cash, quote - strike * (1 - base)))
            phys = min(TARGET, base)
            gross, outcome, close = cash + phys * (late - strike), "exercise", ex
            out["availableBase"] = base
            out["cashClaim"] = cash * BPS
    vs_wait = gross - prem
    vs_early = gross - prem * late / s_bid
    fee_saving = phys * late * fee
    writer = prem - gross
    return {**out, "outcome": outcome, "eligible": True, "closeBlock": close, "capBlock": first_cap,
            "bidPriceRatio": s_bid, "latePriceRatio": late, "lateBlock": ex, "physicalBase": phys,
            "premiumBp": prem * BPS, "grossBp": gross * BPS, "buyerVsWaitBp": vs_wait * BPS,
            "buyerVsEarlyBp": vs_early * BPS, "buyerVsBothBp": min(vs_wait, vs_early) * BPS,
            "writerVsPlainBp": writer * BPS, "buyerVsWaitFeeBp": (vs_wait + fee_saving) * BPS,
            "buyerVsEarlyFeeBp": (vs_early + fee_saving) * BPS,
            "buyerVsBothFeeBp": (min(vs_wait, vs_early) + fee_saving) * BPS,
            "_strike": strike, "_capCash": cap_cash, "_elapsed": elapsed, "_gross": gross}


def stats(rows, fee=False):
    el = [r for r in rows if r.get("eligible")]
    sfx = "FeeBp" if fee else "Bp"
    n = len(el)
    if not n:
        return {"offered": len(rows), "eligible": 0}
    buyer = [r for r in el if r["buyerVsWait" + sfx] > 0 and r["buyerVsEarly" + sfx] > 0]
    writer = [r for r in el if r["writerVsPlainBp"] > 0]
    both = [r for r in buyer if r["writerVsPlainBp"] > 0]
    mw, mb = mean(r["writerVsPlainBp"] for r in el), mean(r["buyerVsBoth" + sfx] for r in el)
    return {
        "offered": len(rows), "eligible": n,
        "skips": {k: sum(r["outcome"] == k for r in rows) for k in ("entered before bid", "too close", "auction ended")},
        "capLatches": sum(r["outcome"] == "latch" for r in el),
        "physicalDeliveries": sum(r["outcome"] == "exercise" and r["physicalBase"] > 0 for r in el),
        "lapses": sum(r["outcome"] == "lapse" for r in el),
        "daysBuyerAhead": len(buyer), "daysWriterAhead": len(writer), "daysBothAhead": len(both),
        "bothAheadShare": len(both) / n,
        "meanPremiumBp": mean(r["premiumBp"] for r in el),
        "meanGrossBp": mean(r["grossBp"] for r in el),
        "meanBuyerVsWaitBp": mean(r["buyerVsWait" + sfx] for r in el),
        "meanBuyerVsEarlyBp": mean(r["buyerVsEarly" + sfx] for r in el),
        "meanBuyerVsBothBp": mb,
        "meanWriterVsPlainBp": mw,
        "medianWriterVsPlainBp": median(r["writerVsPlainBp"] for r in el),
        "worstWriterVsPlainBp": min(r["writerVsPlainBp"] for r in el),
        "bestBuyerVsBothBp": max(r["buyerVsBoth" + sfx] for r in el),
        "barI": len(both) / n >= 0.25,
        "barII": mw >= 0 and mb >= 0,
    }


def break_even(rows):
    el = [r for r in rows if r.get("eligible")]
    if not el:
        return None
    target = mean(r["_gross"] for r in el)

    def mp(x):
        return mean(premium_at(x, r["_strike"], r["_capCash"], r["_elapsed"]) for r in el)

    lo, hi = 0.0, 10000.0
    if mp(hi) < target:
        return None
    for _ in range(80):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if mp(m) < target else (lo, m)
    return (lo + hi) / 2


EVENTS = {
    "NVDA": {"2026-11-17": "Q3 FY2027 results after the US close", "2026-11-18": "first US session after results"},
    "SPCX": {"2026-08-04": "Q2 2026 results after the close", "2026-08-05": "first session after Q2 results",
             "2026-10-20": "Q3 2026 results (single uncorroborated source)", "2026-10-21": "first session after Q3 (uncorroborated)"},
}


def eth_reference():
    wh = S.read_json(S.HERE.parent / "rangecall-reserve/wallet-holdout/results.json.gz")
    el = [d for d in wh["days"] if d["eligible"]]
    rows = []
    for d in el:
        route = d["routes"]["bidOnly"]
        value = d["routes"]["wait"]["closeSpotUSDC"] / 0.75  # USDC6 value of 1 WETH at the late mark
        rows.append({"date": d["date"], "outcome": d["outcome"], "vsWaitBp": route["vsWait"] / value * BPS,
                     "vsBothBp": route["vsBoth"] / value * BPS,
                     "writerBp": float(route["writer"]) * 1e6 / value * BPS,
                     "premiumBp": d["premium"] / value * BPS})
    g = wh["groups"]["all"]["policies"]["bidOnly"]["eligible"]
    return {
        "source": "research/rangecall-reserve/wallet-holdout/results.json.gz (bidOnly policy, 53 eligible of 55 dates, Oct 8 - Dec 2 2026, Ethereum WETH/USDC v4, finite venue quotes)",
        "eligible": g["count"], "daysBuyerAhead": g["buyerBeatsBoth"], "daysWriterAhead": g["writerBeatsPlain"],
        "daysBothAhead": g["jointCount"], "meanBuyerVsWaitUSDC": g["meanVsWait"], "meanWriterUSDC": g["meanWriter"],
        "outcomes": {k: sum(r["outcome"] == k for r in rows) for k in ("latch", "exercise", "lapse")},
        "approxBp": {"note": "USDC divided by the late value of 1 WETH (the 1-WETH deposit), x 1e4",
                     "meanPremiumBp": mean(r["premiumBp"] for r in rows),
                     "meanBuyerVsWaitBp": mean(r["vsWaitBp"] for r in rows),
                     "meanBuyerVsBothBp": mean(r["vsBothBp"] for r in rows),
                     "meanWriterBp": mean(r["writerBp"] for r in rows)},
    }


def main():
    days = S.read_json(S.RESULTS / "01-days.json")
    pools = S.read_json(S.RESULTS / "01-pools.json")
    last = date.fromisoformat(S.LAST_DAY)
    all_rows, summary = [], {"model": "marginal-size model replay on each pool's own swap path (see PREREG.json)", "tokens": {}}
    for t in S.TOKENS:
        sym = t["symbol"]
        path = Path(S.read_json(S.CACHE / f"swaps-{sym}.json.gz"), t["base0"])
        fee = t["feeBps"] / BPS
        rows = []
        for key in sorted(days):
            d = date.fromisoformat(key)
            nxt = str(d + timedelta(days=1))
            if d > last or nxt not in days or "decision" not in days[key]:
                continue
            row = days[key]
            if row["opening"] < path.b[0]:
                continue
            r = term(path, key, row, days[nxt]["opening"], fee)
            r["symbol"] = sym
            r["weekend"] = d.weekday() >= 5
            r["event"] = EVENTS.get(sym, {}).get(key, "")
            rows.append(r)
        if sym == "ANT" and rows:
            rows[0]["event"] = "first full UTC day of pool trading (listing)"
        all_rows += rows
        wk = [r for r in rows if r["weekend"]]
        ev = [r for r in rows if r["event"]]
        summary["tokens"][sym] = {
            "pool": t["pool"], "venue": t["venue"], "stockIsCurrency0": t["base0"], "inVerdict": t["core"],
            "firstDay": rows[0]["date"] if rows else None, "lastDay": rows[-1]["date"] if rows else None,
            "swapsInSample": sum(r["swapsInTerm"] for r in rows), "daysWithoutSwaps": sum(r["swapsInTerm"] == 0 for r in rows),
            "primary": stats(rows), "feeInclusive": stats(rows, fee=True),
            "weekdays": stats([r for r in rows if not r["weekend"]]), "weekends": stats(wk),
            "eventTerms": [{k: r.get(k) for k in ("date", "event", "outcome", "premiumBp", "grossBp", "buyerVsBothBp", "writerVsPlainBp", "physicalBase")} for r in ev],
            "breakEvenReserveBpOfStrike": break_even(rows),
        }
        p = summary["tokens"][sym]["primary"]
        print(f"{sym:5} {summary['tokens'][sym]['firstDay']}..{summary['tokens'][sym]['lastDay']} "
              f"elig {p.get('eligible')}/{p['offered']} latch {p.get('capLatches')} phys {p.get('physicalDeliveries')} "
              f"lapse {p.get('lapses')} buyer {p.get('daysBuyerAhead')} writer {p.get('daysWriterAhead')} both {p.get('daysBothAhead')} "
              f"meanBuyerVsBoth {p.get('meanBuyerVsBothBp', 0):+.2f} meanWriter {p.get('meanWriterVsPlainBp', 0):+.2f} "
              f"breakEven {summary['tokens'][sym]['breakEvenReserveBpOfStrike']}")
    summary["eth"] = eth_reference()
    core = [s for s in S.TOKENS if s["core"]]
    summary["verdict"] = {
        "passesPrimary": [s["symbol"] for s in core if summary["tokens"][s["symbol"]]["primary"].get("barI") or summary["tokens"][s["symbol"]]["primary"].get("barII")],
        "passesFeeInclusive": [s["symbol"] for s in core if summary["tokens"][s["symbol"]]["feeInclusive"].get("barI") or summary["tokens"][s["symbol"]]["feeInclusive"].get("barII")],
    }
    el = [r for r in all_rows if r.get("eligible")]
    phys = [r for r in el if r["outcome"] == "exercise"]
    if phys:
        best = max(phys, key=lambda r: min(r["buyerVsBothFeeBp"], r["writerVsPlainBp"]))
        rule = "physical delivery with the largest fee-inclusive joint margin"
    else:
        best = max([r for r in el if r["outcome"] == "latch"], key=lambda r: r["buyerVsBothBp"])
        rule = "no physical delivery: largest buyer gain on a cap latch"
    summary["demoDay"] = {"rule": rule, **{k: v for k, v in best.items() if not k.startswith("_")}}
    summary["physicalDeliveries"] = [{k: r[k] for k in ("symbol", "date", "lateBlock", "physicalBase", "premiumBp", "grossBp", "buyerVsBothBp", "buyerVsBothFeeBp", "writerVsPlainBp")} for r in phys]
    cols = ["symbol", "date", "weekday", "weekend", "event", "outcome", "eligible", "openingBlock", "bidBlock", "lateBlock",
            "capBlock", "closeBlock", "endBlock", "swapsInTerm", "openPriceUSDG", "strikeRatio", "capRatio", "bidPriceRatio",
            "latePriceRatio", "physicalBase", "premiumBp", "grossBp", "buyerVsWaitBp", "buyerVsEarlyBp", "buyerVsBothBp",
            "writerVsPlainBp", "buyerVsWaitFeeBp", "buyerVsEarlyFeeBp", "buyerVsBothFeeBp"]
    with open(S.RESULTS / "02-terms.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in all_rows:
            w.writerow({k: (f"{r[k]:.6f}" if isinstance(r.get(k), float) else r.get(k, "")) for k in cols})
    S.write_json(S.RESULTS / "02-summary.json", summary, indent=1)
    print("verdict", summary["verdict"], "demo", summary["demoDay"]["symbol"], summary["demoDay"]["date"], rule)


if __name__ == "__main__":
    main()
