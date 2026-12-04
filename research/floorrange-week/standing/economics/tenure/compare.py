"""Price the pre-opening tenure decision over the same eight native LP opportunities."""

import gzip
import json
import runpy
from decimal import Decimal
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent


def load(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if raw.startswith(b"\x1f\x8b") else raw)


def evaluate(offers, signal, metric):
    assert len(offers) == len(signal) == 8
    held = {row["date"]: row["passesAtOpening"] for row in signal}
    dates = [w["date"] for w in offers]
    assert dates == [r["date"] for r in signal]
    first = {
        next((d for d in half if held[d]), None) for half in [dates[:4], dates[4:]]
    }
    classification = []
    for w, s in zip(offers, signal, strict=True):
        assert s["position"] == w["position"] and int(s["required"]) == int(w["lot"])
        short = w["shortfall"]
        classification.append(
            {
                "date": w["date"],
                "accept": held[w["date"]],
                "exercised": bool(w["signal"]),
                "heldToExit": short is None or short["block"] > w["exit"]["block"],
                "heldToExpiry": short is None,
            }
        )
        assert classification[-1]["heldToExpiry"] == s["retainedToCalendarExpiry"]

    def categories(endpoint):
        return {
            key: [
                r["date"] for r in classification if (r["accept"], r[endpoint]) == pair
            ]
            for key, pair in (
                ("truePositive", (True, True)),
                ("trueNegative", (False, False)),
                ("falsePositive", (True, False)),
                ("falseNegative", (False, True)),
            )
        }

    def arm(week, side, common):
        accepted = held[week["date"]]
        # A skipped native range stays in the ordinary pool through its scheduled week end.
        amounts = metric(
            week, side, common or not accepted, False, week["date"] in first
        )
        if not accepted:
            for key in ("writerNet", "writerBeforeCarryAndGas", "gas", "aave"):
                amounts[key] = Decimal(0)
            amounts["protected"] = amounts["ordinary"]
        return amounts

    def margins(rows, controls):
        return {
            key + label: fn([r["protected"] for r in rows])
            - fn([r[key] for r in controls])
            for key in ("ordinary", "cash")
            for label, fn in (("Mean", mean), ("Worst", min))
        }

    def group(subset):
        if not subset:
            return {"scheduled": 0}
        result = {
            "scheduled": len(subset),
            "accepted": sum(held[w["date"]] for w in subset),
        }
        for label, common in (("sameExit", False), ("commonDate", True)):
            low = [arm(w, 0, common) for w in subset]
            high = [arm(w, 1, common) for w in subset]
            data = {}
            for side, rows in (("low", low), ("high", high)):
                data[side] = {
                    "writerNet": mean(r["writerNet"] for r in rows),
                    "writerBeforeCarryAndGas": mean(
                        r["writerBeforeCarryAndGas"] for r in rows
                    ),
                    "gas": mean(r["gas"] for r in rows),
                    "aave": mean(r["aave"] for r in rows),
                    "lp": margins(rows, rows),
                }
            adverse = margins(low, high)
            data["adverseLPMargins"] = adverse
            data["jointUnderAdverseBounds"] = (
                data["low"]["writerNet"] >= 0 and min(adverse.values()) >= 0
            )
            result[label] = data
        return result

    return {
        "rule": "Seven continuous prior days at the opening's required liquidity",
        "classifications": classification,
        "calendarExpiry": categories("heldToExpiry"),
        "nativeRelease": categories("heldToExit"),
        "approvalDates": sorted(d for d in first if d),
        "scheduled": {
            label: group(subset)
            for label, subset in (
                ("October", offers[:4]),
                ("November", offers[4:]),
                ("pooled", offers),
            )
        },
        "accepted": {
            label: group([w for w in subset if held[w["date"]]])
            for label, subset in (
                ("October", offers[:4]),
                ("November", offers[4:]),
                ("pooled", offers),
            )
        },
    }


if __name__ == "__main__":
    study = evaluate(
        load(HERE.parent / "observations.json.gz")["weeks"],
        load(HERE / "selection.json")["weeks"],
        runpy.run_path(str(HERE.parent / "compare.py"))["metric"],
    )
    print(
        json.dumps(
            study,
            default=lambda x: format(x.quantize(Decimal(".000000001")), "f"),
            indent=2,
        )
    )
