"""Replay the predeclared 10 WETH lot with unchanged background depth."""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v3"))
import replay as v3
from safe_batch import PERMIT2, ROUTER

f = v3.f
d = f.demo
FULL = 7_500_000_000_000_000_000
TAIL = 663_652_038_099_533_069
OUT = {"full": FULL, "tail": TAIL}
UNIT = 10**6


def difference(end, start):
    return [a - b for a, b in zip(end, start)]


def capture(n, label):
    tx = n.receipts[label].copy()
    if "rawSigned" not in tx:
        tx["rawSigned"] = n.rpc("eth_getRawTransactionByHash", tx["hash"])
        tx["receipt"] = n.rpc("eth_getTransactionReceipt", tx["hash"])
    assert f.verify_envelope(tx)["hash"] == tx["receipt"]["transactionHash"]
    return tx


class ScaleStudy(v3.VenueStudy):
    def __init__(self, pristine, reserve):
        super().__init__(pristine, "original" if reserve == 20 else "repriced")
        self.limit = (100 if reserve == 20 else 250) * UNIT
        self.records = {}
        self.signatures = {}

    def save_safe(self, safe, label):
        self.records[label] = capture(safe.n, label)
        self.signatures[label] = safe.envelopes[label]

    def measure_spot_approval(self, safe, expiry):
        # Record the alternative first-use Permit2 approvals on the same empty-allowance parent.
        n = safe.n
        snap, time = n.rpc("evm_snapshot"), n.timestamp
        cap = 20_000 * UNIT
        safe.batch(
            "spot.approve",
            [
                (f.USDC, d.calldata("approve(address,uint256)", PERMIT2, cap)),
                (
                    PERMIT2,
                    d.calldata("approve(address,address,uint160,uint48)", f.USDC, ROUTER, cap, expiry),
                ),
            ],
        )
        self.save_safe(safe, "spot.approve")
        assert n.rpc("evm_revert", snap)
        n.timestamp = time

    def early_twin(self, safe, hook, managed, plain, swaps, wallet, quote, expiry, closing):
        n = safe.n
        snap, time = n.rpc("evm_snapshot"), n.timestamp
        cost = quote(plain, FULL)[0]
        safe.execute(
            "preview.bid", hook, d.calldata("bid(uint256,uint256,address)", 1, self.limit, safe.address)
        )
        premium = 20_000 * UNIT - wallet(safe.address)[1]
        assert n.rpc("evm_revert", snap)
        n.timestamp = time
        snap = n.rpc("evm_snapshot")
        early_partial = safe.read(
            f.QUOTER,
            f"quoteExactInputSingle(({d.KEY},bool,uint128,bytes))",
            f"({plain},true,{premium},0x)",
        )[0]
        before = wallet(safe.address)
        safe.execute("early.twin", ROUTER, safe.router(plain, FULL, cost, time + 120))
        self.save_safe(safe, "early.twin")
        assert difference(wallet(safe.address), before) == [FULL, -cost]
        self.early = {
            "pool": plain,
            "before": before,
            "after": wallet(safe.address),
            "cost": cost,
            "premiumInput": premium,
            "partialWETH": early_partial,
        }
        assert n.rpc("evm_revert", snap)
        n.timestamp = time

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
        n = safe.n
        initial = wallet(safe.address)
        assert initial == [0, 20_000 * UNIT]
        before_bid = v3.mixed.state(f, safe, wallet, hook)
        start_time = n.timestamp
        records = self.records
        setup_gas = {name: row["gasUsed"] for name, row in n.receipts.items()}
        for label in (
            "deploy.RangeCallHook",
            "deploy.RangeCallExerciseLens",
            "series.open",
            "writer.deposit",
            "plain.deposit",
            "path.bid.hook",
            "path.bid.plain",
            "seed.hook",
            "seed.plain",
            "safe.funding",
            "approval.writer",
            "approval.plainLP",
        ):
            records[label] = capture(n, label)
        self.save_safe(safe, "safe.approvals")

        def twin_parts():
            return {
                name: {
                    str(part): quote(plain, part)[0]
                    for part in sorted(
                        {part for i in (1, 2, 3) for part in (qty * i // 4, qty - qty * i // 4)}
                    )
                }
                for name, qty in OUT.items()
            }

        budget = json.loads((HERE / "budget.json").read_text())
        closing_order = budget["close"]["orders"][str(self.reserve_bps)]

        def census():
            result = v3.census(n, OUT)
            assert v3.stable(result) == v3.stable(self.pristine)
            routes = v3.mixed.quotes(f, plain, quote, result, OUT)
            routes["twinBudgetRemainder"] = quote(plain, closing_order["amount"])[0]
            return routes

        def router(route, name):
            return v3.mixed.winning_swap(
                f,
                route,
                name,
                safe.address,
                n.timestamp + 120,
                OUT[name],
                lambda key, holder, deadline: super(ScaleStudy, self).router(key, holder, deadline, OUT),
            )

        def check_restore(snap, time):
            assert n.rpc("evm_revert", snap)
            n.timestamp = time

        def balance(actor):
            return {"tokens": wallet(actor), "native": int(n.rpc("eth_getBalance", actor, "latest"), 16)}

        def sale(label, route, name, calls=None):
            before = balance(safe.address)
            gas_before = balance(safe.owner)["native"]
            if calls:
                safe.batch(label, calls)
            else:
                safe.execute(label, ROUTER, router(route, name))
            after = balance(safe.address)
            self.save_safe(safe, label)
            assert gas_before - balance(safe.owner)["native"] == records[label]["gasUsed"] * f.GAS_PRICE
            assert (
                after["native"] == before["native"] and after["tokens"][0] - before["tokens"][0] == FULL
            )
            return {"before": before["tokens"], "after": after["tokens"], "route": route}

        def withdraw(label):
            before = balance(plain_lp)
            withdraw_plain(label)
            after = balance(plain_lp)
            records[label] = capture(n, label)
            assert before["native"] - after["native"] == records[label]["gasUsed"] * f.GAS_PRICE
            return difference(after["tokens"], before["tokens"])

        base = n.rpc("evm_snapshot")
        ordinary_move = close_twins("ordinaryClose")
        for which in ("hook", "plain"):
            key = "path.ordinaryClose." + which
            records[key] = capture(n, key)
        at_close, close_time = n.rpc("evm_snapshot"), n.timestamp
        branch_parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
        controls = {}
        for order in ("buyerFirst", "writerFirst"):
            if order == "writerFirst":
                lp = withdraw(order + ".withdraw")
            route = census()
            route["twinSplitQuotes"] = twin_parts()
            buy = sale(order + ".spot", route, "full")
            cost = route["inputs"]["full"][route["winner"]["full"]]
            assert difference(buy["after"], buy["before"]) == [FULL, -cost]
            if order == "buyerFirst":
                lp = withdraw(order + ".withdraw")
            controls[order] = {"sale": buy, "proceeds": lp}
            if order == "buyerFirst":
                check_restore(at_close, close_time)
                assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == branch_parent

        check_restore(base, start_time)
        assert v3.mixed.state(f, safe, wallet, hook) == before_bid
        safe.execute(
            "scale.bid", hook, d.calldata("bid(uint256,uint256,address)", 1, self.limit, safe.address)
        )
        self.save_safe(safe, "scale.bid")
        premium = initial[1] - wallet(safe.address)[1]
        assert self.early["premiumInput"] == premium
        assert 0 < premium <= self.limit and safe.read(
            hook, "balanceOf(address,uint256)", safe.address, 1
        ) == [1]
        option_move = close_twins("optionClose")
        assert option_move == ordinary_move
        for which in ("hook", "plain"):
            key = "path.optionClose." + which
            records[key] = capture(n, key)
        route = census()
        route["twinSplitQuotes"] = twin_parts()
        assert route == controls["buyerFirst"]["sale"]["route"]
        quote_data = n.call(
            safe.address,
            lens,
            "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)",
            hook,
            1,
            FULL - TAIL,
            FULL - TAIL,
            0,
            "0x",
        )
        bought, claim, strike = d.words(quote_data)[:3]
        assert bought == FULL - TAIL
        exercise = d.calldata(
            "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)",
            1,
            bought,
            bought,
            claim,
            strike,
            "0x",
        )
        buy = sale("scale.cover", route, "tail", [(hook, exercise), (ROUTER, router(route, "tail"))])
        tail_cost = route["inputs"]["tail"][route["winner"]["tail"]]
        assert difference(buy["after"], buy["before"]) == [FULL, claim - strike - tail_cost]
        assert safe.read(hook, "balanceOf(address,uint256)", safe.address, 1) == [0]
        prev = balance(writer)
        n.invoke("scale.redeem", writer, hook, "redeem(uint256)", 1)
        after = balance(writer)
        records["scale.redeem"] = capture(n, "scale.redeem")
        assert prev["native"] - after["native"] == records["scale.redeem"]["gasUsed"] * f.GAS_PRICE
        payouts = difference(after["tokens"], prev["tokens"])
        return {
            "chainId": 31337,
            "anchors": anchors,
            "epoch": epoch,
            "hook": hook,
            "safe": safe.address,
            "owner": safe.owner,
            "writer": writer,
            "plainLP": plain_lp,
            "seriesReserve": self.reserve_bps,
            "bidCap": self.limit,
            "supplyLimitWETH": 20 * 10**18,
            "delivered": bought,
            "target": FULL,
            "residual": TAIL,
            "premium": premium,
            "strike": strike,
            "claim": claim,
            "earlyTwin": self.early,
            "setupGas": setup_gas,
            "deployedBytes": {
                name: len(bytes.fromhex(n.rpc("eth_getCode", address, "latest")[2:]))
                for name, address in (("RangeCallHook", hook), ("RangeCallExerciseLens", lens))
            },
            "markerDelta": option_move,
            "census": self.pristine,
            "funding": self.funding,
            "controlParent": branch_parent,
            "preBid": before_bid,
            "controls": controls,
            "option": buy,
            "redemption": payouts,
            "receipts": records,
            "authorizations": self.signatures,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reserve", type=int, choices=[20, 134], required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())
    row = next(
        day["call"]["119"] for day in rows["daily"] if day["call"]["119"].get("closeBlock") == 26_423_850
    )
    with f.fork(row["closeBlock"]) as n:
        study = ScaleStudy(v3.census(n, OUT), args.reserve)
        result = f.run(
            n,
            row,
            safe_batch=True,
            study=study,
            before_safe_bid=study.early_twin,
            fund_setup=study.seed,
            safe_funding=20_000 * UNIT,
            lot_weth=10,
        )
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
