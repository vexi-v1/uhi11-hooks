"""Sign the observed order size with a disposable Safe at the archived settlement-parent market.

The protocol's opening and bid observations are replayed against equally funded synthetic v4 twins.
Only the external spot control and top-up use the canonical venue at its historical liquidity.
The chain-31337 clock reproduces term-relative seconds after local setup.
Run with --out signed.json.gz on an archive fork or --verify signed.json.gz offline.
"""

import argparse
import gzip
import json
import sys
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v3"))
import replay as v3
from safe_batch import ROUTER
from safe_order_proof import recover_signed_call, topic

f, d = v3.f, v3.f.demo
BLOCK = 26_419_988
BLOCK_HASH = "0xfb62fcd5ab9ca16ab57c5e037d8663c2a17ed5f28b6f7b62aabb9941ca9314ca"
SETTLEMENT = "0xe9e3955ec89d8fb34ba35dc39c6652ad89dc1612dbe766e6816200de065b399a"
TARGET = 765_171_137_863_897_650
BUDGET = 1_400_000_000
EXERCISE = "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)"
BID = "bid(uint256,uint256,address)"
TRANSFER = "Transfer(address,address,uint256)"


def packed(calls):
    from safe_prepare import multisend

    return multisend([{"to": to, "data": data} for to, data in calls])


def swap(venue, holder, size, cap, deadline):
    if venue == "v4.500":
        from safe_prepare import router_call

        return router_call(f.key(10, d.ZERO), True, f.WETH, f.USDC, size, cap, deadline)
    path = f.WETH.lower() + f"{int(venue.split('.')[1]):06x}" + f.USDC[2:].lower()
    payload = d.cast("abi-encode", "x(address,uint256,uint256,bytes,bool)", holder, size, cap, path, "true")
    return d.calldata("execute(bytes,bytes[],uint256)", "0x01", f"[{payload}]", deadline)


def moves(item, asset, account):
    event = d.cast("keccak", TRANSFER)
    return sum(
        int(log["data"], 16) * ((log["topics"][2] == topic(account)) - (log["topics"][1] == topic(account)))
        for log in item["receipt"]["logs"]
        if log["address"].lower() == asset.lower() and len(log["topics"]) == 3 and log["topics"][0] == event
    )


def direct_quotes(n, sizes):
    venues = v3.census(n, sizes)
    result = {}
    for name, size in sizes.items():
        row = {
            "v4.500": v3.read(
                n,
                f.QUOTER,
                f"quoteExactOutputSingle(({d.KEY},bool,uint128,bytes))",
                f"({f.key(10, d.ZERO)},true,{size},0x)",
            )[0]
        }
        for tier in v3.TIERS:
            pool = venues["tiers"][str(tier)]
            row[f"v3.{tier}"] = None if pool is None else pool["quotes"][name].get("usdc")
        result[name] = {
            "size": size,
            "inputs": row,
            "winner": min((v for v in row if row[v] is not None), key=lambda v: row[v]),
        }
    return result


def principal(sqrt, lower, upper):
    a, b = f.sqrt_even_tick(lower), f.sqrt_even_tick(upper)
    units = 10**18 * d.Q96 // (b - a)
    point = min(max(sqrt, a), b)
    return units, [units * (point - a) // d.Q96, ((units << 96) * (b - point) // b) // point]


class Order(v3.VenueStudy):
    def __init__(self, n, term):
        super().__init__(None, "original")
        self.term = term
        slot = v3.read(n, f.STATE, "getSlot0(bytes32)", f.HISTORICAL_POOL_ID)
        _, amounts = principal(slot[0], term["far"], term["near"])
        tail = TARGET - min(TARGET, amounts[0])
        self.sizes = {"full": TARGET, **({"tail": tail} if tail else {})}
        self.offers = direct_quotes(n, self.sizes)

    def compare(
        self,
        safe,
        hook,
        lens,
        plain,
        wallet,
        quote,
        close_twins,
        withdraw_plain,
        writer,
        plain_lp,
        anchors,
        epoch,
    ):
        n, who = safe.n, safe.address
        head = lambda: n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
        price = anchors["close"]["slot0"][0]
        mark = (Decimal(d.Q96) / price) ** 2 * 10**12
        units, principal_amounts = principal(price, self.term["far"], self.term["near"])

        def balance(w):
            return wallet(w)

        def state():
            return {
                "wallet": wallet(who),
                "right": safe.read(hook, "balanceOf(address,uint256)", who, 1)[0],
                "safeNonce": safe.nonce(),
                "hookAllowance": safe.read(f.USDC, "allowance(address,address)", who, hook)[0],
                "hookReceipt": safe.read(hook, "receipt(uint256)", 1),
            }

        def capture(label):
            r = n.receipts[label]
            if "receipt" not in r:
                r["receipt"] = n.rpc("eth_getTransactionReceipt", r["hash"])
                r["rawSigned"] = n.rpc("eth_getRawTransactionByHash", r["hash"])
            f.verify_envelope(r)
            return r

        def batch(name, legs, fail=False):
            if fail:
                tx, trace = safe.batch(name, legs, reject=True)
                detail = [
                    {
                        "to": t.get("to"),
                        "input": t.get("input", "")[:10],
                        "error": t.get("error"),
                        "output": t.get("output"),
                    }
                    for t in trace
                    if t.get("error")
                ]
                return {
                    "signed": tx,
                    "auth": tx["safeSignature"],
                    "failed": detail,
                    "succeededExercise": any(
                        t.get("to", "").lower() == hook.lower()
                        and t.get("input") == legs[0][1]
                        and not t.get("error")
                        for t in trace
                    ),
                }
            safe.batch(name, legs)
            return {"signed": capture(name), "auth": safe.envelopes[name]}

        def fill(name):
            quote_row = self.offers[name]
            venue = quote_row["winner"]
            return venue, quote_row["size"], quote_row["inputs"][venue]

        def difference(after, before):
            return [a - b for a, b in zip(after, before)]

        def restore(snap, stamp, parent):
            assert n.rpc("evm_revert", snap)
            n.timestamp = stamp
            assert head() == parent

        root = head()
        start = n.timestamp
        initial = state()
        assert initial["wallet"] == [0, BUDGET] and initial["right"] == 0
        deposits = {k: capture(k) for k in ("series.open", "writer.deposit", "plain.deposit")}

        def path(label):
            return [capture(f"path.{label}.{x}") for x in ("hook", "plain")]

        paths = {"bid": path("bid")}
        snap = n.rpc("evm_snapshot")
        close_twins("spot.close")
        paths["spotClose"] = path("spot.close")
        assert self.offers == direct_quotes(n, self.sizes)
        venue, size, cost = fill("full")
        deadline = n.timestamp + 120
        assert cost <= BUDGET
        before = wallet(who)
        safe.execute("spot", ROUTER, swap(venue, who, size, cost, deadline))
        spot = {
            "before": before,
            "after": wallet(who),
            "signed": capture("spot"),
            "auth": safe.envelopes["spot"],
            "deadline": deadline,
        }
        assert difference(spot["after"], before) == [TARGET, -cost]
        lp_before = balance(plain_lp)
        withdraw_plain("ordinary.withdraw")
        lp_after = balance(plain_lp)
        lp = {
            "owner": plain_lp,
            "before": lp_before,
            "after": lp_after,
            "proceeds": difference(lp_after, lp_before),
            "signed": capture("ordinary.withdraw"),
        }
        lp["fees"] = difference(lp["proceeds"], principal_amounts)
        assert min(lp["fees"]) >= 0
        restore(snap, start, root)
        assert state() == initial
        safe.execute("bid", hook, d.calldata(BID, 1, 10 * 10**6, who))
        bid = {"signed": capture("bid"), "auth": safe.envelopes["bid"], "after": state()}
        premium = initial["wallet"][1] - bid["after"]["wallet"][1]
        assert premium == 3_760_085 and bid["after"]["right"] == 1
        close_twins("range.close")
        paths["rangeClose"] = path("range.close")
        assert self.offers == direct_quotes(n, self.sizes)
        saved = state()
        at = n.timestamp
        parent = head()
        quoted = safe.read(hook, "quote(uint256)", 1)
        assert quoted[2] == principal_amounts[0], (quoted, principal_amounts, saved["hookReceipt"])
        physical = min(TARGET, quoted[2])
        tail = TARGET - physical
        prepared = safe.read(
            lens,
            "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)",
            hook,
            1,
            physical,
            physical,
            0,
            "0x",
        )
        bought, claim, strike = prepared[:3]
        assert bought == physical and claim == quoted[1]
        deadline = at + 120

        def exercise(q, cost):
            return (hook, d.calldata(EXERCISE, 1, q, q, claim, cost, "0x"))

        def spot_leg(name, minus=0):
            venue, size, cap = fill(name)
            return (ROUTER, swap(venue, who, size, cap - minus, deadline))

        legs = [exercise(bought, strike)] + ([spot_leg("tail")] if tail else [])
        range_due = strike - claim + (fill("tail")[2] if tail else 0)
        assert range_due <= saved["wallet"][1]
        snap = n.rpc("evm_snapshot")
        tight_legs = legs[:-1] + [spot_leg("tail", 1)] if tail else [exercise(bought, strike - 1)]
        rejected = batch("tight", tight_legs, True)
        rejected["after"] = state()
        assert rejected["after"] == saved and (not tail or rejected["succeededExercise"])
        restore(snap, at, parent)
        snap = n.rpc("evm_snapshot")
        cash_legs = [exercise(0, 0), spot_leg("full")]
        cash_due = cost - claim
        cash = batch("cash", cash_legs, cash_due > saved["wallet"][1])
        cash["after"] = state()
        if cash_due <= saved["wallet"][1]:
            assert (
                difference(cash["after"]["wallet"], saved["wallet"]) == [TARGET, -cash_due]
                and cash["after"]["right"] == 0
            )
        else:
            assert cash["after"] == saved
        restore(snap, at, parent)
        cash_funded = None
        if cash_due > saved["wallet"][1]:
            snap = n.rpc("evm_snapshot")
            gap = cash_due - saved["wallet"][1]
            n.invoke("cash.shortfall", n.actors[0], f.USDC, "transfer(address,uint256)", who, gap)
            topup = capture("cash.shortfall")
            close_wallet = wallet(who)
            cash_funded = batch("cash.funded", cash_legs)
            cash_funded.update(funding=topup, extraUSDC6=gap, beforeWallet=close_wallet, after=state())
            assert cash_funded["after"]["wallet"] == [TARGET, 0] and cash_funded["after"]["right"] == 0
            restore(snap, at, parent)
        ranged = batch("inventory", legs)
        ranged["after"] = state()
        assert (
            difference(ranged["after"]["wallet"], saved["wallet"]) == [TARGET, -range_due]
            and ranged["after"]["right"] == 0
        )
        writer_before = balance(writer)
        n.invoke("writer.redeem.order", writer, hook, "redeem(uint256)", 1)
        writer_after = balance(writer)
        wr = {
            "owner": writer,
            "before": writer_before,
            "after": writer_after,
            "proceeds": difference(writer_after, writer_before),
            "signed": capture("writer.redeem.order"),
        }
        delta = difference(wr["proceeds"], lp["proceeds"])
        assert delta == [-physical, premium + strike - claim]
        return {
            "chainId": 31337,
            "paths": paths,
            "cashWithExactExtra": cash_funded,
            "historical": anchors,
            "historicalSettlement": {"block": BLOCK + 1, "hash": SETTLEMENT},
            "localEpoch": epoch,
            "initial": initial,
            "safe": who,
            "owner": safe.owner,
            "hook": hook,
            "ordinaryTwin": plain,
            "writer": wr,
            "ordinaryLP": lp,
            "twins": {
                "ticks": [self.term["far"], self.term["near"]],
                "liquidityEach": units,
                "closePrincipal": principal_amounts,
            },
            "setup": deposits,
            "prebidParent": root,
            "offers": self.offers,
            "spot": spot,
            "bid": bid,
            "premium": premium,
            "closeParent": parent,
            "beforeClose": saved,
            "hookQuote": quoted,
            "target": TARGET,
            "budgetUSDC": BUDGET,
            "inventory": physical,
            "tail": tail,
            "claim": claim,
            "strike": strike,
            "deadline": deadline,
            "inventoryRoute": ranged,
            "cashRoute": cash,
            "oneAtomTight": rejected,
            "economics": {
                "markUSDCperWETH": str(mark),
                "holderCloseUSDC6": range_due,
                "holderIncludingPremiumUSDC6": premium + range_due,
                "cashIncludingPremiumUSDC6": premium + cash_due,
                "directUSDC6": cost,
                "writerMinusOrdinary": [*delta],
                "writerMinusOrdinaryUSDC": str(Decimal(delta[0]) / 10**18 * mark + Decimal(delta[1]) / 10**6),
            },
        }


def live():
    terms = json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())
    row = next(i["call"]["119"] for i in terms["daily"] if i["call"]["119"]["date"] == "2026-11-15")
    row = {**row, "closeBlock": BLOCK}
    following = f.archive("eth_getBlockByNumber", hex(BLOCK + 1), False)
    assert (
        following["hash"] == SETTLEMENT
        and following["parentHash"] == BLOCK_HASH
        and int(following["timestamp"], 16) == 1794740711
    )
    with f.fork(BLOCK) as n:
        assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == BLOCK_HASH
        study = Order(n, row)
        return f.run(
            n,
            row,
            True,
            study=study,
            fund_setup=study.seed,
            safe_funding=BUDGET,
            expected_fork_hash=BLOCK_HASH,
        )


def premium_bounds(s):
    economics = s["economics"]
    mark = Decimal(economics["markUSDCperWETH"])
    buyer = Decimal(economics["directUSDC6"] - economics["holderCloseUSDC6"]) / 10**6
    writer = Decimal(s["premium"]) / 10**6 - Decimal(economics["writerMinusOrdinaryUSDC"])
    buyer_gas = (
        s["bid"]["signed"]["gasUsed"]
        + s["inventoryRoute"]["signed"]["gasUsed"]
        - s["spot"]["signed"]["gasUsed"]
    )
    writer_gas = (
        s["setup"]["writer.deposit"]["gasUsed"]
        + s["writer"]["signed"]["gasUsed"]
        - s["setup"]["plain.deposit"]["gasUsed"]
        - s["ordinaryLP"]["signed"]["gasUsed"]
    )
    return {
        "buyerMaxExPostUSDC": str(buyer),
        "writerMinExPostUSDC": str(writer),
        "buyerExtraGas": buyer_gas,
        "writerExtraGas": writer_gas,
        "buyerMaxAt1GweiUSDC": str(buyer - Decimal(buyer_gas) * mark / 10**9),
        "writerMinAt1GweiUSDC": str(writer + Decimal(writer_gas) * mark / 10**9),
        "overlapBreakEvenGwei": str((buyer - writer) * 10**9 / mark / (buyer_gas + writer_gas)),
    }


def verify(s):
    safe, owner, hook = s["safe"].lower(), s["owner"].lower(), s["hook"].lower()
    anchors = s["historical"]
    assert anchors["close"]["hash"] == BLOCK_HASH and anchors["close"]["block"] == BLOCK
    assert (
        anchors["open"]["block"] == 26_416_669
        and anchors["bid"]["block"] == 26_417_262
        and anchors["bid"]["timestamp"] % 86400 == 7151
    )
    assert s["historicalSettlement"] == {"block": BLOCK + 1, "hash": SETTLEMENT}
    assert s["chainId"] == 31337 and s["initial"]["wallet"] == [0, BUDGET] and s["initial"]["right"] == 0
    p = s["beforeClose"]
    prefix = s["premium"]
    assert (
        prefix == 3_760_085
        and p["right"] == 1
        and p["wallet"] == [0, BUDGET - prefix]
        and p == s["bid"]["after"]
    )
    asset, tail, claim, strike = s["inventory"], s["tail"], s["claim"], s["strike"]
    assert s["target"] == TARGET == asset + tail and s["budgetUSDC"] == BUDGET and asset > 0 and tail > 0
    twins = s["twins"]
    assert twins["ticks"] == [200840, 201330] and principal(
        anchors["close"]["slot0"][0], *twins["ticks"]
    ) == (twins["liquidityEach"], twins["closePrincipal"])
    assert s["hookQuote"][1:3] == [claim, asset] and twins["closePrincipal"][0] == asset

    def receipt(row):
        outer = f.verify_envelope(row)
        r = row["receipt"]
        assert int(r["status"], 16) == row["status"] and r["transactionHash"] == row["hash"]
        assert (
            int(r["gasUsed"], 16) == row["gasUsed"]
            and int(outer["gasPrice"], 16) == int(r["effectiveGasPrice"], 16) == f.GAS_PRICE
        )
        assert r["from"].lower() == outer["signer"].lower() and r["to"].lower() == outer["to"].lower()
        assert r["blockHash"] == row["blockHash"] and int(r["blockNumber"], 16) == row["block"]
        return outer

    def event(item, address, signature, topics):
        (record,) = [
            l
            for l in item["receipt"]["logs"]
            if l["address"].lower() == address.lower()
            and l["topics"] == [d.cast("keccak", signature), *map(topic, topics)]
        ]
        return d.words(record["data"])

    def check_delta(after, before, desired):
        assert [a - b for a, b in zip(after, before)] == desired

    def pool_fee_input(name, guard=0):
        offer = s["offers"][name]
        venue = offer["winner"]
        rates = offer["inputs"]
        assert set(rates) == {"v4.500", "v3.100", "v3.500", "v3.3000", "v3.10000"}
        assert venue == min((v for v in rates if rates[v] is not None), key=lambda v: rates[v])
        return swap(venue, safe, offer["size"], rates[venue] - guard, s["deadline"])

    assert s["offers"]["full"]["size"] == TARGET and s["offers"]["tail"]["size"] == tail

    def cost(name):
        return s["offers"][name]["inputs"][s["offers"][name]["winner"]]

    full, tail_cost = cost("full"), cost("tail")
    due = strike - claim + tail_cost

    def exercise(amount, cap):
        return (hook, d.calldata(EXERCISE, 1, amount, amount, claim, cap, "0x"))

    from safe_batch import MULTI

    plans = {
        "bid": (hook, d.calldata(BID, 1, 10 * 10**6, safe), 0),
        "spot": (ROUTER, pool_fee_input("full"), 0),
        "inventoryRoute": (MULTI, packed([exercise(asset, strike), (ROUTER, pool_fee_input("tail"))]), 1),
        "cashRoute": (MULTI, packed([exercise(0, 0), (ROUTER, pool_fee_input("full"))]), 1),
        "oneAtomTight": (MULTI, packed([exercise(asset, strike), (ROUTER, pool_fee_input("tail", 1))]), 1),
    }
    same_close = []
    with d.fresh_node() as evm:
        for name, (to, data, op) in plans.items():
            case = s[name]
            auth = case["auth"]
            item = case["signed"]
            outer = receipt(item)
            assert outer["signer"].lower() == owner and outer["to"].lower() == safe
            recover_signed_call(evm, safe, owner, auth, to, data, op, outer["input"])
            before_bid = name in ("bid", "spot")
            assert auth["nonce"] == s["initial"]["safeNonce"] + (0 if before_bid else 1)
            if name == "bid":
                assert item["parentHash"] == s["prebidParent"] and s["bid"]["after"]["right"] == 1
            elif name == "spot":
                assert case["deadline"] == s["deadline"] and item["status"] == 1
            else:
                assert item["parentHash"] == s["closeParent"]
                same_close.append(item["timestamp"])
            cash_can_fill = full - claim <= p["wallet"][1]
            if name == "oneAtomTight" or (name == "cashRoute" and not cash_can_fill):
                assert not item["status"] and not item["receipt"]["logs"] and case["after"] == p
                assert case["succeededExercise"]
                if name == "oneAtomTight":
                    assert any(
                        l["to"].lower() == ROUTER.lower()
                        and l["output"] == d.calldata("V3TooMuchRequested()")
                        for l in case["failed"]
                    )
                else:
                    assert any(
                        l["to"].lower() == f.USDC.lower()
                        and l["output"]
                        == d.calldata("Error(string)", "ERC20: transfer amount exceeds balance")
                        for l in case["failed"]
                    )
                continue
            assert item["status"] == 1
            event(item, safe, "ExecutionSuccess(bytes32,uint256)", [auth["innerHash"]])
            trade = {
                "spot": (TARGET, -full),
                "bid": (0, -prefix),
                "inventoryRoute": (TARGET, -due),
                "cashRoute": (TARGET, claim - full),
            }[name]
            assert [moves(item, t, safe) for t in (f.WETH, f.USDC)] == list(trade)
            after = s["spot"]["after"] if name == "spot" else case["after"]["wallet"]
            check_delta(after, s["initial"]["wallet"] if before_bid else p["wallet"], list(trade))
            if not before_bid:
                q, k = (asset, strike) if name == "inventoryRoute" else (0, 0)
                assert event(
                    item, hook, "Exercised(uint256,address,uint256,uint256,uint256,uint160)", [1, safe]
                ) == [q, k, claim, anchors["close"]["slot0"][0]]
                assert case["after"]["right"] == 0 and case["after"]["safeNonce"] == p["safeNonce"] + 1
        funded = s["cashWithExactExtra"]
        if funded:
            gap = prefix + full - claim - BUDGET
            assert funded["extraUSDC6"] == gap > 0 and funded["beforeWallet"] == [0, p["wallet"][1] + gap]
            out = receipt(funded["funding"])
            assert out["to"].lower() == f.USDC.lower() and out["input"] == d.calldata(
                "transfer(address,uint256)", safe, gap
            )
            assert (
                moves(funded["funding"], f.USDC, safe) == gap
                and funded["funding"]["parentHash"] == s["closeParent"]
            )
            item = funded["signed"]
            out = receipt(item)
            assert (
                item["status"] == 1
                and item["parentHash"] == funded["funding"]["blockHash"]
                and out["to"].lower() == safe
            )
            recover_signed_call(evm, safe, owner, funded["auth"], *plans["cashRoute"], out["input"])
            assert (
                funded["auth"] == s["cashRoute"]["auth"]
                and funded["after"]["wallet"] == [TARGET, 0]
                and funded["after"]["right"] == 0
            )
            assert [moves(item, t, safe) for t in (f.WETH, f.USDC)] == [TARGET, claim - full]
    assert len(set(same_close)) == 1 and same_close[0] == s["spot"]["signed"]["timestamp"]
    opened = s["setup"]["series.open"]
    receipt(opened)
    values = event(
        opened,
        hook,
        "SeriesOpened(uint256,address,int24,int24,uint40,uint40,uint40,uint16,uint128)",
        [1, opened["signer"]],
    )
    assert values[:2] == twins["ticks"] and values[-2:] == [20, 2 * 10**18]
    assert (
        s["bid"]["signed"]["timestamp"] == s["localEpoch"] + 7151
        and same_close[0] == s["localEpoch"] + anchors["close"]["timestamp"] % 86400
    )
    for label, actor in [("writer.deposit", s["writer"]), ("plain.deposit", s["ordinaryLP"])]:
        deposit = s["setup"][label]
        receipt(deposit)
        assert deposit["signer"].lower() == actor["owner"].lower()
        opening_need = (
            twins["liquidityEach"]
            * (f.sqrt_even_tick(twins["ticks"][1]) - f.sqrt_even_tick(twins["ticks"][0]))
            + d.Q96
            - 1
        ) // d.Q96
        assert [moves(deposit, t, actor["owner"]) for t in (f.WETH, f.USDC)] == [-opening_need, 0]
        exit_tx = actor["signed"]
        receipt(exit_tx)
        check_delta(actor["after"], actor["before"], actor["proceeds"])
        assert [moves(exit_tx, t, actor["owner"]) for t in (f.WETH, f.USDC)] == actor["proceeds"]
    pool = s["ordinaryTwin"]
    spacing = int(pool.strip("()").split(",")[3])
    ids = [f.pool_id(f.key(spacing, hook)), f.pool_id(pool)]
    signature = d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
    lots = {}
    assert set(s["paths"]) == {"bid", "spotClose", "rangeClose"}
    for step, pair in s["paths"].items():
        assert len(pair) == 2 and pair[1]["parentHash"] == pair[0]["blockHash"]
        changes = []
        for item, pid in zip(pair, ids):
            receipt(item)
            (record,) = [
                l
                for l in item["receipt"]["logs"]
                if l["address"].lower() == f.MANAGER.lower() and l["topics"][:2] == [signature, pid]
            ]
            changes.append(d.words(record["data"]))
        assert (
            changes[0] == changes[1]
            and changes[0][2] == anchors["bid" if step == "bid" else "close"]["slot0"][0]
        )
        lots[step] = changes[0]
    assert lots["spotClose"] == lots["rangeClose"]
    ordinary = s["ordinaryLP"]
    wr = s["writer"]
    check_delta(ordinary["proceeds"], twins["closePrincipal"], ordinary["fees"])
    assert min(ordinary["fees"]) >= 0
    delta = [-asset, prefix + strike - claim]
    check_delta(wr["proceeds"], ordinary["proceeds"], delta)
    assert s["inventoryRoute"]["after"]["hookReceipt"][15:17] == ordinary["fees"]
    economics = s["economics"]
    mark = (Decimal(d.Q96) / anchors["close"]["slot0"][0]) ** 2 * 10**12
    assert economics["holderCloseUSDC6"] == due and economics["holderIncludingPremiumUSDC6"] == prefix + due
    assert (
        economics["cashIncludingPremiumUSDC6"] == prefix + full - claim and economics["directUSDC6"] == full
    )
    assert economics["writerMinusOrdinary"] == delta and Decimal(economics["markUSDCperWETH"]) == mark
    assert (
        Decimal(economics["writerMinusOrdinaryUSDC"])
        == Decimal(delta[0]) / 10**18 * mark + Decimal(delta[1]) / 10**6
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path, help="Run the 31337 fork and save gzipped signed evidence")
    group.add_argument("--verify", type=Path, help="Check an existing gzipped receipt set offline")
    a = parser.parse_args()
    s = live() if a.out else json.loads(gzip.decompress(a.verify.read_bytes()))
    if a.out:
        s["exPostPremiumBounds"] = premium_bounds(s)
    verify(s)
    assert s["exPostPremiumBounds"] == premium_bounds(s)
    if a.out:
        a.out.write_bytes(gzip.compress(json.dumps(s, separators=(",", ":")).encode(), mtime=0))
    print(json.dumps({**s["economics"], **s["exPostPremiumBounds"]}, indent=2))
