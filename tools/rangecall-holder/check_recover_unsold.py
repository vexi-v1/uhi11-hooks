"""Regression checks for pinned Safe preparation on either side of an unsold-series close."""

import unittest
from unittest.mock import patch

import recover_unsold as recovery
from compare import Reverted, cast
from run import SERIES_SLOTS, slots_from_receipt
from safe_prepare import HASH_TX

HOLDER, HOOK = ("0x" + b * 20 for b in ("55", "77"))
BLOCK = "0x" + "ab" * 32


def encoded(*values):
    return "0x" + "".join(f"{x:064x}" for x in values)


class Chain:
    def __init__(self, phase=3, shares=4, base0=False):
        self.phase, self.shares, self.base0 = phase, shares, int(base0)
        self.calls = []
        self.preview = True
        self.sim = True
        self.digest = 12345
        self.code = {
            a: hex(16 + i)
            for i, a in enumerate(
                (HOLDER, recovery.MANAGER, recovery.SAFE, recovery.MULTISEND, recovery.MULTICALL)
            )
        }
        self.hashes = {
            self.code[a]: h
            for a, h in {
                HOLDER: recovery.PROXY_HASH,
                recovery.MULTICALL: recovery.MULTICALL_HASH,
                **{a: recovery.RUNTIMES[a] for a in (recovery.MANAGER, recovery.SAFE, recovery.MULTISEND)},
            }.items()
        }
        self.selectors = {
            cast("sig", sig): sig
            for sig in (
                "masterCopy()",
                "poolManager()",
                "poolKey()",
                "baseIsCurrency0()",
                "getOwners()",
                "getThreshold()",
                "nonce()",
                "phase(uint256)",
                "sharesOf(uint256,address)",
                SERIES_SLOTS,
                "redeem(uint256)",
                "aggregate((address,bytes)[])",
                "simulateAndRevert(address,bytes)",
                HASH_TX,
            )
        }

    def __call__(self, method, *args):
        if method == "eth_chainId":
            return "0x7a69"
        if method in ("eth_getBlockByNumber", "eth_getBlockByHash"):
            return dict(number="0x55", timestamp="0x11", hash=BLOCK)
        assert args[-1] == {"blockHash": BLOCK, "requireCanonical": True}
        if method == "eth_getCode":
            return self.code[args[0]]
        assert method == "eth_call"
        tx = args[0]
        assert tx["from"] == HOLDER
        sig = self.selectors[tx["data"][:10]]
        self.calls.append(sig)
        closed = slots_from_receipt([6, 0, 0, 0, 0, 10, 0, 0, 0, 0, 0, 0, 0, 21, 37] + [0] * 6)
        pre = slots_from_receipt([1, 0, 0, 0, 0, 10] + [0] * 15)
        if sig == "simulateAndRevert(address,bytes)":
            raise Reverted("reverted", encoded(int(self.sim), 0))
        if sig == "aggregate((address,bytes)[])":
            if not self.preview:
                raise RuntimeError("preview unavailable")
            return encoded(85, 64, 2, 64, 96, 0, 448, *closed)
        answers = {
            "masterCopy()": [int(recovery.SAFE, 16)],
            "poolManager()": [int(recovery.MANAGER, 16)],
            "poolKey()": [1, 2, 500, 10, int(HOOK, 16)],
            "baseIsCurrency0()": [self.base0],
            "getOwners()": [32, 1, 99],
            "getThreshold()": [1],
            "nonce()": [3],
            "phase(uint256)": [self.phase],
            "sharesOf(uint256,address)": [self.shares, 0],
            SERIES_SLOTS: closed if self.phase == 9 else pre,
            "redeem(uint256)": [8, 14],
            HASH_TX: [self.digest],
        }
        return encoded(*answers[sig])

    def prepare(self):
        with patch.object(recovery, "cast", side_effect=lambda _, code: self.hashes[code]):
            return recovery.prepare_recovery(self, HOLDER, HOOK, 7, BLOCK)


class RecoveryChecks(unittest.TestCase):
    def test_void_simulates_then_batches_close_and_redeem(self):
        c = Chain()
        plan = c.prepare()
        self.assertEqual(plan["status"], "prepared")
        self.assertEqual(plan["baseToken"], "0x" + f"{2:040x}")
        self.assertEqual(
            plan["expectedPayout"], dict(baseRaw="8", quoteRaw="14", source="simulated close receipt")
        )
        self.assertEqual([x["action"] for x in plan["innerCalls"]], ["close", "redeem"])
        self.assertTrue(
            all(x["to"] == HOOK and x["value"] == "0" and x["operation"] == 0 for x in plan["innerCalls"])
        )
        self.assertEqual(plan["safeTransaction"]["data"], recovery.multisend(plan["innerCalls"]))
        self.assertEqual(plan["safeTransaction"]["nonce"], "3")
        self.assertEqual(plan["safeTransactionHash"], encoded(12345))

    def test_third_party_closed_refresh_only_redeems_other_token_order(self):
        plan = Chain(phase=9, base0=True).prepare()
        self.assertEqual(plan["status"], "prepared")
        self.assertEqual(plan["baseToken"], "0x" + f"{1:040x}")
        self.assertEqual(plan["quoteToken"], "0x" + f"{2:040x}")
        self.assertEqual([x["action"] for x in plan["innerCalls"]], ["redeem"])
        self.assertEqual([plan["expectedPayout"][k] for k in ("baseRaw", "quoteRaw")], ["8", "14"])

    def test_unavailable_preview_is_unknown_and_failed_batch_has_no_payload(self):
        c = Chain()
        c.preview = False
        plan = c.prepare()
        self.assertEqual(plan["status"], "prepared")
        self.assertIsNone(plan["expectedPayout"]["baseRaw"])
        self.assertIsNone(plan["expectedPayout"]["quoteRaw"])
        c.sim = False
        plan = c.prepare()
        self.assertEqual(plan["status"], "unavailable")
        self.assertNotIn("safeTransaction", plan)

    def test_no_shares_early_or_sold_has_no_transaction(self):
        for c in [
            Chain(shares=0),
            Chain(phase=9, shares=0),
            *(Chain(phase=p) for p in (0, 1, 2, 4, 5, 6, 7, 8)),
        ]:
            plan = c.prepare()
            self.assertEqual(plan["status"], "unavailable")
            self.assertNotIn("safeTransaction", plan)
            self.assertNotIn("simulateAndRevert(address,bytes)", c.calls)


if __name__ == "__main__":
    unittest.main()
