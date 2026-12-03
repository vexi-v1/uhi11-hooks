"""Compare five precommitted FloorRange notionals using observed ordinary LP capacity."""

import json
import runpy
from decimal import Decimal as D
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
X = runpy.run_path(str(BASE / "capture.py"))
N, C = X["N"], X["C"]
A = runpy.run_path(str(BASE / "aave/compare.py"))
B = A["BASE"]
SIZES = [500, 1000, 2500, 5000, 10000]
MICRO, Q96 = 10**6, 2**96
FEE_BOUNDS = {"lowFees": (0, 0), "highFees": (1, 1), "optimisticCrossedFees": (1, 0)}
WINDOWS = {"first14": (0, 14, 3), "last14": (14, 28, 3), "all28": (0, 28, 6)}


def build(notional, d, old, hist, index):
    eligible = sorted(
        (t for t in d["terms"] if t["valueUsdcAtoms"] >= notional * MICRO),
        key=lambda t: (-t["valueUsdcAtoms"], t["ticks"]),
    )
    capacity = max((t["valueUsdcAtoms"] for t in d["terms"]), default=0)
    row = {"date": d["date"], "eligible": bool(eligible), "maximumCapacityAtoms": capacity}
    if not eligible:
        return {
            **row,
            "observation": {"date": d["date"], "selected": None},
            "carry": A["carry"]({"date": d["date"], "escrowUSDC": 0}),
        }
    t = eligible[0]
    (pid,) = t["positions"]
    # All qualifying sizes in this history use the same winning range as the archived fee observation.
    # Fail closed for any future dataset with new range, changed funding/exit, or different shortfall.
    assert pid == hist["position"] == old["selected"]["position"] and t["ticks"] == old["selected"]["range"]
    assert t["floorGuard"] and old["openingChoice"] == t["ticks"]
    units = int(t["positions"][pid])
    assert int(hist["unitsAtFundingParent"]) >= units
    root = int(old["openingSqrt"])
    lo, hi = map(N["sqrt_tick"], t["ticks"])

    def value(liq):
        usdc, weth = N["balances"](root, lo, hi, liq)
        return usdc + weth * Q96**2 // root**2

    assert value(units) == capacity == t["valueUsdcAtoms"]
    left, right = 1, units
    while left < right:
        mid = (left + right) // 2
        if value(mid) >= notional * MICRO:
            right = mid
        else:
            left = mid + 1
    lot = left
    assert value(lot - 1) < notional * MICRO <= value(lot)
    short = next((h for h, _, amount, _ in hist["newMinimaThroughExit"] if int(amount) < lot), None)
    assert short == (old["firstShortfall"]["height"] if old["firstShortfall"] else None)
    selected = {**old["selected"], "lot": str(lot), "escrowAtoms": N["escrow"](lot, lo, hi)}
    opening = N["balances"](root, lo, hi, lot)
    deposit = N["balances"](root, lo, hi, lot, True)
    exit_root = min(hi, max(lo, int(old["exitSqrt"])))
    terminal = list(N["balances"](exit_root, lo, hi, lot))
    payout = terminal[1] * int(t["floorX96"]) // Q96 if old["exercise"] else 0
    o = {**old, "selected": selected, "closingPrincipalRaw": terminal, "floorPayoutAtoms": payout}
    assert (
        index["funding"]["hash"] == o["funding"][1]
        and index["exit"]["hash"] == (o["closingMark"] if o["exercise"] else o["closeGas"])[1]
    )
    escrow = selected["escrowAtoms"]
    assert all(min(index[k]["physicalUSDC"], index[k]["virtualUSDC"]) >= escrow for k in ("funding", "exit"))
    if notional == 1000:
        assert o == old and index["escrowUSDC"] == escrow
    return {
        **row,
        "position": pid,
        "ticks": t["ticks"],
        "continuousUnits": str(units),
        "lotUnits": str(lot),
        "depositUSDC6": deposit[0],
        "depositWETH18": str(deposit[1]),
        "withdrawReaddDust": [a - b for a, b in zip(deposit, opening)],
        "escrowUSDC6": escrow,
        "floorPayoutUSDC6": payout,
        "exercise": old["exercise"],
        "firstShortfall": short,
        "observation": o,
        "carry": A["carry"]({**index, "escrowUSDC": escrow}),
    }


def summarize(rows, notional, k):
    funded = [r for r in rows if r["eligible"]]
    if not funded:
        return {"dates": len(rows), "funded": 0, "status": "no funded observation", "feeBounds": {}}
    assert 1 <= k <= len(rows)
    # The existing observations meter approval in the funding-parent block of each half's first eligible day.
    # Check that removing unavailable and non-common dates hasn't moved either approval to a new date.
    for half in [lambda x: x < "2026-11-19", lambda x: x >= "2026-11-19"]:
        part = [r for r in funded if half(r["date"])]
        if part:
            assert part[0]["observation"]["approvalGas"] and all(
                not r["observation"]["approvalGas"] for r in part[1:]
            )
    by = [[B["term"](r["observation"], side, notional) for r in rows] for side in (0, 1)]
    cases = {}
    for bound, (covered, control) in FEE_BOUNDS.items():
        src = by[covered]
        ctrl = by[control]
        endpoint = {}
        for rounding in ("aaveLow", "aaveHigh"):
            for with_gas in (True, False):
                calc = [
                    {**t, "carry": D(r["carry"][rounding]) / MICRO, "gas": t["gas"] if with_gas else D(0)}
                    for t, r in zip(src, rows)
                ]
                out = B["summary"](calc, ctrl, k)
                lp = out["lpPlainMaxPips"], out["lpCashMaxPips"]
                cap = min(lp) if None not in lp else None
                max_gas = (
                    None
                    if cap is None
                    else mean(t["split"](cap)[0] - t["protection"] - t["carry"] for t in calc)
                )
                entry = {
                    "lpPlainMaxPips": lp[0],
                    "lpCashMaxPips": lp[1],
                    "writerMinimumPips": out["writerMinimumPips"],
                    "beforeRoundingWriterPct": out["writerSharePctBeforeTokenRounding"],
                    "allowedPips": out["allowedPips"],
                    "writerAtDutch": out["atDutch"]["writerNet"],
                    "writerAt50": out["atCap"]["writerNet"],
                    "lpAtDutchMinusCashTail": out["atDutch"]["gapCash"],
                    "lpAtDutchMinusPlainTail": out["atDutch"]["gapPlain"],
                    "meanPostFee": out["postFeeMean"],
                    "meanProtection": out["protectionMean"],
                    "meanGas": out["gasMean"],
                    "meanCarry": out["carryMean"],
                    "maxMeanGasAfterAaveUSDC": max_gas,
                }
                endpoint[rounding + ("WithGas" if with_gas else "ZeroGas")] = entry
        cases[bound] = endpoint
    return {
        "dates": len(rows),
        "funded": len(funded),
        "exercised": sum(r["exercise"] for r in funded),
        "tail": k,
        "feeBounds": cases,
    }


def norm(obj):
    return json.loads(json.dumps(obj, default=lambda x: format(x, ".9f")))


def result():
    census = C["read"](BASE.parent / "floorrange-existing-ranges/results.json")
    hist = C["read"](HERE / "history.json")
    assert hist["historySha256"] == census["historySha256"]
    obs = C["read"](BASE / "observations.json")
    indices = C["read"](BASE / "aave/indices.json")["dates"]
    prior = C["read"](BASE / "aave/results.json")
    assert [r["date"] for r in obs] == [r["date"] for r in census["days"]] == [r["date"] for r in indices]
    cases = {
        n: [
            build(n, day, o, hist["dates"].get(day["date"]), i)
            for day, o, i in zip(census["days"], obs, indices, strict=True)
        ]
        for n in SIZES
    }
    sets = {n: {r["date"] for r in cases[n] if r["eligible"]} for n in SIZES}
    report = {
        "calendar": {},
        "commonVersus1000": {},
        "allFiveCommonDates": sorted(set.intersection(*sets.values())),
        "daily": {},
    }
    for n, series in cases.items():
        schedule = report["calendar"][n] = {}
        common = report["commonVersus1000"][n] = {}
        common_days = sets[n] & sets[1000]
        for window, (a, b, count) in WINDOWS.items():
            schedule[window] = summarize(series[a:b], n, count)
            if n == 1000:
                for bounds, details in schedule[window]["feeBounds"].items():
                    ref = prior["periods"][window][bounds]
                    for case, raw in details.items():
                        old = ref["cases"][case]
                        new = norm(raw)
                        assert [new["lpPlainMaxPips"], new["lpCashMaxPips"]] == [
                            ref["lpPlainMaxPips"],
                            ref["lpCashMaxPips"],
                        ]
                        for here, there in [
                            ("writerMinimumPips", "writerMinimumPips"),
                            ("allowedPips", "allowedPips"),
                            ("writerAtDutch", "writerNetAtDutch"),
                            ("writerAt50", "writerNetAtCap"),
                            ("meanCarry", "meanCarryUSDC"),
                            ("meanGas", "meanGasUSDC"),
                            ("beforeRoundingWriterPct", "writerTheoreticalPct"),
                        ]:
                            assert new[here] == old[there], (window, bounds, case, here)
            common[window] = {}
            for key, size in [("case", n), ("control", 1000)]:
                sub = [r for r in cases[size][a:b] if r["date"] in common_days]
                common[window][key] = summarize(sub, size, min(len(sub), count))
        report["daily"][n] = []
        for r in series:
            row = {k: v for k, v in r.items() if k not in ("observation", "carry")}
            if r["eligible"]:
                row.update(
                    carryAtoms=[r["carry"]["aaveLow"], r["carry"]["aaveHigh"]],
                    escrowSeconds=r["carry"]["seconds"],
                )
                row["gasUSDC"] = B["term"](r["observation"], 0, n)["gas"]
            report["daily"][n].append(row)
    return norm(report)


if __name__ == "__main__":
    print(json.dumps(result(), indent=2))
