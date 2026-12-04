"""Shared helpers for the stock-pool volume ranking (read-only JSON-RPC, stdlib only).

RPC endpoints are read from an env file by variable NAME (default file below, override with STOCK_POOLS_ENV_FILE).
The URL value is never printed, logged or written: every error message passes through `redact()`.
Raw getLogs pages are cached under ./cache (gitignored) so a rerun makes no repeat requests.
"""
import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE / "cache"
RESULTS = HERE / "results"
ENV_FILE = Path(os.environ.get(
    "STOCK_POOLS_ENV_FILE",
    "rpc.env"))
EVIDENCE = Path("prior-evidence/uhi11-liquidity-20261118")

# Robinhood Chain 4663 constants (verified by eth_getCode / calls in 03-infra.py and 02-swaps.py)
PM = "0x8366a39cc670b4001a1121b8f6a443a643e40951"
STATE_VIEW = "0xf3334192d15450cdd385c8b70e03f9a6bd9e673b"
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
WETH = "0x0bd7d308f8e1639fab988df18a8011f41eacad73"
ETH = "0x0000000000000000000000000000000000000000"
ETHUSDG_V3 = "0x52e65b17fb6e5ba00ed806f37afcd2daa50271ca"  # v3 WETH/USDG 0.01 %: ETH/USD reference
REF_POOL_V3 = "0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3"  # NVDA/USDG v3 0.05 %; its factory() is the v3 factory
MC3 = "0xca11bde05977b3631167028862be2a173976ca11"
HEAD0 = 116875114  # head of the 2026-11-17 evidence (corrpairs / hooked4663)

T_V3_SWAP = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
T_V4_SWAP = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"
T_V4_INIT = "0xdd466e674ea557f56295e2d0218a125ea4b4f0f6f3307b95f85e6110838d6438"
T_V3_POOLCREATED = "0x783cca1c0412dd0d695e784568c96da2e9c22ff989357a2e8b1d9b2b4e6b7118"
T_V4_MODLIQ = "0xf208f4912782fd25c7f114ca3723a2d5dd6f3bcc3ac8db5af63baa85f711d5ec"

_SECRETS = []


def load_env(path=ENV_FILE):
    env = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip().strip('"').strip("'")
        env[k.strip()] = v
        if v:
            _SECRETS.append(v)
            m = re.match(r"https?://([^/]+)(/.*)?", v)
            if m and m.group(2) and len(m.group(2)) > 4:
                _SECRETS.append(m.group(2).strip("/"))
    return env


def redact(text):
    s = str(text)
    for sec in _SECRETS:
        if sec:
            s = s.replace(sec, "<redacted>")
    return re.sub(r"https?://\S+", "<url>", s)


class Rpc:
    def __init__(self, var, chain_id=None, label=None, timeout=60):
        env = load_env()
        if var not in env:
            raise SystemExit(f"{var} not in env file")
        self.url = env[var]
        self.label = label or var
        self.timeout = timeout
        self.lock = threading.Lock()
        self.n = 0
        self.errors = 0
        if chain_id is not None:
            got = int(self.call("eth_chainId", []), 16)
            if got != chain_id:
                raise SystemExit(f"{self.label}: chain id {got} != {chain_id}")

    def _post(self, payload):
        req = urllib.request.Request(self.url, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "stock-pools/1"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read())

    def call(self, method, params, tries=8):
        last = None
        for i in range(tries):
            try:
                with self.lock:
                    self.n += 1
                out = self._post({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
                if "error" in out:
                    raise RpcError(out["error"].get("code"), redact(out["error"].get("message")))
                return out["result"]
            except RpcError as e:
                if e.code in (-32602, -32000, -32005) and ("limit" in e.msg or "range" in e.msg or "exceed" in e.msg):
                    raise
                last = e
            except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException, json.JSONDecodeError) as e:
                last = RpcError(getattr(e, "code", None), redact(e))
            with self.lock:
                self.errors += 1
            time.sleep(min(30, 0.5 * 2 ** i))
        raise RpcError(None, f"{self.label} {method} failed after {tries} tries: {redact(last)}")

    def batch(self, calls, tries=6):
        """calls: list of (method, params). Returns results in order (None for per-item errors)."""
        if not calls:
            return []
        for i in range(tries):
            try:
                with self.lock:
                    self.n += 1
                out = self._post([{"jsonrpc": "2.0", "id": j, "method": m, "params": p} for j, (m, p) in enumerate(calls)])
                if isinstance(out, dict):
                    raise RpcError(out.get("error", {}).get("code"), redact(out.get("error")))
                by = {o["id"]: o for o in out}
                return [by[j].get("result") if j in by else None for j in range(len(calls))]
            except Exception as e:  # noqa: BLE001 - retried, message redacted
                with self.lock:
                    self.errors += 1
                if i == tries - 1:
                    raise RpcError(None, f"{self.label} batch failed: {redact(e)}")
                time.sleep(min(30, 0.5 * 2 ** i))


PUBLIC_RPC_4663 = "https://rpc.mainnet.chain.robinhood.com"  # keyless public endpoint (no secret)


def public_rpc_4663():
    """Keyless public 4663 RPC: no 10,000-block range cap (10,000-log result cap), used for whole-life sparse queries."""
    r = Rpc.__new__(Rpc)
    r.url, r.label, r.timeout, r.lock, r.n, r.errors = PUBLIC_RPC_4663, "rh-public", 60, threading.Lock(), 0, 0
    if int(r.call("eth_chainId", []), 16) != 4663:
        raise SystemExit("public RPC chain id mismatch")
    return r


class RpcError(Exception):
    def __init__(self, code, msg):
        super().__init__(f"{code} {msg}")
        self.code = code
        self.msg = str(msg)


def get_logs_window(rpc, name, address, topics, lo, hi, min_span=1):
    """Logs in [lo, hi], cached per window file; splits the window on result-cap / range errors."""
    d = CACHE / name
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{lo}-{hi}.json"
    if f.exists():
        return json.loads(f.read_text())
    try:
        logs = rpc.call("eth_getLogs", [{"address": address, "topics": topics,
                                         "fromBlock": hex(lo), "toBlock": hex(hi)}])
    except RpcError as e:
        if hi - lo + 1 <= min_span:
            raise
        mid = (lo + hi) // 2
        return (get_logs_window(rpc, name, address, topics, lo, mid, min_span)
                + get_logs_window(rpc, name, address, topics, mid + 1, hi, min_span))
    slim = [{"a": l["address"].lower(), "t": l["topics"], "d": l["data"], "b": int(l["blockNumber"], 16),
             "i": int(l["logIndex"], 16), "h": l["transactionHash"]} for l in logs]
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(slim, separators=(",", ":")))
    tmp.replace(f)
    return slim


def get_logs(rpc, name, address, topics, lo, hi, window=10_000, workers=8, progress=True):
    spans = [(a, min(hi, a + window - 1)) for a in range(lo, hi + 1, window)]
    out = []
    done = [0]
    t0 = time.time()

    def one(sp):
        r = get_logs_window(rpc, name, address, topics, sp[0], sp[1])
        done[0] += 1
        if progress and done[0] % 100 == 0:
            print(f"  {name}: {done[0]}/{len(spans)} windows, {time.time() - t0:.0f}s, rpc req {rpc.n}", flush=True)
        return r

    with ThreadPoolExecutor(workers) as ex:
        for r in ex.map(one, spans):
            out.extend(r)
    out.sort(key=lambda l: (l["b"], l["i"]))
    return out


def words(data):
    h = data[2:] if data.startswith("0x") else data
    return [h[i:i + 64] for i in range(0, len(h), 64)]


def sint(w, bits=256):
    v = int(w, 16)
    return v - (1 << 256) if v >= 1 << 255 else v


def addr(w):
    return "0x" + w[-40:].lower()


def dec_string(res):
    if not res or res == "0x":
        return None
    w = words(res)
    try:
        if len(w) >= 3 and int(w[0], 16) == 32:
            n = int(w[1], 16)
            return bytes.fromhex("".join(w[2:]))[:n].decode("utf-8", "replace")
        return bytes.fromhex(res[2:]).rstrip(b"\0").decode("utf-8", "replace")
    except ValueError:
        return None


def try_aggregate(rpc, calls, block, chunk=200):
    """Multicall3 tryAggregate(false, calls) at `block`; calls = [(target, calldata_hex)]; returns [hex or None]."""
    out = []
    for i in range(0, len(calls), chunk):
        part = calls[i:i + chunk]
        n = len(part)
        enc = [f"{0:064x}", f"{0x40:064x}", f"{n:064x}"]
        bodies, off = [], 32 * n
        for to, data in part:
            d = data[2:]
            ln = len(d) // 2
            padded = d + "0" * ((64 - len(d) % 64) % 64)
            body = "0" * 24 + to[2:] + f"{0x40:064x}" + f"{ln:064x}" + padded
            enc.append(f"{off:064x}")
            bodies.append(body)
            off += len(body) // 2
        res = rpc.call("eth_call", [{"to": MC3, "data": "0xbce38bd7" + "".join(enc) + "".join(bodies)}, hex(block)])
        w = words(res)
        base = int(w[0], 16) // 32
        m = int(w[base], 16)
        for j in range(m):
            t = base + 1 + int(w[base + 1 + j], 16) // 32
            ok = int(w[t], 16) == 1
            p = t + int(w[t + 1], 16) // 32
            ln = int(w[p], 16)
            data = "0x" + "".join(w[p + 1:p + 1 + (ln + 31) // 32])[:ln * 2]
            out.append(data if ok else None)
    return out


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=1))
    tmp.replace(path)
    text = path.read_text()
    for s in _SECRETS:
        if s and s in text:
            path.unlink()
            raise SystemExit(f"refused to write {path.name}: contains an endpoint secret")


def read_json(path):
    return json.loads(Path(path).read_text())
