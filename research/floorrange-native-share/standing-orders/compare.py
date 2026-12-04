"""Offline comparison of the two customers' signed spot purchases with native FloorRange underwriting."""

import argparse
import json
import runpy
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).resolve().parent
RATES = runpy.run_path(str(HERE.parent / "aave/compare.py"))
BASE = RATES["BASE"]
METER, Q96, Q128 = [BASE[k] for k in ("METER", "Q96", "Q128")]
NATIVE = runpy.run_path(str(HERE.parents[1] / "floorrange-existing-ranges/replay.py"))


def budget(row, through, escrow, omit=None):
    # Apply each observed token debit/credit in log order. A negative running
    # balance measures the top-up required to preserve the remaining transfers.
    balances = {k: row["wallets"]["funding"][k] for k in ("usdc", "weth")}
    balances["usdc"] -= escrow
    low = balances.copy()
    first_short = {k: None for k in balances}
    selected = next(e for e in row["allFills"] if e["tx"] == row["selectedTx"])
    for e in row["events"]:
        if through == "fill" and (e["block"], e["transactionIndex"]) > (
            selected["block"],
            selected["transactionIndex"],
        ):
            break
        if e["tx"] == omit:
            continue
        k = e["asset"]
        balances[k] += e["after"] - e["before"]
        low[k] = min(low[k], balances[k])
        if balances[k] < 0 and first_short[k] is None:
            first_short[k] = [e["block"], e["index"], e["tx"]]
    return dict(
        unfundedEnd=balances,
        minimum=low,
        extraNeeded={k: max(0, -v) for k, v in low.items()},
        firstDeficit=first_short,
    )


def compare(r, o, a):
    here = r["anchors"]
    sel, share = o["selected"], o["fundingSharePips"]
    escrow, floor, lot = sel["escrowAtoms"], int(sel["floorX96"]), int(sel["lot"])
    lo, hi = [NATIVE["sqrt_tick"](t) for t in sel["range"]]
    max_base = NATIVE["balances"](hi, lo, hi, lot)[1]
    assert NATIVE["escrow"](lot, lo, hi) == escrow and NATIVE["floor_x96"](hi) == floor
    f = next(e for e in r["allFills"] if e["tx"] == r["selectedTx"])
    order = r["signedOrder"]
    signed_quote, min_base = int(order["sellAmount"]), int(order["buyAmount"])
    purchased = o["closingPrincipalRaw"][1] if o["exercise"] else 0
    paid = o["floorPayoutAtoms"]
    assert paid == purchased * floor // Q96 and purchased <= max_base
    assert all(r["owner"] != e["outerPayer"].lower() for e in r["allFills"])
    assert (
        here["funding"]["timestamp"] < f["timestamp"] < here["lpExit"]["timestamp"] < here["claim"]["timestamp"]
    )
    assert (
        r["filledUSDC"] == 0 and a["escrowUSDC"] == escrow and a["funding"]["hash"] == here["funding"]["hash"]
    )
    assert a["exit"]["hash"] == here["lpExit" if o["exercise"] else "claim"]["hash"]
    assert o["fundGas"][:2] == o["funding"] and o["closeGas"][1] == here["claim"]["hash"]
    assert o["approvalGas"] is None and o["firstShortfall"] is None and share == BASE["AUCTION"]

    def quote_mark(pair, sqrt):
        return (pair[0] + D(pair[1]) * Q96**2 / int(sqrt) ** 2) / 10**6

    def meter(b, units):
        wei = units * (b[2] + b[3])
        return dict(units=units, wei=wei, markedUSDC=quote_mark([0, wei], b[4]))

    path = "full_exercise" if o["exercise"] else "no_exercise"
    approval = meter(o["fundGas"], METER["approval"]["gas_used"])
    fund = meter(o["fundGas"], METER["guarded_funding"]["gas_used"])
    claim = meter(o["closeGas"], METER["closes"][path]["combined"]["gas_used"])
    gas = fund["markedUSDC"] + claim["markedUSDC"]
    claim_index = dict(**r["claimAave"], **here["claim"])
    costs = {}
    for label, end in [("originalLPExitOrExpiry", a["exit"]), ("actualClaimBlock", claim_index)]:
        c = RATES["carry"](dict(a, exit=end))
        costs[label] = {k: c[k] for k in ("seconds", "aaveLow", "aaveHigh")}
    term = BASE["term"](o, 0)
    # Both selected positions were present for the entire path, so the low/high
    # fee-growth endpoints coincide. Keep both assets in the original token units.
    assert o["postGrowthX128"][0] == o["postGrowthX128"][1]
    pre = list(map(int, o["preGrowthX128"]))
    post = list(map(int, o["postGrowthX128"][0]))
    prefees, postfees, plainfees = [
        [g * lot // Q128 for g in growth] for growth in (pre, post, [x + y for x, y in zip(pre, post)])
    ]
    writer = [x * share // 10**6 for x in postfees]
    retained = [
        (x * Q128 // lot + (y - w) * Q128 // lot) * lot // Q128 for x, y, w in zip(prefees, postfees, writer)
    ]
    plain_principal = o["closingPrincipalRaw"]
    protected_principal = [plain_principal[0] + paid, plain_principal[1] - purchased]

    def amounts(principal, fees):
        totals = [a + b for a, b in zip(principal, fees)]
        return dict(principal=principal, fees=fees, total=totals, markedUSDC=quote_mark(totals, o["exitSqrt"]))

    plain, protected = amounts(plain_principal, plainfees), amounts(protected_principal, retained)
    assert abs(plain["markedUSDC"] - term["plain"]) < D("1e-55")
    assert abs(protected["markedUSDC"] - term["split"](share)[1]) < D("1e-55")
    assert abs(gas - term["gas"]) < D("1e-55")
    spot_leg = quote_mark([-f["sold"], f["bought"]], o["closeGas"][4])
    fee_mark = quote_mark(writer, o["closeGas"][4])
    principal_net = quote_mark([-paid, purchased], o["closeGas"][4])
    idle_net = fee_mark + principal_net - gas
    carry = costs["actualClaimBlock"]
    net = [idle_net - D(carry[k]) / 10**6 for k in ("aaveHigh", "aaveLow")]
    wallet = r["wallets"]["funding"]
    (ordinary, both, replace) = [
        {at: budget(r, at, lock, skip) for at in ("fill", "claim")}
        for lock, skip in [(0, None), (escrow, None), (escrow, f["tx"])]
    ]
    available = min(wallet["usdc"], r["allowance"], signed_quote)
    available_after_bid = min(wallet["usdc"] - escrow, r["allowance"], signed_quote)
    assert available >= f["sold"] and wallet["eth"] >= sum(x["wei"] for x in (fund, claim, approval))
    return {
        "date": r["date"],
        "selectedTx": f["tx"],
        "actualSelectedUSDC": f["sold"],
        "actualSelectedWETH": f["bought"],
        "earlierUIDFills": [
            x["tx"] for x in r["allFills"] if (x["block"], x["logIndex"]) < (f["block"], f["logIndex"])
        ],
        "escrowUSDC": escrow,
        "availableForCoWAtFunding": available,
        "availableForCoWAfterEscrowAtFunding": available_after_bid,
        "fullOrderCashGapBeforeEscrow": signed_quote - available,
        "fullOrderCashGapAfterEscrow": signed_quote - available_after_bid,
        "signedLimitUSDCperWETH": D(signed_quote) * 10**12 / min_base,
        "floorUSDCperWETH": D(floor) * 10**12 / Q96,
        "withinSignedUnitLimit": floor * min_base <= signed_quote * Q96,
        "actualSelectedPriceUSDCperWETH": D(f["sold"]) * 10**12 / f["bought"],
        "maximumLotPrincipalWETH": max_base,
        "selectedWETHBeyondMaximumLot": max(0, f["bought"] - max_base),
        "principalWETHBySelectedFill": 0,
        "feeWETHBySelectedFill": 0,
        "replacementWETHMissingBySelectedFill": f["bought"],
        "principalWETHAtClaim": purchased,
        "residualAtClaimExcludingFeeWETH": max(0, f["bought"] - purchased),
        "residualAtClaimIncludingFeeWETH": max(0, f["bought"] - purchased - writer[1]),
        "claimSecondsAfterSelectedFill": here["claim"]["timestamp"] - f["timestamp"],
        "floorPaidUSDC": paid,
        "unusedEscrowUSDC": escrow - paid,
        "writerFees": writer,
        "writerWalletReceiptAtClaim": [escrow - paid + writer[0], purchased + writer[1]],
        "ordinaryCashFlows": ordinary,
        "addingUnderwriting": both,
        "replacingSelectedFill": replace,
        "grossWriterFeeMarkedUSDC": fee_mark,
        "principalNetMarkedAtClaimUSDC": principal_net,
        "claimMarkUSDCPerWETH": quote_mark([0, 10**18], o["closeGas"][4]),
        "writerGas": {"fund": fund, "claim": claim, "firstApproval": approval, "originalTotalUSDC": gas},
        "foregoneAaveInterestAtoms": costs,
        "selectedSpotConsiderationMarkedAtClaimUSDC": spot_leg,
        "replacementMinusSelectedSpotMarkFirstApprovalAndAaveUSDC": [
            v - approval["markedUSDC"] - spot_leg for v in net
        ],
        "writerNetIdleUSDC": idle_net,
        "writerNetIdleFirstApprovalUSDC": idle_net - approval["markedUSDC"],
        "writerNetAaveUSDC": net,
        "writerNetAaveFirstApprovalUSDC": [v - approval["markedUSDC"] for v in net],
        "ordinaryLP": plain,
        "protectedLP": protected,
        "protectedMinusOrdinaryUSDC": protected["markedUSDC"] - plain["markedUSDC"],
        "cashSleeveControlUSDC": term["cash"],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("observations", nargs="?", type=Path, default=HERE / "observations.json")
    rows = json.loads(p.parse_args().observations.read_text())
    obs = {r["date"]: r for r in json.loads((HERE.parent / "observations.json").read_text())}
    aave = {r["date"]: r for r in json.loads((HERE.parent / "aave/indices.json").read_text())["dates"]}
    print(
        json.dumps(
            [compare(r, obs[r["date"]], aave[r["date"]]) for r in rows],
            indent=2,
            default=lambda x: format(x, ".9f"),
        )
    )
