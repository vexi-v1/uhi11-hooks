"""Shared helpers for the size-aware term replay (research/stock-depth/replay).

Reads (never writes) research/stock-replay: the term logic (02_replay.py) and the cached swap paths.
RPC: rpcx.Rpc (endpoint from UHI_RPC_4663, never printed or written). Everything this study writes goes to ./cache
(gitignored) and ./results.
"""
import gzip
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parent.parent
REPLAY = RESEARCH / "stock-replay"  # read only
CACHE = HERE / "cache"
RESULTS = HERE / "results"
CACHE.mkdir(exist_ok=True)
RESULTS.mkdir(exist_ok=True)

HEAD = 129185073  # stage-1 pinned head, 2026-12-03T18:10:01Z
LAST_DAY = "2026-12-02"
SIZES = [10000, 50000, 100000, 250000]
TARGET = 0.75
FEE = 0.0005

USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
WETH = "0x0bd7d308f8e1639fab988df18a8011f41eacad73"
V3_FACTORY = "0x1f7d7550b1b028f7571e69a784071f0205fd2efa"
QUOTER_V2 = "0x33e885ed0ec9bf04ecfb19341582aadcb4c8a9e7"  # verified in 00_quoter.py
V4_QUOTER = "0x8dc178efb8111bb0973dd9d722ebeff267c98f94"  # research/stock-pools/results/03-infra.json
WETH_USDG_V3 = "0x52e65b17fb6e5ba00ed806f37afcd2daa50271ca"  # v3 WETH/USDG 0.01 %

TOKENS = [
    {"symbol": "NVDA", "pool": "0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3", "token": "0xd0601ce157db5bdc3162bbac2a2c8af5320d9eec", "base0": False, "core": True},
    {"symbol": "ANT", "pool": "0x75ae79fd767a7cc410ab4eed13f8d3498e878d6a", "token": "0xbbb6c29bcc3a1028a2b54310df73f4f7a3bcb373", "base0": False, "core": True},
    {"symbol": "SPCX", "pool": "0xc61284332117c3fb23a2a56cceffd07f7af60029", "token": "0x4a0e65a3eccec6dbe60ae065f2e7bb85fae35eea", "base0": True, "core": True},
    {"symbol": "QQQ", "pool": "0xd60a5d14db690b7afad71f76b108071d7175597d", "token": "0xd5f3879160bc7c32ebb4dc785f8a4f505888de68", "base0": False, "core": False},
]


def load_replay_module():
    """Import research/stock-replay/02_replay.py (term logic) without modifying it."""
    sys.path.insert(0, str(REPLAY))
    spec = importlib.util.spec_from_file_location("sr_replay", REPLAY / "02_replay.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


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


def swaps(sym):
    return read_json(REPLAY / "cache" / f"swaps-{sym}.json.gz")


# ---- ABI helpers -------------------------------------------------------------------------------------------------

def addr_word(a):
    return a.lower().replace("0x", "").rjust(64, "0")


def uint_word(x):
    return hex(int(x))[2:].rjust(64, "0")


def words(hexdata):
    h = hexdata[2:] if hexdata.startswith("0x") else hexdata
    return [h[i:i + 64] for i in range(0, len(h), 64)]


def s256(w):
    v = int(w, 16)
    return v - (1 << 256) if v >= 1 << 255 else v


SEL_QEOS = "bd21704a"  # quoteExactOutputSingle((address,address,uint256,uint24,uint160))
SEL_QEIS = "c6a5026a"  # quoteExactInputSingle((address,address,uint256,uint24,uint160))
SEL_QEO = "2f80bb1d"   # quoteExactOutput(bytes,uint256)
SEL_SLOT0 = "3850c7bd"
SEL_LIQ = "1a686502"


def q_exact_output_single(token_in, token_out, amount_out, fee_pips=500):
    return "0x" + SEL_QEOS + addr_word(token_in) + addr_word(token_out) + uint_word(amount_out) + uint_word(fee_pips) + uint_word(0)


def q_exact_input_single(token_in, token_out, amount_in, fee_pips=500):
    return "0x" + SEL_QEIS + addr_word(token_in) + addr_word(token_out) + uint_word(amount_in) + uint_word(fee_pips) + uint_word(0)


def q_exact_output_path(path_tokens_out_to_in, fees, amount_out):
    """v3 exactOutput path is encoded in reverse: tokenOut, fee, ..., tokenIn."""
    p = path_tokens_out_to_in[0].lower().replace("0x", "")
    for f, t in zip(fees, path_tokens_out_to_in[1:]):
        p += hex(f)[2:].rjust(6, "0") + t.lower().replace("0x", "")
    blen = len(p) // 2
    pad = p + "0" * ((64 - len(p) % 64) % 64)
    return "0x" + SEL_QEO + uint_word(64) + uint_word(amount_out) + uint_word(blen) + pad


def decode_quote(res):
    """QuoterV2 single returns (amount, sqrtPriceX96After, initializedTicksCrossed, gasEstimate)."""
    w = words(res)
    return int(w[0], 16), int(w[1], 16)


def decode_quote_path(res):
    w = words(res)
    return int(w[0], 16)
