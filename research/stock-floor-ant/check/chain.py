"""Independent helpers for checking research/stock-floor-ant (stdlib only, nothing imported from the folder above).

- `Local`: JSON-RPC over HTTP to a local Anvil port on 127.0.0.1.
- `Archive`: read-only JSON-RPC to an archive node. The URL comes from an environment variable named on the command
  line; it is never printed or written, and error text is redacted.
- A pure-Python Keccak-256, ABI word helpers and the exact Uniswap TickMath.getSqrtPriceAtTick.
"""
import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

Q96 = 2**96

# ---------------------------------------------------------------- Keccak-256 (original padding 0x01, not SHA3's 0x06)
_RC = [0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000, 0x000000000000808B,
       0x0000000080000001, 0x8000000080008081, 0x8000000000008009, 0x000000000000008A, 0x0000000000000088,
       0x0000000080008009, 0x000000008000000A, 0x000000008000808B, 0x800000000000008B, 0x8000000000008089,
       0x8000000000008003, 0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
       0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008]
_ROT = [[0, 36, 3, 41, 18], [1, 44, 10, 45, 2], [62, 6, 43, 15, 61], [28, 55, 25, 21, 56], [27, 20, 39, 8, 14]]
_M = 2**64 - 1


def _rol(x, n):
    return ((x << n) | (x >> (64 - n))) & _M if n else x


def _f(s):
    for rc in _RC:
        c = [s[x][0] ^ s[x][1] ^ s[x][2] ^ s[x][3] ^ s[x][4] for x in range(5)]
        dd = [c[(x - 1) % 5] ^ _rol(c[(x + 1) % 5], 1) for x in range(5)]
        s = [[s[x][y] ^ dd[x] for y in range(5)] for x in range(5)]
        b = [[0] * 5 for _ in range(5)]
        for x in range(5):
            for y in range(5):
                b[y][(2 * x + 3 * y) % 5] = _rol(s[x][y], _ROT[x][y])
        s = [[b[x][y] ^ ((~b[(x + 1) % 5][y]) & b[(x + 2) % 5][y]) for y in range(5)] for x in range(5)]
        s[0][0] ^= rc
    return s


def keccak(data: bytes) -> bytes:
    rate = 136
    if len(data) % rate == rate - 1:  # the two padding bytes share one byte
        msg = bytearray(data) + b"\x81"
    else:
        msg = bytearray(data) + b"\x01" + b"\x00" * ((-len(data) - 2) % rate) + b"\x80"
    s = [[0] * 5 for _ in range(5)]
    for off in range(0, len(msg), rate):
        blk = msg[off:off + rate]
        for i in range(rate // 8):
            x, y = i % 5, i // 5
            s[x][y] ^= int.from_bytes(blk[8 * i:8 * i + 8], "little")
        s = _f(s)
    out = b"".join(s[i % 5][i // 5].to_bytes(8, "little") for i in range(4))
    return out


def keccak_hex(hexdata):
    return "0x" + keccak(bytes.fromhex(hexdata[2:] if hexdata.startswith("0x") else hexdata)).hex()


def keccak_text(text):
    return "0x" + keccak(text.encode()).hex()


def selector(sig):
    return keccak_text(sig)[:10]


assert keccak_text("") == "0xc5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"
assert selector("transfer(address,uint256)") == "0xa9059cbb"


# ---------------------------------------------------------------- ABI words
def words(hexdata):
    raw = hexdata[2:] if hexdata.startswith("0x") else hexdata
    return [int(raw[i:i + 64], 16) for i in range(0, len(raw), 64) if raw[i:i + 64]]


def word(x):
    return f"{x % 2**256:064x}"


def addr_word(a):
    return f"{int(a, 16):064x}"


def signed(x, bits=256):
    return x - 2**bits if x >= 2**(bits - 1) else x


# ---------------------------------------------------------------- TickMath.getSqrtPriceAtTick (exact, Uniswap v3/v4)
_TM = [0xfffcb933bd6fad37aa2d162d1a594001, 0xfff97272373d413259a46990580e213a, 0xfff2e50f5f656932ef12357cf3c7fdcc,
       0xffe5caca7e10e4e61c3624eaa0941cd0, 0xffcb9843d60f6159c9db58835c926644, 0xff973b41fa98c081472e6896dfb254c0,
       0xff2ea16466c96a3843ec78b326b52861, 0xfe5dee046a99a2a811c461f1969c3053, 0xfcbe86c7900a88aedcffc83b479aa3a4,
       0xf987a7253ac413176f2b074cf7815e54, 0xf3392b0822b70005940c7a398e4b70f3, 0xe7159475a2c29b7443b29c7fa6e889d9,
       0xd097f3bdfd2022b8845ad8f792aa5825, 0xa9f746462d870fdf8a65dc1f90e061e5, 0x70d869a156d2a1b890bb3df62baf32f7,
       0x31be135f97d08fd981231505542fcfa6, 0x9aa508b5b7a84e1c677de54f3e99bc9, 0x5d6af8dedb81196699c329225ee604,
       0x2216e584f5fa1ea926041bedfe98, 0x48a170391f7dc42444e8fa2]


def sqrt_at_tick(tick):
    a = abs(tick)
    ratio = _TM[0] if a & 1 else 1 << 128
    for i in range(1, 20):
        if a & (1 << i):
            ratio = (ratio * _TM[i]) >> 128
    if tick > 0:
        ratio = (2**256 - 1) // ratio
    return (ratio >> 32) + (1 if ratio % (1 << 32) else 0)


# ---------------------------------------------------------------- transports
class RpcError(RuntimeError):
    def __init__(self, method, error):
        super().__init__(f"{method}: {json.dumps(error)[:400]}")
        self.error = error


class _Http:
    def __init__(self, url, allowed=None):
        self._url = url
        self._allowed = allowed
        self.calls = 0
        self._lock = threading.Lock()

    def rpc(self, method, *params):
        if self._allowed is not None and method not in self._allowed:
            raise ValueError(f"{method} is not allowed on this transport")
        body = json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=list(params))).encode()
        last = None
        for attempt in range(6):
            try:
                req = urllib.request.Request(self._url, data=body, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=120) as r:
                    reply = json.load(r)
                with self._lock:
                    self.calls += 1
                if "error" in reply:
                    if attempt < 5 and "rate" in json.dumps(reply["error"]).lower():
                        time.sleep(1 + attempt)
                        continue
                    raise RpcError(method, reply["error"])
                return reply["result"]
            except (urllib.error.URLError, OSError, json.JSONDecodeError, http.client.HTTPException) as exc:
                last = type(exc).__name__
                time.sleep(1 + attempt)
        raise RuntimeError(f"{method} failed after retries ({last})")

    def call(self, to, data, block="latest", sender=None):
        tx = {"to": to, "data": data}
        if sender:
            tx["from"] = sender
        return self.rpc("eth_call", tx, block if isinstance(block, str) else hex(block))


class Local(_Http):
    def __init__(self, port):
        super().__init__(f"http://127.0.0.1:{int(port)}")


class Archive(_Http):
    READ_ONLY = ("eth_call", "eth_getBlockByNumber", "eth_chainId", "eth_getCode", "eth_getLogs", "eth_getStorageAt",
                 "eth_blockNumber", "eth_getTransactionReceipt", "eth_getTransactionByHash")

    def __init__(self, var):
        url = os.environ.get(var, "").strip().strip('"').strip("'")
        if not url:
            raise SystemExit(f"environment variable {var} is not set")
        super().__init__(url, allowed=self.READ_ONLY)

    def rpc(self, method, *params):
        try:
            return super().rpc(method, *params)
        except Exception as exc:  # never let the URL reach a message
            raise RuntimeError(re.sub(r"(https?|wss?)://\S+", "<url>", str(exc))) from None
