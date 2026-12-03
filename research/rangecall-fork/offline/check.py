"""Regression checks for the bounded offline reviewer checkpoint."""

from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
import unittest
from unittest.mock import patch

from replay import HERE, f, run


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

    def test_changed_checkpoint_and_wrong_authorization(self):
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            run(self.manifest, self.state[:-1], "inventory")
        damaged = deepcopy(self.manifest)
        damaged["routes"]["cash"]["authorization"] = self.manifest["routes"]["inventory"]["authorization"]
        with self.assertRaises(AssertionError):
            self.replay("cash", damaged)


if __name__ == "__main__":
    unittest.main()
