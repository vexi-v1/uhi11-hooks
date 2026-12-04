"""Offline boundary checks for the Safe builder. The pinned fork test exercises the full public CLI."""
import unittest

import compare  # Select the same Foundry helpers as the public CLI.
import safe_prepare as builder

TOKEN0 = "0x" + "11" * 20
TOKEN1 = "0x" + "22" * 20
HOLDER = "0x" + "33" * 20


def word(data, index):
    return int.from_bytes(data[index * 32:index * 32 + 32], "big")


def dynamic(data, offset):
    size = word(data[offset:], 0)
    return data[offset + 32:offset + 32 + size]


def array(data):
    size = word(data, 0)
    elements = data[32:]
    return [dynamic(elements, word(elements, i)) for i in range(size)]


class BuilderChecks(unittest.TestCase):
    def test_both_erc20_directions(self):
        key = f"({TOKEN0},{TOKEN1},500,5,{compare.ZERO})"
        for base, quote in [(TOKEN0, TOKEN1), (TOKEN1, TOKEN0)]:
            zero_for_one = quote == TOKEN0
            data = builder.router_call(key, zero_for_one, base, quote, 175, 321, 1599)
            self.assertEqual(data[:10], compare.cast("sig", "execute(bytes,bytes[],uint256)"))
            body = bytes.fromhex(data[10:])
            self.assertEqual((dynamic(body, word(body, 0)), word(body, 2)), (b"\x10", 1599))
            (plan,) = array(body[word(body, 1):])
            self.assertEqual(dynamic(plan, word(plan, 0)), bytes.fromhex("080c0f"))
            swap, settle, take = array(plan[word(plan, 1):])
            params = swap[word(swap, 0):]
            self.assertEqual([word(params, i) for i in range(8)],
                             [int(TOKEN0, 16), int(TOKEN1, 16), 500, 5, 0, int(zero_for_one), 175, 321])
            self.assertEqual(dynamic(params, word(params, 8)), b"")
            self.assertEqual([word(settle, i) for i in range(2)], [int(quote, 16), 321])
            self.assertEqual([word(take, i) for i in range(2)], [int(base, 16), 175])

    def test_sale_spends_exact_prefunded_base_and_requires_minimum_quote(self):
        key = f"({TOKEN0},{TOKEN1},500,5,{compare.ZERO})"
        for base, quote in [(TOKEN0, TOKEN1), (TOKEN1, TOKEN0)]:
            data = builder.sale_call(key, base == TOKEN0, base, quote, 175, 321, 1599)
            body = bytes.fromhex(data[10:])
            self.assertEqual((dynamic(body, word(body, 0)), word(body, 2)), (b"\x10", 1599))
            (plan,) = array(body[word(body, 1):])
            self.assertEqual(dynamic(plan, word(plan, 0)), bytes.fromhex("060b0f"))
            swap, settle, take = array(plan[word(plan, 1):])
            params = swap[word(swap, 0):]
            self.assertEqual([word(params, i) for i in (5, 6, 7)], [int(base == TOKEN0), 175, 321])
            self.assertEqual([word(settle, i) for i in range(3)], [int(base, 16), 175, 0])
            self.assertEqual([word(take, i) for i in range(2)], [int(quote, 16), 321])

    def test_three_allowances_and_expiry(self):
        def check(hook=15, token=20, permit=20, expiry=99, series_expiry=101, fail=False):
            def read(addr, method, *args):
                if fail:
                    raise RuntimeError("Missing pinned read")
                if addr == TOKEN0:
                    self.assertEqual((method, args), ("allowance(address,address)", (HOLDER, builder.PERMIT2)))
                    return [token]
                self.assertEqual((addr, method, args), (builder.PERMIT2, "allowance(address,address,address)",
                                                       (HOLDER, TOKEN0, builder.ROUTER)))
                return [permit, expiry, 0]
            return builder.authorizations(read, HOLDER, TOKEN0, hook, 15, 20, series_expiry, 110, 50)

        self.assertIsNone(check()[1])
        for args in (dict(hook=14), dict(token=19), dict(permit=19), dict(expiry=50), dict(series_expiry=51),
                     dict(fail=True), dict(permit=2**160)):
            self.assertIsNotNone(check(**args)[1])

    def test_batch_has_no_payload_for_unavailable_route_or_unknown_wallet(self):
        decision = dict(block=dict(number=1, hash="0x" + "11"*32, timestamp=50), holder=HOLDER,
                        hook=TOKEN0, lens=TOKEN1, series=1, requestedBaseRaw=5, chainId=1,
                        baseToken=TOKEN1, quoteToken=TOKEN0, baseDecimals=18, quoteDecimals=6,
                        poolManager=builder.MANAGER, spot=dict(quoter=builder.QUOTER),
                        phase="Live", holderRight=1, partialPlusSpot=dict(status="conditional", spotInputRaw=20))
        def no_code(method, address, pin):
            self.assertEqual((method, address, pin),
                             ("eth_getCode", HOLDER, dict(blockHash=decision["block"]["hash"], requireCanonical=True)))
            return "0x"
        for change in ({}, {"phase": "Lapsed"}, {"holderRight": 0}, {"chainId": 42},
                       {"partialPlusSpot": dict(status="unavailable", reason="Not enough spot liquidity")}):
            result = builder.prepare(no_code, {**decision, **change}, "partialPlusSpot")
            self.assertEqual(result["status"], "unavailable")
            self.assertNotIn("safeTransaction", result)

    def test_safe_simulation_envelope(self):
        def simulation(raw):
            def rpc(method, tx, pin):
                self.assertEqual((method, tx["to"], pin), ("eth_call", HOLDER, {"blockHash": "fixed"}))
                raise compare.Reverted("reverted", raw)
            return builder.simulate(rpc, HOLDER, "0x", {"blockHash": "fixed"})["status"]
        self.assertEqual(simulation("0x" + f"{1:064x}" + "00" * 32), "succeeded")
        self.assertEqual(simulation("0x" + "00" * 64), "reverted")
        for raw in (None, {}, "0x", "0x" + f"{1:064x}", "0x" + f"{2:064x}" + "00" * 32):
            self.assertEqual(simulation(raw), "unknown")


if __name__ == "__main__":
    unittest.main()
