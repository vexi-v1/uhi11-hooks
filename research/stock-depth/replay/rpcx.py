"""Minimal read-only JSON-RPC client for chain 4663 (stdlib only).

The endpoint is taken from the environment variable UHI_RPC_4663 and is never printed, logged or written: every
error message passes through redact(). Only eth_call / eth_getCode / eth_getBlockByNumber / eth_getStorageAt /
eth_getTransactionReceipt style reads are issued; nothing is signed or sent.
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

_URL = os.environ.get("UHI_RPC_4663", "")


def redact(text):
    s = str(text)
    if _URL:
        s = s.replace(_URL, "<rpc>")
    return re.sub(r"https?://\S+", "<url>", s)


class RpcError(Exception):
    pass


class Rpc:
    def __init__(self, timeout=60):
        if not _URL:
            raise SystemExit("set UHI_RPC_4663 in the environment (archive RPC for chain 4663)")
        self.timeout = timeout
        self.n = 0
        self.lock = threading.Lock()

    def _post(self, payload):
        data = json.dumps(payload).encode()
        last = None
        for attempt in range(8):
            try:
                req = urllib.request.Request(_URL, data=data, headers={"Content-Type": "application/json", "User-Agent": "research-client"})
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    out = json.loads(r.read())
                with self.lock:
                    self.n += 1
                return out
            except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as e:
                last = e
                time.sleep(min(30, 0.5 * 2 ** attempt))
        raise RpcError(redact(f"rpc failed after retries: {last!r}"))

    def call(self, method, params):
        for attempt in range(6):
            out = self._post({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
            if "error" in out:
                msg = redact(out["error"])
                if any(k in msg.lower() for k in ("rate", "429", "timeout", "temporar")) and attempt < 5:
                    time.sleep(1 + attempt * 2)
                    continue
                raise RpcError(msg)
            return out["result"]
        raise RpcError("retries exhausted")

    def batch(self, calls):
        """calls: list of (method, params). Returns results in order (None where the item errored)."""
        if not calls:
            return []
        for attempt in range(6):
            out = self._post([{"jsonrpc": "2.0", "id": i, "method": m, "params": p} for i, (m, p) in enumerate(calls)])
            if isinstance(out, dict):
                msg = redact(out.get("error"))
                if attempt < 5:
                    time.sleep(1 + attempt * 2)
                    continue
                raise RpcError(msg)
            byid = {o["id"]: o for o in out}
            res = [byid.get(i, {}).get("result") for i in range(len(calls))]
            bad = [i for i in range(len(calls)) if "error" in byid.get(i, {"error": 1})]
            if bad and attempt < 5 and all(any(k in str(byid.get(i, {}).get("error", "rate")).lower() for k in ("rate", "429", "limit", "timeout")) for i in bad):
                time.sleep(1 + attempt * 2)
                continue
            return res
        raise RpcError("batch retries exhausted")

    def eth_call(self, to, data, block):
        return self.call("eth_call", [{"to": to, "data": data}, hex(block) if isinstance(block, int) else block])
