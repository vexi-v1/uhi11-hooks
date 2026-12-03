#!/usr/bin/env python3
"""Compare checked Foundry scenario paths in quote tokens (base = currency0)."""

import argparse
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


def trial(profile, contract, test):
    signature = test + "()"
    result = subprocess.run(
        ["forge", "test", "--offline", "--match-contract", f"^{contract}$",
         "--match-test", rf"^{test}\(\)$", "--json", "-vv"],
        cwd=ROOT, env={**os.environ, "FOUNDRY_PROFILE": profile},
        text=True, capture_output=True,
    )
    if result.returncode:
        raise ValueError(f"{contract}.{test} failed. Run FOUNDRY_PROFILE={profile} "
                         f"forge test --match-contract '^{contract}$' -vv in {ROOT}.\n"
                         + result.stderr.strip())
    suites = json.loads(result.stdout)
    if len(suites) != 1 or not next(iter(suites)).endswith(":" + contract):
        raise ValueError(f"expected exactly one {contract} test suite")
    tests = next(iter(suites.values()))["test_results"]
    if set(tests) != {signature} or tests[signature]["status"] != "Success":
        raise ValueError(f"expected exactly one passing {contract}.{signature}")
    return tests[signature]["decoded_logs"]


def table(logs, first_columns, expected_ids):
    """Read one logged Markdown table and validate every row before using it."""
    lines = [[cell.strip() for cell in line.strip("|").split("|")]
             for line in logs if line.startswith("|") and line.endswith("|")]
    starts = [i for i, cells in enumerate(lines) if cells[:2] == first_columns]
    if len(starts) != 1:
        raise ValueError(f"expected one table starting with {first_columns}")
    start = starts[0]
    columns = lines[start]
    rows = {}
    for cells in lines[start + 1:]:
        if cells[0] in ("Ending", "row"):
            break
        if cells[0] == "---":
            continue
        row_id = cells[0].split()[0]
        if row_id in rows or len(cells) != len(columns):
            raise ValueError(f"duplicate or malformed {first_columns} row {row_id}")
        rows[row_id] = dict(zip(columns, cells))
    if set(rows) != set(expected_ids):
        raise ValueError(f"{first_columns}: expected {expected_ids}, got {list(rows)}")
    return rows


def zero_weight(first, second):
    """Weight of the second path that makes (1-w)*first + w*second zero."""
    if first == second == 0:
        return "all weights"
    if first * second > 0:
        return "no crossing in [0, 1]"
    return f"{first / (first - second):.4%}"


def report_range(logs):
    rows = table(logs, ["row", "path"], [str(i) for i in range(1, 9)])
    expired, exercised = rows["1"], rows["2"]
    if (expired["status"], exercised["status"]) != ("Expired", "Exercised"):
        raise ValueError("RangeCall rows 1 and 2 must be expiry and exercise")
    premium = Decimal(expired["premium"])
    if premium != Decimal(exercised["premium"]):
        raise ValueError("RangeCall paths use different auction premiums")
    print(f"RangeCall | Fixed auction premium {premium} quote")
    print("Seller vs a shadow LP with the same range, liquidity and closing time. "
          "Base is marked at each path's final pool price.")
    for row in (expired, exercised):
        print(f"  {row['row']} {row['status']} ({row['path']}): seller {row['LP with right']}, "
              f"plain {row['plain, same close']}, seller minus plain {row['LP minus plain']}, "
              f"holder net {row['holder net']} quote.")
    threshold = zero_weight(Decimal(expired["LP minus plain"]), Decimal(exercised["LP minus plain"]))
    print(f"  Exercise-path weight for zero mean seller-minus-plain value: {threshold}.")


def report_floor(logs, weight):
    ids = ["A", "B", "C1", "C2"]
    lp = table(logs, ["Ending", "LP+floor quote"], ids)
    uw = table(logs, ["Ending", "UW escrow back"], ids)
    fees = table(logs, ["Ending", "feesEarned0"], ids)
    info = [line for line in logs if line.startswith("FloorRange scenario,")]
    if len(info) != 1:
        raise ValueError("expected one FloorRange fee split and valuation header")
    print(f"\n{info[0]}")
    print("Floor LP vs an equal deposit in the same range of a plain pool. "
          "The auction fill sets the underwriter's share of swap fees. "
          "Underwriter P&L values fees and returned assets at the ending price, less the initial escrow.")
    lp_deltas, uw_results = [], []
    for key in ("A", "B"):
        if not lp[key]["Ending"] == uw[key]["Ending"] == fees[key]["Ending"]:
            raise ValueError(f"FloorRange tables disagree on ending {key}")
        covered = Decimal(lp[key]["LP+floor value"])
        plain = Decimal(lp[key]["No-floor value"])
        lp_deltas.append(covered - plain)
        uw_results.append(Decimal(uw[key]["UW result at mark"]))
        print(f"  {lp[key]['Ending']}: floor LP {covered}, plain {plain}, "
              f"floor minus plain {covered - plain:+f}, underwriter P&L {uw_results[-1]:+f}, "
              f"underwriter fee share at mark {fees[key]['Fees paid, value at mark']} quote.")
    for label, (flat, down) in (("LP floor minus plain", lp_deltas), ("underwriter P&L", uw_results)):
        print(f"  Downside B weight for zero mean {label}: {zero_weight(flat, down)}.")
        if weight is not None:
            mean = (1 - weight) * flat + weight * down
            print(f"  At {weight:%} downside B weight, mean {label}: {mean:+.4f} quote.")


    # A fixed fractional claim on the same plain position keeps the pool and swaps identical.
    # Choose the investor's exposure once on the specified stress, then use it on every path.
    deposit_label = "Value deposited by the LP (at price 1): "
    deposits = [line[len(deposit_label):].split(";", 1)[0] for line in logs if line.startswith(deposit_label)]
    if len(deposits) != 1:
        raise ValueError("expected one opening deposit for the cash allocation comparison")
    opening = Decimal(deposits[0])
    floor_stress = Decimal(lp["B"]["LP+floor value"])
    plain_stress = Decimal(lp["B"]["No-floor value"])
    if not plain_stress < floor_stress < opening:
        raise ValueError("a long-only cash allocation cannot match this stress payout")
    share = (opening - floor_stress) / (opening - plain_stress)
    print(f"  Alternative with equal starting capital: own {share:.2%} of the plain position "
          f"and keep {1 - share:.2%} in quote at zero interest. Match B, then hold weights fixed.")
    for row in lp.values():
        cash_mix = share * Decimal(row["No-floor value"]) + (1 - share) * opening
        advantage = Decimal(row["LP+floor value"]) - cash_mix
        print(f"    {row['Ending']}: mix {cash_mix:.4f}, covered minus mix {advantage:+.4f} quote.")


def probability(value):
    try:
        weight = Decimal(value)
    except InvalidOperation:
        raise argparse.ArgumentTypeError("enter a decimal probability from 0 to 1") from None
    if not weight.is_finite() or not 0 <= weight <= 1:
        raise argparse.ArgumentTypeError("enter a decimal probability from 0 to 1")
    return weight


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--downside-weight", type=probability, metavar="0..1",
                        help="illustrative weight of FloorRange path B, with the balance on A")
    args = parser.parse_args()
    range_logs = trial("rangecall", "RangeCallScenarioBase0Test", "test_I18_I9_scenarioTable")
    floor_logs = trial("floorrange", "ScenarioTest_Base0", "test_scenarioTable")
    report_range(range_logs)
    report_floor(floor_logs, args.downside_weight)
    print("\nEach sensitivity mixes only the two displayed paths. Weights are illustrative. "
          "Values and thresholds use the scenario logs' displayed precision and exclude gas and funding costs.")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, InvalidOperation, OSError, ValueError) as exc:
        sys.exit(f"Scenario comparison failed: {exc}")
