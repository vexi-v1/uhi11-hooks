"""Summary statistics of PREREG.json `report` (standard library only)."""
from decimal import Decimal

SERIES = ("premiumA_USDG", "premiumB_USDG", "holderA_USDG", "holderB_USDG", "writerA_vsPlain_USDG",
          "writerB_vsPlain_USDG", "holderA_bp", "holderB_bp", "writerA_vsPlain_bp", "writerB_vsPlain_bp")


def r6(x):
    return str(round(Decimal(x), 6))


def describe(days, xs):
    """Mean, median, and the share of the mean from the single largest day (largest |x|)."""
    xs = [Decimal(x) for x in xs]
    if not xs:
        return dict(n=0)
    n = len(xs)
    s = sorted(xs)
    med = s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2
    i = max(range(n), key=lambda k: (abs(xs[k]), -k))
    total = sum(xs)
    rest = total - xs[i]
    return dict(n=n, mean=r6(total / n), median=r6(med), sum=r6(total), min=r6(s[0]), max=r6(s[-1]),
                largestDay=days[i], largestDayValue=r6(xs[i]),
                largestDayShareOfMean=r6(xs[i] / total) if total else None,
                meanWithoutLargestDay=r6(rest / (n - 1)) if n > 1 else None)


def summarize(rows):
    for r in rows:
        r.setdefault("premiumA_USDG", r6(Decimal(r["premiumA"]) / 10**6))
        r.setdefault("premiumB_USDG", r6(Decimal(r["premiumB"]) / 10**6))
    counts = {}
    for r in rows:
        counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1
    res = dict(days=len(rows), firstDay=min((r["day"] for r in rows), default=None),
               lastDay=max((r["day"] for r in rows), default=None), outcomes=counts,
               outcomeDays={k: sorted(r["day"] for r in rows if r["outcome"] == k) for k in counts},
               floorMatteredDays=sorted(r["day"] for r in rows if r["floorMattered"]),
               floorMatteredCount=sum(1 for r in rows if r["floorMattered"]),
               lensQuoteEqualsExecutionOnEveryCheckedDay=all(r["lensQuoteEqualsExecution"] is not False for r in rows),
               lensCheckedDays=sum(1 for r in rows if r["lensQuoteEqualsExecution"] is not None),
               lifecycleConservationHoldsEveryDay=all(r["lifecycleConservationHolds"] for r in rows),
               everyLocalTickEqualsRealEveryDay=all(r["everyLocalTickEqualsReal"] for r in rows))
    for name, subset in (("allDays", rows), ("soldDays", [r for r in rows if r["sold"]])):
        subset = sorted(subset, key=lambda r: r["day"])
        res[name] = {k: describe([r["day"] for r in subset], [r[k] for r in subset]) for k in SERIES}
        res[name]["holderAMinusB_USDG"] = describe([r["day"] for r in subset],
                                                   [Decimal(r["holderA_USDG"]) - Decimal(r["holderB_USDG"]) for r in subset])
    res["note"] = ("holder = value at the 23:59 mark of what the right delivered minus the premium (PREREG holderRule); "
                   "writer = writer vs a plain LP at identical ticks (writer A also vs the held floor), at the 23:59 mark "
                   "after expiry; bp of the range lot's value at the opening price. 'allDays' counts no-sale days with "
                   "holder 0 and the writer's actual result versus the plain LP (0). largestDayShareOfMean = value of the "
                   "day with the largest |value| / sum over the days.")
    return res
