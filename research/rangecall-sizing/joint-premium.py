#!/usr/bin/env python3
"""Find the premium interval for a buyer and a matched writer on two signed spot exit paths."""

import json
import os
import subprocess
import sys
from decimal import Decimal as D, getcontext

sys.dont_write_bytecode = True
import measure as m

getcontext().prec = 65
MARK = D("1.0404")
QUOTE_PER_GAS_AT_1_GWEI = D("0.000003")


def receipt(node, raw):
    tx = node.rpc("eth_getTransactionByHash", raw["transactionHash"])
    m.check(int(raw["status"], 16) == 1 and all(int(tx[k], 16) for k in ("r", "s")),
            "Expected a successful signed transaction")
    return dict(hash=tx["hash"], sender=tx["from"], block=int(raw["blockNumber"], 16),
                status=1, gas=int(raw["gasUsed"], 16))


def paired_controls(env):
    n = env.node
    root = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    stamp = n.timestamp
    buyer_start = env.wallet(env.buyer)
    writer_start = env.wallet(env.control)
    m.check(env.initial_writer == env.initial_control and env.wallet(env.writer) == writer_start,
            "Writer portfolios or opening deposits mismatch")
    controls = {}
    for name in ("spot-first", "withdraw-first"):
        snap = n.rpc("evm_snapshot")
        n.timestamp = env.start + 1800
        n.rpc("evm_setNextBlockTimestamp", n.timestamp)
        n.rpc("evm_mine")
        moves = []
        event = env.advance(m.Q96 * 102 // 100, moves)
        order = ("spot", "withdraw") if name == "spot-first" else ("withdraw", "spot")
        operations = {}
        for step in order:
            if step == "spot":
                raw = n.send(env.buyer, env.swaps, m.SWAP, env.plain,
                             f"(false,{m.REQUEST},{m.MAX_SQRT_PRICE_MINUS_ONE})", "(false,false)", "0x")
            else:
                raw = env.position(env.control, env.plain, 200, 690, -m.TOTAL_LIQUIDITY)
            operations[step] = receipt(n, raw)
        m.check(operations[order[1]]["block"] == operations[order[0]]["block"] + 1,
                "Expected adjacent operations in the named order")
        buyer_end, writer_end = env.wallet(env.buyer), env.wallet(env.control)
        m.check(buyer_end[0] - buyer_start[0] == m.REQUEST and
                m.words(n.call(env.buyer, env.hook, "balanceOf(address,uint256)", env.buyer, 1))[0] == 0,
                "Spot must deliver exactly 100 BASE to a buyer who owns no right")
        controls[name] = dict(buyerFinal=buyer_end, writerFinal=writer_end, spotQuote=buyer_start[1]-buyer_end[1],
                              withdrawal=m.difference(writer_end, writer_start), operations=operations, moveEvent=event,
                              externalTrader=[receipt(n, tx) for tx in moves])
        m.check(n.rpc("evm_revert", snap) and n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == root and
                env.wallet(env.buyer) == buyer_start and env.wallet(env.control) == writer_start, "Restore failed")
        n.timestamp = stamp
    return controls


def quote_value(wallet):
    return (D(wallet[0]) * MARK + D(wallet[1])) / m.UNIT


def main():
    subprocess.run(["forge", "build", "--quiet", "--offline"], cwd=m.ROOT,
                   env={**os.environ, "FOUNDRY_PROFILE": "default"}, check=True)
    with m.fresh_node() as n:
        fixture, controls, buyer_start = None, None, None
        def compare(env):
            nonlocal fixture, controls, buyer_start
            fixture, buyer_start = env, env.wallet(env.buyer)
            controls = paired_controls(env)
        row = m.run_case(n, 1, "original", before_bid=compare)
        reference = json.loads((m.ROOT / "demo/rangecall/example-receipt.json").read_text())
        txs = row["transactions"]
        m.check(txs["exercise"]["hash"] == reference["exerciseTx"] and row["writerCombined"] == reference["lpRedeemable"],
                "Canonical exercise or withdrawal changed")
        buyer_final, writer_final = fixture.wallet(fixture.buyer), fixture.wallet(fixture.writer)
        def gas(*ops):
            return sum(txs[k]["gas"] for k in ops)
        buyer_gas = gas("buyerApproveHook", "bid", "exercise")
        writer_gas = gas("writerApproveHook", "writerDepositHook", "writerRedeem")
        actual = D(row["premium"]) / m.UNIT
        for case in controls.values():
            m.check(case["moveEvent"] == row["firstSwap"], "Common price moves differed across branches")
            spot_gas = gas("buyerApproveSpot") + case["operations"]["spot"]["gas"]
            plain_gas = gas("controlApproveRouter", "controlDeposit") + case["operations"]["withdraw"]["gas"]
            db, dw = buyer_gas - spot_gas, writer_gas - plain_gas
            ceiling = actual + quote_value(buyer_final) - quote_value(case["buyerFinal"])
            floor = actual + quote_value(case["writerFinal"]) - quote_value(writer_final)
            m.check(ceiling == D(case["spotQuote"] - row["exerciseNetQuote"]) / m.UNIT,
                    "Buyer ceiling should charge the premium exactly once")
            interval = {}
            for gwei in (0, 1):
                upper = ceiling - db * gwei * QUOTE_PER_GAS_AT_1_GWEI
                lower = floor + dw * gwei * QUOTE_PER_GAS_AT_1_GWEI
                interval[str(gwei)] = dict(writerMinimum=str(lower), buyerMaximum=str(upper), width=str(upper-lower),
                                           buyerAtActualPremium=str(upper-actual), writerAtActualPremium=str(actual-lower))
            case.update(spotBuyerGas=spot_gas, plainWriterGas=plain_gas, extraBuyerGas=db, extraWriterGas=dw,
                        intervals=interval, breakEvenGweiAt3000=str((ceiling-floor) / (db+dw) / QUOTE_PER_GAS_AT_1_GWEI))
        funding = {k: txs[k] for k in ("writerApproveHook", "writerDepositHook", "controlApproveRouter",
                                        "controlDeposit", "buyerApproveHook", "buyerApproveSpot")}
        result = dict(chainId=31337, markQuotePerBase=str(MARK), quotePerNative=3000,
                      initialBuyerWallet=buyer_start,
                      initialWriterWallet=fixture.initial_writer, buyer=fixture.buyer, enrolledWriter=fixture.writer,
                      ordinaryWriter=fixture.control, opening=receipt(n, fixture.opened), setupTransactions=funding,
                      right=dict(premium=row["premium"], buyerFinal=buyer_final, writerFinal=writer_final,
                                 writerWithdrawal=row["writerCombined"], buyerGas=buyer_gas, writerGas=writer_gas,
                                 bid=txs["bid"], exercise=txs["exercise"], redeem=txs["writerRedeem"],
                                 externalTrader=[receipt(n, raw) for raw in fixture.canonical_moves]),
                      noBidControls=controls)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
