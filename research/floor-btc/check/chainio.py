"""Independent helpers for the floor-btc verification (stdlib only; nothing is imported from the folder above).

- `Http`: JSON-RPC over HTTP. `Archive` reads its URL from an environment variable, allows read-only methods only
  and redacts every error so the URL never reaches a message, a file or a command line.
- Exact integer math of the hook (TickMath.getSqrtPriceAtTick, mulDivRoundingUp, strikeQuote).
- Event decoding for Uniswap v3 / v4 Swap and v4 Initialize logs.
"""
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request

Q96 = 2**96
MAX256 = 2**256 - 1


class RpcError(RuntimeError):
    def __init__(self, method, error):
        super().__init__(f"{method}: {json.dumps(error)[:300]}")
        self.error = error


class Http:
    def __init__(self, url, allowed=None):
        self._url = url
        self._allowed = allowed
        self.calls = 0

    def rpc(self, method, *params):
        if self._allowed is not None and method not in self._allowed:
            raise ValueError(f"{method} is not allowed on this transport")
        body = json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=list(params))).encode()
        last = None
        for attempt in range(6):
            try:
                req = urllib.request.Request(self._url, data=body, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=180) as r:
                    reply = json.load(r)
                self.calls += 1
                if "error" in reply:
                    raise RpcError(method, reply["error"])
                return reply["result"]
            except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
                last = type(exc).__name__
                time.sleep(1 + 2 * attempt)
        raise RuntimeError(f"{method} failed after retries ({last})")

    def call(self, to, data, block="latest", sender=None):
        tx = {"to": to, "data": data}
        if sender:
            tx["from"] = sender
        return self.rpc("eth_call", tx, block if isinstance(block, str) else hex(block))


class Local(Http):
    def __init__(self, port):
        super().__init__(f"http://127.0.0.1:{int(port)}")


class Archive(Http):
    READ_ONLY = ("eth_call", "eth_getBlockByNumber", "eth_chainId", "eth_getCode", "eth_getLogs",
                 "eth_getStorageAt", "eth_blockNumber", "eth_getTransactionByHash", "eth_getTransactionReceipt")

    def __init__(self, var="CHAINSTACK_RPC_1"):
        url = os.environ.get(var, "").strip().strip('"').strip("'")
        if not url:
            raise SystemExit(f"{var} is not set")
        super().__init__(url, allowed=self.READ_ONLY)

    def rpc(self, method, *params):
        try:
            return super().rpc(method, *params)
        except RpcError as exc:
            exc.args = (re.sub(r"https?://\S+", "<url>", str(exc)),)
            raise
        except Exception as exc:
            raise RuntimeError(re.sub(r"https?://\S+", "<url>", str(exc))) from None


def keccak_text(text):
    return subprocess.check_output(["cast", "keccak", text], text=True).strip()


def keccak_hex(h):
    return subprocess.check_output(["cast", "keccak", h], text=True).strip()


def selector(sig):
    return keccak_text(sig)[:10]


def word(x):
    return f"{x % 2**256:064x}"


def addr_word(a):
    return "0" * 24 + a.lower().removeprefix("0x")


def words(h):
    b = bytes.fromhex(h.removeprefix("0x"))
    return [int.from_bytes(b[i:i + 32], "big") for i in range(0, len(b) - len(b) % 32, 32)]


def s256(x):
    return x - 2**256 if x >= 2**255 else x


def topic_addr(t):
    return "0x" + t[-40:].lower()


def mul_div_up(a, b, d):
    return -((-a * b) // d)


_C = [0xfff97272373d413259a46990580e213a, 0xfff2e50f5f656932ef12357cf3c7fdcc, 0xffe5caca7e10e4e61c3624eaa0941cd0,
      0xffcb9843d60f6159c9db58835c926644, 0xff973b41fa98c081472e6896dfb254c0, 0xff2ea16466c96a3843ec78b326b52861,
      0xfe5dee046a99a2a811c461f1969c3053, 0xfcbe86c7900a88aedcffc83b479aa3a4, 0xf987a7253ac413176f2b074cf7815e54,
      0xf3392b0822b70005940c7a398e4b70f3, 0xe7159475a2c29b7443b29c7fa6e889d9, 0xd097f3bdfd2022b8845ad8f792aa5825,
      0xa9f746462d870fdf8a65dc1f90e061e5, 0x70d869a156d2a1b890bb3df62baf32f7, 0x31be135f97d08fd981231505542fcfa6,
      0x9aa508b5b7a84e1c677de54f3e99bc9, 0x5d6af8dedb81196699c329225ee604, 0x2216e584f5fa1ea926041bedfe98,
      0x48a170391f7dc42444e8fa2]


def sqrt_at(tick):
    a = abs(tick)
    p = 0xfffcb933bd6fad37aa2d162d1a594001 if a & 1 else 1 << 128
    for i, c in enumerate(_C, start=1):
        if a & (1 << i):
            p = (p * c) >> 128
    if tick > 0:
        p = MAX256 // p
    return (p + (1 << 32) - 1) >> 32


def tick_at(sp):
    lo, hi = -887272, 887272
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if sqrt_at(mid) <= sp:
            lo = mid
        else:
            hi = mid - 1
    return lo


def usdc_per_btc(sp):
    """WBTC (8 dec) is currency0, USDC (6 dec) currency1: price1/0 * 10^(8-6)."""
    from fractions import Fraction
    return Fraction(sp * sp, Q96 * Q96) * 100


def logs_adaptive(node, flt, frm, to, step=10_000, min_step=50):
    """eth_getLogs over [frm, to] with range halving on any provider error."""
    out = []
    a = frm
    s = step
    while a <= to:
        b = min(to, a + s - 1)
        try:
            out.extend(node.rpc("eth_getLogs", dict(flt, fromBlock=hex(a), toBlock=hex(b))))
            a = b + 1
            if s < step:
                s = min(step, s * 2)
        except (RpcError, RuntimeError):
            if s <= min_step:
                raise
            s //= 2
    return out


def v3_swap(lg):
    w = words(lg["data"])
    return dict(amount0=s256(w[0]), amount1=s256(w[1]), sqrt=w[2], liquidity=w[3], tick=s256(w[4]),
                block=int(lg["blockNumber"], 16), logIndex=int(lg["logIndex"], 16), tx=lg["transactionHash"])


def v4_swap(lg):
    w = words(lg["data"])
    return dict(id=lg["topics"][1], amount0=s256(w[0]), amount1=s256(w[1]), sqrt=w[2], liquidity=w[3], tick=s256(w[4]),
                fee=w[5], block=int(lg["blockNumber"], 16), logIndex=int(lg["logIndex"], 16), tx=lg["transactionHash"])
