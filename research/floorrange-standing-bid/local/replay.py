#!/usr/bin/env python3
"""Mine and verify the two funded BASE-accumulation strategies on a private v4 PoolManager."""

import argparse
import json
import re
import sys
from decimal import ROUND_CEILING, Decimal, localcontext
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "demo/rangecall"))
import run as d  # noqa: E402

UNIT, Q96 = 10**18, 2**96
SHARES, WIDE = 1_000 * UNIT, 10_000 * UNIT
FEE, SPACING, GAS_PRICE = 500, 10, 10**9
DROP = 68_613_601_432_514_898_801_242_805_944
SCENARIOS = ("flat", "drop", "recovery", "pending-reversal")
FUND = "underwriteWithMinPrice(uint256,uint256,uint256)"
CLOSE = "settleAndClaim(uint256)"
EXERCISE = "exercise(uint256,uint128,uint256)"
APPROVE = "approve(address,uint256)"


def sqrt_tick(tick):
    with localcontext() as ctx:
        ctx.prec = 110
        return int((Decimal("1.0001") ** (Decimal(tick) / 2) * Q96).to_integral_value(rounding=ROUND_CEILING))


def batch(n, timestamp, calls):
    """Include ordered signed transactions in one block with no external RPC or state overrides."""
    n.rpc("evm_setAutomine", False)
    n.rpc("evm_setNextBlockTimestamp", timestamp)
    hashes = []
    try:
        for label, sender, target, data in calls:
            hashes.append(
                n.rpc(
                    "eth_sendTransaction",
                    dict(
                        **{"from": sender},
                        to=target,
                        data=data,
                        gas=hex(10_000_000),
                        gasPrice=hex(GAS_PRICE),
                    ),
                )
            )
        n.rpc("evm_mine")
    finally:
        n.rpc("evm_setAutomine", True)
    n.timestamp = timestamp
    block = n.rpc("eth_getBlockByNumber", "latest", False)
    assert block["transactions"] == hashes and int(block["timestamp"], 16) == timestamp
    items = {}
    for (label, _, _, _), tx_hash in zip(calls, hashes):
        receipt = n.rpc("eth_getTransactionReceipt", tx_hash)
        assert receipt["status"] == "0x1", (label, tx_hash, receipt["gasUsed"])
        items[label] = dict(
            receipt=receipt,
            raw=n.rpc("eth_getRawTransactionByHash", tx_hash),
            parent=block["parentHash"],
            timestamp=timestamp,
        )
    return items


def market_key(a, hooked):
    return f"({a['base']},{a['quote']},{FEE},{SPACING},{a['hook'] if hooked else d.ZERO})"


def modify(a, hooked, lo, hi, units):
    return d.calldata(d.MODIFY, market_key(a, hooked), f"({lo},{hi},{units},{d.ZERO_WORD})", "0x")


def swap(a, hooked, down, target):
    return d.calldata(
        d.SWAP,
        market_key(a, hooked),
        f"({str(down).lower()},{-(10**25)},{target})",
        "(false,false)",
        "0x",
    )


def generate(n):
    assert n.rpc("eth_chainId") == "0x7a69"
    sponsor, lp, plain_lp, writer, bidder = n.rpc("eth_accounts")[:5]

    def deploy(name, types, *args):
        return n.tx(sponsor, d.initcode(name, types, *args))["contractAddress"]

    manager = deploy("PoolManager", "address", sponsor)
    router = deploy("PoolModifyLiquidityTest", "address", manager)
    swaps = deploy("PoolSwapTest", "address", manager)
    base, quote = sorted(
        deploy("MockERC20", "string,string,uint8", name, name, 18)
        for name in ("Base or quote A", "Base or quote B")
    )
    code = d.initcode(
        "FloorRangeHook",
        "address,address,address,uint24,int24,address",
        manager,
        base,
        quote,
        FEE,
        SPACING,
        sponsor,
    )
    mined = d.cast(
        "create2",
        "--no-random",
        "--threads",
        "1",
        "--deployer",
        d.FACTORY,
        "--ends-with",
        "2040",
        "--init-code-hash",
        d.cast("keccak", code),
    )
    hook = re.search(r"Address:\s*(0x[0-9a-fA-F]{40})", mined)[1]
    salt = re.search(r"Salt:\s*(0x[0-9a-fA-F]{64})", mined)[1]
    n.tx(sponsor, salt + code[2:], d.FACTORY)
    a = dict(
        manager=manager,
        router=router,
        swaps=swaps,
        hook=hook,
        base=base,
        quote=quote,
        sponsor=sponsor,
        lp=lp,
        plainLP=plain_lp,
        writer=writer,
        bidder=bidder,
    )
    for h in (True, False):
        n.send(sponsor, manager, f"initialize({d.KEY},uint160)", market_key(a, h), Q96)
    for token in (base, quote):
        for owner, spenders in (
            (sponsor, (router, swaps)),
            (lp, (hook,)),
            (plain_lp, (router,)),
        ):
            n.send(sponsor, token, "mint(address,uint256)", owner, 100_000 * UNIT)
            for spender in spenders:
                n.send(owner, token, APPROVE, spender, d.MAX)
    for h in (True, False):
        n.tx(sponsor, modify(a, h, -6000, 6000, WIDE), router)
    deposit_end = n.timestamp + 3600
    auction_end = deposit_end + 3600
    expiry = auction_end + 86400
    n.send(
        sponsor,
        hook,
        "openTerm((int24,int24,uint40,uint40,uint40,uint24,uint24,uint128,uint128))",
        f"(-840,840,{deposit_end},{auction_end},{expiry},100000,400000,{SHARES},0)",
    )
    n.send(lp, hook, "deposit(uint256,uint128,uint256,uint256)", 1, SHARES, d.MAX, d.MAX)
    n.tx(plain_lp, modify(a, False, -840, 840, SHARES), router)
    escrow = d.words(n.call(sponsor, hook, "escrowRequired(uint256)", 1))[0]
    liq = escrow * Q96 // (sqrt_tick(-840) - sqrt_tick(-850))
    assert liq > 0
    for investor in (writer, bidder):
        n.send(sponsor, quote, "mint(address,uint256)", investor, escrow)

    def wallets():
        return {
            k: [d.words(n.call(sponsor, token, "balanceOf(address)", a[k]))[0] for token in (base, quote)]
            for k in ("writer", "bidder")
        }

    before = wallets()
    assert before == dict(writer=[0, escrow], bidder=[0, escrow])
    approvals = batch(
        n,
        n.timestamp + 1,
        [
            ("writer.approve", writer, quote, d.calldata(APPROVE, hook, escrow)),
            ("bid.approve", bidder, quote, d.calldata(APPROVE, router, escrow)),
        ],
    )
    start = deposit_end + 1980
    entry = batch(
        n,
        start,
        [
            ("writer.fund", writer, hook, d.calldata(FUND, 1, auction_end, Q96)),
            ("bid.add", bidder, router, modify(a, False, -850, -840, liq)),
        ],
    )
    funded = wallets()
    assert funded["writer"] == [0, 0] and funded["bidder"][0] == 0
    assert 0 <= funded["bidder"][1] < 2

    def moves(label, down, target):
        return [
            (f"{label}.{market}", sponsor, swaps, swap(a, hooked, down, target))
            for market, hooked in (("floor", True), ("plain", False))
        ]

    common = dict(**approvals, **entry)
    common.update(batch(n, start + 60, moves("up", False, sqrt_tick(300))))
    common.update(batch(n, start + 120, moves("down", True, sqrt_tick(-300))))
    cases = {}
    for label in SCENARIOS:
        snap = n.rpc("evm_snapshot")
        saved = n.timestamp
        txs = {}
        if label == "flat":
            txs.update(batch(n, start + 43_200, moves("terminal", False, Q96)))
            end = expiry
            calls = []
            mark = Q96
        else:
            txs.update(batch(n, start + 43_200, moves("dip", True, DROP)))
            end = start + 43_212
            calls = moves("partial", False, sqrt_tick(-845)) if label == "pending-reversal" else []
            calls += [
                ("lp.exercise", lp, hook, d.calldata(EXERCISE, 1, SHARES, 0)),
                (
                    "plainLP.remove",
                    plain_lp,
                    router,
                    modify(a, False, -840, 840, -SHARES),
                ),
            ]
            mark = sqrt_tick(-845) if label == "pending-reversal" else DROP
        calls += [
            ("writer.close", writer, hook, d.calldata(CLOSE, 1)),
            ("bid.remove", bidder, router, modify(a, False, -850, -840, -liq)),
        ]
        txs.update(batch(n, end, calls))
        if label == "recovery":
            mark = Q96
            txs.update(batch(n, expiry, moves("terminal", False, mark)))
        elif end < expiry:
            n.rpc("evm_setNextBlockTimestamp", expiry)
            n.rpc("evm_mine")
        cases[label] = dict(mark=mark, final=wallets(), transactions=txs)
        assert n.rpc("evm_revert", snap)
        n.timestamp = saved
    return dict(
        chainId=31337,
        accounts=a,
        escrow=escrow,
        bidLiquidity=liq,
        auctionEnd=auction_end,
        expiry=expiry,
        before=before,
        funded=funded,
        common=common,
        cases=cases,
    )


def verify(s):
    a = s["accounts"]
    assert s["chainId"] == 31337 and set(s["cases"]) == set(SCENARIOS)
    escrow, liq = s["escrow"], s["bidLiquidity"]
    assert liq == escrow * Q96 // (sqrt_tick(-840) - sqrt_tick(-850))
    assert s["before"] == dict(writer=[0, escrow], bidder=[0, escrow])
    actors = {
        "writer": a["writer"],
        "bid": a["bidder"],
        "lp": a["lp"],
        "plainLP": a["plainLP"],
    }
    transfer = d.cast("keccak", "Transfer(address,address,uint256)")
    traded = d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
    claim = d.cast("keccak", "UnderwriterClaimed(uint256,address,uint256,uint256,uint256,uint256)")
    poolids = {
        key: d.cast(
            "keccak",
            d.cast("abi-encode", f"pool({d.KEY})", market_key(a, key == "floor")),
        )
        for key in ("floor", "plain")
    }
    marks = dict(
        up=(False, sqrt_tick(300)),
        down=(True, sqrt_tick(-300)),
        dip=(True, DROP),
        partial=(False, sqrt_tick(-845)),
        terminal=(False, Q96),
    )
    calldata = {
        "writer.approve": (a["quote"], d.calldata(APPROVE, a["hook"], escrow)),
        "bid.approve": (a["quote"], d.calldata(APPROVE, a["router"], escrow)),
        "writer.fund": (a["hook"], d.calldata(FUND, 1, s["auctionEnd"], Q96)),
        "bid.add": (a["router"], modify(a, False, -850, -840, liq)),
        "bid.remove": (a["router"], modify(a, False, -850, -840, -liq)),
        "writer.close": (a["hook"], d.calldata(CLOSE, 1)),
        "lp.exercise": (a["hook"], d.calldata(EXERCISE, 1, SHARES, 0)),
        "plainLP.remove": (a["router"], modify(a, False, -840, 840, -SHARES)),
    }
    for movement, (down, target) in marks.items():
        for pool in poolids:
            calldata[f"{movement}.{pool}"] = (
                a["swaps"],
                swap(a, pool == "floor", down, target),
            )

    def signed(label, item):
        raw, r = item["raw"], item["receipt"]
        tx = json.loads(d.cast("decode-transaction", raw, "--json"))
        actor = actors.get(label.split(".")[0], a["sponsor"])
        to, data = calldata[label]
        assert tx["hash"] == d.cast("keccak", raw) == r["transactionHash"]
        assert tx["to"].lower() == to.lower() == r["to"].lower() and tx["input"] == data
        assert tx["signer"].lower() == r["from"].lower() == actor.lower() and int(tx["chainId"], 16) == 31337
        assert (
            r["status"] == "0x1" and int(tx["gasPrice"], 16) == int(r["effectiveGasPrice"], 16) == GAS_PRICE
        )
        return r

    def transferred(r, owner, token):
        return sum(
            (int(log["topics"][2], 16) == int(owner, 16)) * int(log["data"], 16)
            - (int(log["topics"][1], 16) == int(owner, 16)) * int(log["data"], 16)
            for log in r["logs"]
            if log["address"].lower() == token.lower() and log["topics"][0] == transfer
        )

    def swaps_for(r, pool, movement):
        (event,) = [
            log
            for log in r["logs"]
            if log["address"].lower() == a["manager"].lower() and log["topics"][:2] == [traded, poolids[pool]]
        ]
        x, y, price, _, _, fee = d.words(event["data"])
        assert price == marks[movement][1] and fee == FEE
        return [z - 2**256 if z >= 2**255 else z for z in (x, y)]

    assert set(s["common"]) == {
        "writer.approve",
        "bid.approve",
        "writer.fund",
        "bid.add",
        "up.floor",
        "up.plain",
        "down.floor",
        "down.plain",
    }
    assert (
        s["common"]["writer.fund"]["receipt"]["blockHash"] == s["common"]["bid.add"]["receipt"]["blockHash"]
    )
    for label, item in s["common"].items():
        signed(label, item)
    for name, case in s["cases"].items():
        own = {"writer": [0, escrow], "bidder": [0, escrow]}
        gas = dict(writer=0, bidder=0)
        revenues = {}
        moves_seen = []
        data = {**s["common"], **case["transactions"]}
        for label, item in data.items():
            r = item["receipt"] if label in s["common"] else signed(label, item)
            path, op = label.split(".")
            if op in poolids:
                revenues[label] = swaps_for(r, op, path)
                if op == "floor":
                    moves_seen.append(path)
            for role in own:
                owner = a[role]
                for k, token in enumerate((a["base"], a["quote"])):
                    own[role][k] += transferred(r, owner, token)
                if r["from"].lower() == owner.lower():
                    gas[role] += int(r["gasUsed"], 16)
            if label == "bid.add":
                assert own == s["funded"]
        assert own == case["final"]
        expected = ["up", "down", "terminal"] if name == "flat" else ["up", "down", "dip"]
        expected += {"recovery": ["terminal"], "pending-reversal": ["partial"]}.get(name, [])
        assert moves_seen == expected
        assert all(revenues[k + ".floor"] == revenues[k + ".plain"] for k in ("up", "down"))
        if name != "flat":
            assert revenues["dip.plain"][0] < revenues["dip.floor"][0]
            assert data["bid.remove"]["parent"] == data["dip.plain"]["receipt"]["blockHash"]
        assert data["writer.close"]["receipt"]["blockHash"] == data["bid.remove"]["receipt"]["blockHash"]
        assert (data["writer.close"]["timestamp"] == s["expiry"]) == (name == "flat")
        if name == "pending-reversal":
            assert int(data["partial.plain"]["receipt"]["transactionIndex"], 16) < int(
                data["bid.remove"]["receipt"]["transactionIndex"], 16
            )
        if name in ("drop", "recovery"):
            assert own["bidder"][0] > own["writer"][0] and own["bidder"][1] == 0
        elif name == "pending-reversal":
            assert 0 < own["bidder"][0] < own["writer"][0] and 0 < own["bidder"][1] < escrow
        else:
            assert own["bidder"][0] == 0 and escrow - own["bidder"][1] in (0, 1)
        # Every included block was mined solely for the listed calls.
        prior = {}
        for item in data.values():
            r = item["receipt"]
            idx, gas_before = prior.get(r["blockHash"], (0, 0))
            assert int(r["transactionIndex"], 16) == idx
            gas_after = int(r["cumulativeGasUsed"], 16)
            assert gas_after - gas_before == int(r["gasUsed"], 16)
            prior[r["blockHash"]] = (idx + 1, gas_after)
        last = expected[-1]
        assert case["mark"] == marks[last][1]
        assert (name == "flat") == ("lp.exercise" not in data)
        (record,) = [
            log
            for log in data["writer.close"]["receipt"]["logs"]
            if log["address"].lower() == a["hook"].lower() and log["topics"][0] == claim
        ]
        escrow_returned, bought, base_fees, quote_fees = d.words(record["data"])
        assert int(record["topics"][2], 16) == int(a["writer"], 16)
        assert own["writer"] == [bought + base_fees, escrow_returned + quote_fees]
        assert (bought == 0) == (name == "flat")
        print(name)
        px = Decimal(case["mark"]) ** 2 / Q96**2
        duration = data["writer.close"]["timestamp"] - data["writer.fund"]["timestamp"]
        carry = Decimal(escrow) / UNIT * Decimal("0.05") * duration / (365 * 86400)
        values = {}
        for side, (base, quote) in own.items():
            value = (Decimal(base) * px + quote) / UNIT
            values[side] = value
            print(
                f"  {side:7}: {Decimal(base) / UNIT:.9f} BASE + {Decimal(quote) / UNIT:.9f} QUOTE = {value:.9f} QUOTE; {gas[side]:,} gas"
            )
        gross = values["writer"] - values["bidder"]
        gas_delta = (gas["writer"] - gas["bidder"]) * Decimal(GAS_PRICE) / UNIT
        print(
            f"  Carry per wallet {carry:.9f} QUOTE over {duration}s. Writer minus bid: {gross:+.9f} QUOTE before gas, "
            f"{gross - gas_delta * 3000:+.9f} at illustrative 3,000 QUOTE/native."
        )
        if name != "flat":
            print(
                f"  Additional BASE input for ordinary pool to reach 0.75: {Decimal(revenues['dip.floor'][0] - revenues['dip.plain'][0]) / UNIT:.9f}"
            )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--record", type=Path)
    group.add_argument("--verify", type=Path)
    args = ap.parse_args()
    if args.record:
        if args.record.exists():
            ap.error("choose a new receipt file")
        with d.fresh_node() as node:
            sample = generate(node)
        verify(sample)
        with args.record.open("x") as dest:
            json.dump(sample, dest, separators=(",", ":"))
            dest.write("\n")
    else:
        verify(json.loads(args.verify.read_text()))
