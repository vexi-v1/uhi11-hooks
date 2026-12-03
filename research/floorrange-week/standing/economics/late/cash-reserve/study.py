"""Find all static cash fractions matching the protected LP's weekly mean and worst wealth."""

from fractions import Fraction as F
import gzip
import json
from pathlib import Path
import runpy
from statistics import mean
from decimal import Decimal, localcontext


HERE = Path(__file__).resolve().parent
LATE = HERE.parent
SOURCE = runpy.run_path(str(LATE / "study.py"))
INHERITED = F(SOURCE["REPORT"]["W"]["CASH"])
MICRO, GROWTH = 10**6, 2**128
ONE = F(1)


def load(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def marked(tokens, root):
    # USDC currency0 (6 decimals); WETH currency1 (18). The raw Q96 token conversion
    # already includes their decimal difference, so divide the total quote atoms only once.
    return (tokens[0] + F(tokens[1] * 2**192, int(root) ** 2)) / MICRO


def cash_wealth(row, fraction):
    return row["ordinary"] * (1 - fraction) + row["capital"] * fraction


def observations():
    base, changes = load(SOURCE["PRIMARY"]), load(LATE / "observations.json.gz")
    verified = load(LATE / "results.json.gz")
    assert changes["sourceSHA256"] == SOURCE["inputs"]()
    rows = {"low": [], "high": []}
    for old, diff, offer in zip(base["weeks"], changes["changes"], verified["offers"], strict=True):
        w = {k: v for k, v in old.items() if k not in diff["remove"]} | diff["replace"]
        assert w["date"] == offer["date"] and w["share"] == 395916
        qty = int(w["lot"])
        end = w["close"]
        capital = marked(w["openPaid"], w["openSqrt"])
        exit0, exit1 = w["exit"]["principal"]
        if w["signal"]:
            assert exit0 == 0
            exit0 += exit1 * int(w["floorX96"]) // 2**96
            exit1 = 0
        for side, label in enumerate(("low", "high")):
            pre, post, after = [w[phase][side] for phase in ("pre", "post", "after")]
            lp_tokens, ordinary_tokens = [exit0, exit1], list(end["principal"])
            for i in (0, 1):
                early = pre[i] * qty // GROWTH
                gross = post[i] * qty // GROWTH
                retained = gross - gross * w["share"] // MICRO
                lp_tokens[i] += (early * GROWTH // qty + retained * GROWTH // qty) * qty // GROWTH
                ordinary_tokens[i] += (pre[i] + post[i] + after[i]) * qty // GROWTH
            row = dict(
                date=w["date"],
                capital=capital,
                ordinary=marked(ordinary_tokens, end["sqrt"]),
                protected=marked(lp_tokens, end["sqrt"]),
                ordinaryCloseTokens=ordinary_tokens,
                insuredCloseTokens=lp_tokens,
                openingPaidTokens=w["openPaid"],
            )
            source = offer["outcomes"]["commonDate"][label]
            for result, saved in (
                (capital, offer["openingCapitalUSDC"]),
                (row["ordinary"], source["ordinary"]),
                (row["protected"], source["protected"]),
                (cash_wealth(row, INHERITED), source["cash"]),
            ):
                assert abs(result - F(saved)) <= F(1, 2 * 10**9)
            assert cash_wealth(row, 0) == row["ordinary"] and cash_wealth(row, 1) == capital
            rows[label].append(row)
    return rows


def fit(rows, require_mean):
    """Intersect the linear wealth constraints over [0,1], retaining both lower and upper bounds."""
    worst = min(r["protected"] for r in rows)
    constraints = [(r["date"], r["ordinary"], r["capital"], worst) for r in rows]
    if require_mean:
        avg = lambda key: mean(r[key] for r in rows)
        constraints.append(("mean", avg("ordinary"), avg("capital"), avg("protected")))
    lo, hi, lower, upper = F(0), F(1), "0%", "100%"
    for name, initial, terminal, target in constraints:
        slope = terminal - initial
        if slope > 0 and (target - initial) / slope > lo:
            lo, lower = (target - initial) / slope, name
        elif slope < 0 and (target - initial) / slope < hi:
            hi, upper = (target - initial) / slope, name
        elif slope == 0 and initial < target:
            return None
    if lo > hi:
        return None
    # Both endpoints must really meet *every* inequality, including negative-slope weeks.
    for x in (lo, hi):
        assert all(
            initial + x * (terminal - initial) >= target for _, initial, terminal, target in constraints
        )
    return dict(low=lo, high=hi, bindingLow=lower, bindingHigh=upper)


def ceil(x):
    return -(-x.numerator // x.denominator)


def display(x, places=9):
    with localcontext() as c:
        c.prec = 85
        return f"{Decimal(x.numerator) / Decimal(x.denominator):.{places}f}"


def limits(interval):
    if interval is None:
        return None
    a, b = interval["low"], interval["high"]
    first, last = ceil(a * 10000), b * 10000 // 1
    return dict(
        lowExact=str(a),
        highExact=str(b),
        lowPercent=display(a * 100),
        highPercent=display(b * 100),
        wholeBasisPoints=[first, last] if first <= last else None,
        bindingLow=interval["bindingLow"],
        bindingHigh=interval["bindingHigh"],
    )


def point(rows, cash):
    protected = [r["protected"] for r in rows]
    control = [cash_wealth(r, cash) for r in rows]
    m, w = mean(protected) - mean(control), min(protected) - min(control)

    def worst_dates(values):
        return [r["date"] for r, v in zip(rows, values) if v == min(values)]

    return dict(
        fraction=str(cash),
        USDCper1000=display(1000 * cash),
        meanCashRange=display(mean(control)),
        worstCashRange=display(min(control)),
        worstCashRangeWeeks=worst_dates(control),
        meanInsured=display(mean(protected)),
        worstInsured=display(min(protected)),
        worstInsuredWeeks=worst_dates(protected),
        insuredMinusCashMean=display(m),
        insuredMinusCashWorst=display(w),
        cashClearsBoth=m <= 0 and w <= 0,
        purchaserOfWorstImprovement=("insured" if w > 0 and m < 0 else "cash" if w < 0 and m > 0 else None),
        meanSacrificedPerUSDCOfWorstImprovement=display(abs(m / w)) if m * w < 0 else None,
    )


def intersection(intervals):
    if any(x is None for x in intervals):
        return None
    a = max(x["low"] for x in intervals)
    b = min(x["high"] for x in intervals)
    return None if a > b else dict(low=a, high=b, bindingLow="intersection", bindingHigh="intersection")


def study():
    rows = observations()
    calibration = fit(rows["low"][:4], False)
    rounded = F(ceil(calibration["low"] * 10000), 10000) if calibration else None
    valid = calibration is not None and calibration["low"] <= rounded <= calibration["high"]
    selected = rounded if valid else INHERITED
    samples = {}
    raw = {}
    for group, dates in (("first4", slice(4)), ("last4Forward", slice(4, 8)), ("all8", slice(8))):
        samples[group] = {}
        raw[group] = {}
        for label, items in rows.items():
            window = items[dates]
            interval = raw[group][label] = fit(window, True)
            samples[group][label] = dict(
                dates=[r["date"] for r in window],
                constantSharesClearingMeanAndWorst=limits(interval),
                selected=point(window, selected),
                ordinary=point(window, F(0)),
                inherited=point(window, INHERITED),
                allCash=point(window, ONE),
            )
            if interval is not None:
                first = ceil(interval["low"] * 10000)
                if F(first, 10000) <= interval["high"]:
                    at_limit = point(window, F(first, 10000))
                    assert at_limit["cashClearsBoth"]
                    samples[group][label]["firstWholeBasisPoint"] = at_limit
                    if first:
                        below = point(window, F(first - 1, 10000))
                        assert not below["cashClearsBoth"]
                        samples[group][label]["oneBasisPointLower"] = below
        samples[group]["bothFeeEndpoints"] = limits(intersection(list(raw[group].values())))
    return dict(
        trainingWorstOnly=limits(calibration),
        roundedIsFeasible=valid,
        selectedFraction=str(selected),
        inheritedFraction=str(INHERITED),
        selectedUSDCper1000=display(selected * 1000),
        samples=samples,
        constantSharesClearingEachHalfAtBothFeeEndpoints=limits(
            intersection(
                [raw[group][label] for group in ("first4", "last4Forward") for label in ("low", "high")]
            )
        ),
        weekly={
            k: [
                dict(
                    date=r["date"],
                    openingUSDC=display(r["capital"]),
                    ordinaryUSDC=display(r["ordinary"]),
                    insuredUSDC=display(r["protected"]),
                    inheritedUSDC=display(cash_wealth(r, INHERITED)),
                    openingPaidTokens=r["openingPaidTokens"],
                    ordinaryCloseTokens=r["ordinaryCloseTokens"],
                    insuredCloseTokens=r["insuredCloseTokens"],
                )
                for r in v
            ]
            for k, v in rows.items()
        },
    )


if __name__ == "__main__":
    print(json.dumps(study(), indent=2))
