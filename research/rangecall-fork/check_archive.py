"""Exercise transient pinned reads and permanent failures without a public RPC."""

from contextlib import redirect_stderr
from io import BytesIO, StringIO
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

# Use the same entry point as the hosted rehearsal; run.py also loads the token demo named run.
fork = runpy.run_path(str(Path(__file__).with_name("run.py")))
read = fork["archive"]
scope = read.__globals__
pin = {"blockHash": "0x" + "ab" * 32, "requireCanonical": True}


def reply(**fields):
    return BytesIO(json.dumps(dict(id=1, jsonrpc="2.0", **fields)).encode())


class ArchiveReads(unittest.TestCase):
    def call(self, outcomes, fail=None):
        requests = []
        queue = iter(outcomes)

        def fetch(req, timeout):
            requests.append(json.loads(req.data))
            self.assertEqual(timeout, 10)
            outcome = next(queue)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        with patch.dict(scope, {"urlopen": fetch}), patch.object(scope["time"], "sleep") as sleep:
            with redirect_stderr(StringIO()):
                if fail:
                    with self.assertRaisesRegex(RuntimeError, fail):
                        read("eth_call", {"to": fork["STATE"], "data": "0x01"}, pin)
                else:
                    self.assertEqual(read("eth_call", {"to": fork["STATE"], "data": "0x01"}, pin), "0xbeef")
            self.assertEqual(sleep.call_count, len(requests) - 1)
        self.assertEqual(len(requests), len(outcomes))
        self.assertTrue(all(r == requests[0] and r["params"][-1] == pin for r in requests))

    def test_temporary_transport_and_rpc_errors_repeat_the_identical_read(self):
        self.call(
            [TimeoutError(), reply(error=dict(code=-32005, message="rate limit")), reply(result="0xbeef")]
        )

    def test_missing_state_reverts_and_http_denials_fail_without_retry(self):
        self.call([reply(error=dict(code=3, message="execution reverted: timed out"))], "JSON-RPC 3")
        self.call([reply(error=dict(code=-32000, message="missing trie node"))], "JSON-RPC -32000")
        self.call([HTTPError("private-url", 403, "Forbidden", {}, None)], "HTTP 403")
        self.call([HTTPError("private-url", 429, "", {"Retry-After": "60"}, None)], "HTTP 429")

    def test_recovery_is_bounded_and_writes_are_excluded(self):
        self.call([HTTPError("private-url", 503, "", {}, None) for _ in range(3)], r"3/3 \(HTTP 503\)")
        with self.assertRaisesRegex(ValueError, "only accepts"):
            read("eth_sendRawTransaction", "0x00")


if __name__ == "__main__":
    unittest.main()
