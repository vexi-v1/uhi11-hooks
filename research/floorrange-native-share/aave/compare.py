"""Replace the writer's 5% assumption with the observed USDC supply-index return."""

import argparse
import json
import runpy
from decimal import Decimal as D
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE.parent / "compare.py"))
RAY = 10**27
USDC = 10**6
YEAR = 365 * 86400


def carry(row):
    if not row["escrowUSDC"]:
        return {"date": row["date"], "annualEscrow": D(0), "idle": 0, "aaveLow": 0, "aaveHigh": 0}
    start, end = row["funding"], row["exit"]
    qty = row["escrowUSDC"]
    first, last = int(start["incomeRay"]), int(end["incomeRay"])
    seconds = end["timestamp"] - start["timestamp"]
    # Withdrawing an exact underlying amount burns aToken shares rounded up. At the
    # terminal index, a holder's balance is floor(total scaled shares * index / RAY).
    # The marginal difference depends on that wallet's other shares by at most one atom.
    burned = -(-qty * RAY // first)
    start_units = burned * first // RAY
    lower = burned * last // RAY - qty
    upper = -(-burned * last // RAY) - qty
    fractional = D(qty) * (D(last) / first - 1)
    assert 0 <= start_units - qty <= 1 and lower >= 0 and upper - lower in (0, 1)
    return {
        "date": row["date"],
        "seconds": seconds,
        "annualEscrow": D(qty) * seconds / (USDC * YEAR),
        "indexSimpleAPRPercent": (D(last) / first - 1) * YEAR * 100 / seconds,
        "idealUSDCAtoms": fractional,
        "withdrawBurnScaled": burned,
        "openingTokenRoundingAtoms": start_units - qty,
        "idle": 0,
        "aaveLow": lower,
        "aaveHigh": upper,
    }


def calculate(capture):
    obs = json.loads((HERE.parent / "observations.json").read_text())
    dates = [carry(x) for x in capture["dates"]]
    assert len(dates) == len(obs) == 28 and [x["date"] for x in obs] == [x["date"] for x in dates]
    original = [[BASE["term"](x, side) for x in obs] for side in (0, 1)]
    periods = {}
    for name, clip in [("first14", slice(0, 14)), ("last14", slice(14, 28)), ("all28", slice(None))]:
        rows = dates[clip]
        period = {}
        for key, hook_side, control_side in [
            ("lowFees", 0, 0),
            ("highFees", 1, 1),
            ("optimisticCrossedFees", 1, 0),
        ]:
            src = original[hook_side][clip]
            ctrl = original[control_side][clip]
            mean_gas = mean(r["gas"] for r in src)
            annual = sum(r["annualEscrow"] for r in rows) / len(rows)
            bounds = BASE["summary"](src, ctrl)
            lo, hi = bounds["lpPlainMaxPips"], bounds["lpCashMaxPips"]
            joint_cap = min(lo, hi) if lo is not None and hi is not None else None
            budget = (
                None if joint_cap is None else mean(r["split"](joint_cap)[0] - r["protection"] for r in src)
            )
            aave_high = mean(D(c["aaveHigh"]) / USDC for c in rows)
            after_carry = None if budget is None else budget - aave_high
            cases = {}
            for wallet in ("idle", "aaveLow", "aaveHigh"):
                for with_gas in (False, True):
                    updated = [
                        dict(r, carry=D(c[wallet]) / USDC, gas=(r["gas"] if with_gas else D(0)))
                        for r, c in zip(src, rows)
                    ]
                    out = BASE["summary"](updated, ctrl)
                    cases[wallet + ("WithGas" if with_gas else "ZeroGas")] = {
                        "meanCarryUSDC": out["carryMean"],
                        "meanGasUSDC": out["gasMean"],
                        "writerMinimumPips": out["writerMinimumPips"],
                        "writerTheoreticalPct": out["writerSharePctBeforeTokenRounding"],
                        "allowedPips": out["allowedPips"],
                        "writerNetAtDutch": out["atDutch"]["writerNet"],
                        "writerNetAtCap": out["atCap"]["writerNet"],
                        "writerNetAtHighestLP": None if joint_cap is None else out["atMaxLP"]["writerNet"],
                    }
            period[key] = {
                "lpPlainMaxPips": lo,
                "lpCashMaxPips": hi,
                "jointLPMaxPips": joint_cap,
                "budgetSharePips": joint_cap,
                "jointBudgetGasPlusCarryUSDC": budget if joint_cap is not None else None,
                "annualEscrowUSDC": annual,
                "referenceGasUSDC": mean_gas,
                "maximumGasAtAaveUSDC": after_carry if joint_cap is not None else None,
                "maximumGasFractionAtAave": after_carry / mean_gas if joint_cap is not None else None,
                "maximumAPRPercentAtZeroGas": 100 * budget / annual if joint_cap is not None else None,
                "maximumAPRPercentAtReferenceGas": 100 * (budget - mean_gas) / annual
                if joint_cap is not None
                else None,
                "cases": cases,
            }
        periods[name] = period
    return {"periods": periods, "days": dates}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("capture", nargs="?", type=Path, default=HERE / "indices.json")
    print(
        json.dumps(
            calculate(json.loads(p.parse_args().capture.read_text())),
            indent=2,
            default=lambda x: format(x, ".9f"),
        )
    )
