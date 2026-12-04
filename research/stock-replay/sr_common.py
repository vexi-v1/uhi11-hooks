"""Shared constants and helpers for the stock-token RangeCall replay.

Reuses the read-only RPC client of ../stock-pools/common.py (endpoint URLs are read from the .secrets env file by
variable name and never printed or written). Raw pages are cached under ./cache (gitignored).
"""
import gzip
import threading
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "stock-pools"))
import common as C  # noqa: E402

CACHE = HERE / "cache"
RESULTS = HERE / "results"
CACHE.mkdir(exist_ok=True)
C.CACHE = CACHE  # keep every getLogs page of this study inside this folder
RESULTS.mkdir(exist_ok=True)

HEAD = 129185073  # stage-1 pinned head (research/stock-pools/results/pin.json), 2026-12-03T18:10:01Z
LAST_DAY = "2026-12-02"
PM = C.PM
STATE_VIEW = C.STATE_VIEW
T_V3_SWAP = C.T_V3_SWAP
T_V4_SWAP = C.T_V4_SWAP
T_V4_INIT = C.T_V4_INIT

TOKENS = [
    # symbol, pool (v3 address or v4 poolId), venue, stock is currency0, fee bps
    {"symbol": "NVDA", "pool": "0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3", "venue": "v3", "base0": False, "feeBps": 5, "core": True},
    {"symbol": "ANT", "pool": "0x75ae79fd767a7cc410ab4eed13f8d3498e878d6a", "venue": "v3", "base0": False, "feeBps": 5, "core": True},
    {"symbol": "SPCX", "pool": "0xc61284332117c3fb23a2a56cceffd07f7af60029", "venue": "v3", "base0": True, "feeBps": 5, "core": True},
    {"symbol": "SPY", "pool": "0xe5923c8a8be481ec89a2ca784a2bbfa4235de6d88f92260fd66b660c4babf907", "venue": "v4", "base0": True, "feeBps": 5, "core": True},
    {"symbol": "QQQ", "pool": "0xd60a5d14db690b7afad71f76b108071d7175597d", "venue": "v3", "base0": False, "feeBps": 5, "core": False},
]


def rpc():
    return C.Rpc("CHAINSTACK_RPC_4663", chain_id=4663, label="chainstack-4663")


def s32(h):
    v = int(h, 16)
    return v - (1 << 256) if v >= 1 << 255 else v


def read_json(p):
    p = Path(p)
    if p.suffix == ".gz":
        with gzip.open(p, "rt") as f:
            return json.load(f)
    return json.loads(p.read_text())


def write_json(p, obj, gz=False, indent=None):
    p = Path(p)
    tmp = p.with_name(p.name + ".tmp")
    data = json.dumps(obj, separators=(",", ":") if indent is None else None, indent=indent, default=str)
    if gz:
        with gzip.open(tmp, "wt") as f:
            f.write(data)
    else:
        tmp.write_text(data)
    tmp.replace(p)


class Headers:
    """Block -> timestamp with a disk cache (Chainstack headers)."""

    def __init__(self, r):
        self.r = r
        self.f = CACHE / "timestamps.json"
        self.ts = {int(k): v for k, v in read_json(self.f).items()} if self.f.exists() else {}
        self.dirty = 0
        self.lock = threading.Lock()

    def get_many(self, blocks):
        need = sorted({b for b in blocks if b not in self.ts})
        for i in range(0, len(need), 100):
            chunk = need[i:i + 100]
            res = self.r.batch([("eth_getBlockByNumber", [hex(b), False]) for b in chunk])
            for b, h in zip(chunk, res):
                if h is None:
                    h = self.r.call("eth_getBlockByNumber", [hex(b), False])
                self.ts[b] = int(h["timestamp"], 16)
            self.dirty += len(chunk)
        if self.dirty > 500:
            self.save()
        return [self.ts[b] for b in blocks]

    def get(self, b):
        return self.get_many([b])[0]

    def save(self):
        with self.lock:
            snap = {str(k): v for k, v in list(self.ts.items())}
            write_json(self.f, snap)
            self.dirty = 0

    def first_at_or_after(self, t, lo, hi):
        """Smallest block in [lo, hi] with timestamp >= t (requires ts(hi) >= t)."""
        while hi - lo > 64:
            tl, th = self.get_many([lo, hi])
            # interpolation probe plus a bracket of nearby blocks in one batch
            guess = lo + int((t - tl) * (hi - lo) / max(1, th - tl))
            probes = sorted({min(hi, max(lo, guess + d)) for d in (-400, -40, 0, 40, 400)})
            got = self.get_many(probes)
            for b, x in zip(probes, got):
                if x < t:
                    lo = max(lo, b)
                else:
                    hi = min(hi, b)
                    break
        span = list(range(lo, hi + 1))
        for b, x in zip(span, self.get_many(span)):
            if x >= t:
                return b
        return hi
