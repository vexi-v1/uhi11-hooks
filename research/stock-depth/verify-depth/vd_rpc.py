"""Independent verifier: minimal read-only JSON-RPC client (stdlib). Endpoint from os.environ['UHI_RPC_4663'];
never printed, logged or written. Only eth_call / eth_getLogs / eth_getBlockByNumber are issued."""
import json
import os
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

URL = os.environ["UHI_RPC_4663"]


def _red(s):
    return re.sub(r"https?://\S+", "<url>", str(s).replace(URL, "<rpc>"))


class Rpc:
    def __init__(self):
        self.n = 0

    def _post(self, payload):
        body = json.dumps(payload).encode()
        err = None
        for k in range(8):
            try:
                req = urllib.request.Request(URL, body, {"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=90) as f:
                    self.n += 1
                    return json.loads(f.read())
            except Exception as e:  # noqa: BLE001
                err = _red(e)
                time.sleep(0.5 * 2 ** k)
        raise RuntimeError("rpc failed: " + err)

    def call(self, method, params):
        r = self._post({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        if "error" in r:
            return {"__error__": _red(r["error"])}
        return r["result"]

    def many(self, reqs, threads=8):
        """reqs: list of (method, params). Returns results in order (errors as {'__error__': msg})."""
        with ThreadPoolExecutor(threads) as ex:
            return list(ex.map(lambda mp: self.call(*mp), reqs))

    def eth_call(self, to, data, block):
        return ("eth_call", [{"to": to, "data": data}, hex(block)])
