"""Optimistic buyer costs subject to a nonlosing writer, at every allowed reserve."""

from fractions import Fraction as F
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
BOTH = HERE.parent
FORK = BOTH.parents[3]
ROOT = FORK.parents[1]
Q96 = 2**96
USDC = 10**6
BUDGET = 25 * USDC
TARGET = 75 * 10**16
SPACING = {100: 1, 500: 10, 3000: 60, 10000: 200}
sqrt_tick = runpy.run_path(str(ROOT / "tools/rangecall-holder/tick_math.py"))["sqrt_tick"]


def load(path):
    with (gzip.open(path, "rt") if path.suffix == ".gz" else path.open()) as file:
        return json.load(file)


def swap_fee(venue):
    if venue["protocol"] == "v3":
        return venue["fee"]
    protocol = venue["slot0"][2] & 0xfff  # low twelve bits apply in the zero-for-one direction.
    lp = venue["slot0"][3]
    assert lp == venue["fee"] and 0 <= protocol <= 1000
    return protocol + lp - protocol * lp // 10**6


def marginal(sqrt_price, fee):
    return F(Q96**2 * 10**6, sqrt_price**2 * (10**6 - fee))


def closing_lower_bound(venue, amount):
    """Real-valued USDC atoms. Give the venue unlimited liquidity at its next possible grid crossing."""
    amount = F(amount)
    root, tick, *_ = venue["slot0"]
    liquidity, fee = venue["liquidity"], swap_fee(venue)
    edge = sqrt_tick(tick - tick % SPACING[venue["fee"]])
    assert 0 < edge <= root and liquidity > 0 and amount >= 0
    inside = min(amount, F(liquidity * (root - edge), Q96))
    end = root - inside * Q96 / liquidity
    # In this interval token1 leaves the pool. Its continuous token0 cost is dx*Q96²/(start*end).
    first = inside * Q96**2 / (root * end) * F(10**6, 10**6 - fee)
    return first + (amount - inside) * marginal(edge, fee)


def calculate():
    data = load(BOTH / "quotes.json")
    venues = load(BOTH.parent / "market.json")["venueStates"]
    lot = data["lot"]
    assert data["target"] == TARGET and lot["ordinaryWriter"][0] == lot["inventory"]
    assert all(swap_fee(venues[t][0]) == 625 for t in ("close", "bid"))
    morning_price = min(marginal(v["slot0"][0], swap_fee(v)) for v in venues["bid"])
    strike = F(Q96**2, sqrt_tick(lot["ticks"][1]) ** 2)
    mark = F(Q96**2, venues["close"][0]["slot0"][0] ** 2)
    # Prices are USDC atoms per wei of WETH. Strict slopes justify both optimizations.
    assert all(marginal(v["slot0"][0], swap_fee(v)) > max(morning_price, strike) for v in venues["close"])
    assert mark > strike and sqrt_tick(lot["ticks"][1]) > Q96
    assert TARGET - BUDGET / morning_price > lot["inventory"]
    for amount, quotes in data["eveningExactOutputQuotes"].items():
        for venue, quoted in zip(venues["close"], quotes, strict=True):
            assert closing_lower_bound(venue, F(int(amount))) <= quoted
    for amount, quotes in data["morningExactInputQuotes"].items():
        assert max(quotes) <= F(int(amount)) / morning_price

    morning = load(BOTH / "morning.json.gz")["budgets"]["25"]
    evening = load(BOTH / "evening.json.gz")
    prices = load(FORK / "fees/results.json")["blocks"]

    def gas(phase, units):
        b = prices[phase]
        return units * (b["baseFeeWei"] + b["effectivePriorityWei"][1]) * F(b["priceUSDCperWETH"]) / 10**12

    def totals(rows):
        return sum(gas(t, units) for t, units in rows)

    ctl = evening["20"]
    ordinary_buyer_gas = totals([("bid", morning["20"]["ordinary"]["tx"]["gasUsed"]),
                                 ("close", ctl["rows"]["ordinary.25"]["tx"]["gasUsed"])])
    ordinary_writer_gas = totals([("open", ctl["setups"]["plain.deposit"]["gasUsed"]),
                                  ("child", ctl["ordinary"]["tx"]["gasUsed"])])
    buyer_token_cost = data["budgets"]["25"]["ordinary"]["spot"]["totalUSDC"]
    assert ctl["rows"]["ordinary.25"]["after"]["tokens"] == [TARGET, data["bidderFunding"] - buyer_token_cost]
    close_rows = [r[k] for e in evening.values() for label, r in e["rows"].items()
                  if label.startswith("25.") for k in ("physical", "cash")]
    measured_buyer = totals([("bid", min(m["bid"]["tx"]["gasUsed"] for m in morning.values())),
                             ("close", min(r["tx"]["gasUsed"] for r in close_rows))])
    measured_writer = totals([("open", min(e["setups"]["writer.deposit"]["gasUsed"] for e in evening.values())),
                              ("child", min(r["writer"]["tx"]["gasUsed"] for r in close_rows))])

    # Each pair holds the ordinary party's gas less the gas assigned to its option alternative.
    models = {
        "tokensOnly": (0, 0),
        "freeOptionTransactions": (ordinary_buyer_gas, ordinary_writer_gas),
        "intrinsicOnly": (ordinary_buyer_gas - totals([("bid", 21000), ("close", 21000)]),
                          ordinary_writer_gas - totals([("open", 21000), ("child", 21000)])),
        "lightestMeasuredLegs": (ordinary_buyer_gas - measured_buyer, ordinary_writer_gas - measured_writer),
    }
    curve = runpy.run_path(str(FORK / "joint/assess.py"))
    elapsed = curve["ELAPSED"]
    def payment(bps):
        return curve["curve"](bps, elapsed)

    affordable = [b for b in range(10, 201) if max(curve["curve"](b, elapsed - 1), payment(b)) <= BUDGET]
    def optimistic_buyer_cost(premium, delivered):
        early_weth = (BUDGET - premium) / morning_price
        residual = TARGET - delivered - early_weth
        assert residual > 0
        spot = min(closing_lower_bound(venue, residual) for venue in venues["close"])
        return BUDGET + delivered * strike - lot["cashClaim"] + spot

    results = {}
    for scenario, (buyer_gas_credit, writer_gas_credit) in models.items():
        cases = {"full": [], "any": []}
        for bps in affordable:
            premium = payment(bps)
            # The strike payment S obeys K*q <= S < K*q + 2 raw USDC atoms (two upward roundings).
            possible_q = (premium - lot["cashClaim"] + writer_gas_credit + 2) / (mark - strike)
            if possible_q < 0:
                continue
            for mode in cases:
                if mode == "full" and possible_q < lot["inventory"]:
                    continue
                q = min(F(lot["inventory"]), possible_q)
                min_cost = optimistic_buyer_cost(premium, q)
                gain_ceiling = buyer_token_cost + buyer_gas_credit - min_cost
                cases[mode].append((bps, q, gain_ceiling))
        results[scenario] = {}
        for mode, rows in cases.items():
            best = max(rows, key=lambda r: r[2])
            results[scenario][mode] = dict(
                tested=len(affordable), writerCouldBreakEven=len(rows),
                notRuledOut=[b for b, _, g in rows if g >= 0],
                largestBuyerCeilingAtReserve=best[0],
                # Round upper bounds toward +infinity at one micro-USDC.
                maxBuyerGainCeilingAtoms=-(-best[2] // 1),
                deliveryUpperBoundWei=-(-best[1] // 1),
            )
    bins = 1024
    ceilings = []
    for i in range(bins):
        low = F(i * lot["inventory"], bins)
        high = F((i + 1) * lot["inventory"], bins)
        # A nonlosing writer requires at least this much at every q >= low.
        minimum_premium = max(0, lot["cashClaim"] + low * (mark - strike) - 2)
        if minimum_premium <= BUDGET:
            ceilings.append((buyer_token_cost - optimistic_buyer_cost(minimum_premium, high), i))
    gain, index = max(ceilings)
    return dict(
        eligibleReserves=[min(affordable), max(affordable)], eligibleCount=len(affordable),
        unaffordable=191 - len(affordable), scenarios=results,
        anyPremiumBeforeGas=dict(bins=bins, writerCanPossiblyBreakEvenIn=len(ceilings), highestCeilingBin=index,
                                 maxBuyerGainCeilingAtoms=-(-gain // 1)),
    )


if __name__ == "__main__":
    print(json.dumps(calculate(), indent=2))
