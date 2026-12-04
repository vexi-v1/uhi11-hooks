"""Private Anvil fork of Robinhood Chain 4663 plus read-only archive reads (stdlib only).

The archive endpoint is read by variable NAME from the env file whose path is in $UHI_4663_RPC_ENV
(variable CHAINSTACK_RPC_4663 unless $UHI_4663_RPC_VAR says otherwise). The URL is never printed,
logged, written to disk or put on a command line: Anvil receives it through Foundry's environment
interpolation in a private temporary foundry.toml, and every error message is redacted.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "demo/rangecall"))
import run as demo  # noqa: E402  (cast, calldata, words, check, Node, initcode, KEY, MODIFY, SWAP ...)

CACHE = HERE / "cache"
ANVIL_PORT = 18463  # fixed, unique to this study; the script refuses to start if it is taken
LOCAL_CHAIN_ID = 31337  # the fork answers with this chain id, so no signature made here can replay on 4663
_SECRETS = []


def _env():
    path = os.environ.get("UHI_4663_RPC_ENV")
    if not path:
        raise SystemExit("Set UHI_4663_RPC_ENV to the env file that defines the 4663 archive RPC")
    var = os.environ.get("UHI_4663_RPC_VAR", "CHAINSTACK_RPC_4663")
    values = {}
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip().strip('"').strip("'")
    if not values.get(var):
        raise SystemExit(f"{var} is not defined in the env file")
    url = values[var]
    _SECRETS.append(url)
    m = re.match(r"https?://([^/]+)(/.*)?", url)
    if m and m.group(2) and len(m.group(2)) > 4:
        _SECRETS.append(m.group(2).strip("/"))
    return url


def redact(text):
    s = str(text)
    for secret in _SECRETS:
        s = s.replace(secret, "<redacted>")
    return re.sub(r"https?://\S+", "<url>", s)


class Archive:
    """Read-only JSON-RPC to the 4663 archive node: eth_call, eth_getBlockByNumber, eth_blockNumber only."""

    ALLOWED = ("eth_call", "eth_getBlockByNumber", "eth_blockNumber", "eth_chainId", "eth_getCode")

    def __init__(self):
        self._url = _env()
        self.requests = 0

    def rpc(self, method, *params):
        if method not in self.ALLOWED:
            raise ValueError("archive transport is read-only")
        body = json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=list(params))).encode()
        for attempt in range(5):
            try:
                req = urllib.request.Request(self._url, data=body, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    reply = json.load(r)
                self.requests += 1
                if "error" in reply:
                    raise RuntimeError(redact(f"{method}: {reply['error']}"))
                return reply["result"]
            except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
                if attempt == 4:
                    raise RuntimeError(redact(f"{method} failed: {type(exc).__name__}")) from None
                time.sleep(1 + attempt)

    def cached(self, name, fn):
        CACHE.mkdir(exist_ok=True)
        path = CACHE / f"{name}.json"
        if path.exists():
            return json.loads(path.read_text())
        value = fn()
        path.write_text(json.dumps(value))
        return value


class Fork(demo.Node):
    """Anvil fork over a Unix socket. Writes are only ever sent here, and only after a chain-id check."""

    def __init__(self, path):
        super().__init__(path)
        self.receipts = {}
        self.gas_price = None

    def rpc(self, method, *params):
        if method.startswith(("eth_send", "anvil_", "evm_")):
            demo.check(super().rpc("eth_chainId") == hex(LOCAL_CHAIN_ID), "Refusing to write: not the local fork")
        return super().rpc(method, *params)

    def tx(self, sender, data, to=None, expected_status=1, label=None, value=0, gas=30_000_000):
        self.timestamp += 1
        self.rpc("evm_setNextBlockTimestamp", self.timestamp)
        t = {"from": sender, "data": data, "gas": hex(gas), "gasPrice": hex(self.gas_price), "value": hex(value)}
        if to is not None:
            t["to"] = to
        txid = self.rpc("eth_sendTransaction", t)
        receipt = None
        for _ in range(600):
            receipt = self.rpc("eth_getTransactionReceipt", txid)
            if receipt:
                break
            time.sleep(0.02)
        demo.check(receipt is not None, f"Missing receipt at {label}")
        status = int(receipt["status"], 16)
        if status != expected_status:
            try:
                trace = self.rpc("debug_traceTransaction", txid, {"tracer": "callTracer"})
                def deepest(c, depth=0):
                    best = (depth, c.get("to"), c.get("error"), c.get("output", "")[:202]) if c.get("error") else None
                    for sub in c.get("calls", []) or []:
                        r = deepest(sub, depth + 1)
                        if r and (best is None or r[0] > best[0]):
                            best = r
                    return best
                print("revert trace:", deepest(trace), file=sys.stderr)
            except Exception as exc:  # diagnostics only
                print("trace failed", redact(exc), file=sys.stderr)
        demo.check(status == expected_status, f"{label}: status {status}, expected {expected_status} ({txid})")
        if label:
            self.receipts[label] = dict(hash=txid, block=int(receipt["blockNumber"], 16), blockHash=receipt["blockHash"],
                                        gasUsed=int(receipt["gasUsed"], 16), status=status, sender=sender, to=to,
                                        timestamp=self.timestamp)
        return receipt

    def send(self, label, sender, to, signature, *args, expected_status=1):
        return self.tx(sender, demo.calldata(signature, *args), to, expected_status, label)

    def call(self, sender, to, signature, *args):
        return self.rpc("eth_call", {"from": sender, "to": to, "data": demo.calldata(signature, *args)}, "latest")

    def read(self, to, signature, *args):
        return demo.words(self.call(demo.ZERO, to, signature, *args))

    def snapshot(self):
        return self.rpc("evm_snapshot"), self.timestamp, self.rpc("eth_getBlockByNumber", "latest", False)["hash"]

    def revert(self, snap):
        sid, ts, head = snap
        demo.check(self.rpc("evm_revert", sid), "evm_revert failed")
        self.timestamp = ts
        demo.check(self.rpc("eth_getBlockByNumber", "latest", False)["hash"] == head, "Revert did not restore the parent")


def _port_free(port):
    import socket
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


@contextmanager
def fork(block, seed=4663011):
    url = _env()
    demo.check(_port_free(ANVIL_PORT), f"Port {ANVIL_PORT} is in use; stop that process first")
    anvil = shutil.which("anvil")
    with tempfile.TemporaryDirectory(prefix="uhi-4663-fork-", dir="/tmp") as work:
        ipc = Path(work) / "node.ipc"
        (Path(work) / "foundry.toml").write_text('[rpc_endpoints]\nuhi_4663 = "${UHI_4663_ARCHIVE}"\n')
        args = [anvil, "--fork-url", "uhi_4663", "--fork-block-number", str(block), "--chain-id", str(LOCAL_CHAIN_ID),
                "--host", "127.0.0.1", "--port", str(ANVIL_PORT), "--ipc", str(ipc), "--mnemonic-seed-unsafe", str(seed),
                "--no-rate-limit", "--quiet"]
        env = {**os.environ, "UHI_4663_ARCHIVE": url}
        with subprocess.Popen(args, cwd=work, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as proc:
            try:
                for _ in range(600):
                    if proc.poll() is not None:
                        raise RuntimeError(redact("Anvil exited: " + proc.stderr.read().decode(errors="replace")[-400:]))
                    if ipc.exists():
                        break
                    time.sleep(0.1)
                else:
                    raise RuntimeError("Timed out waiting for the Anvil IPC socket")
                node = Fork(ipc)
                yield node
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
