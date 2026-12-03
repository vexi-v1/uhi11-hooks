"""Reprice only the keep-cash policy at the two registered contract reserves."""

import json
from fractions import Fraction as F
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import study as risk

HOLD = HERE.parents[1]
Q, LOT = 2**96, 10**18


def raw_holdings():
    holdings = {}
    for path in (
        risk.RESEARCH / "v4-october/writer/observations.json.gz",
        HOLD.parent / "writer-buffer/observations.json.gz",
    ):
        for h in risk.load(path)["days"]:
            holdings[h["date"]] = h
    return holdings


def auction(h, bps):
    lower, upper = [risk.writer.B["bounds"](t) for t in h["ticks"]]
    quantity = LOT * Q // (upper[0] - lower[0])
    assert quantity == h["liquidity"]
    lo, hi = lower[1], upper[1]
    base = quantity * (hi - lo) // Q
    ceil = risk.writer.CEIL
    notional = ceil(ceil(base * Q, hi) * Q, hi)
    cap = (base * Q // hi) * Q // lo * (hi - lo) // hi
    r = ceil(notional * bps, 10000)
    start = max(r, min(4 * r, cap))
    t = h["bid"]["timestamp"] % 86400
    assert 3600 < t < 7200

    def ask(when):
        return start - (start - r) * (when - 3600) // 3600

    display, paid = ask(t - 1), ask(t)
    assert r <= paid <= display <= start
    # Lots entering the range before the scheduled bid void the entire original auction.
    assert display <= 10_000_000
    assert h["sold"] == (h["outcome"] != "entered before bid")
    if h["sold"]:
        assert h["bid"]["tick"] >= h["ticks"][1]
    return dict(
        ticks=h["ticks"],
        liquidity=quantity,
        lotWETHWei=base,
        notionalUSDC6=notional,
        capUSDC6=cap,
        reserveUSDC6=r,
        openingAskUSDC6=start,
        displayedAskUSDC6=display if h["sold"] else None,
        nextBlockPaymentUSDC6=paid if h["sold"] else 0,
        eligible=h["sold"],
        bidSecondUTC=t,
    )


def reprice(bps, wallets, parents, sources):
    rows, records = [], []
    for row, day in zip(wallets, parents, strict=True):
        h = sources[day["date"]]
        old = auction(h, 20)
        cur = auction(h, bps)
        assert row["date"] == day["date"] and day["eligible"] == cur["eligible"]
        assert (
            old["nextBlockPaymentUSDC6"] == day["premium"] and (old["displayedAskUSDC6"] or 0) == day["ask"]
        )
        delta = cur["nextBlockPaymentUSDC6"] - old["nextBlockPaymentUSDC6"]
        route = day["routes"]["bidOnly"]
        assert not route["earlySpot"] and not route["earlyWETH"]
        # Price both close endpoints again with the same quoted canonical size and actual cash claim.
        cash, physical = [route[k] + delta for k in ("cashCostUSDC6", "inventoryCostUSDC6")]
        new_cost = cur["nextBlockPaymentUSDC6"] + route["strike"] - route["claim"] + route["closeSpotUSDC"]
        assert (
            new_cost == min(cash, physical) == route["tokenCost"] + delta and 0 <= new_cost <= 2_000_000_000
        )
        assert route["base"] + route["closeSpotWETH"] == 750000000000000000
        if not day["eligible"]:
            assert new_cost == day["routes"]["wait"]["tokenCost"] and delta == 0
        dollars = F(delta, 10**6)
        new = row | {
            "costs": row["costs"] | {"bidOnly": F(new_cost, 10**6)},
            "writerChangeBp": row["writerChangeBp"]
            | {
                "bidOnly": row["writerChangeBp"]["bidOnly"] + 10000 * dollars / row["openingOneWETHValueUSDC"]
            },
        }
        writer_change = (
            (new["writerChangeBp"]["bidOnly"] - row["writerChangeBp"]["bidOnly"])
            * row["openingOneWETHValueUSDC"]
            / 10000
        )
        buyer_change = row["costs"]["bidOnly"] - new["costs"]["bidOnly"]
        assert writer_change + buyer_change == 0
        rows.append(new)
        records.append(
            dict(
                date=day["date"],
                outcome=day["outcome"],
                offer=cur,
                priceChangeUSDC6=delta,
                morningUSDCRemaining=25_000_000 - cur["nextBlockPaymentUSDC6"],
                baseWei=route["base"],
                closeSpotWei=route["closeSpotWETH"],
                strikeUSDC6=route["strike"],
                claimUSDC6=route["claim"],
                buyerUSDC6=new_cost,
                writerVsPlainBp=new["writerChangeBp"]["bidOnly"],
            )
        )
    return rows, records


def report():
    data = risk.wallets()
    parent = risk.load(HOLD / "results.json.gz")["days"]
    refs = risk.load(HERE.parent / "results.json.gz")
    sources = raw_holdings()
    results = {}
    for bps in (20, 10):
        rows, offers = reprice(bps, data, parent, sources)
        selected = [r for r in rows if r["eligible"]]
        assert len(selected) == 53
        sampled = dict(
            scheduled=risk.preference(rows, "bidOnly"), eligible=risk.preference(selected, "bidOnly")
        )
        if bps == 20:
            rounded = json.loads(json.dumps(sampled, default=risk.numeric))
            assert all(r == refs[sample]["bidOnly"] for sample, r in rounded.items())
        results[str(bps)] = dict(preferences=sampled, offers=offers)
    return results


if __name__ == "__main__":
    print(json.dumps(report(), default=risk.numeric, indent=2))
