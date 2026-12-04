"""Minimal independent JSON-RPC client for the checker (no code shared with the replay under test).

The endpoint is read by variable name from the .secrets env file and is never printed or written."""
import gzip
import json
import os
import time
import urllib.request
from pathlib import Path

ENV = Path(os.environ.get("CHECK_ENV_FILE", "rpc.env"))
HERE = Path(__file__).resolve().parent
CACHE = HERE / "cache"
CACHE.mkdir(exist_ok=True)


def _url(var="CHAINSTACK_RPC_4663"):
    for line in ENV.read_text().splitlines():
        line = line.strip()
        if line.startswith("export "):
            line = line[7:]
        if line.startswith(var + "="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(f"{var} not found in env file")


class Rpc:
    def __init__(self):
        self._u = _url()
        self.n = 0

    def call(self, method, params, tries=8):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        for k in range(tries):
            try:
                req = urllib.request.Request(self._u, data=body, headers={"Content-Type": "application/json", "User-Agent": "rpc-check"})
                with urllib.request.urlopen(req, timeout=90) as r:
                    res = json.loads(r.read())
                self.n += 1
                if "error" in res:
                    raise RpcErr(str(res["error"].get("message", ""))[:200])
                return res["result"]
            except RpcErr:
                raise
            except Exception as e:  # network; never include the URL
                time.sleep(1 + k)
                last = type(e).__name__
        raise RuntimeError(f"rpc failed after retries ({last})")


class RpcErr(Exception):
    pass


def cached(name, fn):
    p = CACHE / name
    if p.exists():
        with gzip.open(p, "rt") as f:
            return json.load(f)
    v = fn()
    with gzip.open(p, "wt") as f:
        json.dump(v, f)
    return v
