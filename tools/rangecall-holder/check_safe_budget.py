"""Decode the fixed-budget Safe payload and exercise the public builder's pinned-read decisions."""

import unittest
from unittest.mock import patch

from check_safe import HOLDER, TOKEN0, TOKEN1, array, builder, compare, dynamic, word
from run import SERIES_SLOTS, slots_from_receipt


HOOK = "0x" + "44" * 20
LENS = "0x" + "55" * 20
OWNER = "0x" + "66" * 20
EXERCISE = "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)"
PIN = {"blockHash": "0x" + "ab" * 32, "requireCanonical": True}


def encoded(*values):
    return "0x" + "".join(f"{value:064x}" for value in values)


class BudgetBuilder(unittest.TestCase):
    def prepare(
        self,
        *,
        reverse=False,
        direct=False,
        cap=False,
        explicit=None,
        status=None,
        simulation="success",
        v3=False,
        entry_kind=None,
    ):
        base, quote = (TOKEN1, TOKEN0) if reverse else (TOKEN0, TOKEN1)
        quantity, strike, cash = (0, 0, 27) if cap else (45, 34, 7)
        budget = strike - cash if direct else 100
        spot_in = budget + cash - strike
        spot_out = 63 if spot_in else 0
        predicted = quantity + spot_out
        name = "cashPlusSpot" if cap else "inventoryPlusSpot"
        route = dict(
            status=status or ("simulated" if direct else "conditional"),
            exerciseBaseRaw=quantity,
            grossStrikeRaw=strike,
            cashClaimRaw=cash,
            spotInputRaw=spot_in,
            spotBaseRaw=spot_out,
            baseReceivedRaw=predicted,
            netQuoteRaw=budget,
        )
        if v3:
            selected = dict(
                protocol="v3",
                fee=500,
                pool=TOKEN0,
                inputRaw=str(spot_in),
                outputRaw=str(spot_out),
                status="quoted",
            )
            route.update(spotVenue=selected, spotCandidates=[selected])
        decision = dict(
            mode="quoteBudget",
            chainId=31337,
            block=dict(hash=PIN["blockHash"], timestamp=100, number=5),
            holder=HOLDER,
            hook=HOOK,
            lens=LENS,
            series=1,
            quoteToken=quote,
            baseToken=base,
            quoteDecimals=6,
            baseDecimals=18,
            spot=dict(
                poolKey=f"({TOKEN0},{TOKEN1},500,5,{builder.ZERO})",
                zeroForOne=quote == TOKEN0,
                quoter=builder.QUOTER,
            ),
            poolManager=builder.MANAGER,
            phase="KnockedOut" if cap else "Live",
            holderRight=1,
            closingBudgetRaw=budget,
            minimumBaseRaw=explicit or 0,
            holderQuoteBalanceRaw=100,
            **{name: route},
        )
        if not cap:
            decision["holderHookAllowanceRaw"] = strike - cash
        read = {
            HOLDER: {
                "masterCopy()": [int(builder.SAFE, 16)],
                "getOwners()": [32, 1, int(OWNER, 16)],
                "getThreshold()": [1],
                "nonce()": [7],
                builder.HASH_TX: [123],
            },
            HOOK: {SERIES_SLOTS: slots_from_receipt([0] * 4 + [200] + [0] * 17), EXERCISE: [quantity, strike, cash]},
        }
        if not direct:
            read.update(
                {
                    builder.ROUTER: {"poolManager()": [int(builder.MANAGER, 16)]},
                    quote: {"allowance(address,address)": [spot_in]},
                    builder.PERMIT2: {"allowance(address,address,address)": [spot_in, 300, 0]},
                }
            )
        if entry_kind:
            name = "bidPlusSpot"
            entry_route = dict(status=status or "quoted", swapKind=entry_kind,
                               maxBidPremiumRaw=7, maxCombinedQuoteSpendRaw=80,
                               quoteSpendRaw=73, baseReceivedRaw=63)
            if v3:
                entry_route.update(spotVenue=route["spotVenue"], spotCandidates=route["spotCandidates"])
            decision.update(mode="beforeBid", phase="Auction", holderRight=0, entryBudgetRaw=80,
                            requestedBaseRaw=63 if entry_kind == "exactOutput" else 100,
                            bid=dict(status="simulated", premiumRaw=7), spotWithBidChange=entry_route)
        selectors = {
            (addr, compare.cast("sig", sig)): encoded(*values)
            for addr, calls in read.items()
            for sig, values in calls.items()
        }
        simulate = compare.cast("sig", "simulateAndRevert(address,bytes)")
        codes = {HOLDER: builder.PROXY_HASH, **builder.RUNTIMES}
        requests = []

        def rpc(method, target, pin):
            self.assertEqual(pin, PIN)
            if method == "eth_getCode":
                if direct:
                    self.assertIn(target, (HOLDER, builder.SAFE, builder.MANAGER))
                return "runtime-" + target
            self.assertEqual(method, "eth_call")
            addr, sel = target["to"], target["data"][:10]
            requests.append((addr, sel))
            if sel == simulate:
                self.assertFalse(direct)
                self.assertEqual(addr, HOLDER)
                result = {"success": encoded(1, 0), "failure": encoded(0, 0), "unknown": "0x"}[simulation]
                raise compare.Reverted("simulated", result)
            return selectors[addr, sel]

        cast = builder.cast

        def mock_cast(command, *args):
            if command == "keccak" and args[0].startswith("runtime-"):
                return codes[args[0][8:]]
            return cast(command, *args)

        with patch.object(builder, "cast", mock_cast):
            result = builder.prepare(rpc, decision, name, minimum_supplied=explicit is not None)
        return decision, result, requests

    def test_entry_caps_bid_and_spot_in_one_safe_envelope(self):
        for reverse in (False, True):
            for v3 in (False, True):
                for kind in ("exactInput", "exactOutput"):
                    with self.subTest(reverse=reverse, v3=v3, kind=kind):
                        decision, plan, _ = self.prepare(reverse=reverse, v3=v3, entry_kind=kind)
                        self.assertEqual(plan["status"], "prepared")
                        self.assertEqual(plan["maximumCombinedQuoteRaw"], "80")
                        bid, spot = plan["innerCalls"]
                        self.assertEqual(bid["to"], HOOK)
                        self.assertEqual(bid["data"], compare.calldata("bid(uint256,uint256,address)", 1, 7, HOLDER))
                        self.assertEqual(spot["to"], builder.ROUTER)
                        self.assertEqual(spot["data"][:10], compare.cast("sig", "execute(bytes,bytes[],uint256)"))
                        self.assertEqual(plan["safeTransaction"]["data"], builder.multisend([bid, spot]))
                        self.assertEqual(plan["safeTransaction"]["operation"], 1)
                        self.assertEqual(plan["authorizations"]["hookDueRaw"], "7")
                        self.assertEqual(plan["authorizations"]["routerMaximumQuoteRaw"], "73")
                        self.assertEqual(plan["routerAuthorizationUntil"], 199)
        for outcome in ("failure", "unknown"):
            _, plan, _ = self.prepare(entry_kind="exactInput", simulation=outcome)
            self.assertEqual(plan["status"], "unavailable")
            self.assertNotIn("safeTransaction", plan)
        _, hold, _ = self.prepare(entry_kind="exactInput", status="hold")
        self.assertEqual(hold["status"], "unavailable")

    def test_budget_and_minimum_for_both_token_orders(self):
        for reverse in (False, True):
            for explicit in (None, 0, 80):
                with self.subTest(reverse=reverse, minimum=explicit):
                    decision, plan, _ = self.prepare(reverse=reverse, explicit=explicit)
                    self.assertEqual(plan["status"], "prepared")
                    minimum = 108 if explicit is None else explicit
                    self.assertEqual(
                        (plan["minimumSource"], int(plan["minimumBaseRaw"]), int(plan["expectedBaseRaw"])),
                        ("pinnedQuote" if explicit is None else "user", minimum, 108),
                    )
                    self.assertEqual(int(plan["closingBudgetRaw"]), int(plan["netQuoteRaw"]))
                    first, spot = plan["innerCalls"]
                    self.assertEqual(first["data"], builder.calldata(EXERCISE, 1, 45, 45, 7, 34, "0x"))
                    out_min = max(0, minimum - 45)
                    body = bytes.fromhex(spot["data"][10:])
                    self.assertEqual((dynamic(body, word(body, 0)), word(body, 2)), (b"\x10", 220))
                    (program,) = array(body[word(body, 1) :])
                    self.assertEqual(dynamic(program, word(program, 0)), bytes.fromhex("060c0f"))
                    swap, settle, take = array(program[word(program, 1) :])
                    params = swap[word(swap, 0) :]
                    self.assertEqual([word(params, i) for i in (5, 6, 7)], [int(reverse), 73, out_min])
                    self.assertEqual(
                        [word(settle, i) for i in range(2)], [int(decision["quoteToken"], 16), 73]
                    )
                    self.assertEqual(
                        [word(take, i) for i in range(2)], [int(decision["baseToken"], 16), out_min]
                    )
                    self.assertEqual(34 - 7 + 73, int(plan["closingBudgetRaw"]))

    def test_v3_fixed_input_uses_the_forward_path_and_cumulative_user_minimum(self):
        for reverse in (False, True):
            decision, plan, _ = self.prepare(reverse=reverse, explicit=100, v3=True)
            self.assertEqual(plan["status"], "prepared")
            call = plan["innerCalls"][1]
            self.assertEqual([call["exactQuoteRaw"], call["minimumBaseRaw"]], ["73", "55"])
            body = bytes.fromhex(call["data"][10:])
            self.assertEqual(dynamic(body, word(body, 0)), bytes.fromhex("00"))
            (swap,) = array(body[word(body, 1) :])
            self.assertEqual([word(swap, i) for i in (0, 1, 2, 4)], [int(HOLDER, 16), 73, 55, 1])
            path = decision["quoteToken"][2:] + "0001f4" + decision["baseToken"][2:]
            self.assertEqual(dynamic(swap, word(swap, 3)), bytes.fromhex(path))

    def test_inventory_only_and_funded_cap(self):
        _, direct, requests = self.prepare(direct=True)
        self.assertEqual(direct["status"], "prepared")
        self.assertEqual(direct["safeTransaction"]["operation"], 0)
        self.assertEqual(
            (direct["router"], direct["permit2"], direct["multiSendCallOnly"]), (None, None, None)
        )
        self.assertEqual(len(direct["innerCalls"]), 1)
        self.assertLessEqual(int(direct["netQuoteRaw"]), int(direct["closingBudgetRaw"]))
        self.assertTrue(all(addr in (HOLDER, HOOK) for addr, _ in requests))
        _, cap, _ = self.prepare(cap=True)
        first, spot = cap["innerCalls"]
        self.assertEqual(first["data"], builder.calldata("claim(uint256)", 1))
        self.assertEqual(cap["lastValidTimestamp"], 220)
        self.assertEqual(cap["authorizations"]["hookDueRaw"], "0")
        self.assertEqual(int(spot["exactQuoteRaw"]) - 27, int(cap["closingBudgetRaw"]))

    def test_unavailable_never_leaks_a_transaction(self):
        for args in (
            {"explicit": 109, "status": "below_minimum"},
            {"explicit": 109},
            {"simulation": "failure"},
            {"simulation": "unknown"},
        ):
            with self.subTest(args=args):
                _, result, _ = self.prepare(**args)
                self.assertEqual(result["status"], "unavailable")
                self.assertNotIn("safeTransaction", result)
                self.assertNotIn("safeTransactionHash", result)


if __name__ == "__main__":
    unittest.main()
