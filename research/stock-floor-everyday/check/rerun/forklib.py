"""Private Anvil fork of Robinhood Chain 4663 plus read-only archive reads (stdlib only).

Copied from research/stock-floor-ant/forklib.py (default port 18700, allowed range 18700-18719, own cache). The archive endpoint is read from an environment variable,
CHAINSTACK_RPC_4663 unless $UHI_4663_RPC_VAR names another one. The URL is never printed, logged, written to
disk or put on a command line: Anvil receives it through Foundry's environment interpolation in a private
temporary foundry.toml, and every error message is redacted.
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

import socket
import types

HERE = Path(__file__).resolve().parents[2]  # VERIFIER COPY: the builder folder (PREREG.json)
ROOT = HERE.parents[1]


def _cast(*args):
    return subprocess.check_output(["cast", *map(str, args)], cwd=ROOT, text=True).strip()


def _words(raw):
    data = bytes.fromhex(raw.removeprefix("0x"))
    if len(data) % 32:
        raise ValueError("Invalid ABI word length")
    return [int.from_bytes(data[i:i + 32], "big") for i in range(0, len(data), 32)]


def _check(condition, message):
    if not condition:
        raise RuntimeError(message)


class _Node:
    """JSON-RPC over the Anvil IPC socket (same transport as demo/rangecall/run.py, copied so this folder is
    self-contained)."""

    def __init__(self, path):
        self.path = str(path)
        self.timestamp = 0

    def rpc(self, method, *params):
        payload = json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=list(params))).encode()
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(60)
            sock.connect(self.path)
            sock.sendall(payload + b"\n")
            data = bytearray()
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    raise RuntimeError(f"{method} received an empty response")
                data.extend(chunk)
                try:
                    reply = json.loads(data)
                    break
                except json.JSONDecodeError:
                    continue
        if "error" in reply:
            raise RuntimeError(f"{method}: {reply['error']}")
        return reply["result"]


_KEY = "(address,address,uint24,int24,address)"
demo = types.SimpleNamespace(
    cast=_cast, calldata=lambda signature, *args: _cast("calldata", signature, *args), words=_words, check=_check,
    Node=_Node, ZERO="0x" + "00" * 20, ZERO_WORD="0x" + "00" * 32, FACTORY="0x4e59b44847b379578588920ca78fbf26c0b4956c",
    KEY=_KEY, MODIFY=f"modifyLiquidity({_KEY},(int24,int24,int256,bytes32),bytes)",
    SWAP=f"swap({_KEY},(bool,int256,uint160),(bool,bool),bytes)")

CACHE = Path(os.environ["VCHECK_DIR"]) / "rerun-cache"  # VERIFIER COPY: a copy of the builder cache
ANVIL_PORT = int(os.environ.get("UHI_VCHECK_ANVIL_PORT", "18720"))  # refused if taken or outside 18700-18719
LOCAL_CHAIN_ID = 31337  # the fork answers with this chain id, so no signature made here can replay on 4663
_SECRETS = []


def _env():
    var = os.environ.get("UHI_4663_RPC_VAR", "CHAINSTACK_RPC_4663")
    url = os.environ.get(var, "").strip().strip('"').strip("'")
    if not url:
        raise SystemExit(f"Set {var} to the Robinhood Chain (4663) archive RPC endpoint")
    _SECRETS.append(url)
    m = re.match(r"https?://([^/]+)(/.*)?", url)
    if m:
        _SECRETS.append(m.group(1))
        if m.group(2) and len(m.group(2)) > 4:
            _SECRETS.append(m.group(2).strip("/"))
    return url


def redact(text):
    s = str(text)
    for secret in _SECRETS:
        s = s.replace(secret, "<redacted>")
    return re.sub(r"https?://\S+", "<url>", s)


class Archive:
    """Read-only JSON-RPC to the 4663 archive node."""

    ALLOWED = ("eth_call", "eth_getBlockByNumber", "eth_blockNumber", "eth_chainId", "eth_getCode", "eth_getLogs")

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
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(value))
        tmp.replace(path)  # atomic, so a concurrent reader never sees a partial file
        return value


class Fork(demo.Node):
    """Anvil fork over a Unix socket. Writes are only ever sent here, and only after a chain-id check."""

    def __init__(self, path):
        super().__init__(path)
        self.receipts = {}
        self.gas_price = None
        self.raw = []  # VERIFIER COPY: every transaction, raw receipt and balances, plus snapshot/revert events
        self.watch_addrs, self.watch_tokens = [], []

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
        self._capture(label, txid, receipt)
        if label:
            self.receipts[label] = dict(hash=txid, block=int(receipt["blockNumber"], 16), blockHash=receipt["blockHash"],
                                        gasUsed=int(receipt["gasUsed"], 16), status=status, sender=sender, to=to,
                                        timestamp=self.timestamp)
        return receipt

    def _bal(self, token, addr, block):
        data = "0x70a08231" + addr[2:].lower().rjust(64, "0")
        return str(int(super().rpc("eth_call", {"to": token, "data": data}, hex(block)), 16))

    def _capture(self, label, txid, receipt):
        """VERIFIER COPY: raw transaction, raw receipt, ERC20 balances at the parent block and at the tx block."""
        blk = int(receipt["blockNumber"], 16)
        tr = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
        tokens = set(t.lower() for t in self.watch_tokens)
        addrs = set(a.lower() for a in self.watch_addrs)
        for l in receipt["logs"]:
            if l["topics"] and l["topics"][0] == tr and len(l["topics"]) == 3:
                tokens.add(l["address"].lower())
                addrs.add("0x" + l["topics"][1][-40:])
                addrs.add("0x" + l["topics"][2][-40:])
        addrs.discard("0x" + "00" * 20)
        bals = {t: {a: [self._bal(t, a, blk - 1), self._bal(t, a, blk)] for a in sorted(addrs)} for t in sorted(tokens)}
        self.raw.append(dict(event="tx", label=label, hash=txid,
                             tx=super().rpc("eth_getTransactionByHash", txid), receipt=receipt, balances=bals,
                             head=super().rpc("eth_getBlockByNumber", "latest", False)["hash"]))

    def send(self, label, sender, to, signature, *args, expected_status=1):
        return self.tx(sender, demo.calldata(signature, *args), to, expected_status, label)

    def call(self, sender, to, signature, *args):
        return self.rpc("eth_call", {"from": sender, "to": to, "data": demo.calldata(signature, *args)}, "latest")

    def read(self, to, signature, *args):
        return demo.words(self.call(demo.ZERO, to, signature, *args))

    def snapshot(self):
        s = (self.rpc("evm_snapshot"), self.timestamp, self.rpc("eth_getBlockByNumber", "latest", False)["hash"])
        self.raw.append(dict(event="snapshot", id=s[0], head=s[2]))
        return s

    def revert(self, snap):
        sid, ts, head = snap
        demo.check(self.rpc("evm_revert", sid), "evm_revert failed")
        self.raw.append(dict(event="revert", id=sid, head=head))
        self.timestamp = ts
        demo.check(self.rpc("eth_getBlockByNumber", "latest", False)["hash"] == head, "Revert did not restore the parent")


def _port_free(port):
    import socket
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


@contextmanager
def fork(block, seed):
    url = _env()
    demo.check(18720 <= ANVIL_PORT <= 18739, "UHI_VCHECK_ANVIL_PORT must be in 18720-18739")
    demo.check(_port_free(ANVIL_PORT), f"Port {ANVIL_PORT} is in use; stop that process or set UHI_EVERYDAY_ANVIL_PORT")
    anvil = shutil.which("anvil")
    with tempfile.TemporaryDirectory(prefix="uhi-vcheck-fork-") as work:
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
                yield Fork(ipc)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
