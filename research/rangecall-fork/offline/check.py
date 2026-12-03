"""Regression checks for the bounded offline reviewer checkpoint."""

from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
import unittest
from unittest.mock import patch

import foundry_release
from replay import HERE, compare_choices, f, run


class OfflineChoice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = HERE / "fixture"
        cls.manifest = json.loads((fixture / "manifest.json").read_text())
        cls.state = (fixture / "state.json.gz").read_bytes()

    def replay(self, route, manifest=None):
        with (
            patch.object(f, "archive", side_effect=AssertionError("Unexpected archive read")),
            redirect_stdout(io.StringIO()),
        ):
            return run(manifest or self.manifest, self.state, route)

    def test_sibling_choices_and_fresh_repeated_signature(self):
        inventory, cash, repeat = (self.replay(route) for route in ("inventory", "cash", "inventory"))
        self.assertEqual(inventory["localParent"], cash["localParent"])
        self.assertEqual(inventory["walletAfter"], [750_000_000_000_000_000, 643_999_172])
        self.assertEqual(cash["walletAfter"], [750_000_000_000_000_000, 621_969_093])
        for choice in (inventory, cash):
            writer, ordinary = choice["writerWallet"], choice["ordinaryWallet"]
            self.assertEqual(writer["before"], writer["afterExercise"])
            self.assertEqual(writer["before"], self.manifest["initialWriter"])
            self.assertEqual([a - b for a, b in zip(writer["afterRedemption"], writer["afterExercise"])],
                             choice["writerProceeds"])
            self.assertEqual([a - b for a, b in zip(ordinary["afterWithdrawal"], ordinary["before"])],
                             choice["ordinaryProceeds"])
        self.assertEqual(inventory["ordinaryProceeds"], cash["ordinaryProceeds"])
        self.assertEqual(inventory["ownerAuthorization"], repeat["ownerAuthorization"])
        self.assertNotEqual(
            inventory["ownerAuthorization"]["innerHash"], cash["ownerAuthorization"]["innerHash"]
        )
        self.assertNotEqual(inventory["relay"], repeat["relay"])
        self.assertNotEqual(inventory["localTransaction"]["hash"], repeat["localTransaction"]["hash"])

    def test_two_signed_choices_conserve_token_atoms(self):
        with redirect_stdout(io.StringIO()):
            result = compare_choices(self.manifest, self.state)
        changes = result["tokenChanges"]
        self.assertEqual(changes["holder"]["usdcAtoms"], 22_030_079)
        self.assertEqual(changes["writer"]["wethWei"], -683_634_796_190_046_459)
        self.assertEqual(changes["spotPool"]["usdcAtoms"], -1_256_869_567)
        for unit in ("wethWei", "usdcAtoms"):
            self.assertEqual(sum(row[unit] for row in changes.values()), 0)
        self.assertGreater(result["extraGasCostWei"]["holderRelayer"], 0)
        self.assertLess(result["extraGasCostWei"]["writerRedemption"], 0)

    def test_changed_checkpoint_and_wrong_authorization(self):
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            run(self.manifest, self.state[:-1], "inventory")
        damaged = deepcopy(self.manifest)
        damaged["routes"]["cash"]["authorization"] = self.manifest["routes"]["inventory"]["authorization"]
        with self.assertRaises(AssertionError):
            self.replay("cash", damaged)

    def test_reject_unverified_foundry_before_opening_archive(self):
        with (
            patch.object(foundry_release.platform, "system", return_value="Darwin"),
            patch.object(foundry_release.platform, "machine", return_value="arm64"),
            patch.dict(foundry_release.ASSETS, {("Darwin", "arm64"): ("darwin_arm64", 4, "0" * 64)}),
            patch.object(foundry_release, "urlopen", return_value=io.BytesIO(b"test")),
            patch.object(foundry_release.tarfile, "open", side_effect=AssertionError("Unverified archive opened")),
            redirect_stdout(io.StringIO()),
            self.assertRaisesRegex(ValueError, "SHA-256"),
            foundry_release.temporary_foundry(),
        ):
            self.fail("Unverified tools became available")


if __name__ == "__main__":
    unittest.main()
