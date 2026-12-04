"""Separate the attainable buyer/writer expected gains at each reserve on the November 15 close."""

import json
import runpy
from fractions import Fraction as F
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEMAND, BOTH = HERE.parent, HERE.parents[1]
frontier = runpy.run_path(str(BOTH / "frontier/bound.py"))
spec = runpy.run_path(str(DEMAND / "limit.py"))
curve = runpy.run_path(str(frontier["FORK"] / "joint/assess.py"))
load = frontier["load"]
Q = 2**96
MICRO = 10**6


def ceil(x):
    return -(-x.numerator // x.denominator)


def receipt_floor(words):
    base = 21000 + 20000 * words
    return base - base // 5


def inputs():
    q = load(BOTH / "quotes.json")
    venues = load(BOTH.parent / "market.json")["venueStates"]
    observations = load(frontier["FORK"] / "fees/results.json")["blocks"]
    first = load(BOTH / "morning.json.gz")["budgets"]["25"]["20"]["ordinary"]
    last = load(BOTH / "evening.json.gz")["20"]
    sales = load(DEMAND / "sales.json.gz")["cases"]["20"]
    deposits = load(BOTH / "frontier/gas/deposits.json.gz")
    lots = q["lot"]
    gas = {
        phase: F((r["baseFeeWei"] + r["effectivePriorityWei"][1]), 10**12) * F(r["priceUSDCperWETH"])
        for phase, r in observations.items()
    }
    budget = frontier["BUDGET"]
    asks = {
        r: curve["curve"](r, curve["ELAPSED"])
        for r in range(10, 201)
        if max(curve["curve"](r, t) for t in (curve["ELAPSED"] - 1, curve["ELAPSED"])) <= budget
    }
    assert list(asks) == [row["reserve"] for row in deposits["branches"]] == list(range(10, 137))
    dep = min(row["deposit"]["gasUsed"] for row in deposits["branches"])
    entry_usd = first["tx"]["gasUsed"] * gas["bid"]
    confirm = last["rows"]["ordinary.25"]
    ordinary = (
        budget
        + confirm["before"]["tokens"][1]
        - confirm["after"]["tokens"][1]
        + entry_usd
        + confirm["tx"]["gasUsed"] * gas["close"]
    )
    sale_controls = [
        budget - s["saleOutput"] + entry_usd + s["tx"]["gasUsed"] * gas["close"]
        for s in [sales["ordinary"], sales["unfundedOrdinary"]]
    ]
    writer_credit = (deposits["ordinary"]["gasUsed"] - dep) * gas["open"] + (
        last["ordinary"]["tx"]["gasUsed"] - receipt_floor(0)
    ) * gas["child"]
    M = min(frontier["marginal"](v["slot0"][0], frontier["swap_fee"](v)) for v in venues["bid"])
    K = F(Q**2, frontier["sqrt_tick"](lots["ticks"][1]) ** 2)
    mark = F(Q**2, q["anchors"]["close"]["slot0"][0] ** 2)
    J = max(mark, *(spec["sale_price_cap"](v) for v in venues["close"]))
    markets = []
    for v in venues["close"]:
        root, tick = v["slot0"][:2]
        boundary = frontier["sqrt_tick"](tick - tick % frontier["SPACING"][v["fee"]])
        markets.append((root, boundary, v["liquidity"], frontier["swap_fee"](v)))
    assert [q["anchors"][key]["hash"] for key in ("bid", "close")] == [
        observations[key]["hash"] for key in ("bid", "close")
    ]
    assert (
        confirm["before"]["tokens"][0] == first["after"]["tokens"][0]
        and confirm["after"]["tokens"][0] == q["target"]
    )
    assert all(
        sales[key]["saleInput"] == first["after"]["tokens"][0] and sales[key]["walletAfter"][0] == 0
        for key in ("ordinary", "unfundedOrdinary")
    )
    assert all(frontier["marginal"](r, f) > max(K, M) for r, _, _, f in markets)
    assert J > max(K, M) and mark > K and q["target"] - budget / M > lots["inventory"]
    return {
        "markets": markets,
        "budget": budget,
        "target": q["target"],
        "inventory": lots["inventory"],
        "claim": lots["cashClaim"],
        "asks": asks,
        "writerCredit": writer_credit,
        "gas": gas,
        "ordinaryConfirmed": ordinary,
        "ordinaryCancelled": max(sale_controls),
        "morning": M,
        "strike": K,
        "mark": mark,
        "sale": J,
    }


def tangent(market, y):
    """Value and derivative of the continuous exact-output cost underestimate, in USDC atoms."""
    root, edge, liquidity, fee = market
    x = min(y, F(liquidity * (root - edge), Q))
    end = root - x * Q / liquidity
    factor = F(Q**2 * MICRO, MICRO - fee)
    at = factor * x / (root * end) + (y - x) * factor / (edge**2)
    return at, factor / (end**2)


def concave_ceiling(market, slope, low, high):
    """Upper-bound slope*y - cost(y) everywhere in [low,high] by one supporting tangent."""
    left, right = low, high
    if tangent(market, low)[1] >= slope:
        point = low
    elif tangent(market, high)[1] <= slope:
        point = high
    else:
        # The valid tangent works at any point. Bisection tightens it near the stationary point.
        for _ in range(23):
            mid = (left + right) / 2
            if tangent(market, mid)[1] < slope:
                left = mid
            else:
                right = mid
        point = (left + right) / 2
    cost, grad = tangent(market, point)
    return grad * point - cost + max((slope - grad) * low, (slope - grad) * high)


def assess(data, reserve, lambda_ppm, cash_words=5):
    lam = F(lambda_ppm, MICRO)
    assert lam >= 0
    P, A = data["asks"][reserve], data["budget"]
    T, I = data["target"], data["inventory"]
    M, K, J = data["morning"], data["strike"], data["sale"]
    early = (A - P) / M
    gap = T - early
    assert gap > I
    slope = K + lam * (data["mark"] - K)
    constant = data["claim"] - A - receipt_floor(6) * data["gas"]["bid"]
    credit = P - data["claim"] + data["writerCredit"]
    yes, no = [], []
    for positive in (False, True):
        # The two ceiling divisions add < 2 raw USDC atoms only when the quantity is positive.
        limit = I if positive else 0
        base = (
            constant
            + lam * (credit + 2 * positive)
            - receipt_floor(9 if positive else cash_words) * data["gas"]["close"]
        )
        # Give every canonical venue its own supporting tangent, then allow the cheapest direct venue.
        low, high = gap - limit, gap
        yes.append(
            base
            + data["ordinaryConfirmed"]
            - slope * gap
            + max(concave_ceiling(v, slope, low, high) for v in data["markets"])
        )
        # The zero-impact sale upper slope J exceeds all actual direct sale prices.
        no.append(base + data["ordinaryCancelled"] + J * early + max(0, (J - slope) * limit))
    return max(yes), max(no)


def scan():
    data = inputs()
    rows = []
    # Candidate multipliers are a search convenience. Each selected coefficient is verified exactly.
    candidates = [0, 2_000_000, 1_059_750, 1_059_700, 1_059_850, 1_059_500, 1_060_000]
    for reserve in data["asks"]:
        found = []
        for lm in candidates:
            c, x = assess(data, reserve, lm)
            found.append((max(c, x), lm, c, x))
        v, lm, c, x = min(found)
        if v >= 0:
            for lm in range(1_055_000, 1_065_001, 100):
                c, x = assess(data, reserve, lm)
                found.append((max(c, x), lm, c, x))
            v, lm, c, x = min(found)
        rows.append(
            {
                "reserveBps": reserve,
                "lambdaPpm": lm,
                "weightedUpperAtoms": ceil(v),
                "confirmedUpperAtoms": ceil(c),
                "cancelledUpperAtoms": ceil(x),
            }
        )
    return {
        "rows": rows,
        "highestWeightedUpperAtoms": max(r["weightedUpperAtoms"] for r in rows),
        "nonexcluded": [r["reserveBps"] for r in rows if r["weightedUpperAtoms"] >= 0],
    }


if __name__ == "__main__":
    print(json.dumps(scan(), indent=2))
