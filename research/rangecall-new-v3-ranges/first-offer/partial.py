"""Size the observed deposit for a fixed order and reproduce its two partial bids on private Anvil."""

import argparse
import gzip
import json
import runpy
from decimal import Decimal
from pathlib import Path

from bid import d, f, setup, signed
from compare import HERE, LIMIT, Q96, TARGET, V4, ceiling, sqrt_tick
from safe_order_proof import recover_signed_call

BALANCE = 2_000_000_000
FEE = runpy.run_path(str(HERE.parent / "v3-fees.py"))


def lots(m):
    row = m["mint"]
    low, high = row["lower"], row["upper"]
    a, mid, b = map(sqrt_tick, (low, (low + high) // 2, high))
    full = int(row["units"])

    def amount(units, s):
        return units * (s - a) // Q96

    result = {}
    for name, s, L in [
        ("whole", b, full),
        ("opening", b, ceiling(TARGET * Q96, b - a)),
        ("midpoint", mid, ceiling(TARGET * Q96, mid - a)),
    ]:
        if name != "whole":
            assert amount(L - 1, s) < TARGET <= amount(L, s)
        result[name] = {
            "units": L,
            "deposit": ceiling(L * (b - a), Q96),
            "allWeth": amount(L, b),
            "midpointWeth": amount(L, mid),
            "oneUnitLessAtSizingPrice": amount(L - 1, s),
            "ordinaryUnits": full - L,
            "ordinaryDeposit": ceiling((full - L) * (b - a), Q96),
            "ordinaryWeth": amount(full - L, b),
        }
        assert result[name]["deposit"] + result[name]["ordinaryDeposit"] == int(row["paidWethWei"])
    return result


def bid_args(safe):
    return d.calldata("bid(uint256,uint256,address)", 1, LIMIT, safe)


def exercise_args(strike):
    return d.calldata(
        "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)",
        1,
        TARGET,
        TARGET,
        0,
        strike,
        "0x",
    )


def mine(m, row, *, plain_control):
    lo, hi = m["mint"]["lower"], m["mint"]["upper"]
    checkpoint = m["blockStates"]
    with f.fork(checkpoint["mint"]["height"]) as n:
        h, safe, writer, admin, owner, read = setup(n, m, row["units"], row["deposit"])
        key = f.key(10, h)

        def router(label):
            return n.rpc("eth_getTransactionReceipt", n.receipts[label]["hash"])["contractAddress"]

        modifier, swapper = router("modify"), router("swap")

        def wallet(w):
            return [read(t, "balanceOf(address)", w)[0] for t in (f.WETH, f.USDC)]

        def modify(label, units):
            return n.invoke(
                label, writer, modifier, d.MODIFY, key, f"({lo},{hi},{units},{d.ZERO_WORD})", "0x"
            )

        def move(label, sqrt):
            current = read(f.STATE, "getSlot0(bytes32)", f.pool_id(key))[0]
            n.invoke(
                label,
                admin,
                swapper,
                d.SWAP,
                key,
                f"({str(sqrt < current).lower()},{-(10**22)},{sqrt})",
                "(false,false)",
                "0x",
            )
            assert read(f.STATE, "getSlot0(bytes32)", f.pool_id(key))[0] == sqrt

        def envelope(label):
            item = n.receipts[label]
            return signed(f, n, label, n.rpc("eth_getTransactionReceipt", item["hash"]))

        def checkpoint_state():
            return n.rpc("evm_snapshot"), n.timestamp

        def restore(point):
            assert n.rpc("evm_revert", point[0])
            n.timestamp = point[1]

        def advance(ts):
            n.rpc("evm_setNextBlockTimestamp", ts)
            n.rpc("evm_mine")
            n.timestamp = ts

        n.mine("wrap.remainder", writer, f.WETH, d.calldata("deposit()"), row["ordinaryDeposit"])
        n.invoke("plain.approve", writer, f.WETH, "approve(address,uint256)", modifier, d.MAX)
        late = checkpoint["scheduledFill"]
        close_sqrt = int(late["v4"]["sqrt"])
        before_split = checkpoint_state()
        control = None
        if plain_control:
            # Remove the study's setup lot before the freeze. One rounding wei tops the test balance up.
            n.invoke("control.unwindSetup", writer, h, "withdraw(uint256,uint128)", 1, row["units"])
            short = int(m["mint"]["paidWethWei"]) - wallet(writer)[0]
            assert short in (0, 1)
            if short:
                n.mine("control.rounding", writer, f.WETH, d.calldata("deposit()"), short)
            units = int(m["mint"]["units"])
            modify("control.add", units)
            move("control.align", close_sqrt)
            n.timestamp = m["expiry"] - 1
            start = wallet(writer)
            modify("control.remove", -units)
            end = wallet(writer)
            control = {
                "delta": [y - x for x, y in zip(start, end)],
                "add": envelope("control.add"),
                "remove": envelope("control.remove"),
            }
            assert control["delta"] == [int(m["mint"]["rangeCallWethWei"]), 0]
            restore(before_split)
        modify("plain.add", row["ordinaryUnits"])
        ts = checkpoint["bid"]["timestamp"]
        before_bid = checkpoint_state()
        advance(ts)
        quote = read(h, "quote(uint256)", 1)
        restore(before_bid)
        assert 0 < quote[0] <= LIMIT and quote[1:3] == [0, row["allWeth"]]
        n.timestamp = ts - 1
        cash = wallet(safe.address)
        safe.execute("bid", h, bid_args(safe.address))
        paid = wallet(safe.address)
        assert (
            cash == [0, BALANCE]
            and paid == [0, BALANCE - quote[0]]
            and read(h, "balanceOf(address,uint256)", safe.address, 1) == [1]
        )
        strike = m["compare"]["scheduledFill"]["paths"]["v4"]["strikeUsdcAtoms"]
        after_bid = checkpoint_state()
        move("stress.midpoint", sqrt_tick((lo + hi) // 2))
        stress = read(h, "quote(uint256)", 1)
        assert stress[2] == row["midpointWeth"]
        stress_before = wallet(safe.address)
        nonce = safe.nonce()
        if stress[2] < TARGET:
            tx, trace = safe.execute("stress.reject", h, exercise_args(strike), reject=True)
            selector = d.cast("sig", "BaseBelowMin()")
            assert any(
                call.get("to", "").lower() == h.lower() and call.get("output") == selector for call in trace
            )
            assert wallet(safe.address) == stress_before and safe.nonce() == nonce
            assert read(h, "balanceOf(address,uint256)", safe.address, 1) == [1]
            stress_result = {"signed": tx, "auth": tx["safeSignature"], "error": selector}
        else:
            safe.execute("stress.fill", h, exercise_args(strike))
            assert wallet(safe.address) == [TARGET, stress_before[1] - strike + stress[1]]
            stress_result = {
                "signed": envelope("stress.fill"),
                "auth": safe.envelopes["stress.fill"],
                "error": None,
            }
        restore(after_bid)
        move("close.align", close_sqrt)
        n.timestamp = late["timestamp"] - 2
        advance(late["timestamp"] - 1)
        q = read(h, "quote(uint256)", 1)
        assert q[1:3] == [0, row["allWeth"]]
        ready = checkpoint_state()
        safe.execute("guarded", h, exercise_args(strike))
        exercised = wallet(safe.address)
        assert exercised == [TARGET, paid[1] - strike] and read(h, "phase(uint256)", 1) == [6]
        exercise = {
            "quote": q,
            "before": paid,
            "after": exercised,
            "signed": envelope("guarded"),
            "auth": safe.envelopes["guarded"],
        }
        restore(ready)
        advance(m["expiry"])
        assert read(h, "phase(uint256)", 1) == [5]
        n.invoke("lapse.close", admin, h, "close(uint256)", 1)
        before = wallet(writer)
        n.invoke("lapse.redeem", writer, h, "redeem(uint256)", 1)
        between = wallet(writer)
        modify("plain.remove", -row["ordinaryUnits"])
        after = wallet(writer)
        assert wallet(safe.address) == paid and read(h, "balanceOf(address,uint256)", safe.address, 1) == [0]
        assert [b - a for a, b in zip(before, between)] == [row["allWeth"], quote[0]]
        assert [b - a for a, b in zip(between, after)] == [row["ordinaryWeth"], 0]
        return {
            "size": row,
            "hook": h,
            "safe": safe.address,
            "owner": owner,
            "writer": writer,
            "admin": admin,
            "bidQuote": quote,
            "bidBefore": cash,
            "bidAfter": paid,
            "bidAuth": safe.envelopes["bid"],
            "bid": envelope("bid"),
            "midpointQuote": stress,
            "midpointGuarded": stress_result,
            "guardedScheduledFill": exercise,
            "lapseWriterBefore": before,
            "lapseAfterHook": between,
            "lapseAfterPlain": after,
            "lapseClose": envelope("lapse.close"),
            "redeem": envelope("lapse.redeem"),
            "plainRemove": envelope("plain.remove"),
            "gas": {
                k: n.receipts[k]["gasUsed"]
                for k in (
                    "open",
                    "approve.writer",
                    "deposit",
                    "plain.approve",
                    "plain.add",
                    "safe.approve",
                    "bid",
                    "guarded",
                    "lapse.close",
                    "lapse.redeem",
                    "plain.remove",
                )
            },
            "setupReceipts": {
                k: envelope(k)
                for k in ("open", "approve.writer", "deposit", "plain.approve", "plain.add", "safe.approve")
            },
            "control": control,
        }


def wallet_change(receipt, wallet):
    transfer = d.cast("keccak", "Transfer(address,address,uint256)")
    delta = {f.WETH.lower(): 0, f.USDC.lower(): 0}
    for log in receipt["logs"]:
        token, t = log["address"].lower(), log["topics"]
        if token in delta and len(t) == 3 and t[0] == transfer:
            delta[token] += int(log["data"], 16) * (
                int(int(t[2], 16) == int(wallet, 16)) - int(int(t[1], 16) == int(wallet, 16))
            )
    return list(delta.values())


def verify(m, specs, result):
    from bid import verify as verify_whole
    from spot import verify as verify_spot

    whole = json.loads((HERE / "bid.json").read_text())
    ordinary = json.loads((HERE / "spot.json").read_text())
    verify_whole(m, whole)
    verify_spot(m, ordinary)
    scheduled = m["blockStates"]["scheduledFill"]
    assert result["scheduledHash"] == scheduled["hash"]
    assert m["v4WholeDayMinimumTick"] > m["mint"]["upper"]
    spot = m["compare"]["scheduledFill"]["bestSpotUsdcAtoms"]
    assert spot == ordinary["quote"]
    strike = m["compare"]["scheduledFill"]["paths"]["v4"]["strikeUsdcAtoms"]
    assert strike > spot
    mark = Decimal(10**12) * (Decimal(Q96) / int(scheduled["v3"]["sqrt"])) ** 2

    def fee_value(pair):
        return Decimal(pair[0]) / 10**6 + Decimal(pair[1]) / 10**18 * mark

    def earned(L):
        return [L * x // 2**128 for x in result["feeGrowthInsideDelta"]]

    all_fees = earned(specs["whole"]["units"])
    assert all_fees == m["compare"]["scheduledFill"]["ordinaryV3IncrementalFees_USDCatoms_WETHwei"]
    ctrl = result["sizes"]["opening"]["control"]
    expected_plain = specs["whole"]["allWeth"]
    assert ctrl["delta"] == [expected_plain, 0]

    def checked(item, signer, status=1):
        tx = f.verify_envelope(item)
        rc = item["receipt"]
        assert (
            tx["signer"].lower() == rc["from"].lower() == signer.lower()
            and tx["to"].lower() == rc["to"].lower()
        )
        assert rc["transactionHash"] == item["hash"] and rc["blockHash"] == item["blockHash"]
        assert int(rc["status"], 16) == status and int(rc["gasUsed"], 16) == item["gasUsed"]
        assert int(tx["gasPrice"], 16) == int(rc["effectiveGasPrice"], 16) == f.GAS_PRICE
        return tx

    ctrl_writer = result["sizes"]["opening"]["writer"]
    for key, delta in [("add", [-specs["whole"]["deposit"], 0]), ("remove", [expected_plain, 0])]:
        checked(ctrl[key], ctrl_writer)
        assert wallet_change(ctrl[key]["receipt"], ctrl_writer) == delta
    report = {
        "scheduledSpotUSDC6": spot,
        "spotSafeGas": ordinary["transaction"]["gasUsed"],
        "spotApprovalGas": ordinary["approvalGas"],
        "whole": {
            "size": specs["whole"],
            "askUSDC6": whole["quote"][0],
            "signedRejection": whole["failedBid"]["hash"],
        },
        "scheduledMarkUSDCPerWETH": str(mark),
        "ordinaryV3Accrued": all_fees,
    }
    for tag, row in result["sizes"].items():
        spec = specs[tag]
        assert spec == row["size"]
        safe = row["safe"]
        buyer = row["owner"]
        writer = row["writer"]
        ask = row["bidQuote"][0]
        paid = [0, BALANCE - ask]
        assert ask <= LIMIT and row["bidBefore"] == [0, BALANCE] and row["bidAfter"] == paid
        assert (
            row["bidQuote"][1:3] == [0, spec["allWeth"]] and row["midpointQuote"][2] == spec["midpointWeth"]
        )
        exercise = row["guardedScheduledFill"]
        assert exercise["quote"][1:3] == [0, spec["allWeth"]]
        assert exercise["before"] == paid and exercise["after"] == [TARGET, paid[1] - strike]
        assert (
            row["bid"]["timestamp"] == m["blockStates"]["bid"]["timestamp"]
            and exercise["signed"]["timestamp"] == scheduled["timestamp"]
        )
        with d.fresh_node() as node:
            for item, auth, calldata, delta in [
                (row["bid"], row["bidAuth"], bid_args(safe), [0, -ask]),
                (exercise["signed"], exercise["auth"], exercise_args(strike), [TARGET, -strike]),
            ]:
                raw = checked(item, buyer)
                recover_signed_call(node, safe, buyer, auth, row["hook"], calldata, 0, raw["input"])
                assert wallet_change(item["receipt"], safe) == delta
            mid = row["midpointGuarded"]
            ok = spec["midpointWeth"] >= TARGET
            raw = checked(mid["signed"], buyer, int(ok))
            recover_signed_call(
                node, safe, buyer, mid["auth"], row["hook"], exercise_args(strike), 0, raw["input"]
            )
            if ok:
                assert wallet_change(mid["signed"]["receipt"], safe) == [
                    TARGET,
                    row["midpointQuote"][1] - strike,
                ]
            else:
                assert (
                    mid["error"] == d.cast("sig", "BaseBelowMin()") and not mid["signed"]["receipt"]["logs"]
                )
        assert row["lapseClose"]["timestamp"] >= m["expiry"]
        close = checked(row["lapseClose"], row["admin"])
        assert close["input"] == d.calldata("close(uint256)", 1)
        redeemed = checked(row["redeem"], writer)
        assert redeemed["input"] == d.calldata("redeem(uint256)", 1)
        assert wallet_change(row["redeem"]["receipt"], writer) == [spec["allWeth"], ask]
        checked(row["plainRemove"], writer)
        assert wallet_change(row["plainRemove"]["receipt"], writer) == [spec["ordinaryWeth"], 0]
        forfeited = [x - y for x, y in zip(all_fees, earned(spec["ordinaryUnits"]))]
        gas = row["gas"]
        for label, item in [
            ("bid", row["bid"]),
            ("guarded", exercise["signed"]),
            ("lapse.close", row["lapseClose"]),
            ("lapse.redeem", row["redeem"]),
            ("plain.remove", row["plainRemove"]),
        ]:
            assert gas[label] == item["gasUsed"]
        for label, item in row["setupReceipts"].items():
            who = {"open": row["admin"], "safe.approve": buyer}.get(label, writer)
            raw = checked(item, who)
            assert gas[label] == item["gasUsed"]
            if label == "deposit":
                assert raw["input"] == d.calldata(
                    "deposit(uint256,uint128,uint256)", 1, spec["units"], spec["deposit"]
                )
                assert wallet_change(item["receipt"], writer) == [-spec["deposit"], 0]
            if label == "plain.add":
                assert wallet_change(item["receipt"], writer) == [-spec["ordinaryDeposit"], 0]
        plain_gas = gas["plain.approve"] + ctrl["add"]["gasUsed"] + ctrl["remove"]["gasUsed"]
        writer_gas = sum(
            gas[k]
            for k in (
                "approve.writer",
                "deposit",
                "plain.approve",
                "plain.add",
                "lapse.redeem",
                "plain.remove",
            )
        )
        report[tag] = {
            "size": spec,
            "askUSDC6": ask,
            "protectedBaseAtClose18": TARGET,
            "guardedGrossUSDC6": strike,
            "spotAfterLapsePlusPremiumUSDC6": spot + ask,
            "guardedCostWithPremiumUSDC6": strike + ask,
            "lostV3FeesAtObservedGrowth": forfeited,
            "lostV3FeesAtCloseMarkUSDC": str(fee_value(forfeited)),
            "lapseV4AdditionalUSDC6": ask,
            "lapseV4BaseDifferenceWei": spec["allWeth"] + spec["ordinaryWeth"] - expected_plain,
            "premiumLessDisplacedV3FeesBeforeGasUSDC": str(Decimal(ask) / 10**6 - fee_value(forfeited)),
            "buyerAdditionalGasOverSpotIfLapsed": {
                "existingHookApproval": gas["bid"],
                "firstHookApproval": gas["safe.approve"] + gas["bid"],
            },
            "midpointGuardedFilled": ok,
            "midpointGuardedGas": mid["signed"]["gasUsed"],
            "buyerGuardedGas": gas["guarded"],
            "firstUsePlainWriterGas": plain_gas,
            "firstUseSplitWriterGas": writer_gas,
            "splitWriterExtraGas": writer_gas - plain_gas,
            "curatorOpenGas": gas["open"],
            "closerGas": gas["lapse.close"],
        }
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mine", type=Path)
    p.add_argument("--cache", type=Path, default=Path("/tmp/uhi-v3-partial-market"))
    p.add_argument("--verify", type=Path, default=HERE / "partial.json.gz")
    args = p.parse_args()
    m = json.loads((HERE / "market.json").read_text())
    specs = lots(m)
    if args.mine:
        fee_file = json.loads((HERE.parent / "v3-fees.json").read_text())
        h = m["blockStates"]["scheduledFill"]
        close = FEE["state"](V4["Chain"](f.HISTORICAL_RPC, args.cache), h["height"])
        assert close["hash"] == h["hash"]
        growth = [
            (e - b) % 2**256 for b, e in zip(fee_file["states"]["mintBlock"]["inside"], close["inside"])
        ]
        result = {
            "scheduledHash": close["hash"],
            "feeGrowthInsideDelta": growth,
            "sizes": {k: mine(m, specs[k], plain_control=k == "opening") for k in ("opening", "midpoint")},
        }
        args.mine.write_bytes(gzip.compress(json.dumps(result, separators=(",", ":")).encode(), mtime=0))
    else:
        result = json.loads(gzip.decompress(args.verify.read_bytes()))
    print(json.dumps(verify(m, specs, result), indent=2))


if __name__ == "__main__":
    main()
