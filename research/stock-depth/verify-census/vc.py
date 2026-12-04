"""Independent verifier for research/stock-depth/census (does not import any census code).

RPC: read-only JSON-RPC URL from the environment variable UHI_RPC_4663 only. Never printed, logged or written.
Errors are reduced to their exception class name. Paths are relative to this file.
"""
import gzip
import json
import os
import time
import urllib.request
from decimal import Decimal, getcontext
from pathlib import Path

getcontext().prec = 80

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parent.parent
CACHE = HERE / "cache"
OUT = HERE / "results"
CACHE.mkdir(exist_ok=True)
OUT.mkdir(exist_ok=True)

SWAP_V3 = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
Q96 = 2 ** 96


def load(p):
    p = Path(p)
    if p.suffix == ".gz":
        with gzip.open(p, "rt") as f:
            return json.load(f)
    return json.loads(p.read_text())


def save(p, obj, indent=None):
    p = Path(p)
    tmp = p.with_name(p.name + ".part")
    s = json.dumps(obj, indent=indent, default=str)
    if p.suffix == ".gz":
        with gzip.open(tmp, "wt") as f:
            f.write(s)
    else:
        tmp.write_text(s)
    tmp.replace(p)


def pools():
    """Pool metadata derived from stock-pools 04-top.json (token order derived from currency0, not hard-coded)."""
    top = load(RESEARCH / "stock-pools" / "results" / "04-top.json")
    want = {"0x75ae79fd767a7cc410ab4eed13f8d3498e878d6a": "ANT", "0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3": "NVDA",
            "0xc61284332117c3fb23a2a56cceffd07f7af60029": "SPCX", "0xd60a5d14db690b7afad71f76b108071d7175597d": "QQQ"}
    out = []
    for t in top["top"]:
        if (t.get("pool") or "").lower() in want:
            tok, quote = t["token"].lower(), t["quote"].lower()
            assert t["quoteSymbol"] == "USDG"
            stock0 = t["currency0"].lower() == tok
            assert stock0 == (int(tok, 16) < int(quote, 16))
            out.append({"sym": want[t["pool"].lower()], "pool": t["pool"].lower(), "token": tok, "quote": quote,
                        "stock0": stock0, "sdec": t["tokenDecimals"], "qdec": t["quoteDecimals"],
                        "fee": Decimal(t["feePips"]) / Decimal(10 ** 6), "vol30d": t["volume30dUsd"]})
    assert len(out) == 4
    return out, top["pin"]


def price(sq, stock0, sdec, qdec):
    """USDG per stock (human units), Decimal, from sqrtPriceX96."""
    sq = Decimal(int(sq))
    raw = sq * sq / Decimal(Q96 * Q96)  # token1 per token0, raw
    scale = Decimal(10) ** (sdec - qdec)
    return raw * scale if stock0 else scale / raw


def s256(h):
    v = int(h, 16)
    return v - (1 << 256) if v >= 1 << 255 else v


def word(data, i):
    return data[2 + 64 * i: 2 + 64 * (i + 1)]


class Rpc:
    def __init__(self):
        self._u = os.environ.get("UHI_RPC_4663")
        if not self._u:
            raise SystemExit("UHI_RPC_4663 not set")
        self.n = 0
        assert int(self.batch([("eth_chainId", [])])[0], 16) == 4663

    def _post(self, body):
        self.n += 1
        rq = urllib.request.Request(self._u, data=json.dumps(body).encode(),
                                    headers={"Content-Type": "application/json", "User-Agent": "verify/1"})
        with urllib.request.urlopen(rq, timeout=120) as r:
            return json.loads(r.read())

    def batch(self, calls):
        res = [None] * len(calls)
        todo = list(range(len(calls)))
        err = None
        for k in range(12):
            try:
                out = self._post([{"jsonrpc": "2.0", "id": j, "method": calls[j][0], "params": calls[j][1]} for j in todo])
                if isinstance(out, dict):
                    raise RuntimeError("rpc error object")
                for o in out:
                    if "result" in o and o["result"] is not None:
                        res[o["id"]] = o["result"]
                todo = [j for j in todo if res[j] is None]
                if not todo:
                    return res
            except Exception as e:  # noqa: BLE001
                err = type(e).__name__
            time.sleep(min(15, 1.5 ** k))
        raise SystemExit(f"batch failed, {len(todo)} items left ({err})")


def cached(rpc_get, name, keys, mk, chunk=20):
    f = CACHE / f"{name}.json.gz"
    have = load(f) if f.exists() else {}
    need = [k for k in keys if k not in have]
    for i in range(0, len(need), chunk):
        part = need[i:i + chunk]
        res = rpc_get().batch([mk(k) for k in part])
        have.update(zip(part, res))
        save(f, have)
        time.sleep(0.5)
    return have
