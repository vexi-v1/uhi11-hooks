"""Evaluate the frozen 28-date writer strategies on their own and shared tail dates."""

import argparse
import gzip
import json
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
NOV = HERE.parents[1] / "rangecall-reserve/writer-buffer"
sys.path.insert(0, str(NOV))
import analyze as prior


def tail(group, k, best):
    """Enumerate all date sets allowed by uncertain fee attribution and deterministic ties."""
    sign = -1 if best else 1
    side = 1 if best else 0
    outcomes = {}
    for name in prior.S:

        def key(r, b, s=name):
            return sign * r["returnBp"][s][b], r["date"]

        possible = [
            r
            for r in group
            if sum(key(a, 1 - side) < key(r, side) for a in group if a is not r) < k
        ]
        sets = []
        for picked in combinations(possible, k):
            rest = [r for r in group if r not in picked]
            if max(key(r, side) for r in picked) < min(key(r, 1 - side) for r in rest):
                sets.append(picked)
        assert sets
        bounds = [
            mean(
                r["returnBp"][name][b]
                for r in sorted(group, key=lambda r, b=b: key(r, b))[:k]
            )
            for b in (0, 1)
        ]
        outcomes[name] = {
            "bp": bounds,
            "dateSets": [sorted(r["date"] for r in s) for s in sets],
        }
        if name == "plain":
            outcomes["pairedOnPlain"] = {
                pair: [
                    fn(mean(r["pairedBp"][pair][b] for r in subset) for subset in sets)
                    for b, fn in enumerate((min, max))
                ]
                for pair in group[0]["pairedBp"]
            }
    return outcomes


def summary(group, k):
    bounds = lambda key: {
        m: [mean(r[key][m][b] for r in group) for b in (0, 1)] for m in group[0][key]
    }
    output = {
        "meanBp": bounds("returnBp"),
        "meanPairedBp": bounds("pairedBp"),
        "meanPairedUSDC": {
            m: [
                mean(r["pairedBp"][m][b] * r["bidUSDC"] / 10000 for r in group)
                for b in (0, 1)
            ]
            for m in group[0]["pairedBp"]
        },
        "positiveNegativeFlatDays": {
            m: [
                sum(r["pairedBp"][m][0] > 0 for r in group),
                sum(r["pairedBp"][m][1] < 0 for r in group),
                sum(r["pairedBp"][m] == [0, 0] for r in group),
            ]
            for m in group[0]["pairedBp"]
        },
        "worst": tail(group, k, False),
        "best": tail(group, k, True),
    }

    worst = output["worst"]
    own_sets = [worst[name]["dateSets"] for name in prior.S]
    if len(own_sets[0]) == 1 and own_sets[0] == own_sets[1] == own_sets[2]:
        # Apply the November mean–worst preference only where its linear inputs
        # use each strategy's own, certified worst dates.
        thresholds = {}
        for control in ("plain", "buffer"):
            pair = "writer-" + control
            vals = zip(output["meanPairedBp"][pair], worst["pairedOnPlain"][pair])
            ends = [-m / (t - m) for m, t in vals if m < 0 < t]
            if len(ends) == 2:
                thresholds[control] = {
                    "sufficientAbove": max(ends),
                    "possibleAbove": min(ends),
                }
        if thresholds:
            output["meanWorstCrossovers"] = thresholds
    return output


def study(data):
    days = data["days"]
    assert (
        len(days) == 28
        and days[0]["date"] == "2026-10-08"
        and days[-1]["date"] == "2026-11-04"
    )
    swaps = sum(w["events"]["Swap"] for w in data["archive"]["windows"])
    assert (
        swaps == 15731
        and max(d["liquidity"] for d in days) * (2 * 887272 // 10 + 4) * swaps
        < prior.Q128
    )

    def calc(mode):
        rows = [prior.daily(r, mode == "keep") for r in days]
        for d, r in zip(days, rows):
            if not d["sold"]:
                assert (
                    d["swap"] is None
                    and d["cash"] == 0
                    and r["pairedBp"]["writer-plain"] == [0, 0]
                )
        return {
            "days": rows,
            "early": summary(rows[:14], 3),
            "late": summary(rows[14:], 3),
            "all": summary(rows, 6),
        }

    return {
        "outcomes": dict(Counter(d["outcome"] for d in days)),
        "eligibleUnsold": [r["date"] for r in days if r["eligible"] and not r["sold"]],
        "skips": [r["date"] for r in days if not r["eligible"]],
        "matched": calc("matched"),
        "keep": calc("keep"),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "observations", type=Path, nargs="?", default=HERE / "observations.json.gz"
    )
    path = p.parse_args().observations
    with (gzip.open if path.suffix == ".gz" else open)(path, "rt") as f:
        out = study(json.load(f))
    print(json.dumps(out, indent=2, default=lambda v: format(v, ".9f")))
