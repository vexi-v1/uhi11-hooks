"""Read-only JSON-RPC helpers for the memecoin ranking (stdlib only).

Adapted from research/stock-pools/common.py. The endpoint comes from an environment variable (CHAINSTACK_RPC_<chainId>
unless UHI_<chainId>_RPC_VAR names another one). The URL is never printed, logged or written: every error message
passes through redact(), and write_json() refuses a file that contains it. Raw responses are cached under ./cache
(gitignored), so a rerun makes no repeat requests.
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
_SECRETS = []

T_V3_SWAP = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
T_V4_SWAP = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"
T_V4_INIT = "0xdd466e674ea557f56295e2d0218a125ea4b4f0f6f3307b95f85e6110838d6438"
T_V3_POOLCREATED = "0x783cca1c0412dd0d695e784568c96da2e9c22ff989357a2e8b1d9b2b4e6b7118"
MC3 = "0xca11bde05977b3631167028862be2a173976ca11"
ALLOWED = ("eth_call", "eth_getBlockByNumber", "eth_blockNumber", "eth_chainId", "eth_getCode", "eth_getLogs",
           "eth_getTransactionByHash", "eth_getStorageAt")


def endpoint(chain_id):
    var = os.environ.get(f"UHI_{chain_id}_RPC_VAR", f"CHAINSTACK_RPC_{chain_id}")
    url = os.environ.get(var, "").strip().strip('"').strip("'")
    if not url:
        raise SystemExit(f"Set {var} to an archive RPC endpoint for chain {chain_id}")
    _SECRETS.append(url)
    m = re.match(r"https?://([^/]+)(/.*)?", url)
    if m:
        _SECRETS.append(m.group(1))
        if m.group(2) and len(m.group(2)) > 4:
            _SECRETS.append(m.group(2).strip("/"))
    return url


def redact(text):
    s = str(text)
    for sec in _SECRETS:
        if sec:
            s = s.replace(sec, "<redacted>")
    return re.sub(r"https?://\S+", "<url>", s)


class RpcError(Exception):
    def __init__(self, code, msg):
        super().__init__(f"{code} {msg}")
        self.code = code
        self.msg = str(msg)


class Rpc:
    def __init__(self, chain_id, timeout=90):
        self.url = endpoint(chain_id)
        self.chain_id = chain_id
        self.timeout = timeout
        self.lock = threading.Lock()
        self.n = 0
        self.errors = 0
        got = int(self.call("eth_chainId", []), 16)
        if got != chain_id:
            raise SystemExit(f"chain id {got} != {chain_id}")

    def _post(self, payload):
        req = urllib.request.Request(self.url, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "floor-meme/1"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read())

    def call(self, method, params, tries=8):
        if method not in ALLOWED:
            raise ValueError("read-only transport")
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
                low = e.msg.lower()
                if "limit" in low or "range" in low or "exceed" in low or "too many" in low or "size" in low:
                    raise
                last = e
            except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException, json.JSONDecodeError) as e:
                last = RpcError(getattr(e, "code", None), redact(e))
            with self.lock:
                self.errors += 1
            time.sleep(min(30, 0.5 * 2 ** i))
        raise RpcError(None, f"{method} failed after {tries} tries: {redact(last)}")

    def batch(self, calls, tries=6):
        if not calls:
            return []
        for m, _ in calls:
            if m not in ALLOWED:
                raise ValueError("read-only transport")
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
                    raise RpcError(None, f"batch failed: {redact(e)}")
                time.sleep(min(30, 0.5 * 2 ** i))


def words(data):
    h = data[2:] if data.startswith("0x") else data
    return [h[i:i + 64] for i in range(0, len(h), 64)]


def sint(w):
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


def cached(name, fn):
    f = CACHE / f"{name}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    if f.exists():
        return json.loads(f.read_text())
    v = fn()
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(v, separators=(",", ":")))
    tmp.replace(f)
    return v


_HDR = {}
_HDR_LOCK = threading.Lock()


def _hdr(chain_id):
    if chain_id not in _HDR:
        f = CACHE / f"headers-{chain_id}.json"
        _HDR[chain_id] = {int(k): v for k, v in json.loads(f.read_text()).items()} if f.exists() else {}
    return _HDR[chain_id]


def save_headers(chain_id):
    with _HDR_LOCK:
        f = CACHE / f"headers-{chain_id}.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({str(k): v for k, v in sorted(_hdr(chain_id).items())}))


def block_hdr(rpc, n):
    """[timestamp, hash] of block n (cached in cache/headers-<chain>.json after save_headers)."""
    h = _hdr(rpc.chain_id)
    if n not in h:
        b = rpc.call("eth_getBlockByNumber", [hex(n), False])
        with _HDR_LOCK:
            h[n] = [int(b["timestamp"], 16), b["hash"]]
    return h[n]


def block_ts(rpc, n):
    return block_hdr(rpc, n)[0]


def last_before(rpc, ts, lo, hi):
    """Largest block in [lo, hi] with timestamp < ts (requires ts(lo) < ts <= ts(hi))."""
    if not block_ts(rpc, lo) < ts <= block_ts(rpc, hi):
        raise ValueError("bracket does not contain the target time")
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if block_ts(rpc, mid) < ts:
            lo = mid
        else:
            hi = mid
    return lo


def deploy_block(rpc, address, hi):
    lo = 0
    while hi - lo > 1:
        mid = (lo + hi) // 2
        code = cached(f"code-{rpc.chain_id}/{address}-{mid}", lambda: rpc.call("eth_getCode", [address, hex(mid)]))
        if code and code != "0x":
            hi = mid
        else:
            lo = mid
    return hi


def logs_window(rpc, name, address, topics, lo, hi, slim):
    """Logs in [lo, hi], cached per window; splits on result-cap / range errors."""
    d = CACHE / name
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{lo}-{hi}.json"
    if f.exists():
        return json.loads(f.read_text())
    try:
        q = {"topics": topics, "fromBlock": hex(lo), "toBlock": hex(hi)}
        if address is not None:
            q["address"] = address
        logs = rpc.call("eth_getLogs", [q])
    except RpcError:
        if hi <= lo:
            raise
        mid = (lo + hi) // 2
        a = logs_window(rpc, name, address, topics, lo, mid, slim)
        b = logs_window(rpc, name, address, topics, mid + 1, hi, slim)
        return merge_agg(a, b) if isinstance(a, dict) else a + b
    out = slim(sorted(logs, key=lambda l: (int(l["blockNumber"], 16), int(l["logIndex"], 16))))
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, separators=(",", ":")))
    tmp.replace(f)
    return out


def merge_agg(a, b):
    """Merge two per-pool aggregates of adjacent block ranges (a before b)."""
    out = {k: dict(v) for k, v in a.items()}
    for k, v in b.items():
        if k not in out:
            out[k] = dict(v)
            continue
        g = out[k]
        g["n"] += v["n"]
        g["ntx"] += v["ntx"]
        g["a0"] = str(int(g["a0"]) + int(v["a0"]))
        g["a1"] = str(int(g["a1"]) + int(v["a1"]))
        if "tx" in g:
            g["tx"] = (g["tx"] + [t for t in v.get("tx", []) if t not in g["tx"]])[:3]
        g["sqrtP"], g["tick"], g["last"] = v["sqrtP"], v["tick"], v["last"]
    return out


def raw_slim(logs):
    return [{"a": l["address"].lower(), "t": l["topics"], "d": l["data"], "b": int(l["blockNumber"], 16),
             "i": int(l["logIndex"], 16), "h": l["transactionHash"]} for l in logs]


def scan(rpc, name, address, topics, lo, hi, window, slim=raw_slim, workers=8, label=None):
    spans = [(a, min(hi, a + window - 1)) for a in range(lo - lo % window, hi + 1, window)]
    spans = [(max(a, lo), b) for a, b in spans]
    t0 = time.time()
    done = [0]

    def one(sp):
        r = logs_window(rpc, name, address, topics, sp[0], sp[1], slim)
        done[0] += 1
        if done[0] % 500 == 0:
            print(f"  {label or name}: {done[0]}/{len(spans)} windows {time.time() - t0:.0f}s req {rpc.n} retries {rpc.errors}",
                  flush=True)
        return r

    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(one, spans))


def try_aggregate(rpc, calls, block, chunk=200):
    """Multicall3 tryAggregate(false, calls) at `block`; calls = [(target, calldata_hex)] -> [hex or None]."""
    out = []
    for i in range(0, len(calls), chunk):
        part = calls[i:i + chunk]
        n = len(part)
        enc = [f"{0:064x}", f"{0x40:064x}", f"{n:064x}"]
        bodies, off = [], 32 * n
        for to, data in part:
            dd = data[2:]
            ln = len(dd) // 2
            padded = dd + "0" * ((64 - len(dd) % 64) % 64)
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
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, indent=1) + "\n"
    for s in _SECRETS:
        if s and s in text:
            raise SystemExit(f"refused to write {path.name}: contains an endpoint secret")
    if re.search(r"/Users/|/private/|/home/", text):
        raise SystemExit(f"refused to write {path.name}: contains an absolute local path")
    path.write_text(text)


def read_json(path):
    return json.loads(Path(path).read_text())
