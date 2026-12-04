"""Recover the operator's envelopes and value same-parent, no-order settlement alternatives."""

import json
import gzip
from decimal import Decimal as D
from pathlib import Path
from study import EXIT, TRANSFER, d, direct, f, funded, g, sample
from safe_order_proof import topic

HERE = Path(__file__).resolve().parent
# Solc 0.8.26, default Foundry profile; hash the creation code without the two constructor arguments.
CREATION_HASH = {
    "v3": "0xc823ab29c693fe8a9853df8a1207b3f6ad7147e7a15d09ddc877d3319ce29ad5",
    "twin": "0x4d7342357ad1e045ce0a82ad45ed8653e09830c85489b835bd721a6fbca4ac45",
}
U = D(10**6)


def verify(s):
    winner = s["winning"]
    funded.verify(winner)
    a = s["noOrder"]
    addr = {
        k: a[k].lower()
        for k in ("hook", "writer", "plainLP", "solver", "operator", "customer", "settlement", "poolV3")
    }
    hook, solver, owner = addr["hook"], addr["solver"], addr["operator"]
    initial = a["initial"]
    right = winner["solves"]["right"]
    assert right["solver"].lower() == solver and right["owner"].lower() == owner
    assert (
        a["parent"] == right["solverReceipt"]["parentHash"]
        and winner["anchors"]["close"]["hash"] == sample.BLOCK_HASH
    )
    assert initial["tokens"]["solver"] == initial["tokens"]["operator"] == [0, 0] and initial["tokens"][
        "settlement"
    ] == [0, 0]
    assert initial["tokens"]["customer"] == [0, g.BUDGET] and initial["rights"] == dict(
        solver=1, twin=0, v3=0
    )
    assert a["canonicalQuotes"] == g.M["quoteUsdc6"]["sellInventory"] and a["callbackQuotes"][
        "v3"
    ] == max(a["canonicalQuotes"].values())
    amount, claim, strike, debt = [a[k] for k in ("inventory", "claim", "strike", "netDebt")]
    assert debt == strike - claim == g.C["priceTest"]["feeInclusiveStrikeNetPlusTailUsdc6"] - g.TAIL
    assert (
        amount == g.M["quoteSizeWei"]["sellInventory"] and a["callbackQuotes"]["v3"] - debt == 19_356_184
    )
    right_event = d.cast("keccak", "Transfer(address,address,address,uint256,uint256)")
    exercise = d.cast("keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)")
    t = topic

    def only(tx, target, topics):
        (event,) = [
            e
            for e in tx["receipt"]["logs"]
            if e["address"].lower() == target.lower() and e["topics"] == topics
        ]
        return event

    def envelope(tx, signer, status=1, to=None, input_data=None):
        raw = f.verify_envelope(tx)
        r = tx["receipt"]
        assert raw["signer"].lower() == r["from"].lower() == signer.lower()
        assert int(r["status"], 16) == tx["status"] == status and int(r["gasUsed"], 16) == tx["gasUsed"]
        assert int(raw["gasPrice"], 16) == int(r["effectiveGasPrice"], 16) == f.GAS_PRICE
        assert r["transactionHash"] == tx["hash"] and r["blockHash"] == tx["blockHash"]
        if to is not None:
            assert raw["to"].lower() == r["to"].lower() == to.lower()
        if input_data is not None:
            assert raw["input"] == input_data
        return raw

    assert (
        a["signedOrderUid"] == right["uid"]
        and initial["filled"] == 0
        and initial["customerGrant"] == g.BUDGET
    )
    fail = a["unfundedDirect"]
    direct_legs = [
        (hook, d.calldata(sample.EXERCISE, 1, amount, amount, claim, strike, "0x")),
        (f.WETH, d.calldata("approve(address,uint256)", f.V3_ROUTER, amount)),
        (
            f.V3_ROUTER,
            d.calldata(
                "exactInputSingle((address,address,uint24,address,uint256,uint256,uint160))",
                f"({f.WETH},{f.USDC},100,{solver},{amount},{a['callbackQuotes']['v3']},0)",
            ),
        ),
    ]
    envelope(
        fail["tx"], owner, 0, solver, d.calldata("execute" + direct.CALLS, direct.pack(direct_legs))
    )
    assert (
        fail["restored"] == initial
        and fail["tx"]["parentHash"] == a["parent"]
        and not fail["tx"]["receipt"]["logs"]
    )
    assert any(
        e["to"].lower() == f.USDC.lower()
        and e["output"] == d.calldata("Error(string)", "ERC20: transfer amount exceeds balance")
        for e in fail["errors"]
    )
    assert set(a["holders"]) == {"twin", "v3"} and set(a["branches"]) == {"cash", "twin", "v3"}
    for name, actor in a["holders"].items():
        tx = s["deployments"][name]
        raw = envelope(tx, owner)
        # A signed creation envelope commits to both its bytecode and its immutable constructor arguments.
        assert raw.get("to") is None and tx["receipt"]["contractAddress"].lower() == actor.lower()
        assert raw["input"].endswith(d.cast("abi-encode", "x(address,address)", solver, hook)[2:])
        assert d.cast("keccak", raw["input"][:-128]) == CREATION_HASH[name]
        assert initial["tokens"][name] == [0, 0] and initial["allowances"][name] == [0, 0]

    def payout(record, who):
        tx = record["tx"]
        envelope(tx, who)
        assert record["proceeds"] == [sample.moves(tx, c, who) for c in (f.WETH, f.USDC)]
        return record["proceeds"]

    plain = payout(a["ordinary"], addr["plainLP"])
    assert a["ordinary"]["tx"]["parentHash"] == a["parent"]
    for name, branch in a["branches"].items():
        is_cash = name == "cash"
        actor = solver if is_cash else a["holders"][name].lower()
        net = claim if is_cash else a["callbackQuotes"][name] - debt

        def calldata(limit):
            return d.calldata(
                "execute" + direct.CALLS,
                direct.pack(
                    [(hook, d.calldata(sample.EXERCISE, 1, 0, 0, claim, 0, "0x"))]
                    if is_cash
                    else [
                        (hook, d.calldata(TRANSFER, actor, 1, 1)),
                        (actor, d.calldata(EXIT, 1, amount, claim, strike, limit)),
                    ]
                ),
            )

        assert branch["netQuote"] == net
        if not is_cash:
            neg = branch["tight"]
            envelope(neg["tx"], owner, 0, solver, calldata(max(net + 1, 0)))
            assert (
                neg["tx"]["parentHash"] == a["parent"]
                and not neg["tx"]["receipt"]["logs"]
                and branch["restored"] == initial
            )
            if net >= 0:
                assert any(
                    e["to"].lower() == actor
                    and e["output"] == d.calldata("MinimumNetQuote(uint256,uint256)", net + 1, net)
                    for e in neg["errors"]
                )
        if net < 0:
            continue
        tx = branch["tx"]
        envelope(tx, owner, 1, solver, calldata(net))
        assert tx["parentHash"] == a["parent"] and tx["timestamp"] == right["solverReceipt"]["timestamp"]
        end = branch["end"]
        assert end["filled"] == 0 and end["customerGrant"] == g.BUDGET
        assert end["rights"] == dict(solver=0, twin=0, v3=0)
        assert (
            end["tokens"] == dict(initial["tokens"], solver=[0, net])
            and end["allowances"] == initial["allowances"]
        )
        assert sample.moves(tx, f.USDC, solver) == net and sample.moves(tx, f.WETH, solver) == 0
        burn = only(tx, hook, [right_event, t(actor), t(0), t(1)])
        assert d.words(burn["data"]) == [int(actor, 16), 1]
        exercise_log = only(tx, hook, [exercise, t(1), t(actor)])
        assert d.words(exercise_log["data"])[:3] == (
            [0, 0, claim] if is_cash else [amount, strike, claim]
        )
        if not is_cash:
            move = only(tx, hook, [right_event, t(solver), t(actor), t(1)])
            assert d.words(move["data"]) == [int(solver, 16), 1] and int(move["logIndex"], 16) < int(
                burn["logIndex"], 16
            )
            sale = only(tx, actor, [d.cast("keccak", "Sale(uint256,uint256,uint256)")])
            assert d.words(sale["data"]) == [amount, a["callbackQuotes"][name], debt]
            pool = f.MANAGER.lower() if name == "twin" else addr["poolV3"]
            manager = f.MANAGER.lower()
            wt = funded.movements(tx, f.WETH)
            us = funded.movements(tx, f.USDC)
            assert [row[1:] for row in wt] == [(manager, actor, amount), (actor, pool, amount)]
            assert [row[1:] for row in us] == [
                (pool, actor, debt + net),
                (actor, manager, debt),
                (actor, solver, net),
            ]
            # V3 pays the seller before its callback retrieves the input; both venues pay before the hook collects.
            assert wt[0][0] < us[0][0] < us[1][0] < us[2][0]
            assert sum(x[3] * ((x[2] == actor) - (x[1] == actor)) for x in us) == 0
        else:
            assert [r[1:] for r in funded.movements(tx, f.USDC)] == [(f.MANAGER.lower(), solver, claim)]
        assert all(e["address"].lower() != addr["settlement"] for e in tx["receipt"]["logs"])
        covered = payout(branch["writer"], addr["writer"])
        moved_plain = payout(branch["ordinaryAfterSale"], addr["plainLP"])
        assert covered == (
            [plain[0], plain[1] + funded.PREMIUM - claim]
            if is_cash
            else [plain[0] - amount, plain[1] + funded.PREMIUM + debt]
        )
        assert branch["writer"]["tx"]["parentHash"] == tx["blockHash"]
        if name != "twin":
            assert moved_plain == plain
    return economics(s)


def economics(s):
    a = s["noOrder"]
    gamma = g.M["gasMarketAtAnchors"]
    market = g.C["priceTest"]
    bid_price = (
        D(gamma["bid"]["baseFee"] + gamma["bid"]["medianTip"])
        * D(gamma["bid"]["v4MarkUSDCPerETH"])
        / 10**18
    )
    close_price = D(g.M["gasPriceWei"]) * D(gamma["settle"]["v4MarkUSDCPerETH"]) / 10**18
    mark = D(market["markUSDCPerETH"])
    old = json.loads(gzip.decompress((HERE.parent / "operator/receipts.json.gz").read_bytes()))["paths"][
        "noOrder"
    ]
    net_old = (old["final"]["solver"][1] - old["initial"]["solver"][1]) / U
    win = s["winning"]["solves"]["right"]
    bid_gas = win["signedBid"]["gasUsed"]

    def value(pair):
        return D(pair[0]) * mark / 10**18 + D(pair[1]) / U

    out = dict(historicalPerGasUSDC=dict(bid=bid_price, settle=close_price), rows={})
    for name, branch in a["branches"].items():
        if "tx" not in branch:
            continue
        gas = branch["tx"]["gasUsed"]
        deploy = s["deployments"][name]["gasUsed"] if name in s["deployments"] else 0
        recovery = D(branch["netQuote"]) / U
        win_adv = (
            D(win["final"]["solver"][1]) / U
            - recovery
            - (win["solverReceipt"]["gasUsed"] - gas) * close_price
        )

        def costs(bid_unit, close_unit):
            recurring = recovery - D(funded.PREMIUM) / U - bid_gas * bid_unit - gas * close_unit
            return dict(
                afterPremiumBidClose=recurring,
                afterFirstDeployment=recurring - deploy * close_unit,
                deployAtCloseUSDC=deploy * close_unit,
                deployAtBidUSDC=deploy * bid_unit,
                afterFirstIfDeployedAtBid=recurring - deploy * bid_unit,
            )

        out["rows"][name] = dict(
            received=recovery,
            closeGas=gas,
            deploymentGas=deploy,
            dated=costs(bid_price, close_price),
            flat1Gwei=costs(mark / 10**9, mark / 10**9),
            winningOrderOverThisRecurringUSDC=win_adv,
            fundedIndependentMinusThisBeforeGas=net_old - recovery,
            fundedIndependentMinusThisAfterClosingGas=net_old
            - recovery
            - (old["solverReceipt"]["gasUsed"] - gas) * close_price,
            writerVsMatchedOrdinary=value(branch["writer"]["proceeds"])
            - value(a["ordinary"]["proceeds"]),
            writerVsActualPostSaleOrdinary=value(branch["writer"]["proceeds"])
            - value(branch["ordinaryAfterSale"]["proceeds"]),
        )
    lp_hurdle = D(market["sensitivity"]["historicalByStage"]["lpPlusCuratorMinimum"])
    for row in out["rows"].values():
        row["premiumCapacityAfterTradeGas"] = (
            row["dated"]["afterPremiumBidClose"] + D(funded.PREMIUM) / U
        )
    v3 = out["rows"]["v3"]
    out["physicalJointAtDatedCosts"] = dict(
        lpAndCuratorHurdle=lp_hurdle,
        noOrderExistingHolderGap=v3["premiumCapacityAfterTradeGas"] - lp_hurdle,
        noOrderFirstUseGap=v3["premiumCapacityAfterTradeGas"]
        - lp_hurdle
        - v3["dated"]["deployAtCloseUSDC"],
    )
    out["winningOrder"] = dict(
        received=win["final"]["solver"][1] / U,
        closeGas=win["solverReceipt"]["gasUsed"],
        bidGas=bid_gas,
        sameGrossCustomerFunding=g.BUDGET,
        originalPremium=funded.PREMIUM,
    )
    out["prefunded"] = dict(
        received=net_old,
        closeGas=old["solverReceipt"]["gasUsed"],
        workingCapitalUSDC=D(a["netDebt"]) / U,
        historicalBeginningUSDC=D(old["initial"]["solver"][1]) / U,
    )
    return out
