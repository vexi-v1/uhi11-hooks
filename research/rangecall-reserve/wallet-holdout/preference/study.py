"""Price the existing confirmed-order policies against each party's mean and own worst fifth."""

import gzip
import json
import sys
from datetime import date, timedelta
from decimal import Decimal, localcontext
from fractions import Fraction as F
from itertools import combinations
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
HOLD = HERE.parent
RESEARCH = HOLD.parents[1]
sys.path.insert(0, str(HOLD.parent / "writer-buffer"))
import analyze as writer

USDC, WETH, Q = 10**6, 10**18, 2**96
BUYERS = ("bidOnly", "bidAndSpot")
ORDINARY = ("wait", "ordinary25")
COHORTS = ("october", "november")


def load(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def marked(q, b, root):
    return (q + F(b * Q * Q, int(root) ** 2)) / USDC


def wallets():
    holdings = {}
    for path in (
        RESEARCH / "v4-october/writer/observations.json.gz",
        HOLD.parent / "writer-buffer/observations.json.gz",
    ):
        for h in load(path)["days"]:
            assert h["date"] not in holdings
            holdings[h["date"]] = h
    parent = load(HOLD / "results.json.gz")["days"]
    rows = []
    for d in parent:
        h = holdings[d["date"]]
        # The existing one-WETH lot includes its deposit rounding dust, even on a void listing.
        start, exit = h["opened"], h["matched"]
        assert h["bid"]["block"] == d["bidBlock"] and h["sold"] == d["funded"] == d["eligible"]
        if d["eligible"]:
            assert all(d["close"][k] == exit[k] for k in ("block", "hash"))
            assert d["close"]["sqrt"] == int(exit["sqrt"])
        else:
            assert d["close"] is None and h["cash"] == 0
        lo, hi = (writer.B["bounds"](tick)[1] for tick in h["ticks"])
        full = h["liquidity"]
        idle = WETH - writer.CEIL(full * (hi - lo), Q)
        assert idle >= 0
        b, q = writer.P["principal"](full, lo, hi, int(exit["sqrt"]))
        b += idle
        principal = marked(q, b, exit["sqrt"])
        capital = marked(0, WETH, start["sqrt"])
        fees = writer.fees(exit["fees"], full, h["depthFloor"])
        fee_bp = [10000 * marked(f0, f1, exit["sqrt"]) / capital for f0, f1 in fees]
        plain = (principal / capital - 1) * 10000
        inherited = writer.daily(h, False)
        assert abs(principal - F(inherited["principalUSDC"]["plain"])) < F(1, 10**50)
        costs = {}
        changes = {}
        for name, r in d["routes"].items():
            assert r["extraLifetimeCash"] == 0 and r["tokenCost"] <= 2000 * USDC
            assert r["earlyWETH"] + r["base"] + r["closeSpotWETH"] == 750000000000000000
            assert r["earlySpot"] + (d["premium"] if name in BUYERS else 0) <= 25 * USDC
            costs[name] = F(r["tokenCost"], USDC)
            if name in BUYERS:
                delta = marked(d["premium"] + r["strike"] - r["claim"], -r["base"], exit["sqrt"])
                assert abs(delta - F(r["writer"])) <= F(1, 2 * USDC)
                changes[name] = delta / capital * 10000
        if not d["eligible"]:
            assert costs["bidOnly"] == costs["wait"] and costs["bidAndSpot"] == costs["ordinary25"]
            assert all(v == 0 for v in changes.values())
        rows.append(
            dict(
                date=d["date"],
                cohort=d["cohort"],
                eligible=d["eligible"],
                bid=d["premium"],
                openingOneWETHValueUSDC=capital,
                exitBlock=exit["block"],
                ordinaryPrincipal=[q, b],
                feeTokens=fees,
                plainReturnBeforeFeesBp=plain,
                feeReturnBp=fee_bp,
                writerChangeBp=changes,
                costs=costs,
            )
        )
    calendar = [str(date(2026, 10, 8) + timedelta(days=i)) for i in range(56)]
    assert [d["date"] for d in rows] == [d for d in calendar if d != "2026-11-15"]
    assert len(rows) == 55 and sum(r["eligible"] for r in rows) == 53
    return rows


def weights(values, highest):
    order = sorted(range(len(values)), key=lambda i: (-values[i] if highest else values[i], i))
    mass = F(len(values), 5)
    left = mass
    out = [F(0)] * len(order)
    for idx in order:
        taken = min(left, 1)
        out[idx] = taken / mass
        left -= taken
        if not left:
            break
    assert sum(out) == 1
    return out


def dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def own_tail(xs, highest=False):
    return dot(xs, weights(xs, highest))


def tails_certified(bounds, coeff):
    # Dates with the same mass can exchange rank freely, including dates in the full-mass tail.
    return all(
        bounds[i][1] < bounds[j][0]
        for i in range(len(bounds))
        for j in range(len(bounds))
        if coeff[i] > coeff[j]
    )


def writer_line(rows, policy):
    basic = [r["plainReturnBeforeFeesBp"] for r in rows]
    delta = [r["writerChangeBp"][policy] for r in rows]
    endpoints = [r["feeReturnBp"] for r in rows]
    plain = [(x + a, x + b) for x, (a, b) in zip(basic, endpoints)]
    sold = [(a + d, b + d) for (a, b), d in zip(plain, delta)]
    p0, p1 = zip(*plain)
    s0, s1 = zip(*sold)
    pw, sw = weights(p0, False), weights(s0, False)
    stable = tails_certified(plain, pw) and tails_certified(sold, sw)
    if stable:
        # Common fees need not cancel in a tail comparison when the two tails pick different dates.
        changes = [s - p for s, p in zip(sw, pw)]
        base = dot(sw, delta) + dot(changes, basic)
        low = base + sum(min(a * c, b * c) for (a, b), c in zip(endpoints, changes))
        high = base + sum(max(a * c, b * c) for (a, b), c in zip(endpoints, changes))
    else:
        # Marginal monotonicity gives a conservative enclosure if fee uncertainty changes ranks.
        low = own_tail(s0) - own_tail(p1)
        high = own_tail(s1) - own_tail(p0)
    assert low <= high
    return dict(
        mean=mean(delta),
        tailLow=low,
        tailHigh=high,
        rankCertified=stable,
        writerMean=[mean(s0), mean(s1)],
        ordinaryMean=[mean(p0), mean(p1)],
        writerTail=[own_tail(s0), own_tail(s1)],
        ordinaryTail=[own_tail(p0), own_tail(p1)],
        writerLowerTail={r["date"]: c for r, c in zip(rows, sw) if c},
        ordinaryLowerTail={r["date"]: c for r, c in zip(rows, pw) if c},
    )


def buyer_lines(rows, policy):
    values = lambda name: [r["costs"][name] for r in rows]
    own = values(policy)
    gained = {}
    for name in ORDINARY:
        other = values(name)
        gained[name] = (mean(other) - mean(own), own_tail(other, True) - own_tail(own, True))
    measures = {
        name: dict(
            mean=mean(values(name)),
            tail=own_tail(values(name), True),
            tailDates={r["date"]: v for r, v in zip(rows, weights(values(name), True)) if v},
        )
        for name in (*ORDINARY, policy)
    }
    return gained, measures


def intervals(lines):
    lo, hi = F(0), F(1)
    for m, t in lines.values():
        if m == t and m < 0:
            return dict(weak=None, strict=None)
        if t > m:
            lo = max(lo, -m / (t - m))
        if t < m:
            hi = min(hi, -m / (t - m))
    if lo > hi:
        return dict(weak=None, strict=None)
    all_positive = lambda x: all(m + (t - m) * x > 0 for m, t in lines.values())
    closed = [all_positive(lo), all_positive(hi)]
    strict = None
    if all_positive((lo + hi) / 2):
        strict = dict(low=lo, high=hi, includeLow=closed[0], includeHigh=closed[1])
    return dict(weak=[lo, hi], strict=strict)


def best_margin(lines):
    candidates = {F(0), F(1)}
    for (a, b), (c, d) in combinations(lines.values(), 2):
        slope = (b - a) - (d - c)
        if slope:
            w = (c - a) / slope
            if 0 <= w <= 1:
                candidates.add(w)
    minima = {w: min(a + (b - a) * w for a, b in lines.values()) for w in candidates}
    best = max(minima.values())
    opt = [w for w, v in minima.items() if v == best]
    where = [min(opt), max(opt)]
    return dict(
        margin=best,
        weights=where,
        binding={
            str(i): [label for label, (a, b) in lines.items() if a + (b - a) * w == best]
            for i, w in enumerate(where)
        },
    )


def preference(rows, policy):
    tables = {}
    for name in (*COHORTS, "pooled"):
        group = rows if name == "pooled" else [r for r in rows if r["cohort"] == name]
        buyer, measures = buyer_lines(group, policy)
        w = writer_line(group, policy)
        tables[name] = dict(count=len(group), buyerScoreInputs=measures, buyerMargins=buyer, writer=w)

    def assess(names):
        controls = {k + ":" + name: v for k in names for name, v in tables[k]["buyerMargins"].items()}
        buyer = intervals(controls)
        result = dict(buyerWeights=buyer, buyerMaximinUSDC=best_margin(controls))
        for ep, field in (("guaranteed", "tailLow"), ("possible", "tailHigh")):
            cons = {name: (tables[name]["writer"]["mean"], tables[name]["writer"][field]) for name in names}
            weights = intervals(cons)
            result[ep] = dict(
                writerWeights=weights,
                writerMaximinBp=best_margin(cons),
                jointStrict=buyer["strict"] is not None and weights["strict"] is not None,
                jointWeak=buyer["weak"] is not None and weights["weak"] is not None,
            )
        return result

    return dict(
        inputs=tables, decisions={k: assess((k,)) for k in tables} | {"samePairBothCohorts": assess(COHORTS)}
    )


def numeric(x):
    if not isinstance(x, F):
        raise TypeError(type(x))
    with localcontext() as ctx:
        ctx.prec = 70
        return format(Decimal(x.numerator) / Decimal(x.denominator), ".12f")


def report():
    rows = wallets()
    return dict(
        scheduled={p: preference(rows, p) for p in BUYERS},
        eligible={p: preference([r for r in rows if r["eligible"]], p) for p in BUYERS},
        writerInputs=[{k: v for k, v in r.items() if k != "costs"} for r in rows],
    )


if __name__ == "__main__":
    print(json.dumps(report(), default=numeric, indent=2))
