"""Independent helpers for the floor-meme verification (stdlib only; nothing is imported from ../).

- `Rpc`: JSON-RPC over HTTP. The archive endpoint is read from an environment variable and never printed; errors are
  redacted so the endpoint cannot reach a message or a file. Only read-only methods are allowed on the archive.
- Exact integer TickMath / mulDiv as written in Uniswap v4-core (re-typed here, not copied from ../).
- Decoders for Uniswap v3 Swap logs.
"""
import json
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

Q96 = 2**96
READ_ONLY = {"eth_getLogs", "eth_call", "eth_getBlockByNumber", "eth_getTransactionByHash",
             "eth_getTransactionReceipt", "eth_getCode", "eth_blockNumber", "eth_chainId", "eth_getStorageAt"}


class Rpc:
    def __init__(self, env=None, port=None):
        if env:
            self._url = os.environ[env]
            self._allowed = READ_ONLY
            self.name = env
        else:
            self._url = "http://127.0.0.1:%d" % int(port)
            self._allowed = None
            self.name = "anvil"
        self.calls = 0

    def rpc(self, method, *params):
        if self._allowed is not None and method not in self._allowed:
            raise ValueError("method not allowed on archive: " + method)
        body = json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=list(params))).encode()
        last = None
        for attempt in range(8):
            try:
                req = urllib.request.Request(self._url, data=body, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=120) as r:
                    reply = json.load(r)
                self.calls += 1
                if "error" in reply:
                    msg = json.dumps(reply["error"])[:200]
                    raise RuntimeError("%s rpc error %s" % (method, msg))
                return reply["result"]
            except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
                last = type(exc).__name__
                time.sleep(1 + 2 * attempt)
        raise RuntimeError("%s failed after retries (%s) on %s" % (method, last, self.name))

    def call(self, to, data, block):
        return self.rpc("eth_call", {"to": to, "data": data}, hex(block) if isinstance(block, int) else block)

    def block(self, n):
        return self.rpc("eth_getBlockByNumber", hex(n), False)

    def ts(self, n):
        return int(self.block(n)["timestamp"], 16)

    def logs(self, address, topics, a, b, step):
        """All logs in [a, b], fetched in windows of `step` blocks, split on errors."""
        out = []
        ranges = [(x, min(b, x + step - 1)) for x in range(a, b + 1, step)]

        def one(rg):
            lo, hi = rg
            try:
                f = {"fromBlock": hex(lo), "toBlock": hex(hi), "topics": topics}
                if address:
                    f["address"] = address
                return self.rpc("eth_getLogs", f)
            except RuntimeError:
                if hi == lo:
                    raise
                mid = (lo + hi) // 2
                return one((lo, mid)) + one((mid + 1, hi))
        with ThreadPoolExecutor(8) as ex:
            for r in ex.map(one, ranges):
                out.extend(r)
        out.sort(key=lambda l: (int(l["blockNumber"], 16), int(l["logIndex"], 16)))
        return out


def word(h, i):
    return int(h[2 + 64 * i: 2 + 64 * (i + 1)], 16)


def signed(x, bits=256):
    return x - (1 << bits) if x >> (bits - 1) else x


def v3swap(lg):
    d = lg["data"]
    return dict(block=int(lg["blockNumber"], 16), logIndex=int(lg["logIndex"], 16), tx=lg["transactionHash"],
                amount0=signed(word(d, 0)), amount1=signed(word(d, 1)), sqrtP=word(d, 2), liq=word(d, 3),
                tick=signed(word(d, 4)))


def sqrt_at_tick(tick):
    """TickMath.getSqrtPriceAtTick, exact (v4-core)."""
    a = abs(tick)
    r = 0xfffcb933bd6fad37aa2d162d1a594001 if a & 1 else 1 << 128
    for bit, m in [(0x2, 0xfff97272373d413259a46990580e213a), (0x4, 0xfff2e50f5f656932ef12357cf3c7fdcc),
                   (0x8, 0xffe5caca7e10e4e61c3624eaa0941cd0), (0x10, 0xffcb9843d60f6159c9db58835c926644),
                   (0x20, 0xff973b41fa98c081472e6896dfb254c0), (0x40, 0xff2ea16466c96a3843ec78b326b52861),
                   (0x80, 0xfe5dee046a99a2a811c461f1969c3053), (0x100, 0xfcbe86c7900a88aedcffc83b479aa3a4),
                   (0x200, 0xf987a7253ac413176f2b074cf7815e54), (0x400, 0xf3392b0822b70005940c7a398e4b70f3),
                   (0x800, 0xe7159475a2c29b7443b29c7fa6e889d9), (0x1000, 0xd097f3bdfd2022b8845ad8f792aa5825),
                   (0x2000, 0xa9f746462d870fdf8a65dc1f90e061e5), (0x4000, 0x70d869a156d2a1b890bb3df62baf32f7),
                   (0x8000, 0x31be135f97d08fd981231505542fcfa6), (0x10000, 0x9aa508b5b7a84e1c677de54f3e99bc9),
                   (0x20000, 0x5d6af8dedb81196699c329225ee604), (0x40000, 0x2216e584f5fa1ea926041bedfe98),
                   (0x80000, 0x48a170391f7dc42444e8fa2)]:
        if a & bit:
            r = (r * m) >> 128
    if tick > 0:
        r = ((1 << 256) - 1) // r
    return (r >> 32) + (1 if r % (1 << 32) else 0)


def tick_at_sqrt(s):
    """Greatest tick t with sqrt_at_tick(t) <= s (binary search on the exact function)."""
    lo, hi = -887272, 887272
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if sqrt_at_tick(mid) <= s:
            lo = mid
        else:
            hi = mid - 1
    return lo


def muldiv_up(a, b, d):
    return -(-(a * b) // d)


def muldiv(a, b, d):
    return a * b // d
