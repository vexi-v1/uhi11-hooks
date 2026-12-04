"""Shared constants and a read-only JSON-RPC client for the impact-cost census.

The RPC URL is read from the environment variable UHI_RPC_4663 only. It is never printed, logged or written:
every error message is passed through redact(). Paths are relative to this file. Raw RPC answers are cached under
./cache (gitignored by the repo-wide `cache/` rule), so a rerun makes no repeat requests.
"""
import gzip
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent  # research/
CACHE = HERE / "cache"
RESULTS = HERE / "results"
CACHE.mkdir(exist_ok=True)
RESULTS.mkdir(exist_ok=True)

REPLAY = ROOT / "stock-replay"          # read-only input (another job may be writing there)
TOP = ROOT / "stock-pools" / "results" / "04-top.json"

HEAD = 129185073          # stage-1 pinned head, 2026-12-03T18:10:01Z (04-top.json pin.head)
HEAD_TS = 1796321401
BLOCK30D = 105259238      # first block with ts >= head ts - 30 d (04-top.json pin.block30d)
BLOCK30D_TS = 1793729401
CHAIN_ID = 4663
FEE = 0.0005              # all four pools: 0.05 %
T_V3_SWAP = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
T_TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"

# symbol, v3 pool, stock token, stock is currency0, stock decimals, quote (USDG) decimals
POOLS = [
    {"symbol": "ANT", "pool": "0x75ae79fd767a7cc410ab4eed13f8d3498e878d6a", "token": "0xbbb6c29bcc3a1028a2b54310df73f4f7a3bcb373", "base0": False, "dec": 18, "qdec": 6},
    {"symbol": "NVDA", "pool": "0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3", "token": "0xd0601ce157db5bdc3162bbac2a2c8af5320d9eec", "base0": False, "dec": 18, "qdec": 6},
    {"symbol": "SPCX", "pool": "0xc61284332117c3fb23a2a56cceffd07f7af60029", "token": "0x4a0e65a3eccec6dbe60ae065f2e7bb85fae35eea", "base0": True, "dec": 18, "qdec": 6},
    {"symbol": "QQQ", "pool": "0xd60a5d14db690b7afad71f76b108071d7175597d", "token": "0xd5f3879160bc7c32ebb4dc785f8a4f505888de68", "base0": False, "dec": 18, "qdec": 6},
]
THRESH_BP = 20.0


def read_json(p):
    p = Path(p)
    for i in range(5):
        try:
            if p.suffix == ".gz":
                with gzip.open(p, "rt") as f:
                    return json.load(f)
            return json.loads(p.read_text())
        except (json.JSONDecodeError, EOFError, OSError):
            if i == 4:
                raise
            time.sleep(2)


def write_json(p, obj, indent=None):
    p = Path(p)
    tmp = p.with_name(p.name + ".tmp")
    data = json.dumps(obj, indent=indent, default=str, separators=None if indent else (",", ":"))
    if p.suffix == ".gz":
        with gzip.open(tmp, "wt") as f:
            f.write(data)
    else:
        tmp.write_text(data)
    tmp.replace(p)


def s256(h):
    v = int(h, 16)
    return v - (1 << 256) if v >= 1 << 255 else v


def words(data):
    d = data[2:]
    return [d[i:i + 64] for i in range(0, len(d), 64)]


def stock_price(sqrt_x96, base0, dec=18, qdec=6):
    """USDG per stock (human units) from a v3 sqrtPriceX96."""
    p = (int(sqrt_x96) / 2 ** 96) ** 2  # token1 per token0, raw units
    if base0:
        return p * 10 ** (dec - qdec)
    return (1 / p) * 10 ** (dec - qdec)


_SECRET = []


def redact(text):
    s = str(text)
    for sec in _SECRET:
        if sec:
            s = s.replace(sec, "<redacted>")
    return re.sub(r"https?://\S+", "<url>", s)


class Rpc:
    def __init__(self, var="UHI_RPC_4663", label="chainstack-4663", timeout=90):
        url = os.environ.get(var)
        if not url:
            raise SystemExit(f"set {var} in the environment (read-only archive RPC for chain {CHAIN_ID})")
        self.url = url
        _SECRET.append(url)
        m = re.match(r"https?://([^/]+)(/.*)?", url)
        if m and m.group(2) and len(m.group(2)) > 4:
            _SECRET.append(m.group(2).strip("/"))
        self.label, self.timeout, self.n = label, timeout, 0
        got = int(self.call("eth_chainId", []), 16)
        if got != CHAIN_ID:
            raise SystemExit(f"{label}: chain id {got} != {CHAIN_ID}")

    def _post(self, payload):
        req = urllib.request.Request(self.url, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "uhi-census/1"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read())

    def call(self, method, params, tries=6):
        last = None
        for i in range(tries):
            try:
                self.n += 1
                out = self._post({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
                if "error" in out:
                    raise RuntimeError(redact(out["error"]))
                return out["result"]
            except Exception as e:  # noqa: BLE001 - retried, redacted
                last = redact(e)
                time.sleep(min(20, 0.5 * 2 ** i))
        raise SystemExit(f"{self.label} {method} failed: {last}")

    def batch(self, calls, tries=12):
        """Per-item retry: items answered with an error (e.g. the provider's RPS limit) are re-sent after a pause."""
        if not calls:
            return []
        res = [None] * len(calls)
        todo = list(range(len(calls)))
        last = None
        for i in range(tries):
            try:
                self.n += 1
                out = self._post([{"jsonrpc": "2.0", "id": j, "method": calls[j][0], "params": calls[j][1]} for j in todo])
                if isinstance(out, dict):
                    raise RuntimeError(redact(out.get("error")))
                for o in out:
                    if o.get("result") is not None:
                        res[o["id"]] = o["result"]
                    elif "error" in o:
                        last = redact(o["error"])
                todo = [j for j in todo if res[j] is None]
                if not todo:
                    return res
            except Exception as e:  # noqa: BLE001
                last = redact(e)
            time.sleep(min(20, 1.0 * 1.5 ** i))
        raise SystemExit(f"{self.label} batch failed ({len(todo)} items): {last}")


def cached_batch(rpc, name, keys, make_call, chunk=20):
    """Fetch rpc results for keys not yet in cache/<name>.json.gz; returns {key: result}."""
    f = CACHE / f"{name}.json.gz"
    have = read_json(f) if f.exists() else {}
    need = [k for k in keys if k not in have]
    for i in range(0, len(need), chunk):
        part = need[i:i + chunk]
        res = rpc.batch([make_call(k) for k in part])
        for k, r in zip(part, res):
            have[k] = r
        write_json(f, have)
        time.sleep(0.8)
    return have
