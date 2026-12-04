"""Can both parties prefer the original sampled asks under independent mean / tail scores?"""

import argparse
import gzip
import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
BUYER = HERE.parent
WRITER = BUYER.parent / "rangecall-reserve/writer-buffer"
BP = 10000
FIT = "2026-11-15"
EPS = 2e-9  # The writer source serializes estimates to 9 decimal places in bp.


def read(path):
    with (gzip.open if path.suffix == ".gz" else open)(path, "rt") as stream:
        return json.load(stream)


def load():
    def run(path, *args):
        return json.loads(
            subprocess.check_output([sys.executable, str(path), *args], text=True)
        )

    buyer = run(BUYER / "study.py", "--json")
    writer = run(WRITER / "analyze.py")
    caps = read(WRITER / "observations.json.gz")["days"]
    bids = read(BUYER / "quotes.json")
    rows = []
    for person, offers in zip(buyer, bids, strict=True):
        date = person["date"]
        i = next(i for i, d in enumerate(caps) if d["date"] == date)
        cap = caps[i]
        assert date != FIT and offers["bid"]["date"] == date
        assert all(
            offers["bid"][k] == cap["bid"][k] for k in ("block", "hash", "timestamp")
        )
        assert (
            int(Decimal(person["premiumUSDC"]["20"]) * 10**6)
            == cap["cash"]
            == cap["swap"]["exactOutUSDC6"]
            == offers["bid"]["orders"]["capped"]["amount"]
        )
        a = writer["matched"]["daily"][i]
        b = writer["keep"]["daily"][i]
        assert a["date"] == b["date"] == date
        assert (
            abs(
                float(person["writerUSDC"]["20"])
                - float(a["pairedBp"]["writer-plain"][0]) * float(a["bidUSDC"]) / BP
            )
            < 1e-8
        )
        rows.append(
            {
                "date": date,
                "budget": float(person["openingBudgetUSDC"]),
                "premium": cap["cash"] / 1e6,
                "year": (offers["late"]["timestamp"] - offers["bid"]["timestamp"])
                / (365 * 86400),
                "buyer": {k: float(v) for k, v in person["overrunBps"].items()},
                "bidGasBp": float(person["bidGasBps"]),
                "matched": a,
                "keep": b,
            }
        )
    assert (
        len(rows) == 27
        and rows[12]["date"] == "2026-11-18"
        and rows[13]["date"] == "2026-11-19"
    )
    return rows


class Buyer:
    def __init__(self, group, k, alternative, stress):
        self.alt = alternative
        self.k = k
        self.overruns = []
        self.right = []
        self.fx = []
        for r in group:
            self.fx.append(BP / r["budget"])
            carried = r["year"] * 0.05 if "carry" in stress else 0
            spending = {"wait": 0, "capped": r["premium"], "early": r["budget"]}
            self.overruns.append(
                r["buyer"][alternative] + self.fx[-1] * spending[alternative] * carried
            )
            self.right.append(
                r["buyer"]["right20"]
                + self.fx[-1] * r["premium"] * carried
                + (r["bidGasBp"] if "gas" in stress else 0)
            )
        self.mean_alt = mean(self.overruns)
        self.tail_alt = mean(sorted(self.overruns)[-k:])

    def lines(self, cost=0):
        total = [r + cost * f for r, f in zip(self.right, self.fx)]
        return self.mean_alt - mean(total), self.tail_alt - mean(
            sorted(total)[-self.k :]
        )


class Writer:
    def __init__(self, group, k, alt, horizon, high=False):
        self.alt = alt
        self.k = k
        # The control receives no extra charge. Its worst set is stable across all fee bounds.
        self.fx = []
        self.shared = []
        self.weighted = []
        i = int(high)
        daily = [r[horizon] for r in group]
        vals = lambda r: tuple(map(float, r["returnBp"][alt]))
        ranked = sorted(
            range(len(daily)), key=lambda j: (vals(daily[j])[0], daily[j]["date"])
        )
        worst = ranked[:k]
        assert max(vals(daily[j])[1] + EPS for j in worst) < min(
            vals(daily[j])[0] - EPS for j in ranked[k:]
        )
        self.control_tail = sum(vals(daily[j])[1 - i] for j in worst)
        for j, r in enumerate(daily):
            self.fx.append(BP / float(r["bidUSDC"]))
            delta = float(r["pairedBp"]["writer-" + alt][i])
            self.shared.append(delta)
            # For any hypothetical writer tail S, dates in both tails cancel
            # common fees. Minimize over ALL choices of S at each trial charge.
            self.weighted.append(
                delta + vals(r)[1 - i]
                if j in worst
                else float(r["returnBp"]["writer"][i])
            )
        self.slack = EPS if high else -EPS

    def lines(self, cost=0):
        avg = mean(d - cost * f for d, f in zip(self.shared, self.fx))
        best_k = sorted(v - cost * f for v, f in zip(self.weighted, self.fx))[: self.k]
        return avg + self.slack, (sum(best_k) - self.control_tail) / self.k + self.slack


def domain(lines):
    a, b = 0.0, 1.0
    for m, t in lines:
        if max(m, t) <= 0:
            return None
        if m <= 0:
            a = max(a, -m / (t - m))
        if t <= 0:
            b = min(b, m / (m - t))
    if a >= b:
        return None
    return {
        "low": a,
        "high": b,
        "includeLow": a == 0 and all(m > 0 for m, _ in lines),
        "includeHigh": b == 1 and all(t > 0 for _, t in lines),
    }


def margin(policies, w, cost):
    return min((1 - w) * m + w * t for m, t in (p.lines(cost) for p in policies))


def room(policies, w):
    # Signed break-even overhead. Negative values require a subsidy before other costs.
    low, high = -1.0, 1.0
    while margin(policies, w, low) <= 0:
        low *= 2
    while margin(policies, w, high) > 0:
        high *= 2
    while high - low > 1e-7:
        mid = (low + high) / 2
        if margin(policies, w, mid) > 0:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def best_room(policies):
    """Most uniform dollar overhead sustainable for any one fixed risk weight."""
    low, high = -1.0, 1.0

    def interval(cost):
        return domain([p.lines(cost) for p in policies])

    while interval(low) is None:
        low *= 2
    while interval(high) is not None:
        high *= 2
    while high - low > 1e-7:
        mid = (low + high) / 2
        if interval(mid) is None:
            high = mid
        else:
            low = mid
    witness = interval(low)
    return {
        "USD": (low + high) / 2,
        "riskWeight": (witness["high"] + witness["low"]) / 2,
    }


def result(rows):
    windows = {
        "early": [(rows[:13], 3)],
        "late": [(rows[13:], 3)],
        "pooled": [(rows, 6)],
        "both": [(rows[:13], 3), (rows[13:], 3)],
    }
    report = {}
    for name, groups in windows.items():
        buyers = {}
        writers = {}
        for stress in ("gross", "carry", "gas", "gas+carry"):
            for controls, alts in (
                ("restricted", ("wait", "capped")),
                ("financed", ("wait", "capped", "early")),
            ):
                ps = [Buyer(g, k, a, stress) for g, k in groups for a in alts]
                metrics = {"weights": domain([p.lines() for p in ps])}
                if stress == "gross" or name in ("both", "late"):
                    metrics["USD"] = {str(w): room(ps, w) for w in (0, 0.5, 0.9, 1)}
                if name == "both" and stress in ("gross", "gas+carry"):
                    metrics["bestUniformUSD"] = best_room(ps)
                buyers[stress + " " + controls] = metrics
        for horizon in ("matched", "keep"):
            p = [
                Writer(g, k, a, horizon) for g, k in groups for a in ("plain", "buffer")
            ]
            hi = [
                Writer(g, k, a, horizon, True)
                for g, k in groups
                for a in ("plain", "buffer")
            ]
            writers[horizon] = {
                "weightsGuaranteed": domain([i.lines() for i in p]),
                "weightsPossible": domain([i.lines() for i in hi]),
                "USD": {str(w): [room(p, w), room(hi, w)] for w in (0, 0.5, 0.9, 1)},
            }
        report[name] = {"buyers": buyers, "writers": writers}
        if len(groups) == 1:
            g, k = groups[0]
            report[name]["grossMeanTailBp"] = {
                "buyer": {
                    a: Buyer(g, k, a, "gross").lines()
                    for a in ("wait", "capped", "early")
                },
                "writer": {
                    a: [Writer(g, k, a, "matched", v).lines() for v in (False, True)]
                    for a in ("plain", "buffer")
                },
            }
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.parse_args()
    print(json.dumps(result(load()), indent=2, allow_nan=False))
