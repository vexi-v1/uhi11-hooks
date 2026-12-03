"""Compare writer exits on the existing 14 Ethereum terms using pinned local receipts and block marks."""
import json
from pathlib import Path
from statistics import mean

from price_gas import transaction_cost
from replay import affordable_gas

HERE = Path(__file__).resolve().parent


def main():
    rows = json.loads((HERE / "results.json").read_text())["daily"]
    days = json.loads((HERE / "gas-marks.json").read_text())["daily"]
    original = json.loads((HERE / "local-writer-gas.json").read_text())
    current = json.loads((HERE / "atomic-writer-gas.json").read_text())
    if [r["day"] for r in rows] != [d["day"] for d in days]:
        raise ValueError("Market and gas sample dates must match")
    headroom = [affordable_gas(rows, key)[1] for key in ("fees_low_bp", "fees_high_bp")]
    samples = {}
    for i, day in enumerate(days):
        path = "full_exercise" if day["exercised"] else "no_exercise"
        closes = current["closes"][path]
        settle, claim = [r["gas_used"] for r in closes["separate"]]
        atomic = closes["combined"]["gas_used"]
        tip = "block-median"

        def cost(key, units):
            return transaction_cost(day[key], units, tip)

        setup = cost("funding", current["guarded_funding"]["gas_used"])
        previous_setup = cost("funding", original["guarded_funding"]["gas_used"])
        if i == 0:
            setup += cost("approval", current["approval"]["gas_used"])
            previous_setup += cost("approval", original["approval"]["gas_used"])
        bills = {
            "Original separate tx, exit+1/+2": previous_setup + cost("settlement", original[path + "_settlement"]["gas_used"])
                + cost("claim", original[path + "_claim"]["gas_used"]),
            "Current separate tx, exit+1/+2": setup + cost("settlement", settle) + cost("claim", claim),
            "Current separate tx, both at exit+1": setup + cost("settlement", settle + claim),
            "Combined tx at exit+1": setup + cost("settlement", atomic),
            "Current separate tx, both at exit+2": setup + cost("claim", settle + claim),
            "Combined tx at exit+2": setup + cost("claim", atomic),
            "Third party settles, writer claims at exit+2": setup + cost("claim", claim),
        }
        for label, bill in bills.items():
            samples.setdefault(label, []).append(bill)
    print("Scenario | mean writer gas cost (USDC) | optimal net dollars/term, low .. high")
    for label, charges in samples.items():
        avg = mean(charges)
        print(f"{label} | {avg:.5f} | {headroom[0]-avg:+.5f} .. {headroom[1]-avg:+.5f}")


if __name__ == "__main__":
    main()
