"""Independently enclose each dual support with rational slopes and audit its cash-only gas witness."""

import copy
import gzip
import json
import runpy
from fractions import Fraction as F
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOTH = HERE.parents[1]
FORK = BOTH.parents[3]
Q = 2**96
PPM = 10**6
BUDGET = 25 * PPM
CASH_WORDS = {
    "series.claimFunded", "series.lpQuote", "series.feeQuote",
    "series.closeSqrtPriceX96", "records.cumClaimFunded",
}
sqrt_tick = runpy.run_path(str(FORK.parents[1] / "tools/rangecall-holder/tick_math.py"))["sqrt_tick"]


def load(path):
    with gzip.open(path, "rt") if path.suffix == ".gz" else path.open() as stream:
        return json.load(stream)


def cash_witness(slots, lot, root):
    z = slots["closes"]["0"]
    words = z["changedWords"]
    assert z["strike"] == 0 and set(words) == CASH_WORDS
    assert len({slots["mappingKeys"][word] for word in words}) == 5
    assert all(words[k] == [0, z["after"][k]] and z["before"][k] == 0 < z["after"][k] for k in words)
    assert words["series.claimFunded"][1] == words["records.cumClaimFunded"][1] == lot["cashClaim"]
    assert words["series.lpQuote"][1] == lot["closePrincipalUSDC"] + lot["accruedFees"][1] - lot["cashClaim"]
    assert words["series.feeQuote"][1] >> 128 == lot["accruedFees"][1] > 0
    assert words["series.closeSqrtPriceX96"][1] % 2**160 == root


def floor_gas(words):
    return (21_000 + 20_000 * words) * 4 // 5


def venue_functions(venue):
    """Marginal and accumulated USDC atoms at a gross trade size in wei. Use infinite depth after one grid."""
    root, tick, *extra = venue["slot0"]
    liquidity, lp = venue["liquidity"], venue["fee"]
    spacing = {100: 1, 500: 10, 3000: 60, 10000: 200}[lp]
    lower = sqrt_tick(tick - tick % spacing)
    upper = sqrt_tick(tick - tick % spacing + spacing)
    assert lower <= root <= upper and liquidity > 0
    protocol = extra[0] if venue["protocol"] == "v4" else 0

    def retained(protocol_fee):
        return F(PPM - lp - protocol_fee + lp * protocol_fee // PPM, PPM)

    buy_fraction = retained(protocol & 4095)
    sell_fraction = retained(protocol >> 12)

    def at(size, buy):
        net = size if buy else size * sell_fraction
        edge = lower if buy else upper
        first_size = min(net, F(liquidity * abs(root - edge), Q))
        first_change = first_size * Q / liquidity
        end = root - first_change if buy else root + first_change
        total = first_size * Q**2 / (root * end) + (net - first_size) * Q**2 / edge**2
        if buy:
            return total / buy_fraction, F(Q**2, end**2) / buy_fraction
        return total, F(Q**2, end**2) * sell_fraction

    return at


def setup():
    q = load(BOTH / "quotes.json")
    market = load(BOTH.parent / "market.json")["venueStates"]
    end = load(BOTH / "evening.json.gz")["20"]
    early = load(BOTH / "morning.json.gz")["budgets"]["25"]["20"]["ordinary"]
    sales = load(HERE.parent / "sales.json.gz")["cases"]["20"]
    fees = load(FORK / "fees/results.json")["blocks"]
    deposits = load(BOTH / "frontier/gas/deposits.json.gz")
    slots = load(BOTH / "frontier/gas/slots.json.gz")
    lot = q["lot"]
    root = market["close"][0]["slot0"][0]
    cash_witness(slots, lot, root)

    def gas(phase, units):
        row = fees[phase]
        return units * (row["baseFeeWei"] + row["effectivePriorityWei"][1]) * F(row["priceUSDCperWETH"]) / 10**12

    curve = runpy.run_path(str(FORK / "joint/assess.py"))
    offers = {r: curve["curve"](r, curve["ELAPSED"]) for r in range(10, 201)
              if max(curve["curve"](r, t) for t in [curve["ELAPSED"] - 1, curve["ELAPSED"]]) <= BUDGET}
    assert list(offers) == [row["reserve"] for row in deposits["branches"]]
    assert all(x["after"] == deposits["branches"][0]["after"] for x in deposits["branches"])
    assert {x["deposit"]["gasUsed"] for x in deposits["branches"]} == {222176}
    buy = min(venue_functions(v)(F(0), True)[1] for v in market["bid"])
    early_gas = gas("bid", early["tx"]["gasUsed"])
    topup = end["rows"]["ordinary.25"]
    confirmed = BUDGET + topup["before"]["tokens"][1] - topup["after"]["tokens"][1] + early_gas + gas("close", topup["tx"]["gasUsed"])
    cancelled = max(BUDGET - s["saleOutput"] + early_gas + gas("close", s["tx"]["gasUsed"])
                    for s in (sales["ordinary"], sales["unfundedOrdinary"]))
    credit = gas("open", deposits["ordinary"]["gasUsed"] - 222176) + gas("child", end["ordinary"]["tx"]["gasUsed"] - floor_gas(0))
    closes = list(map(venue_functions, market["close"]))
    mark = F(Q**2, root**2)
    sale_cap = max(mark, *(fn(F(0), False)[1] for fn in closes))
    for role in (sales["ordinary"], sales["unfundedOrdinary"], *sales["rows"].values()):
        if role["saleInput"] == 0:
            assert role["saleOutput"] == 0 and not role["fiveQuotes"]
            continue
        for fn, observed in zip(closes, role["fiveQuotes"], strict=True):
            assert observed <= fn(F(role["saleInput"]), False)[0] <= sale_cap * role["saleInput"]
    return dict(lot=lot, market=closes, buy=buy, sale_cap=sale_cap,
                mark=F(Q**2, root**2), strike=F(Q**2, sqrt_tick(lot["ticks"][1])**2),
                controls=(confirmed, cancelled), bids=offers, gas=gas, credit=credit, target=q["target"])


def bracket(curve, inventory):
    """An endpoint or two rational endpoints bracketing an interior maximizer of a concave function."""
    lo, hi = F(0), F(inventory)
    left, slope = curve(lo)
    if slope <= 0:
        return left, left
    right, slope = curve(hi)
    if slope >= 0:
        return right, right
    for _ in range(36):
        mid = (lo + hi) / 2
        value, slope = curve(mid)
        if slope >= 0:
            lo = mid
        else:
            hi = mid
    left, ls = curve(lo)
    right, rs = curve(hi)
    return max(left, right), min(left + ls * (hi - lo), right - rs * (hi - lo))


def enclose(d, reserve, ppm, cash_words=5):
    weight = F(ppm, PPM)
    assert weight >= 0
    premium = d["bids"][reserve]
    early = (BUDGET - premium) / d["buy"]
    lot, gas = d["lot"], d["gas"]
    inventory, cash = lot["inventory"], lot["cashClaim"]
    assert d["target"] - early > inventory
    strike = d["strike"]
    opportunity = d["mark"] - strike
    assert opportunity > 0
    cases = []
    for buy, control in zip((True, False), d["controls"], strict=True):
        bounds = []
        for market in d["market"]:
            def payoff(q, positive):
                qty = d["target"] - early - q if buy else early + q
                amount, marginal = market(qty, True) if buy else (qty * d["sale_cap"], d["sale_cap"])
                buyer = control - BUDGET - strike*q + cash + (-amount if buy else amount)
                buyer -= gas("bid", floor_gas(6)) + gas("close", floor_gas(9 if positive else cash_words))
                writer = premium - cash + d["credit"] - opportunity*q + (2 if positive else 0)
                return buyer + weight*writer, marginal - strike - weight*opportunity

            zero = payoff(F(0), False)[0]
            bounds.append((zero, zero))
            bounds.append(bracket(lambda q: payoff(q, True), inventory))
        cases.append(tuple(map(max, zip(*bounds, strict=True))))
    return cases


def check_row(d, row):
    intervals = enclose(d, row["reserveBps"], row["lambdaPpm"])
    published = (row["confirmedUpperAtoms"], row["cancelledUpperAtoms"])
    for (low, high), cap in zip(intervals, published, strict=True):
        # Every true maximum lies in [low,high]. Check tightness and verify each published ceiling.
        assert cap - 1 <= low <= high <= cap
    assert row["weightedUpperAtoms"] == max(published) < 0


def covered(d, rows):
    assert [r["reserveBps"] for r in rows] == list(d["bids"]) == list(range(10, 137))


def rejects(test, *args):
    try:
        test(*args)
    except AssertionError:
        return
    raise AssertionError("A planted incorrect claim passed the independent check")


def verify():
    data = setup()
    result = load(HERE / "results.json")
    rows = result["rows"]
    covered(data, rows)
    for row in rows:
        check_row(data, row)
    worst = max(rows, key=lambda r: r["weightedUpperAtoms"])
    assert result["highestWeightedUpperAtoms"] == worst["weightedUpperAtoms"] and result["nonexcluded"] == []
    rejects(covered, data, rows[1:])
    rejects(check_row, data, {**worst, "confirmedUpperAtoms": worst["confirmedUpperAtoms"] - 1})
    rejects(check_row, data, {**worst, "lambdaPpm": -worst["lambdaPpm"]})

    slots = copy.deepcopy(load(BOTH / "frontier/gas/slots.json.gz"))
    del slots["closes"]["0"]["changedWords"]["series.feeQuote"]
    root = load(BOTH.parent / "market.json")["venueStates"]["close"][0]["slot0"][0]
    rejects(cash_witness, slots, data["lot"], root)
    # With only the intrinsic gas floor for a cash-only close, a real point in the relaxed bound
    # exceeds zero. This is a control for the certificate, not a profitable buyer/writer pair.
    row = next(r for r in rows if r["reserveBps"] == 24)
    assert enclose(data, 24, row["lambdaPpm"], cash_words=0)[0][0] > 0
    print(f"Checked {len(rows)} reserves and both demand branches; highest ceiling "
          f"{worst['weightedUpperAtoms']} micro-USDC at {worst['reserveBps']} bps. Planted controls passed.")


if __name__ == "__main__":
    verify()
