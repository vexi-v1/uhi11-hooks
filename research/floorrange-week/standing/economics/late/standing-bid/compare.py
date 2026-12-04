"""Mark both funded portfolios at each weekly close using the recorded paths, receipts and fee endpoints."""

import json
from decimal import Decimal as D
from statistics import mean

from capture import HERE, LATE, LOAD, NATIVE, RESEARCH, SQRT, weeks


Q, U = 2**96, 10**6
W = NATIVE["REPORT"]["W"]
mark, cost = W["mark"], W["cost"]


def narrow_bid(w, obs):
    tick = w["tickRange"][1]
    a, b = SQRT(tick), SQRT(tick + 10)
    escrow = w["escrow"]
    liquidity = escrow * a * b // (Q * (b - a))

    def deposit(amount):
        return (amount * Q * (b - a) + a * b - 1) // (a * b)

    paid = deposit(liquidity)
    assert paid <= escrow < deposit(liquidity + 1)
    assert int(obs["funding"]["sqrt"]) <= a
    ends = [(h, int(x)) for h, x in obs["blockEnds"]]
    signal = next((h for h, x in ends if x >= b), None)
    expiry = w["close"]["block"]
    remove = min(expiry, signal + 1) if signal is not None else expiry
    rate = obs["removal"]
    assert rate["block"] == remove
    observed = int(rate["sqrt"])
    if signal is None:
        assert observed == int(w["close"]["sqrt"])
    else:
        states = dict(ends)
        assert (states[remove] if remove in states else states[signal]) == observed
    root = max(a, min(b, observed))
    principal = [escrow - paid + liquidity * Q * (b - root) // b // root, liquidity * (root - a) // Q]
    outcome = "quote" if root == a else "full" if root == b else "mixed"

    # Extra liquidity needs extra input to traverse the same price changes. Price those flows
    # continuously before contract rounding and assign only the LP part of each observed swap fee.
    fees, added, historical = ([D(0), D(0)] for _ in range(3))
    count = 0
    for h, before, after, gross_observed, fee in obs["crossings"]:
        if h > remove:
            break
        l, r = (max(a, min(b, int(x))) for x in (before, after))
        asset = int(r > l)
        assert l != r and fee in (500, 625)
        net = D(liquidity) * (r - l) / Q if asset else D(liquidity) * Q * (l - r) / (l * r)
        gross = net * U / (U - fee)
        added[asset] += gross
        historical[asset] += D(gross_observed)
        fees[asset] += gross * 500 / U
        count += 1
    only_swap = None
    if outcome == "full" and count == 1:
        # No earlier swap touched the inactive comparison lot. On this one ingress, all the
        # WETH supplied to the whole historical pool still bounds what any one LP could receive.
        before, after = map(int, obs["crossings"][0][1:3])
        assert before <= a and after >= b and historical[0] == 0
        only_swap = dict(
            block=obs["crossings"][0][0],
            totalHistoricalWETHInWei=int(historical[1]),
            fullBidWETHWei=principal[1],
            shortfallEvenWithZeroFeesWei=max(0, principal[1] - int(historical[1])),
        )
    return dict(
        isolatedFullFill=only_swap,
        ticks=[tick, tick + 10],
        liquidity=str(liquidity),
        entryPaidUSDCAtoms=paid,
        firstFullBlock=signal,
        withdrawBlock=remove,
        outcome=outcome,
        crossingSwaps=count,
        principal=principal,
        feeTokens=fees,
        requiredInputTokens=added,
        observedInputTokens=historical,
    )


def analyze(w, obs, offer, baseline, late_funding, initial):
    assert w["date"] == obs["date"] == offer["date"]
    assert w["tickRange"] == offer["ticks"] and w["share"] == offer["dutchPips"] == 395916
    assert w["escrow"] == int(D(offer["escrowUSDC"]) * U)
    assert obs["funding"]["hash"] == w["fundGas"]["hash"]
    bid = narrow_bid(w, obs)
    root = w["close"]["sqrt"]
    paid = w["exit"]["principal"][1] * int(w["floorX96"]) // Q if w["signal"] else 0
    received = w["exit"]["principal"][1] if w["signal"] else 0
    delivery_cap = None
    if received:
        inputs = obs["allWETHInputsToWriterExercise"]
        first = obs["crossings"][0][0]
        assert first <= w["exit"]["block"] and all(first <= h <= w["exit"]["block"] for h, _ in inputs)
        total = sum(int(v) for _, v in inputs)
        delivery_cap = dict(
            firstTouchedBlock=first,
            throughWriterExercise=w["exit"]["block"],
            swapsWithWETHIn=len(inputs),
            totalObservedWETHInputWei=total,
            writerDeliveredWETHWei=received,
            minimumMissingWETHAtWriterReleaseWei=max(0, received - total),
        )
    assert D(paid) / U == D(offer["floorPaid"])
    writer_principal = [w["escrow"] - paid, received]
    writer_fees = offer["writerFeeTokens"]
    writer_close = W["METER"]["closes"]["full_exercise" if w["signal"] else "no_exercise"]["combined"][
        "gas_used"
    ]
    writer_approval = cost(w["approvalGas"], W["METER"]["approval"]["gas_used"]) if initial else D(0)
    writer_gas = cost(w["fundGas"], late_funding) + cost(w["closeGas"], writer_close) + writer_approval
    ordinary_approval = cost(w["approvalGas"], baseline["approve"]) if initial else D(0)
    add = cost(w["fundGas"], baseline["add"])
    best_units = baseline[bid["outcome"]]
    two_assets = all(p + int(f) > 0 for p, f in zip(bid["principal"], bid["feeTokens"]))
    high_units = baseline["mixed"] if two_assets else best_units
    ordinary_gas = [ordinary_approval + add + cost(obs["removal"], k) for k in (best_units, high_units)]
    controls = offer["outcomes"]["commonDate"]
    standard = W["METER"]["guarded_funding"]["gas_used"]
    assert standard == 167485
    assert abs(
        sum(map(D, controls["low"]["gasParts"])) + cost(w["fundGas"], late_funding - standard) - writer_gas
    ) < D(".000000003")
    bfees = mark(bid["feeTokens"], root)
    bw = mark(bid["principal"], root) + bfees
    wp, bp = mark(writer_principal, root), mark(bid["principal"], root)
    wfees = [mark(x, root) for x in writer_fees]
    ww = [wp + f for f in wfees]
    return dict(
        date=w["date"],
        nativeTicks=w["tickRange"],
        ordinary=bid,
        fundedBlock=w["funding"]["block"],
        close=w["close"]["block"],
        closeUSDCperWETH=mark([0, 10**18], root),
        escrowAtoms=w["escrow"],
        writerPrincipal=writer_principal,
        fixedFlowDeliveryBound=delivery_cap,
        writerFeeTokens=writer_fees,
        writerReleaseBlock=w["exit"]["block"],
        writerExercise=bool(w["signal"]),
        writerFeesAtClose=wfees,
        bidFeesAtClose=bfees,
        writerPrincipalAtClose=wp,
        bidPrincipalAtClose=bp,
        writerGas=writer_gas,
        fundingGasIncrement=cost(w["fundGas"], late_funding - standard),
        bidGas=ordinary_gas,
        writerNetWealth=[x - writer_gas for x in ww],
        bidNetWealth=[bw - g for g in ordinary_gas],
        writerMinusBid=[x - writer_gas - bw + g for x, g in zip(ww, ordinary_gas)],
        writerMinusBidBeforeGas=[x - bw for x in ww],
        writerMinusZeroFeeBid=[x - writer_gas - bp + g for x, g in zip(ww, ordinary_gas)],
        writerNetHeldLessAave=[
            x - writer_gas - D(w["escrow"]) / U - D(controls[k]["aave"]) for x, k in zip(ww, ("low", "high"))
        ],
        requiredInputUSDC=mark(bid["requiredInputTokens"], root),
        observedInputUSDC=mark(bid["observedInputTokens"], root),
    )


def summarize(rows, control):
    metrics = {}
    for idx, label in enumerate(("low", "high")):
        base = control["commonDate"]["exerciseBlock"][label]
        writer = mean(r["writerMinusBid"][idx] for r in rows)
        metrics[label] = dict(
            writerWealth=mean(r["writerNetWealth"][idx] for r in rows),
            bidWealth=mean(r["bidNetWealth"][idx] for r in rows),
            writerFees=mean(r["writerFeesAtClose"][idx] for r in rows),
            writerMinusBid=writer,
            writerMinusBidBeforeGas=mean(r["writerMinusBidBeforeGas"][idx] for r in rows),
            writerMinusZeroFeeBid=mean(r["writerMinusZeroFeeBid"][idx] for r in rows),
            writerVsAaveOnRelease=D(base["writerNet"]) - mean(r["fundingGasIncrement"] for r in rows),
            writerVsAaveHoldingToWeeklyClose=mean(r["writerNetHeldLessAave"][idx] for r in rows),
            lpCommonCloseMargins=base["lpMargins"],
            lpClearsAll=base["lpPass"],
            bothChooseOverStandingBidAndLPControls=writer >= 0 and base["lpPass"],
        )
    assert control["dates"] == [r["date"] for r in rows]
    return dict(
        endpoints=metrics,
        offers=len(rows),
        writerExercises=sum(r["writerExercise"] for r in rows),
        bidFull=sum(r["ordinary"]["outcome"] == "full" for r in rows),
        bidPartial=sum(r["ordinary"]["outcome"] == "mixed" for r in rows),
        writerWETHWei=sum(r["writerPrincipal"][1] for r in rows),
        bidWETHWei=sum(r["ordinary"]["principal"][1] for r in rows),
        meanPrincipalGap=mean(r["writerPrincipalAtClose"] - r["bidPrincipalAtClose"] for r in rows),
        meanOrdinaryFees=mean(r["bidFeesAtClose"] for r in rows),
        meanWriterGas=mean(r["writerGas"] for r in rows),
        meanBidGas=[mean(r["bidGas"][i] for r in rows) for i in (0, 1)],
        requiredInputUSDC=sum(r["requiredInputUSDC"] for r in rows),
        observedInputUSDC=sum(r["observedInputUSDC"] for r in rows),
    )


def report():
    observations = LOAD(HERE / "observations.json.gz")
    spans, terms = weeks()
    assert spans == observations["digestSpans"]
    native = LOAD(LATE / "results.json.gz")
    default = json.loads((RESEARCH / "floorrange-standing-bid/local/receipts.json").read_text())
    common, paths = default["common"], default["cases"]
    units = lambda r: int(r["receipt"]["gasUsed"], 16)
    ordinary = dict(approve=units(common["bid.approve"]), add=units(common["bid.add"]))
    for shape, mode in (("quote", "flat"), ("mixed", "pending-reversal"), ("full", "drop")):
        ordinary[shape] = units(paths[mode]["transactions"]["bid.remove"])
    signed = LOAD(LATE.parents[2] / "late/receipt.json.gz")["transaction"]
    late_funding = int(signed["receipt"]["gasUsed"], 16)
    assert late_funding == signed["gasUsed"] == 230358
    rows = [
        analyze(w, b, o, ordinary, late_funding, i in (0, 4))
        for i, (w, b, o) in enumerate(zip(terms, observations["weeks"], native["offers"], strict=True))
    ]
    return dict(
        weekly=rows,
        groups={
            k: summarize(rows[span], native["groups"]["contractualAll8"][k])
            for k, span in (("first4", slice(4)), ("last4", slice(4, 8)), ("pooled", slice(8)))
        },
    )


if __name__ == "__main__":
    print(json.dumps(report(), default=lambda n: format(n, "f"), indent=2))
