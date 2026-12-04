"""Offline checks for opt-in one-hop exact-output routing. No chain or signing key required."""

from functools import lru_cache
from io import BytesIO
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import compare
import safe_prepare as builder
import spot_venues as venues
from check_safe import HOLDER, TOKEN0, TOKEN1, array, dynamic, word
from run import SERIES_SLOTS, slots_from_receipt

HOOK = "0x" + "44" * 20
LENS = "0x" + "55" * 20
HEAD = dict(number="0x3", hash="0x" + "66" * 32, timestamp="0x32")
PIN = dict(blockHash=HEAD["hash"], requireCanonical=True)


def packed(*values):
    return "0x" + "".join(f"{value:064x}" for value in values)


class VenueChecks(unittest.TestCase):
    def decision(self, v4, tiers, base=TOKEN0, mode="v3-and-v4"):
        """Capped entitlement leaves one real CLI choice: collect the claim and buy the target."""
        quote = TOKEN1 if base == TOKEN0 else TOKEN0
        opts = SimpleNamespace(
            chain_id=1,
            quoter=None,
            hook=HOOK,
            holder=HOLDER,
            lens=LENS,
            series=1,
            block=HEAD["hash"],
            spot_fee=None,
            spot_spacing=None,
            spot_pool_id=None,
            base_raw=175,
            base=None,
            spot_venues=mode,
        )

        def value(response):
            if isinstance(response, Exception):
                raise response
            return packed(*response)

        # Replace calldata *only* for the comparison fixture, exposing its ABI arguments.
        def rpc(method, *params):
            if method == "eth_chainId":
                return "0x1"
            if method == "eth_getBlockByHash":
                self.assertEqual(params, (HEAD["hash"], False))
                return HEAD
            obj, pin = params
            self.assertEqual(pin, PIN)
            if method == "eth_getCode":
                return "0x01"
            self.assertEqual((method, obj["from"]), ("eth_call", HOLDER))
            sig, *args = obj["data"]
            if sig.startswith("quoteExactOutputSingle"):
                if obj["to"] == builder.QUOTER:
                    direction = str(quote == TOKEN0).lower()
                    self.assertEqual(
                        args[0], f"(({TOKEN0},{TOKEN1},500,10,{compare.ZERO}),{direction},175,0x)"
                    )
                    return value(v4)
                self.assertEqual(obj["to"], venues.QUOTER_V2)
                token_in, token_out, amount, fee, limit = args[0][1:-1].split(",")
                self.assertEqual((token_in, token_out, amount, limit), (quote, base, "175", "0"))
                return value(tiers[int(fee)])
            if sig == "factory()":
                self.assertEqual((mode, obj["to"]), ("v3-and-v4", venues.QUOTER_V2))
                return packed(int(venues.FACTORY, 16))
            if sig.startswith("getPool("):
                self.assertEqual((obj["to"], *args[:2]), (venues.FACTORY, quote, base))
                fee = args[2]
                return packed(fee if fee in tiers else 0)
            receipt = [0] * 22
            receipt[0], receipt[9] = 4, 7
            return packed(
                *{
                    "poolManager()": [int(builder.MANAGER, 16)],
                    "poolKey()": [int(TOKEN0, 16), int(TOKEN1, 16), 500, 10, int(HOOK, 16)],
                    "baseIsCurrency0()": [int(base == TOKEN0)],
                    "decimals()": [18],
                    "phase(uint256)": [7],
                    "balanceOf(address,uint256)": [1],
                    SERIES_SLOTS: slots_from_receipt(receipt),
                    "balanceOf(address)": [2**250],
                    "claim(uint256)": [7],
                }[sig]
            )

        codehash = compare.cast("keccak", "0x01")
        with (
            patch.object(compare, "calldata", lambda *args: args),
            patch.dict(venues.RUNTIME_HASHES, {a: codehash for a in venues.RUNTIME_HASHES}),
        ):
            return compare.decision(rpc, opts)["cashPlusSpot"]

    def test_ties_and_fallback_in_both_orders(self):
        quote = [321, 2**96, 0, 123_456]
        pools = {100: quote, 500: quote, 3000: compare.Reverted("illiquid")}
        for base in (TOKEN0, TOKEN1):
            for v4, expected in (
                ([321, 60000], ("v4", 500)),
                ([322, 60000], ("v3", 100)),
                (compare.Reverted("illiquid"), ("v3", 100)),
            ):
                with self.subTest(base=base, expected=expected, v4=v4):
                    route = self.decision(v4, pools, base)
                    self.assertEqual((route["spotVenue"]["protocol"], route["spotVenue"]["fee"]), expected)
                    self.assertEqual((route["spotInputRaw"], route["netQuoteRaw"]), (321, 314))
                    self.assertEqual(
                        [c["status"] for c in route["spotCandidates"]][1:],
                        ["quoted", "quoted", "reverted", "no_pool"],
                    )

    def test_no_v3_pools_and_standalone_funded_claim(self):
        route = self.decision([315, 60000], {})
        self.assertEqual(route["spotVenue"]["protocol"], "v4")
        self.assertEqual([c["status"] for c in route["spotCandidates"]][1:], ["no_pool"] * 4)
        failed = self.decision(compare.Reverted("illiquid"), {})
        self.assertEqual(failed["status"], "unavailable")
        self.assertIsNone(failed["spotVenue"])
        self.assertEqual((failed["cashAction"], failed["cashClaimRaw"]), ("claim(uint256)", 7))
        legacy = self.decision([315, 60000], {}, mode="v4")
        self.assertNotIn("spotCandidates", legacy)
        self.assertEqual(legacy["netQuoteRaw"], route["netQuoteRaw"])

    def test_input_widths_and_error_propagation(self):
        # Exactly one over each router/Permit2 integer maximum, then the largest allowed input.
        too_large = self.decision([2**128, 1], {100: [2**160, 1, 0, 1]})
        self.assertEqual(
            [row["status"] for row in too_large["spotCandidates"]][:2],
            ["exceeds_router", "exceeds_permit2"],
        )
        self.assertIsNone(too_large["spotVenue"])
        for cost, protocol in ((2**128 - 1, "v4"), (2**160 - 1, "v3")):
            v4 = [cost, 1] if protocol == "v4" else compare.Reverted("illiquid")
            self.assertEqual(self.decision(v4, {100: [2**160 - 1, 1, 0, 1]})["spotInputRaw"], cost)
        for invalid in ([0, 1, 0, 1], [1, 0, 0, 1], [1, 2**160, 0, 1], [1, 1, 2**32, 1], [9]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.decision([315, 60000], {100: invalid})
        for invalid in ([0, 1], [1]):
            with self.assertRaises(ValueError):
                self.decision(invalid, {100: [3, 1, 0, 1]})
        for v4, v3 in (
            (RuntimeError("archive unavailable"), [2, 1, 0, 1]),
            ([3, 5], RuntimeError("archive unavailable")),
        ):
            with self.assertRaisesRegex(RuntimeError, "archive unavailable"):
                self.decision(v4, {100: v3})

    def test_fixed_input_ranks_full_outputs_and_preserves_dust_and_price_limit_results(self):
        pools = {100: TOKEN1, 500: TOKEN1, 3000: TOKEN1, 10000: None}
        expected = {100: 9, 500: 12, 3000: 12}

        def read(to, function, params):
            self.assertEqual(to, venues.QUOTER_V2)
            self.assertTrue(function.startswith("quoteExactInputSingle("))
            token_in, token_out, size, tier, _ = params.strip("()").split(",")
            self.assertEqual((token_in, token_out, size), (TOKEN1, TOKEN0, "10"))
            return [expected[int(tier)], 2**96, 0, 1]

        v4 = dict(protocol="v4", fee=500, poolId=HEAD["hash"])

        def choose(v4_output):
            return venues.quote_choices(
                read, compare.Reverted, pools, TOKEN1, TOKEN0, 10, v4, v4_output, exact_input=True
            )

        winner, rows = choose(11)
        self.assertEqual(
            (winner["protocol"], winner["fee"], winner["inputRaw"], winner["outputRaw"]),
            ("v3", 500, "10", "12"),
        )
        self.assertEqual(rows[-1]["status"], "no_pool")
        self.assertEqual(choose(12)[0]["protocol"], "v4")
        expected[500] = expected[3000] = 0
        self.assertEqual(choose(0)[1][0]["status"], "no_output")
        self.assertEqual(choose(0)[1][2]["status"], "no_output")
        near_limit = lambda *_: [1000, 4295128740, 0, 1]
        winner, rows = venues.quote_choices(
            near_limit, compare.Reverted, pools, TOKEN1, TOKEN0, 10, v4, 8, exact_input=True
        )
        self.assertEqual(winner["protocol"], "v4")
        self.assertEqual(rows[1]["status"], "full_input_unconfirmed")

    def test_entry_venue_distinguishes_fixed_budget_full_target_and_bid(self):
        # One amount returned by each quoter is the ask, the other is the output.
        # The hook premium is independent of both spot quotes.
        def entry(budget, v4_available=True, v3_available=True, phase="Auction"):
            out = dict(hook=HOOK, holder=HOLDER, series=1, requestedBaseRaw=100, phase=phase,
                       quoteToken=TOKEN1, spot=dict(quoter=builder.QUOTER, poolKey="key", zeroForOne=False),
                       comparison={})
            def read(to, method, *args):
                if to == HOOK:
                    return [7, 0, 120, 0, 0]
                if to == builder.QUOTER:
                    if not v4_available:
                        raise compare.Reverted("illiquid")
                    amount = int(args[0].split(",")[-2])
                    return [100 if "ExactOutput" in method else amount - 1, 50]
                self.assertEqual(to, venues.QUOTER_V2)
                asset_in, asset_out, amount, _, _ = args[0][1:-1].split(",")
                self.assertEqual((asset_in, asset_out), (TOKEN1, TOKEN0))
                return [98 if "ExactOutput" in method else int(amount), 5000, 0, 50]

            def mixed(amount, v4_quote, *, exact_input):
                pools = {100: HOOK if v3_available else None}
                best, rows = venues.quote_choices(read, compare.Reverted, pools, TOKEN1, TOKEN0, amount,
                                                  {"protocol": "v4"}, v4_quote, exact_input=exact_input)
                return best, dict(spotVenue=best, spotCandidates=rows)

            def uint(_, method, *args):
                return 7 if method.startswith("bid(") else 150

            return compare.compare_entry(out, read, uint, budget, mixed)

        data = entry(10)
        self.assertEqual((data["bid"]["premiumRaw"], data["bid"]["baseReceivedNowRaw"]), (7, 0))
        for key, amounts in (("spotAtPremium", (7, 7)), ("spotAtEntryBudget", (10, 10)), ("spotFull", (98, 100))):
            row = data[key]
            self.assertEqual((row["quoteSpendRaw"], row["baseReceivedRaw"]), amounts)
            self.assertEqual((row["spotVenue"]["protocol"], row["spotVenue"]["fee"]), ("v3", 100))
        change = data["spotWithBidChange"]
        self.assertEqual((change["maxBidPremiumRaw"], change["quoteSpendRaw"], change["baseReceivedRaw"],
                          change["maxCombinedQuoteSpendRaw"]), (7, 3, 3, 10))
        self.assertEqual(entry(7)["spotWithBidChange"]["status"], "hold")
        self.assertEqual(entry(6)["spotWithBidChange"]["status"], "unavailable")
        large = entry(500)["spotWithBidChange"]
        self.assertEqual((large["swapKind"], large["maxCombinedQuoteSpendRaw"], large["guaranteedUnspentEntryQuoteRaw"]),
                         ("exactOutput", 105, 45))
        self.assertEqual(entry(10, False, False)["spotWithBidChange"]["status"], "unavailable")
        self.assertEqual(entry(10, phase="Live")["spotWithBidChange"]["status"], "unavailable")
        self.assertEqual(entry(500)["spotAtEntryBudget"]["swapKind"], "exactOutput")
        self.assertEqual(entry(0)["spotAtEntryBudget"]["status"], "hold")
        self.assertEqual(entry(10, False)["spotAtPremium"]["spotVenue"]["protocol"], "v3")
        self.assertEqual(entry(10, True, False)["spotFull"]["spotVenue"]["protocol"], "v4")
        self.assertEqual(entry(10, False, False)["spotFull"]["status"], "unavailable")
        inactive = entry(10, phase="Live")
        self.assertEqual(inactive["spotAtPremium"]["status"], "unavailable")
        self.assertEqual(inactive["spotAtEntryBudget"]["quoteSpendRaw"], 10)

    def test_net_close_ceiling_rejects_incompatible_cli_modes_before_rpc(self):
        from contextlib import redirect_stderr
        from io import StringIO
        import sys

        common = ["compare.py", "--rpc", "http://127.0.0.1", "--holder", HOLDER, "--hook", HOOK, "--series", "1"]
        exact = ["--base-raw", "1", "--safe-route", "cashPlusSpot"]
        for extra in (exact + ["--before-bid"], ["--base-raw", "1"], ["--base", "1", "--safe-route", "physical"],
                      ["--quote-budget-raw", "1", "--safe-route", "cashPlusSpot"],
                      ["--liquidate", "--safe-route", "cashOnly"]):
            with patch.object(sys, "argv", common+extra+["--max-close-net-quote-raw","0"]), redirect_stderr(StringIO()) as log, self.assertRaises(SystemExit):
                compare.main()
            self.assertIn("exact BASE cashPlusSpot", log.getvalue())
        for n in (-1,2**256):
            with patch.object(sys, "argv", common+exact+["--max-close-net-quote-raw",str(n)]), redirect_stderr(StringIO()) as log, self.assertRaises(SystemExit):
                compare.main()
            self.assertIn("nonnegative uint256", log.getvalue())

    def test_factory_discovery_rejects_missing_provenance_and_malformed_pool(self):
        def rpc(method, address, pin):
            self.assertEqual((method, pin), ("eth_getCode", PIN))
            return "0x01"

        def pools(factory, address):
            def read(to, sig, *args):
                if to == venues.QUOTER_V2:
                    return factory
                return address

            return venues.find_pools(rpc, PIN, read, TOKEN1, TOKEN0)

        with self.assertRaisesRegex(ValueError, "runtime"):
            pools([], [])
        codehash = compare.cast("keccak", "0x01")
        with patch.dict(venues.RUNTIME_HASHES, {a: codehash for a in venues.RUNTIME_HASHES}):
            with self.assertRaisesRegex(ValueError, "factory"):
                pools([int(HOOK, 16)], [])
            for malformed in ([], [1, 2], [2**160]):
                with self.assertRaisesRegex(ValueError, "pool address"):
                    pools([int(venues.FACTORY, 16)], malformed)

    def test_holder_transport_accepts_pinned_implementation_read(self):
        result = packed(int(builder.USDC_IMPLEMENTATION, 16))
        rpc = compare.rpc_transport("http://127.0.0.1")
        with patch.object(compare, "urlopen", return_value=BytesIO(compare.json.dumps({"result": result}).encode())) as request:
            self.assertEqual(rpc("eth_getStorageAt", builder.USDC, builder.USDC_IMPLEMENTATION_SLOT, PIN), result)
            payload = compare.json.loads(request.call_args.args[0].data)
            self.assertEqual(payload["params"], [builder.USDC, builder.USDC_IMPLEMENTATION_SLOT, PIN])

    def test_scoped_approval_fails_closed_after_usdc_upgrade(self):
        def reads(method, *args):
            self.assertEqual(args[-1], PIN)
            if method == "eth_getStorageAt":
                self.assertEqual(args[:-1], (builder.USDC, builder.USDC_IMPLEMENTATION_SLOT))
                return self.implementation_word
            self.assertEqual(method, "eth_getCode")
            return "0x01"
        self.implementation_word = packed(int(builder.USDC_IMPLEMENTATION, 16))
        digest = compare.cast("keccak", "0x01")
        with patch.dict(builder.USDC_APPROVAL_RUNTIMES, {a: digest for a in builder.USDC_APPROVAL_RUNTIMES}):
            self.assertTrue(builder.known_usdc_approval(reads, PIN))
            with patch.dict(builder.USDC_APPROVAL_RUNTIMES, {builder.USDC_IMPLEMENTATION: "0x" + "00" * 32}):
                self.assertFalse(builder.known_usdc_approval(reads, PIN))
            self.implementation_word = packed(int(TOKEN0, 16))
            self.assertFalse(builder.known_usdc_approval(reads, PIN))

    def test_temporary_grants_only_replace_short_or_expired_layers(self):
        for token in (TOKEN0, TOKEN1):
            for erc20, amount, expiry, erc_changed, permit_changed in (
                (8, 10, 51, True, False),
                (10, 11, 49, False, True),
                (0, 0, 0, True, True),
                (10, 10, 170, False, False),
            ):
                def read(to, signature, *args):
                    return [erc20] if to == token else [amount, expiry, 7]

                # Exercise the currency ordering separately from the production USDC allowlist.
                with patch.object(builder, "USDC", token):
                    auth, reason = builder.authorizations(read, HOLDER, token, None, 0, 10, None, 170, 50, scoped=True)
                if erc_changed:
                    _, unsupported = builder.authorizations(read, HOLDER, token, None, 0, 10, None, 170, 50, scoped=True)
                    self.assertIn("Ethereum USDC", unsupported)
                self.assertIsNone(reason)
                scope = auth["scopedSpotApproval"]
                self.assertEqual((scope["erc20Replaced"], scope["permit2Replaced"]), (erc_changed, permit_changed))
                self.assertEqual(auth["lastValidTimestamp"], 170 if permit_changed else min(170, expiry))
                self.assertEqual(auth["permit2Nonce"], "7")
                before, after = builder.scoped_spot_calls(token, auth)
                existing = bool(erc_changed and erc20)
                self.assertEqual([x["to"] for x in before],
                                 [token] * (int(erc_changed) + int(existing)) + [builder.PERMIT2] * int(permit_changed))
                self.assertEqual([x["to"] for x in after], [token] * int(erc_changed) + [builder.PERMIT2] * int(permit_changed))
                if erc_changed:
                    self.assertEqual(after[0]["data"], compare.calldata("approve(address,uint256)", builder.PERMIT2, 0))
                    if existing:
                        self.assertEqual(before[0]["data"], after[0]["data"])
                if permit_changed:
                    self.assertEqual(after[-1]["data"], compare.calldata("approve(address,address,uint160,uint48)",token,builder.ROUTER,0,170))

    def test_safe_command_recipient_maximum_and_reversed_path(self):
        signature = lru_cache(None)(lambda s: compare.cast("sig", s))
        codehash = compare.cast("keccak", "0x01")
        for base, quote in ((TOKEN0, TOKEN1), (TOKEN1, TOKEN0)):
            maximum = 321 if base == TOKEN0 else 2**128 + 321
            route = self.decision(compare.Reverted("illiquid"), {500: [maximum, 1, 0, 1]}, base)
            route["cashTransaction"]["data"] = compare.calldata("claim(uint256)", 1)
            data = dict(
                block=dict(number=3, hash=HEAD["hash"], timestamp=50),
                holder=HOLDER,
                hook=HOOK,
                lens=LENS,
                series=1,
                requestedBaseRaw=175,
                chainId=1,
                baseToken=base,
                quoteToken=quote,
                baseDecimals=18,
                quoteDecimals=18,
                poolManager=builder.MANAGER,
                spot=dict(
                    quoter=builder.QUOTER,
                    poolId="0x" + "77" * 32,
                    zeroForOne=quote == TOKEN0,
                    poolKey=f"({TOKEN0},{TOKEN1},500,10,{compare.ZERO})",
                ),
                phase="KnockedOut",
                holderRight=1,
                holderQuoteBalanceRaw=maximum - 7,
                cashPlusSpot=route,
            )

            receipt = [0] * 22
            receipt[0], receipt[4], receipt[9] = 4, 400, 7

            def rpc(method, obj, pin):
                self.assertEqual(pin, PIN)
                if method == "eth_getCode":
                    return "0x01"
                self.assertEqual(method, "eth_call")
                selector = obj["data"][:10]
                if selector == signature("simulateAndRevert(address,bytes)"):
                    raise compare.Reverted("Safe simulation", packed(1, 0))
                return packed(
                    *{
                        signature(sig): result
                        for sig, result in (
                            ("masterCopy()", [int(builder.SAFE, 16)]),
                            ("poolManager()", [int(builder.MANAGER, 16)]),
                            ("getOwners()", [32, 1, int(HOLDER, 16)]),
                            ("getThreshold()", [1]),
                            ("nonce()", [9]),
                            (SERIES_SLOTS, slots_from_receipt(receipt)),
                            ("allowance(address,address)", [maximum]),
                            ("allowance(address,address,address)", [maximum, 180, 0]),
                            (builder.HASH_TX, [1]),
                        )
                    }[selector]
                )

            with (
                patch.object(builder, "PROXY_HASH", codehash),
                patch.dict(builder.RUNTIMES, {a: codehash for a in builder.RUNTIMES}),
            ):
                result = builder.prepare(rpc, data, "cashPlusSpot", ttl_seconds=120)
                funded = builder.prepare(rpc, data, "cashPlusSpot", scoped_spot_approval=True)
                self.assertEqual(funded["safeTransaction"], result["safeTransaction"])
                self.assertEqual(len(funded["innerCalls"]), 2)
                expected = maximum - 7
                for limit in (expected, 2**256 - 1):
                    checked = builder.prepare(rpc, data, "cashPlusSpot", max_close_net_quote_raw=limit)
                    self.assertEqual(checked["closeQuoteLimit"]["maximumNetDebitRaw"], str(expected))
                    self.assertEqual(checked["closeQuoteLimit"]["shortfallRaw"], "0")
                    self.assertEqual({k: v for k,v in checked.items() if k != "closeQuoteLimit"}, result)
                for limit in (0, expected - 1):
                    refused = builder.prepare(rpc, data, "cashPlusSpot", max_close_net_quote_raw=limit)
                    self.assertEqual(refused["closeQuoteLimit"]["shortfallRaw"], str(expected - limit))
                    self.assertEqual(refused["status"], "unavailable")
                    self.assertFalse({"safeTransaction", "safeTransactionHash", "innerCalls"} & refused.keys())
                # A live zero-BASE exercise must guarantee the full cash amount before buying spot.
                protected = compare.calldata(compare.EXERCISE, 1, 0, 0, 7, 0, "0x")
                active_route = dict(route, cashTransaction={"data": protected})
                active = dict(data, phase="Live", cashPlusSpot=active_route, holderHookAllowanceRaw=0)
                self.assertEqual(builder.prepare(rpc, active, "cashPlusSpot", max_close_net_quote_raw=expected)["status"], "prepared")
                loose = compare.calldata(compare.EXERCISE, 1, 0, 0, 6, 0, "0x")
                active_route["cashTransaction"] = {"data": loose}
                self.assertNotIn("safeTransaction", builder.prepare(rpc, active, "cashPlusSpot", max_close_net_quote_raw=expected))
                # A funded receipt can make the spot purchase a net credit or exactly free.
                for amount in (maximum, maximum + 1, 2**256 - 1):
                    receipt[9] = amount
                    credited = dict(data, cashPlusSpot=dict(route, cashClaimRaw=amount, netQuoteRaw=maximum-amount))
                    checked = builder.prepare(rpc, credited, "cashPlusSpot", max_close_net_quote_raw=0)
                    self.assertEqual(checked["status"], "prepared")
                    self.assertEqual(checked["closeQuoteLimit"]["maximumNetDebitRaw"], str(maximum-amount))
                receipt[9] = 8
                mismatched = builder.prepare(rpc, data, "cashPlusSpot", max_close_net_quote_raw=expected)
                self.assertNotIn("safeTransaction", mismatched)
                receipt[9] = 7
                def short_grant(layer):
                    def read(method, obj, pin):
                        if method == "eth_call" and obj["data"][:10] == signature(layer):
                            return packed(maximum - 1, 180, 0) if layer.count("address") == 3 else packed(maximum - 1)
                        return rpc(method, obj, pin)
                    return read
                only_permit = builder.prepare(short_grant("allowance(address,address,address)"), data, "cashPlusSpot", scoped_spot_approval=True)
                self.assertEqual(only_permit["status"], "prepared")
                self.assertEqual([x["to"] for x in only_permit["innerCalls"]], [HOOK,builder.PERMIT2,builder.ROUTER,builder.PERMIT2])
                unknown = builder.prepare(short_grant("allowance(address,address)"), data, "cashPlusSpot", scoped_spot_approval=True)
                self.assertEqual(unknown["status"], "unavailable")
                self.assertIn("Ethereum USDC", unknown["reason"])
                not_capped = builder.prepare(rpc, dict(data, phase="Live"), "cashPlusSpot", scoped_spot_approval=True)
                self.assertEqual(not_capped["status"], "unavailable")
                with patch.object(builder, "simulate", return_value=dict(status="unknown", reason="unconfirmed")):
                    no_plan = builder.prepare(rpc, data, "cashPlusSpot", scoped_spot_approval=True)
                    self.assertNotIn("safeTransaction", no_plan)
                v4 = self.decision([75, 60000], {}, base)
                v4["cashTransaction"]["data"] = route["cashTransaction"]["data"]
                control = builder.prepare(rpc, dict(data, cashPlusSpot=v4), "cashPlusSpot", ttl_seconds=120)
            self.assertEqual(control["ordinaryPool"], data["spot"])
            self.assertEqual(control["v4ReferencePool"], data["spot"])
            self.assertEqual(result["v4ReferencePool"], data["spot"])
            self.assertEqual(
                result["ordinaryPool"],
                dict(
                    protocol="v3",
                    pool=f"0x{500:040x}",
                    fee=500,
                    quoter=venues.QUOTER_V2,
                    tokenIn=quote,
                    tokenOut=base,
                ),
            )
            self.assertEqual(result["status"], "prepared")
            tx = result["safeTransaction"]
            self.assertEqual((tx["operation"], tx["to"], tx["nonce"]), (1, builder.MULTISEND, "9"))
            calls = result["innerCalls"]
            self.assertEqual(tx["data"], builder.multisend(calls))
            self.assertEqual(
                (calls[0]["to"], calls[0]["data"], calls[1]["to"]),
                (HOOK, compare.calldata("claim(uint256)", 1), builder.ROUTER),
            )
            router_data = calls[1]["data"]
            self.assertEqual(router_data[:10], signature("execute(bytes,bytes[],uint256)"))
            body = bytes.fromhex(router_data[10:])
            self.assertEqual((dynamic(body, word(body, 0)), word(body, 2)), (b"\x01", 170))
            (swap,) = array(body[word(body, 1) :])
            self.assertEqual([word(swap, i) for i in (0, 1, 2, 4)], [int(HOLDER, 16), 175, maximum, 1])
            self.assertEqual(dynamic(swap, word(swap, 3)), bytes.fromhex(base[2:] + "0001f4" + quote[2:]))


if __name__ == "__main__":
    unittest.main()
