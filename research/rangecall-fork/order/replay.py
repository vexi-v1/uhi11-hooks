"""Execute the confirmed and cancelled procurement order on the finalist private fork."""

import argparse
from contextlib import contextmanager
from decimal import Decimal as D
import json
from pathlib import Path
import os
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from safe_batch import MULTI, ROUTER, SafeHolder, verify as verify_safe
from safe_entry import BUDGET, PREMIUM, TARGET
from safe_prepared import fork as f

d = f.demo
BID = "safe.bid"
EARLY = "early.buy"
LIQUIDATE = "early.sell"
LATE = "wait.buy"
FILL = "right.confirm"
CASH = "right.cash"
RESELL = "right.sell"
EXERCISE = "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)"


def sell_calls(key, amount, minimum, deadline, *, base=f.WETH, quote=f.USDC):
    def encode(types, *values):
        return d.cast("abi-encode", "x(" + types + ")", *values)

    direction = str(int(base, 16) < int(quote, 16)).lower()
    swap = encode(f"({d.KEY},bool,uint128,uint128,bytes)", f"({key},{direction},{amount},{minimum},0x)")
    settle = encode("address,uint256,bool", base, amount, "false")
    take = encode("address,uint256", quote, minimum)
    plan = encode("bytes,bytes[]", "0x060b0f", f"[{swap},{settle},{take}]")
    return [
        (base, d.calldata("transfer(address,uint256)", ROUTER, amount)),
        (ROUTER, d.calldata("execute(bytes,bytes[],uint256)", "0x10", f"[{plan}]", deadline)),
    ]


def calls_for(label, leg, hook, key, safe):
    if label == BID:
        return [(hook, d.calldata("bid(uint256,uint256,address)", 1, 10**7, safe))]
    target, usdc = leg.get("spotWETH", 0), leg.get("spotUSDC", 0)
    calls = []
    if label in (CASH, FILL, RESELL):
        physical = leg["physical"]
        calls.append((hook, d.calldata(EXERCISE, 1, physical, physical, leg["claim"], leg["strike"], "0x")))
    if label in (EARLY, LATE, FILL):
        from types import SimpleNamespace
        calls.append((ROUTER, SafeHolder.router(SimpleNamespace(f=f), key, target, usdc, leg["deadline"])))
    if label in (LIQUIDATE, RESELL):
        calls.extend(sell_calls(key, target, usdc, leg["deadline"]))
    return calls


class OrderStudy:
    reserve_bps = 20

    def measure_spot_approval(self, safe, expiry):
        # All branches start with the finalist Safe's USDC approvals and no WETH spending approval.
        pass

    def before_bid(self, safe, hook, managed, plain, swaps, wallet, quote, close_time, close_sqrt):
        self.managed, self.swaps = managed, swaps
        self.close_time, self.close_sqrt = close_time, close_sqrt

    def compare(self, safe, hook, lens, plain, wallet, quote, close_twins, withdraw_plain, writer, plain_lp, anchors, epoch):
        n = safe.n
        def head():
            return n.rpc("eth_getBlockByNumber", "latest", False)["hash"]

        def acct():
            return dict(wallet=wallet(safe.address), safeNonce=safe.nonce(),
                        ownerWei=int(n.rpc("eth_getBalance", safe.owner, "latest"), 16),
                        right=safe.read(hook, "balanceOf(address,uint256)", safe.address, 1)[0])

        def pools():
            return [dict(slot0=safe.read(f.STATE, "getSlot0(bytes32)", f.pool_id(key)),
                         liquidity=safe.read(f.STATE, "getLiquidity(bytes32)", f.pool_id(key))[0])
                    for key in (plain, self.managed)]

        @contextmanager
        def sibling():
            top, when, snapshot, state = head(), n.timestamp, n.rpc("evm_snapshot"), acct()
            try:
                yield
            finally:
                assert n.rpc("evm_revert", snapshot)
                n.timestamp = when
                assert head() == top and acct() == state

        def trade(label, **values):
            before = acct()
            leg = dict(before=before, **values)
            calls = calls_for(label, leg, hook, plain, safe.address)
            if len(calls) == 1:
                safe.execute(label, *calls[0])
            else:
                safe.batch(label, calls)
            leg["after"] = acct()
            legs[label] = leg
            receipts[label], signs[label] = n.receipts[label], safe.envelopes[label]

        def buy(label, qty):
            trade(label, spotWETH=qty, spotUSDC=quote(plain, qty)[0], deadline=n.timestamp + 120)

        def sell_quote(qty):
            return safe.read(f.QUOTER, f"quoteExactInputSingle(({d.KEY},bool,uint128,bytes))",
                             f"({plain},false,{qty},0x)")[0]

        def closing(mode):
            # An early purchase changed the twin. Move each pool independently to the pinned close.
            n.timestamp = self.close_time - 3
            for name, key in (("hook", self.managed), ("plain", plain)):
                label = f"order.{mode}.{name}"
                n.invoke(label, n.actors[0], self.swaps, d.SWAP, key,
                         f"(true,{-100_000 * 10**6},{self.close_sqrt})", "(false,false)", "0x")
            marks = pools()
            assert marks[0] == marks[1] and marks[0]["slot0"][0] == self.close_sqrt
            closes[mode] = dict(parent=head(), time=n.timestamp, pools=marks)

        entry_parent, start, entry_time = head(), acct(), n.timestamp
        assert start["wallet"] == [0, BUDGET] and start["right"] == 0
        opening = pools()
        assert opening[0] == opening[1]
        legs, receipts, signs, closes, passive = {}, {}, {}, {}, {}
        with sibling():
            buy(EARLY, TARGET)
            closing("early")
            passive["earlyConfirmed"] = acct()
            trade(LIQUIDATE, spotWETH=TARGET, spotUSDC=sell_quote(TARGET), deadline=n.timestamp + 120)
        with sibling():
            closing("wait")
            passive["waitCancelled"] = acct()
            buy(LATE, TARGET)
        with sibling():
            trade(BID)
            assert start["wallet"][1] - acct()["wallet"][1] == PREMIUM
            closing("right")
            initial = acct()
            available = safe.read(hook, "quote(uint256)", 1)[2]
            assert 0 < available < TARGET
            for label, physical in [(CASH, 0), (RESELL, available), (FILL, available)]:
                with sibling():
                    preview = safe.read(lens, "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)",
                                        hook, 1, physical, physical, 0, "0x")
                    assert preview[0] == physical
                    values = dict(physical=physical, claim=preview[1], strike=preview[2])
                    if label != CASH:
                        spot = physical if label == RESELL else TARGET - physical
                        price = sell_quote(spot) if label == RESELL else quote(plain, spot)[0]
                        values.update(spotWETH=spot, spotUSDC=price, deadline=n.timestamp + 120)
                    trade(label, **values)
        mark = D(10)**12 * (D(d.Q96) / self.close_sqrt)**2
        return dict(kind="safe-order-uncertainty", chainId=31337, contracts=safe.code, safe=safe.address,
                    owner=safe.owner, hook=hook, ordinaryKey=plain, ordinaryPoolId=f.pool_id(plain),
                    entryParent=entry_parent, entryTime=entry_time + 1, closeTime=self.close_time, entryPools=opening,
                    start=start, initial=initial, passive=passive, closes=closes, reference=anchors, legs=legs,
                    receipts=receipts, safeSignatures=signs, outcomes={}, premiumUSDC=PREMIUM,
                    gasPriceWei=f.GAS_PRICE, closingUSDCperWETH=str(mark))


def route_costs(s):
    branches = {
        "earlyConfirmed": ([EARLY], s["passive"]["earlyConfirmed"]),
        "earlyCancelled": ([EARLY, LIQUIDATE], s["legs"][LIQUIDATE]["after"]),
        "waitConfirmed": ([LATE], s["legs"][LATE]["after"]),
        "waitCancelled": ([], s["passive"]["waitCancelled"]),
        "rightConfirmed": ([BID, FILL], s["legs"][FILL]["after"]),
        "rightCancelledCash": ([BID, CASH], s["legs"][CASH]["after"]),
        "rightCancelledSell": ([BID, RESELL], s["legs"][RESELL]["after"]),
    }
    rows = {}
    for branch, (labels, terminal) in branches.items():
        base, quote = terminal["wallet"]
        assert base == (TARGET if "Confirmed" in branch else 0) and terminal["right"] == 0
        gas = sum(s["receipts"][label]["gasUsed"] for label in labels)
        wei = gas * s["gasPriceWei"]
        assert s["start"]["ownerWei"] - terminal["ownerWei"] == wei
        cost = D(BUDGET - quote)/10**6 + D(wei)/10**18 * D(s["closingUSDCperWETH"])
        rows[branch] = dict(legs=labels, finalWallet=[base, quote], gas=gas, allInUSDC=str(cost))
    return rows


def verify_routes(s):
    expected = {EARLY, LIQUIDATE, BID, LATE, CASH, RESELL, FILL}
    assert expected == set(s["legs"]) == set(s["receipts"]) == set(s["safeSignatures"])
    assert s["chainId"] == 31337 and s["gasPriceWei"] == 10**9 and s["premiumUSDC"] == PREMIUM
    assert s["reference"]["close"]["block"] == 26_423_850 and s["reference"]["close"]["hash"] == f.CLOSE_HASH
    assert s["closeTime"] - s["entryTime"] == 22 * 3600
    assert s["ordinaryPoolId"] == f.pool_id(s["ordinaryKey"])
    assert s["ordinaryKey"] == f.key(int(s["ordinaryKey"].split(",")[3]), d.ZERO)
    marks = s["reference"]["close"]["slot0"]
    assert D(s["closingUSDCperWETH"]) == D(10)**12 * (D(d.Q96) / marks[0])**2
    assert s["entryPools"][0] == s["entryPools"][1]
    assert s["entryPools"][0]["slot0"][:2] == s["reference"]["bid"]["slot0"][:2]
    close = [row["pools"] for row in s["closes"].values()]
    assert all(pair == close[0] and pair[0] == pair[1] and pair[0]["slot0"][:2] == marks[:2] for pair in close)
    assert s["start"]["wallet"] == [0, BUDGET] and s["start"]["right"] == 0
    assert s["passive"]["waitCancelled"] == s["start"]
    assert s["passive"]["earlyConfirmed"] == s["legs"][EARLY]["after"] == s["legs"][LIQUIDATE]["before"]
    assert s["legs"][LATE]["before"] == s["legs"][EARLY]["before"] == s["legs"][BID]["before"] == s["start"]
    assert s["initial"] == s["legs"][BID]["after"] and s["initial"]["right"] == 1
    assert s["legs"][RESELL]["physical"] == s["legs"][FILL]["physical"] > 0
    assert s["legs"][CASH]["physical"] == s["legs"][CASH]["strike"] == 0
    assert s["legs"][CASH]["claim"] == s["legs"][FILL]["claim"] == s["legs"][RESELL]["claim"]
    assert s["legs"][FILL]["strike"] == s["legs"][RESELL]["strike"]
    transfer = d.cast("keccak", "Transfer(address,address,uint256)")
    burn = d.cast("keccak", "Transfer(address,address,address,uint256,uint256)")
    swap = d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
    for label, leg in s["legs"].items():
        rec = s["receipts"][label]
        before, after = leg["before"], leg["after"]
        assert after["safeNonce"] == before["safeNonce"] + 1 == s["safeSignatures"][label]["nonce"] + 1
        assert before["ownerWei"] - after["ownerWei"] == rec["gasUsed"] * s["gasPriceWei"]
        assert int(rec["receipt"]["effectiveGasPrice"], 16) == s["gasPriceWei"]
        if label in (BID, EARLY):
            assert rec["parentHash"] == s["entryParent"] and rec["timestamp"] == s["entryTime"]
        else:
            mode = "early" if label == LIQUIDATE else "wait" if label == LATE else "right"
            assert rec["parentHash"] == s["closes"][mode]["parent"]
            assert rec["timestamp"] == s["closes"][mode]["time"] + 1 == s["closeTime"]
        if label in (CASH, RESELL, FILL):
            assert before == s["initial"] and after["right"] == 0
            topics = [burn, f"0x{int(s['safe'], 16):064x}", d.ZERO_WORD, f"0x{1:064x}"]
            (right_burn,) = [e for e in rec["receipt"]["logs"] if e["address"].lower() == s["hook"].lower()
                             and e["topics"] == topics]
            assert d.words(right_burn["data"]) == [int(s["safe"], 16), 1]
        calls = calls_for(label, leg, s["hook"], s["ordinaryKey"], s["safe"])
        if len(calls) == 1:
            dest, data = calls[0]
            operation = 0
        else:
            from safe_plans import CLI
            sys.path.insert(0, str(CLI.parent))
            from safe_prepare import multisend
            data = multisend([dict(to=to, data=body) for to, body in calls])
            dest, operation = MULTI, 1
        signature = s["safeSignatures"][label]["signature"]
        from safe_batch import SAFE_TX
        outer = f.verify_envelope(rec)
        assert outer["input"] == d.calldata(SAFE_TX, dest, 0, data, operation, 0, 0, 0, d.ZERO, d.ZERO, signature)
        for i, token in enumerate((f.WETH, f.USDC)):
            net = 0
            for log in rec["receipt"]["logs"]:
                topics = log["topics"]
                if log["address"].lower() == token.lower() and len(topics) == 3 and topics[0] == transfer:
                    delta = int(int(topics[2], 16) == int(s["safe"], 16)) - int(int(topics[1], 16) == int(s["safe"], 16))
                    net += delta * int(log["data"], 16)
            assert net == after["wallet"][i] - before["wallet"][i]
        if "spotWETH" in leg:
            (event,) = [e for e in rec["receipt"]["logs"] if e["address"].lower() == f.MANAGER.lower()
                        and e["topics"][:2] == [swap, s["ordinaryPoolId"]]]
            coin = [word if word < 2**255 else word - 2**256 for word in d.words(event["data"])[:2]]
            sign = -1 if label in (LIQUIDATE, RESELL) else 1
            assert coin == [-sign * leg["spotUSDC"], sign * leg["spotWETH"]]
        if label in (CASH, RESELL, FILL):
            sign = -1 if label == RESELL else 1
            assert after["wallet"][0] - before["wallet"][0] == leg["physical"] + sign * leg.get("spotWETH", 0)
            assert after["wallet"][1] - before["wallet"][1] == leg["claim"] - leg["strike"] - sign * leg.get("spotUSDC", 0)
    assert s["routes"] == route_costs(s)


def print_costs(s):
    rows = s["routes"]
    for name, row in rows.items():
        print(f"{name:20} {D(row['allInUSDC']):12.6f} USDC incl. {row['gas']:7} gas")
    canceled = min(D(rows[key]["allInUSDC"]) for key in ("rightCancelledCash", "rightCancelledSell"))
    for name in ("early", "wait"):
        no = D(rows[name + "Cancelled"]["allInUSDC"]) - canceled
        yes = D(rows[name + "Confirmed"]["allInUSDC"]) - D(rows["rightConfirmed"]["allInUSDC"])
        if no == yes:
            crossover = "constant"
        else:
            crossover = f"{-no / (yes-no):.8f}"
        print(f"Right savings vs {name}: p=0 {no:.6f}, p=1 {yes:.6f} USDC; line intersection p={crossover}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.verify:
        sample = json.loads(args.evidence.read_text())
    else:
        if args.evidence.exists():
            parser.error("choose a new output path")
        subprocess.run(["forge", "build", "--quiet"], cwd=f.ROOT,
                       env={**os.environ, "FOUNDRY_PROFILE": "default"}, check=True)
        data = json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())
        row = next(r["call"]["119"] for r in data["daily"] if r["call"]["119"]["date"] == "2026-11-15")
        study = OrderStudy()
        with f.fork(row["closeBlock"]) as node:
            sample = f.run(node, row, safe_batch=True, study=study, before_safe_bid=study.before_bid)
        sample["routes"] = route_costs(sample)
    verify_safe(f, sample)
    if not args.verify:
        with args.evidence.open("x") as out:
            json.dump(sample, out, indent=2)
            out.write("\n")
    print_costs(sample)


if __name__ == "__main__":
    main()
