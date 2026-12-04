#!/usr/bin/env python3
"""RangeCall escrowed floor on every day of the selected memecoin pool, each replayed on its own fork.

  CHAINSTACK_RPC_4663=<archive endpoint> python3 research/floor-meme/run.py --out research/floor-meme/evidence/4663-run1
  UHI_MEME_CHAIN=1 CHAINSTACK_RPC_1=<archive endpoint> python3 research/floor-meme/run.py --out .../1-run1

Adapted from research/stock-floor-ant/run.py: any token order (from research/floor-btc), any decimals, a v3 or v4
price source, a USDG/USDC or WETH quote. Sample and rules: PREREG.json; pool and days: results/target-<chainId>.json
(select.py). For every day, one private Anvil fork pinned at that day's opening block:
  deploy hook A (floorBps 2500) and twin hook B (floorBps 0), each with its own hooked pool, plus a hookless plain
  pool, all at the real opening price, with the real pool's active liquidity as background -> one series per hook
  on the same ticks (strike 200 ticks, cap 690 ticks above the opening price) -> writer A deposits range + floor,
  writer B the same range, a plain LP the same range in the plain pool -> a trader replays the real sampled path
  (path.py) on all three pools -> one Safe bids for both rights at the real 01:59 mark (if the hook accepts a bid)
  -> the day is classified on the fork (void, unsold, knock-out, live exercise, lapse) and settled under the
  PREREG holder rule; writers and the plain LP exit after expiry at the decision mark.
  Every knock-out day also runs the full floor proof of research/stock-floor: focal exerciseWithMinBase after the
  knock-out, twin claim(), failing transactions, conservation, lens quote = execution, holder vs cash-only twin,
  writer vs plain LP.
Every write goes to the local fork only (chain id 31337). The archive endpoint is never printed or written.
"""
import argparse
from decimal import Decimal, getcontext
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import forklib as F  # noqa: E402
import path as P  # noqa: E402

d = F.demo
getcontext().prec = 60
Q96 = 2**96
MAX = 2**256 - 1
MAX128 = 2**128 - 1

PM = P.PM
STATE = P.STATE
SAFE_L2 = "0x29fcb43b46531bca003ddc8fcb67ffe91900c762"  # SafeL2 1.4.1
SAFE_FACTORY = "0x4e1dcf7ad4e460cfd30791ccc4f9c8a4f820ec67"  # SafeProxyFactory 1.4.1
MULTISEND = "0x9641d764fc13c8b624c04430c7356c1c7c8102e2"  # MultiSendCallOnly 1.4.1
SEL = P.SEL
BASE = P.TOKEN
QUOTE = P.QUOTE
SYMBOL = SEL["symbol"]
QSYM = SEL["quote"]
BD, QD = SEL["decimals"], SEL["quoteDecimals"]  # checked on the fork against decimals()
B0 = P.B0
OFFICIAL = {"PoolManager": PM, "StateView": STATE, "SafeL2": SAFE_L2, "SafeProxyFactory": SAFE_FACTORY,
            "MultiSendCallOnly": MULTISEND, QSYM: QUOTE, SYMBOL: BASE, "Create2Deployer": d.FACTORY}
FEE = 500
LOT_TOKENS = P.TARGET["lotTokens"]
FLOOR_BPS = 2500
RESERVE_BPS = 20
SEED = 4663051 if F.CHAIN_ID == 4663 else 1051
MIN_GAS_PRICE = 10**8
MIN_LOT_QUOTE = 10**6 if QD == 6 else 10**12  # PREREG termGeometry.minLotQuote
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
SWAP_TOPIC = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"
T6909 = d.cast("keccak", "Transfer(address,address,address,uint256,uint256)")
EXERCISED = d.cast("keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)")
SOLD = d.cast("keccak", "Sold(uint256,address,address,uint256,uint256,uint256)")
KNOCKED = d.cast("keccak", "KnockedOut(uint256,uint256,uint160)")
FLOOR_SETTLED = d.cast("keccak", "FloorSettled(uint256,uint256,uint256)")
CLAIM_PAID = d.cast("keccak", "ClaimPaid(uint256,address,uint256)")
CLOSED = d.cast("keccak", "Closed(uint256,uint8,uint256,uint256,uint160)")
EX_SIG = "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)"
PREP_SIG = "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)"
QUOTE_FIELDS = ("baseBought", "claimAmount", "strikePaid", "quoteDue", "quoteReceived", "minClaim", "maxStrike")
RECEIPT_FIELDS = ("status", "curator", "tickLower", "tickUpper", "expiry", "liquidity", "base0", "notionalQuote",
                  "premium", "claimFunded", "claimPaid", "baseBought", "strikePaid", "lpBase", "lpQuote", "feeBase",
                  "feeQuote", "closeSqrtPriceX96", "closedAt", "lpVsPlain", "escrow")
PHASES = ("None", "Open", "Auction", "Void", "Live", "Lapsed", "Exercised", "KnockedOut", "Expired", "Unsold")
SAFE_TX = "execTransaction(address,uint256,bytes,uint8,uint256,uint256,uint256,address,address,bytes)"
SAFE_FIELDS = [("to", "address"), ("value", "uint256"), ("data", "bytes"), ("operation", "uint8"),
               ("safeTxGas", "uint256"), ("baseGas", "uint256"), ("gasPrice", "uint256"), ("gasToken", "address"),
               ("refundReceiver", "address"), ("nonce", "uint256")]
OUT_DIR = Path(os.environ.get("FOUNDRY_OUT") or F.CACHE / "forge-out")
SOURCES = ["src/rangecall/RangeCallHook.sol", "src/rangecall/RangeCallExerciseLens.sol",
           "lib/v4-periphery/lib/v4-core/src/test/PoolSwapTest.sol",
           "lib/v4-periphery/lib/v4-core/src/test/PoolModifyLiquidityTest.sol"]
ERRORS = ["AuctionVoid()", "RangeTraded()", "TooCloseToStrike()", "LotTooSmall()", "PriceAboveMax()",
          "StrikeAboveMax()", "FloorPending()"]
_TICK_CONST = [0xfff97272373d413259a46990580e213a, 0xfff2e50f5f656932ef12357cf3c7fdcc,
               0xffe5caca7e10e4e61c3624eaa0941cd0, 0xffcb9843d60f6159c9db58835c926644,
               0xff973b41fa98c081472e6896dfb254c0, 0xff2ea16466c96a3843ec78b326b52861,
               0xfe5dee046a99a2a811c461f1969c3053, 0xfcbe86c7900a88aedcffc83b479aa3a4,
               0xf987a7253ac413176f2b074cf7815e54, 0xf3392b0822b70005940c7a398e4b70f3,
               0xe7159475a2c29b7443b29c7fa6e889d9, 0xd097f3bdfd2022b8845ad8f792aa5825,
               0xa9f746462d870fdf8a65dc1f90e061e5, 0x70d869a156d2a1b890bb3df62baf32f7,
               0x31be135f97d08fd981231505542fcfa6, 0x9aa508b5b7a84e1c677de54f3e99bc9,
               0x5d6af8dedb81196699c329225ee604, 0x2216e584f5fa1ea926041bedfe98, 0x48a170391f7dc42444e8fa2]


def _utc(ts):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def signed(x):
    return x - 2**256 if x >= 2**255 else x


def sqrt_at(tick):
    """Exact port of v4-core TickMath.getSqrtPriceAtTick (research/floor-btc)."""
    a = abs(tick)
    price = 0xfffcb933bd6fad37aa2d162d1a594001 if a & 1 else 1 << 128
    for i, c in enumerate(_TICK_CONST, start=1):
        if a & (1 << i):
            price = (price * c) >> 128
    if tick > 0:
        price = MAX // price
    return (price + (1 << 32) - 1) >> 32


def price_q(sqrt_price):
    """Quote per whole token from sqrtPriceX96."""
    p = (Decimal(sqrt_price) / Q96) ** 2
    shift = Decimal(10) ** (BD - QD)
    return p * shift if B0 else shift / p


def sig(x, n=10):
    """A price as a string with n significant digits (memecoin prices can be far below 1e-6)."""
    return f"{Decimal(x):.{n - 1}E}" if Decimal(x) != 0 else "0"


def r6(x):
    """An amount in whole quote units, rounded to the quote's decimals."""
    return str(round(Decimal(x), QD))


def rnd6(x):
    return str(round(Decimal(x), 6))


def build():
    env = {**os.environ, "FOUNDRY_PROFILE": "default", "FOUNDRY_OUT": str(OUT_DIR)}
    env.setdefault("FOUNDRY_CACHE_PATH", str(F.CACHE / "forge-cache"))
    subprocess.run(["forge", "build", "--offline", "--quiet", *SOURCES], cwd=F.ROOT, env=env, check=True,
                   stdout=subprocess.DEVNULL)


def artifact(name):
    return json.loads((OUT_DIR / f"{name}.sol" / f"{name}.json").read_text())


def initcode(name, signature, *args):
    creation = artifact(name)["bytecode"]["object"]
    return creation + (d.cast("abi-encode", "ctor(" + signature + ")", *args)[2:] if signature else "")


def error_name(data):
    for e in ERRORS:
        if data == d.cast("sig", e):
            return e
    return None


class Safe:
    def __init__(self, n, owner, salt):
        self.n, self.owner = n, owner
        init = d.calldata("setup(address[],uint256,address,bytes,address,address,uint256,address)",
                          f"[{owner}]", 1, d.ZERO, "0x", d.ZERO, d.ZERO, 0, d.ZERO)
        r = n.send("safe.create", owner, SAFE_FACTORY, "createProxyWithNonce(address,bytes,uint256)", SAFE_L2, init, salt)
        topic = d.cast("keccak", "ProxyCreation(address,address)")
        (log,) = [l for l in r["logs"] if l["address"].lower() == SAFE_FACTORY and l["topics"][0] == topic]
        self.address = ("0x" + (log["topics"][1] if len(log["topics"]) > 1 else log["data"][:66])[-40:]).lower()
        d.check(n.read(self.address, "getThreshold()") == [1] and
                n.read(self.address, "getOwners()") == [32, 1, int(owner, 16)], "Safe setup differs")

    def nonce(self):
        return self.n.read(self.address, "nonce()")[0]

    def exec(self, label, to, data, operation=0, expected_status=1):
        n = self.n
        nonce = self.nonce()
        values = (to, 0, data, operation, 0, 0, 0, d.ZERO, d.ZERO, nonce)
        typed = dict(types={"SafeTx": [dict(name=k, type=t) for k, t in SAFE_FIELDS],
                            "EIP712Domain": [dict(name="chainId", type="uint256"),
                                             dict(name="verifyingContract", type="address")]},
                     primaryType="SafeTx", domain=dict(chainId=F.LOCAL_CHAIN_ID, verifyingContract=self.address),
                     message={k: v for (k, _), v in zip(SAFE_FIELDS, values)})
        sig = n.rpc("eth_signTypedData_v4", self.owner, json.dumps(typed))
        if int(sig[-2:], 16) < 2:
            sig = sig[:-2] + f"{27 + int(sig[-2:], 16):02x}"
        return n.send(label, self.owner, self.address, SAFE_TX, *values[:-1], sig, expected_status=expected_status)

    def batch(self, label, calls, expected_status=1):
        payload = "".join("00" + to[2:].lower() + "00" * 32 + f"{len(data[2:]) // 2:064x}" + data[2:]
                          for to, data in calls)
        return self.exec(label, MULTISEND, d.calldata("multiSend(bytes)", "0x" + payload), 1, expected_status)


def deploy_hook(n, admin, tag, args, floor_bps):
    code = initcode("RangeCallHook", "address,address,address,uint24,int24,uint160,bool,address,uint256,uint16",
                    *args, floor_bps)
    mined = d.cast("create2", "--no-random", "--threads", 1, "--deployer", d.FACTORY, "--ends-with", "2040",
                   "--init-code-hash", d.cast("keccak", code))
    hook = re.search(r"Address:\s*(0x[0-9a-fA-F]{40})", mined).group(1).lower()
    salt = re.search(r"Salt:\s*(0x[0-9a-fA-F]{64})", mined).group(1)
    d.check(hook.endswith("2040") and n.rpc("eth_getCode", hook, "latest") == "0x", "Hook address unusable")
    n.tx(admin, salt + code[2:], d.FACTORY, label=f"deploy.hook{tag}")
    runtime = n.rpc("eth_getCode", hook, "latest")
    art = artifact("RangeCallHook")
    expected = art["deployedBytecode"]["object"]
    imm = [(int(r["start"]), int(r["length"])) for refs in art["deployedBytecode"]["immutableReferences"].values()
           for r in refs]
    raw, ref = bytearray(bytes.fromhex(runtime[2:])), bytearray(bytes.fromhex(expected[2:]))
    for a, ln in imm:
        raw[a:a + ln] = ref[a:a + ln]
    d.check(raw == ref, "Deployed hook runtime differs from the compiled artifact outside immutables")
    d.check(n.read(hook, "floorBps()")[0] == floor_bps, "floorBps differs")
    return dict(address=hook, salt=salt, floorBps=floor_bps, runtimeBytes=len(runtime) // 2 - 1,
                runtimeMatchesArtifactOutsideImmutables=True, runtimeKeccak=d.cast("keccak", runtime))


def revert_data(n, sender, to, signature, *args):
    try:
        n.call(sender, to, signature, *args)
    except RuntimeError as exc:
        m = re.search(r"'data': '(0x[0-9a-fA-F]*)'", str(exc))
        return m.group(1) if m else F.redact(exc)[:200]
    return "did not revert"


def term(n, day_path, actors):
    """One UTC day on one fork. Returns the day's evidence."""
    b0 = B0
    c0, c1 = (BASE, QUOTE) if b0 else (QUOTE, BASE)
    admin, writer_a, writer_b, plain_lp, trader, owner = actors
    marks = day_path["marks"]
    open_mark = marks[0]
    g = day_path["geometry"]
    lo, hi = g["tickLower"], g["tickUpper"]
    bnd = day_path["boundaries"]
    out = dict(day=day_path["day"], symbol=SYMBOL, token=BASE, quote=QUOTE, quoteSymbol=QSYM, tokenIsCurrency0=b0,
               feePips=FEE, floorBps=FLOOR_BPS, reserveBps=RESERVE_BPS, realPool=P.POOL, realPoolVenue=P.VENUE,
               quoteUsd=day_path["quoteUsd"])
    if g is None:
        out["outcome"] = "notForked"
        out["reason"] = "the real pool has no price at the opening block"
        return out
    meta = {}
    for name, a in (("token", BASE), ("quote", QUOTE)):
        meta[name] = dict(address=a, decimals=n.read(a, "decimals()")[0],
                          symbol=d.cast("call", "--rpc-url", "http://127.0.0.1:%d" % F.ANVIL_PORT, a, "symbol()(string)").strip('"'))
    d.check(meta["token"]["decimals"] == BD and meta["quote"]["decimals"] == QD, "Unexpected decimals")
    d.check((int(BASE, 16) < int(QUOTE, 16)) == b0, "Token order differs from the target")
    out["tokenMeta"] = meta
    if P.VENUE == "v3":
        real_slot0 = n.read(P.POOL, "slot0()")
    else:
        real_slot0 = n.read(STATE, "getSlot0(bytes32)", P.POOL)
    d.check(real_slot0[0] == open_mark["sqrtPriceX96"], "Fork state differs from the archive mark at the opening block")
    open_price = price_q(open_mark["sqrtPriceX96"])
    strike_price, cap_price = price_q(sqrt_at(lo if b0 else hi)), price_q(sqrt_at(hi if b0 else lo))
    out["pricePath"] = dict(
        label="REAL sampled path (not constructed); see PREREG.json sampledPath", boundaries=bnd,
        geometry=g, openPriceQuote=sig(open_price), strikePriceQuote=sig(strike_price), capPriceQuote=sig(cap_price),
        realPoolLiquidityAtOpen=open_mark["liquidity"], realSwapPath=day_path["realSwapPath"],
        marks=[dict(m, utc=_utc(m["timestamp"]), entered=P.entered(m["tick"], g), beyondCap=P.capped(m["tick"], g),
                    priceQuote=sig(price_q(m["sqrtPriceX96"]))) for m in marks])
    if open_mark["liquidity"] == 0:
        out["outcome"] = "notForked"
        out["reason"] = "zero active liquidity at the opening block"
        return out

    # ---- Ticks, spacing, sizes -----------------------------------------------------------------------------------
    spacing = None
    for cand in (10, 5, 2, 1):
        pid0 = d.cast("keccak", d.cast("abi-encode", f"pool({d.KEY})", f"({c0},{c1},{FEE},{cand},{d.ZERO})"))
        if n.read(STATE, "getSlot0(bytes32)", pid0)[0] == 0:
            spacing = cand
            break
    d.check(spacing is not None and lo % spacing == 0 and hi % spacing == 0, "No usable free hookless spacing")
    path_ticks = [m["tick"] for m in marks]
    bg_lo = (min(path_ticks + [lo]) - 2000) // spacing * spacing
    bg_hi = -((-(max(path_ticks + [hi]) + 2000)) // spacing) * spacing
    sL, sU = sqrt_at(lo), sqrt_at(hi)
    lot_raw = LOT_TOKENS * 10**BD
    lot_liquidity = lot_raw * Q96 // (sU - sL) if not b0 else lot_raw * sU // (sU - sL) * sL // Q96
    bg_liquidity = open_mark["liquidity"]
    sA, sB = sqrt_at(bg_lo), sqrt_at(bg_hi)
    band0 = bg_liquidity * Q96 * (sB - sA) // (sA * sB) + 1  # all of the band in currency0
    band1 = bg_liquidity * (sB - sA) // Q96 + 1  # all of the band in currency1
    band_base, band_quote = (band0, band1) if b0 else (band1, band0)
    out["range"] = dict(tickLower=lo, tickUpper=hi, tickSpacing=spacing, widthTicks=hi - lo, openTick=open_mark["tick"],
                        lotLiquidity=lot_liquidity, backgroundTicks=[bg_lo, bg_hi], backgroundLiquidity=bg_liquidity)

    # ---- Local contracts -----------------------------------------------------------------------------------------
    def deploy(name, sig, *args):
        return n.tx(admin, initcode(name, sig, *args), None, label=f"deploy.{name}")["contractAddress"].lower()

    modify = deploy("PoolModifyLiquidityTest", "address", PM)
    swaps = deploy("PoolSwapTest", "address", PM)
    lens = deploy("RangeCallExerciseLens", "")
    ctor = (PM, c0, c1, FEE, spacing, open_mark["sqrtPriceX96"], str(b0).lower(), admin, MIN_LOT_QUOTE)
    hook_a = deploy_hook(n, admin, "A", ctor, FLOOR_BPS)
    hook_b = deploy_hook(n, admin, "B", ctor, 0)
    A, B = hook_a["address"], hook_b["address"]
    pid = lambda k: d.cast("keccak", d.cast("abi-encode", f"pool({d.KEY})", k))
    keys = dict(A=f"({c0},{c1},{FEE},{spacing},{A})", B=f"({c0},{c1},{FEE},{spacing},{B})",
                plain=f"({c0},{c1},{FEE},{spacing},{d.ZERO})")
    ids = {k: pid(v) for k, v in keys.items()}
    n.send("plain.initialize", admin, PM, f"initialize({d.KEY},uint160)", keys["plain"], open_mark["sqrtPriceX96"])
    slot = lambda i: n.read(STATE, "getSlot0(bytes32)", i)
    liq = lambda i: n.read(STATE, "getLiquidity(bytes32)", i)[0]
    d.check(all(slot(i)[0] == open_mark["sqrtPriceX96"] for i in ids.values()), "Pools not at the real opening price")
    for h in (A, B):
        d.check(n.read(h, "poolManager()")[0] == int(PM, 16) and n.read(h, "baseIsCurrency0()")[0] == int(b0),
                "Hook wiring differs")
    out["contracts"] = dict(hookA=hook_a, hookB=hook_b, poolIds=ids, PoolSwapTest=swaps,
                            PoolModifyLiquidityTest=modify, RangeCallExerciseLens=lens)

    # ---- Funding (anvil_dealERC20 writes the balance slot on the fork; no holder is impersonated) -----------------
    safe = Safe(n, owner, int(BASE, 16) % 10**9)
    safe_quote = int(cap_price * LOT_TOKENS * 3 * 10**QD) + 10**QD
    big_base, big_quote = 4 * band_base + 10**BD, 4 * band_quote + 10**QD  # 3 pools' background + the path, with room
    funding = {admin: (big_base, big_quote), trader: (big_base, big_quote),
               writer_a: (2 * lot_raw, 0), writer_b: (2 * lot_raw, 0), plain_lp: (2 * lot_raw, 0),
               safe.address: (0, safe_quote)}
    for who, (bq, qq) in funding.items():
        n.rpc("anvil_dealERC20", who, BASE, hex(bq))
        n.rpc("anvil_dealERC20", who, QUOTE, hex(qq))
    out["funding"] = dict(method="anvil_dealERC20", raw={k: list(v) for k, v in funding.items()})
    parties = dict(admin=admin, writerA=writer_a, writerB=writer_b, plainLP=plain_lp, trader=trader, safeOwner=owner,
                   safe=safe.address, hookA=A, hookB=B, PoolManager=PM, PoolSwapTest=swaps,
                   PoolModifyLiquidityTest=modify, lens=lens, MultiSendCallOnly=MULTISEND)
    names = {a.lower(): k for k, a in parties.items()}
    names[d.ZERO] = "zero (mint/burn)"
    tok_name = {BASE: SYMBOL, QUOTE: QSYM}

    def bal(a):
        return [n.read(t, "balanceOf(address)", a)[0] for t in (BASE, QUOTE)]

    def claims(a):
        return [n.read(PM, "balanceOf(address,uint256)", a, int(t, 16))[0] for t in (BASE, QUOTE)]

    def all_bal():
        return {k: bal(a) for k, a in parties.items()}

    def receipt(h):
        w = d.words(n.call(d.ZERO, lens, "receipt(address,uint256)", h, 1))
        r = dict(zip(RECEIPT_FIELDS, w))
        for k in ("tickLower", "tickUpper", "lpVsPlain"):
            r[k] = signed(r[k])
        r["curator"] = "0x%040x" % r["curator"]
        return r

    def phase(h):
        return PHASES[n.read(h, "phase(uint256)", 1)[0]]

    life_start = all_bal()
    life_block = int(n.rpc("eth_blockNumber"), 16)
    for who, tok, spender in [(admin, BASE, modify), (admin, QUOTE, modify), (trader, BASE, swaps), (trader, QUOTE, swaps),
                              (writer_a, BASE, A), (writer_b, BASE, B), (plain_lp, BASE, modify)]:
        n.send("approve", who, tok, "approve(address,uint256)", spender, MAX)
    safe.batch("safe.approvals", [(QUOTE, d.calldata("approve(address,uint256)", A, safe_quote)),
                                  (QUOTE, d.calldata("approve(address,uint256)", B, safe_quote))])

    def position(label, who, k, a, b_, liquidity):
        return n.send(label, who, modify, d.MODIFY, k, f"({a},{b_},{liquidity},{d.ZERO_WORD})", "0x")

    paid = []
    for name in ("A", "B", "plain"):
        before = bal(admin)
        position(f"background.{name}", admin, keys[name], bg_lo, bg_hi, bg_liquidity)
        paid.append([x - y for x, y in zip(before, bal(admin))])
    d.check(paid[0] == paid[1] == paid[2], "Background deposits differ")
    d.check(all(liq(i) == bg_liquidity for i in ids.values()), "Active liquidity differs from the real pool's")

    # ---- Series, deposits ----------------------------------------------------------------------------------------
    mid = bnd["midnightTs"]
    auction_start, auction_end, expiry = mid + 3600, mid + 7200, mid + 86400
    d.check(n.timestamp + 40 < auction_start - 1800, "Setup ran past the deposit window")
    for h in (A, B):
        n.send(f"series.open.{h[-6:]}", admin, h, "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)",
               lo, hi, auction_start, auction_end, expiry, RESERVE_BPS, 2 * lot_raw)
    wa0, wb0, p0 = bal(writer_a), bal(writer_b), bal(plain_lp)
    n.send("writerA.deposit", writer_a, A, "deposit(uint256,uint128,uint256)", 1, lot_liquidity, MAX)
    n.send("writerB.deposit", writer_b, B, "deposit(uint256,uint128,uint256)", 1, lot_liquidity, MAX)
    position("plain.deposit", plain_lp, keys["plain"], lo, hi, lot_liquidity)
    wa_in = [x - y for x, y in zip(wa0, bal(writer_a))]
    wb_in = [x - y for x, y in zip(wb0, bal(writer_b))]
    p_in = [x - y for x, y in zip(p0, bal(plain_lp))]
    range_base = p_in[0]
    floor_in = -((-range_base * FLOOR_BPS) // 10_000)
    d.check(wb_in == p_in and p_in[1] == 0 and wa_in == [range_base + floor_in, 0] and receipt(A)["escrow"] == floor_in
            and claims(A) == [floor_in, 0] and claims(B) == [0, 0], "LP deposits or escrow differ")
    lot_value_open = Decimal(range_base) / 10**BD * open_price
    out["deposits"] = dict(liquidity=lot_liquidity, rangeBase=range_base, floorEscrowed=floor_in,
                           writerAPaidStockQuote=wa_in, writerBPaidStockQuote=wb_in, plainLPPaidStockQuote=p_in,
                           backgroundPerPoolStockQuote=paid[0], lotValueAtOpenQuote=r6(lot_value_open))

    # ---- Path replay; bid at the real bid mark; knock-out -------------------------------------------------------
    steps, latch, auction = [], None, None
    for i, m in enumerate(marks[1:], start=1):
        n.timestamp = max(n.timestamp, m["timestamp"] - 3)
        target = m["sqrtPriceX96"]
        cur = slot(ids["plain"])[0]
        step = dict(kind=m["kind"], realBlock=m["block"], realLogIndex=m["logIndex"], realUtc=_utc(m["timestamp"]),
                    sqrtPriceX96=target, realTick=m["tick"])
        if target != cur:
            zfo = target < cur
            deltas, knocked = {}, {}
            for name in ("A", "B", "plain"):
                lab = f"path.{i:02d}.{m['kind']}.{name}"
                rc = n.send(lab, trader, swaps, d.SWAP, keys[name],
                            f"({str(zfo).lower()},{-10**30},{target})", "(false,false)", "0x")
                (log,) = [l for l in rc["logs"] if l["address"].lower() == PM and l["topics"][0] == SWAP_TOPIC]
                deltas[name] = [signed(x) for x in d.words(log["data"])[:2]]
                knocked[name] = [d.words(l["data"]) for l in rc["logs"] if l["topics"][0] == KNOCKED]
            d.check(all(slot(x)[0] == target for x in ids.values()), f"Pools off the mark at {m['kind']}")
            d.check(deltas["A"] == deltas["B"], f"Hook A and twin B swaps differ at {m['kind']}")
            if latch is None:
                d.check(deltas["A"] == deltas["plain"], f"Hooked and plain swaps differ before the knock-out at {m['kind']}")
            lt = signed(slot(ids["plain"])[1])
            step.update(localTick=lt, localTickEqualsReal=lt == m["tick"], localTimestamp=n.timestamp, zeroForOne=zfo,
                        deltaHooked=deltas["A"], deltaPlain=deltas["plain"], hookedEqualsPlain=deltas["A"] == deltas["plain"],
                        phaseA=phase(A), phaseB=phase(B))
            if knocked["A"] or knocked["B"]:
                d.check(latch is None and len(knocked["A"]) == len(knocked["B"]) == 1, "Unexpected knock-out")
                ra, rb = receipt(A), receipt(B)
                latch = dict(mark=m["kind"], realBlock=m["block"], realLogIndex=m["logIndex"], realUtc=_utc(m["timestamp"]),
                             realTransaction=m.get("transactionHash"),
                             txHookA=n.receipts[f"path.{i:02d}.{m['kind']}.A"],
                             txHookB=n.receipts[f"path.{i:02d}.{m['kind']}.B"],
                             claimFundedA=knocked["A"][0][0], claimFundedB=knocked["B"][0][0],
                             closeSqrtPriceX96=knocked["A"][0][1], phaseA=phase(A), phaseB=phase(B),
                             escrowAfterKnockOutA=ra["escrow"], escrowAfterKnockOutB=rb["escrow"],
                             swapDeltaHookedEqualsPlain=deltas["A"] == deltas["plain"], receiptA=ra, receiptB=rb)
                d.check(latch["phaseA"] == latch["phaseB"] == "KnockedOut" and ra["escrow"] == floor_in
                        and rb["escrow"] == 0 and ra["claimFunded"] == rb["claimFunded"], "Knock-out state differs")
        else:
            step["skipped"] = True
        steps.append(step)

        if m["kind"] == "bid":
            n.rpc("evm_setNextBlockTimestamp", n.timestamp + 1)
            n.rpc("evm_mine")
            n.timestamp += 1
            pa, pb = phase(A), phase(B)
            d.check(pa == pb, "Hook A and twin B differ in phase at the bid")
            qa, qb = n.read(A, "quote(uint256)", 1), n.read(B, "quote(uint256)", 1)
            why = [revert_data(n, safe.address, h, "bid(uint256,uint256,address)", 1, MAX, safe.address) for h in (A, B)]
            auction = dict(auctionStart=auction_start, auctionEnd=auction_end, expiry=expiry, expiryUtc=_utc(expiry),
                           bidLocalTimestamp=n.timestamp, bidUtc=_utc(n.timestamp), phaseAtBid=pa,
                           bidTickLocal=signed(slot(ids["plain"])[1]),
                           distanceToStrikeTicks=(lo - signed(slot(ids["plain"])[1])) if b0
                           else (signed(slot(ids["plain"])[1]) - hi))
            if pa != "Auction" or why[0] != "did not revert" or why[1] != "did not revert":
                d.check(error_name(why[0]) == error_name(why[1]), "Bid refusal differs between the hooks")
                auction.update(sold=False, bidRevertData=why[0], bidRevertError=error_name(why[0]))
                continue
            sb = bal(safe.address)
            rc = safe.batch("safe.bids", [(A, d.calldata("bid(uint256,uint256,address)", 1, qa[0], safe.address)),
                                          (B, d.calldata("bid(uint256,uint256,address)", 1, qb[0], safe.address))])
            sold = {h: d.words(l["data"]) for l in rc["logs"] for h in (A, B)
                    if l["address"].lower() == h and l["topics"][0] == SOLD}
            spent = sb[1] - bal(safe.address)[1]
            d.check(spent == sold[A][0] + sold[B][0] and sold[A][1] == sold[B][1] and sold[A][2] == sold[B][2]
                    and sold[A][0] <= qa[0] and sold[B][0] <= qb[0]
                    and [n.read(h, "balanceOf(address,uint256)", safe.address, 1)[0] for h in (A, B)] == [1, 1],
                    "Bids differ from the quotes")
            auction.update(sold=True, transaction=n.receipts["safe.bids"],
                           hookA=dict(quotedOneSecondEarlier=qa[0], premiumPaid=sold[A][0], lotBase0=sold[A][1],
                                      lotNotionalQuote=sold[A][2],
                                      premiumBpsOfNotional=rnd6(Decimal(sold[A][0]) * 10000 / sold[A][2])),
                           hookB=dict(quotedOneSecondEarlier=qb[0], premiumPaid=sold[B][0], lotBase0=sold[B][1],
                                      lotNotionalQuote=sold[B][2],
                                      premiumBpsOfNotional=rnd6(Decimal(sold[B][0]) * 10000 / sold[B][2])))

    d.check(auction is not None and marks[-1]["kind"] == "decision", "Lifecycle incomplete")
    out.update(auction=auction, pathReplay=dict(steps=len(steps), swapsPerPool=sum(1 for s in steps if not s.get("skipped")),
                                                everyLocalTickEqualsReal=all(s.get("localTickEqualsReal", True) for s in steps),
                                                detail=steps), knockOut=latch)

    # ---- Decision at the real 23:59 block ------------------------------------------------------------------------
    mark_sqrt, mark_tick = slot(ids["plain"])[0], signed(slot(ids["plain"])[1])
    mark_price = price_q(mark_sqrt)
    pa, pb = phase(A), phase(B)
    d.check(pa == pb, "Hook A and twin B differ in phase at the decision")
    itm = P.entered(mark_tick, g)  # tick < tickUpper <=> the mark is above the strike price
    if not auction["sold"]:
        outcome = "void" if auction["phaseAtBid"] == "Void" else "unsold"
    elif pa == "KnockedOut":
        outcome = "knockOut"
    else:
        d.check(pa == "Live", "Unexpected phase at the decision")
        outcome = "liveExercise" if itm else "lapse"
    prem_a = auction["hookA"]["premiumPaid"] if auction["sold"] else 0
    prem_b = auction["hookB"]["premiumPaid"] if auction["sold"] else 0
    parent = n.snapshot()

    def state():
        return dict(safe=bal(safe.address), safeNonce=safe.nonce(),
                    rights=[n.read(h, "balanceOf(address,uint256)", safe.address, 1)[0] for h in (A, B)],
                    phases=[phase(A), phase(B)], receiptA=receipt(A), receiptB=receipt(B),
                    writers=[bal(writer_a), bal(writer_b)], hookClaims=[claims(A), claims(B)], hookERC20=[bal(A), bal(B)],
                    pm=bal(PM), slots=[slot(i)[:2] for i in ids.values()])

    s0 = state()
    out["decision"] = dict(localTimestamp=n.timestamp, utc=_utc(n.timestamp), parentBlockHash=parent[2],
                           markSqrtPriceX96=mark_sqrt, markTick=mark_tick, markQuote=sig(mark_price),
                           strikeQuote=sig(strike_price), markAboveStrike=itm, phase=pa, outcome=outcome, stateBefore=s0)

    def val(v):
        return Decimal(v[0]) / 10**BD * mark_price + Decimal(v[1]) / 10**QD

    def bp(x):
        return rnd6(Decimal(x) * 10000 / lot_value_open)

    def transfers(rc):
        res = []
        for l in rc["logs"]:
            a, t = l["address"].lower(), l["topics"]
            if a in (BASE, QUOTE) and t[0] == TRANSFER and len(t) == 3:
                res.append(dict(kind="ERC20", token=tok_name[a], **{"from": names.get("0x" + t[1][-40:], "0x" + t[1][-40:])},
                                to=names.get("0x" + t[2][-40:], "0x" + t[2][-40:]), amount=int(l["data"], 16)))
            elif t[0] == T6909 and len(t) == 4:
                cid = int(t[3], 16)
                what = ("PoolManager claim " + tok_name.get("0x%040x" % cid, hex(cid))) if a == PM else \
                       (f"right on {names.get(a, a)} id {cid}")
                res.append(dict(kind="ERC6909", token=what, **{"from": names.get("0x" + t[1][-40:], "0x" + t[1][-40:])},
                                to=names.get("0x" + t[2][-40:], "0x" + t[2][-40:]), amount=d.words(l["data"])[1]))
        return res

    def _conserve(before, after, moves):
        res = {}
        for k_i, tok in enumerate((BASE, QUOTE)):
            deltas = {k: after[k][k_i] - before[k][k_i] for k in parties}
            net = {k: 0 for k in parties}
            outside = []
            for t, f, to, v in moves:
                if t != tok:
                    continue
                for addr, sgn in ((f, -1), (to, 1)):
                    if addr in names and addr != d.ZERO:
                        net[names[addr]] += sgn * v
                    elif addr != d.ZERO:
                        outside.append(addr)
            ok = sum(deltas.values()) == 0 and not outside and all(deltas[k] == net[k] for k in parties)
            res[tok_name[tok]] = dict(sumOfDeltas=sum(deltas.values()), nonzeroDeltas={k: v for k, v in deltas.items() if v},
                                      deltasMatchTransferLogs=all(deltas[k] == net[k] for k in parties),
                                      addressesOutsideParties=sorted(set(outside)), holds=ok)
            d.check(ok, f"Token conservation fails for {tok_name[tok]}")
        return res

    def conservation(before, after, rc_list):
        moves = [(l["address"].lower(), "0x" + l["topics"][1][-40:], "0x" + l["topics"][2][-40:], int(l["data"], 16))
                 for rc in rc_list for l in rc["logs"]
                 if l["address"].lower() in (BASE, QUOTE) and l["topics"][0] == TRANSFER and len(l["topics"]) == 3]
        return _conserve(before, after, moves)

    def holder_tx(label, to, data, expected_status=1):
        before, cb = all_bal(), [claims(A), claims(B)]
        rc = safe.exec(label, to, data, expected_status=expected_status)
        after = all_bal()
        ev = dict(transaction=n.receipts[label], transfers=transfers(rc), safeBefore=before["safe"], safeAfter=after["safe"],
                  hookAPoolManagerClaims=[cb[0], claims(A)], hookBPoolManagerClaims=[cb[1], claims(B)],
                  poolManagerERC20=[before["PoolManager"], after["PoolManager"]])
        if expected_status == 1:
            ev["conservation"] = conservation(before, after, [rc])
        ev["stockReceived"] = after["safe"][0] - before["safe"][0]
        ev["quoteNet"] = after["safe"][1] - before["safe"][1]
        return rc, ev

    def restore():
        nonlocal parent
        n.revert(parent)
        parent = n.snapshot()
        d.check(state() == s0, "Parent not restored")

    def lens_call(h, base_to_buy, min_base):
        prep = n.call(safe.address, lens, PREP_SIG, h, 1, base_to_buy, min_base, 0, "0x")
        w = d.words(prep)
        rawp = bytes.fromhex(prep[2:])
        q = dict(zip(QUOTE_FIELDS, w[:7]))
        ln = int.from_bytes(rawp[w[7]:w[7] + 32], "big")
        return q, "0x" + rawp[w[7] + 32:w[7] + 32 + ln].hex()

    def exercise(label, h, base_to_buy, min_base):
        q, call = lens_call(h, base_to_buy, min_base)
        rc, ev = holder_tx(label, h, call)
        (ex,) = [d.words(l["data"]) for l in rc["logs"] if l["address"].lower() == h and l["topics"][0] == EXERCISED]
        bought, strike, claim, ex_sqrt = ex
        ev.update(lensQuote=q, calldata=call, executed=dict(baseBought=bought, strike=strike, claim=claim,
                                                            sqrtPriceX96AtExercise=ex_sqrt),
                  quoteEqualsExecution=[bought, claim, strike] == [q["baseBought"], q["claimAmount"], q["strikePaid"]],
                  floorSettled=[d.words(l["data"]) for l in rc["logs"] if l["address"].lower() == h and l["topics"][0] == FLOOR_SETTLED],
                  rightAfter=n.read(h, "balanceOf(address,uint256)", safe.address, 1)[0], phaseAfter=phase(h),
                  escrowAfter=receipt(h)["escrow"])
        d.check(ev["quoteEqualsExecution"] and ev["stockReceived"] == bought and ev["quoteNet"] == claim - strike
                and ev["rightAfter"] == 0 and ev["escrowAfter"] == 0, f"{label}: exercise differs from the lens quote")
        return ev

    def claim_tx(label, h):
        rc, ev = holder_tx(label, h, d.calldata("claim(uint256)", 1))
        ev.update(claimPaid=[d.words(l["data"])[0] for l in rc["logs"] if l["topics"][0] == CLAIM_PAID],
                  floorSettled=[d.words(l["data"]) for l in rc["logs"] if l["address"].lower() == h and l["topics"][0] == FLOOR_SETTLED],
                  escrowAfter=receipt(h)["escrow"])
        d.check(ev["stockReceived"] == 0 and ev["quoteNet"] == receipt(h)["claimFunded"] and ev["escrowAfter"] == 0,
                f"{label}: claim differs")
        return ev

    def exits(tag):
        """After expiry, same block time: close a void or lapsed series, writers redeem, the plain LP withdraws."""
        n.timestamp = max(n.timestamp, expiry - 1)
        n.rpc("evm_setNextBlockTimestamp", n.timestamp + 1)  # an empty block at expiry, so phase() sees it
        n.rpc("evm_mine")
        n.timestamp += 1
        res = {}
        for h, nm in ((A, "A"), (B, "B")):
            ph = phase(h)
            if ph in ("Void", "Lapsed"):
                rc = n.send(f"{tag}.close.{nm}", admin, h, "close(uint256)", 1)
                res[f"close{nm}"] = dict(phaseBefore=ph, transaction=n.receipts[f"{tag}.close.{nm}"],
                                         closed=[d.words(l["data"]) for l in rc["logs"] if l["topics"][0] == CLOSED])
        for who, label, fn in ((writer_a, "writerA", lambda: n.send(f"{tag}.writerA.redeem", writer_a, A, "redeem(uint256)", 1)),
                               (writer_b, "writerB", lambda: n.send(f"{tag}.writerB.redeem", writer_b, B, "redeem(uint256)", 1)),
                               (plain_lp, "plainLP", lambda: position(f"{tag}.plainLP.withdraw", plain_lp, keys["plain"], lo, hi, -lot_liquidity))):
            bb = bal(who)
            rc = fn()
            res[label] = dict(received=[x - y for x, y in zip(bal(who), bb)], transfers=transfers(rc),
                              transaction=n.receipts[[k for k in n.receipts if k.startswith(f"{tag}.{label}")][0]])
        d.check(all(slot(i)[0] == mark_sqrt for i in ids.values()), "Pools moved between decision and expiry")
        wa_out, wb_out, pl_out = res["writerA"]["received"], res["writerB"]["received"], res["plainLP"]["received"]
        net_a = [wa_out[0] - wa_in[0], wa_out[1] - wa_in[1]]
        net_b = [wb_out[0] - wb_in[0], wb_out[1] - wb_in[1]]
        net_p = [pl_out[0] - p_in[0], pl_out[1] - p_in[1]]
        res.update(netA=net_a, netB=net_b, netPlain=net_p,
                   writerAMinusPlainLPPlusHeldFloorQuote=r6(val(net_a) - val(net_p)),
                   writerBMinusPlainLPQuote=r6(val(net_b) - val(net_p)),
                   writerAMinusWriterBQuote=r6(val(net_a) - val(net_b)),
                   receiptA=receipt(A), receiptB=receipt(B), phases=[phase(A), phase(B)])
        res["writerAvsPlainBp"] = bp(Decimal(res["writerAMinusPlainLPPlusHeldFloorQuote"]))
        res["writerBvsPlainBp"] = bp(Decimal(res["writerBMinusPlainLPQuote"]))
        return res

    def lifecycle_conservation():
        life_end = all_bal()
        end_block = int(n.rpc("eth_blockNumber"), 16)
        logs = n.rpc("eth_getLogs", dict(fromBlock=hex(life_block + 1), toBlock=hex(end_block), address=[BASE, QUOTE],
                                         topics=[TRANSFER]))
        moves = [(l["address"].lower(), "0x" + l["topics"][1][-40:], "0x" + l["topics"][2][-40:], int(l["data"], 16))
                 for l in logs]
        res = _conserve(life_start, life_end, moves)
        res.update(blocks=[life_block + 1, end_block], transferLogs=len(logs))
        return res

    def holder_result(stock_a, quote_a, stock_b, quote_b):
        ha = val([stock_a, quote_a]) - Decimal(prem_a) / 10**QD
        hb = val([stock_b, quote_b]) - Decimal(prem_b) / 10**QD
        return dict(hookA=dict(stock=stock_a, quote=quote_a, premium=prem_a, netAtMarkQuote=r6(ha), netBp=bp(ha)),
                    twinB=dict(stock=stock_b, quote=quote_b, premium=prem_b, netAtMarkQuote=r6(hb), netBp=bp(hb)),
                    aMinusBAtMarkQuote=r6(ha - hb))

    # ---- Branches by outcome ---------------------------------------------------------------------------------------
    if outcome in ("void", "unsold", "lapse"):
        ex = exits("rational")
        out["rational"] = dict(rule="no exercise; series closed after expiry; writers redeem; plain LP withdraws",
                               exits=ex, holder=holder_result(0, 0, 0, 0), floorDelivered=0,
                               lifecycleConservation=lifecycle_conservation())
        if outcome == "lapse":
            d.check(ex["closeA"]["phaseBefore"] == "Lapsed" and ex["netA"][0] - ex["netB"][0] == 0,
                    "Lapse: the floor must return to writer A")
    elif outcome == "liveExercise":
        ea = exercise("live.exercise.hookA", A, MAX128, n.read(A, "quote(uint256)", 1)[2])
        eb = exercise("live.exercise.hookB", B, MAX128, n.read(B, "quote(uint256)", 1)[2])
        d.check(ea["stockReceived"] == eb["stockReceived"] + floor_in and ea["executed"]["claim"] == eb["executed"]["claim"],
                "Live exercise: A should take the remainder + floor and the same claim as B")
        ex = exits("rational")
        out["rational"] = dict(rule="exercise everything on both hooks at the decision mark (mark above strike)",
                               exerciseHookA=ea, exerciseTwinB=eb, rangeRemainder=eb["stockReceived"], floor=floor_in,
                               exits=ex, holder=holder_result(ea["stockReceived"], ea["quoteNet"], eb["stockReceived"], eb["quoteNet"]),
                               floorDelivered=floor_in, lifecycleConservation=lifecycle_conservation())
    else:  # knockOut: the full proof of research/stock-floor, plus the rational branch
        ra = receipt(A)
        e = ra["escrow"]
        q, focal_call = lens_call(A, e, e)
        d.check(focal_call == d.calldata(EX_SIG, 1, e, e, q["minClaim"], q["maxStrike"], "0x") and q["baseBought"] == e
                and q["claimAmount"] == ra["claimFunded"], "Lens calldata differs from the expected focal call")
        proof = dict(escrow=e, lensQuoteFocal=q, focalCalldata=focal_call)
        # (1) Failing: the focal call with maxStrike one atom low; the Safe transaction reverts (GS013) as a whole.
        bad = d.calldata(EX_SIG, 1, e, e, q["minClaim"], q["maxStrike"] - 1, "0x")
        rc, ev = holder_tx("fail.maxStrikeOneAtomLow", A, bad, expected_status=0)
        unchanged = state() == s0
        inner = revert_data(n, safe.address, A, EX_SIG, 1, e, e, q["minClaim"], q["maxStrike"] - 1, "0x")
        d.check(unchanged and rc["logs"] == [] and error_name(inner) == "StrikeAboveMax()", "Failing tx differs")
        proof["failMaxStrikeOneAtomLow"] = dict(transaction=ev["transaction"], status=0, logs=0, stateUnchanged=unchanged,
                                                innerCallRevertData=inner, innerCallError=error_name(inner))
        restore()
        # (1b) Failing: writer A redeems while the floor is pending before expiry.
        pending = revert_data(n, writer_a, A, "redeem(uint256)", 1)
        rc = n.send("fail.redeemWhileFloorPending", writer_a, A, "redeem(uint256)", 1, expected_status=0)
        unchanged = state() == s0
        d.check(unchanged and rc["logs"] == [] and error_name(pending) == "FloorPending()", "Pending redeem differs")
        proof["failRedeemWhileFloorPending"] = dict(transaction=n.receipts["fail.redeemWhileFloorPending"],
                                                    revertData=pending, error=error_name(pending), stateUnchanged=unchanged)
        restore()
        # (2) Control: claim() on twin B; (2b) claim() on A forfeits the floor.
        ctrl = claim_tx("control.claimTwinB", B)
        restore()
        claim_a = claim_tx("control.claimHookA", A)
        d.check(claim_a["quoteNet"] == ctrl["quoteNet"] and claim_a["floorSettled"] == [[0, e]], "claim() on A differs")
        proof.update(controlClaimTwinB=ctrl, claimOnHookA=claim_a)
        restore()
        # (2c) The holder does nothing: at expiry writer A's first redeem releases the floor.
        n.timestamp = max(n.timestamp, expiry - 1)
        wb_ = bal(writer_a)
        rc = n.send("lapse.writerA.redeem", writer_a, A, "redeem(uint256)", 1)
        lapse = dict(transaction=n.receipts["lapse.writerA.redeem"], writerAReceived=[x - y for x, y in zip(bal(writer_a), wb_)],
                     floorSettled=[d.words(l["data"]) for l in rc["logs"] if l["topics"][0] == FLOOR_SETTLED])
        d.check(lapse["floorSettled"] == [[0, e]] and lapse["writerAReceived"][0] == ra["feeBase"] + e, "Lapse differs")
        proof["floorLapsesAtExpiry"] = lapse
        restore()
        # (3) Focal: exerciseWithMinBase on A for the escrowed floor, then twin B claims, then the exits.
        focal = exercise("focal.exerciseFloorAfterKnockOut", A, e, e)
        d.check(focal["stockReceived"] == e and focal["floorSettled"] == [[e, 0]] and focal["phaseAfter"] == "KnockedOut"
                and focal["executed"]["claim"] == ctrl["quoteNet"], "Focal amounts differ")
        proof["focal"] = focal
        ctrl2 = claim_tx("focalBranch.claimTwinB", B)
        ex_focal = exits("focalBranch")
        strike = focal["executed"]["strike"]
        d.check(ex_focal["writerA"]["received"][1] - ex_focal["writerB"]["received"][1] == prem_a - prem_b + strike
                and ex_focal["writerA"]["received"][0] == ex_focal["writerB"]["received"][0],
                "Writer A vs writer B identity fails on the focal branch")
        proof["holderVsCashOnlyTwin"] = dict(
            markQuote=sig(mark_price), strikeQuote=sig(strike_price),
            focalMinusControlAtMarkQuote=r6(val([focal["stockReceived"], focal["quoteNet"] - ctrl["quoteNet"]])),
            premiumA=prem_a, premiumB=prem_b,
            focalMinusControlAfterPremiumsQuote=r6(val([focal["stockReceived"], focal["quoteNet"] - ctrl["quoteNet"]])
                                                  - Decimal(prem_a - prem_b) / 10**QD))
        proof["writerVsPlainLPFocalBranch"] = ex_focal
        proof["lifecycleConservationFocalBranch"] = lifecycle_conservation()
        proof["focalBranchTwinBClaim"] = ctrl2["transaction"]
        if itm:
            out["rational"] = dict(rule="knock-out, mark above strike: A exercises the floor (the focal branch), B claims",
                                   branch="focal", exits=ex_focal,
                                   holder=holder_result(focal["stockReceived"], focal["quoteNet"], 0, ctrl["quoteNet"]),
                                   floorDelivered=e, lifecycleConservation=proof["lifecycleConservationFocalBranch"])
        else:
            restore()
            ca = claim_tx("rational.claimHookA", A)
            cb = claim_tx("rational.claimTwinB", B)
            ex = exits("rational")
            out["rational"] = dict(rule="knock-out, mark at or below strike: both hooks claim(); the floor goes to writer A",
                                   branch="claimBoth", claimHookA=ca, claimTwinB=cb, exits=ex,
                                   holder=holder_result(0, ca["quoteNet"], 0, cb["quoteNet"]), floorDelivered=0,
                                   lifecycleConservation=lifecycle_conservation())
        out["knockOutProof"] = proof
    out["outcome"] = outcome
    out["summaryRow"] = dict(
        day=out["day"], outcome=outcome, sold=auction["sold"], bidRevertError=auction.get("bidRevertError"),
        knockOutMark=latch["mark"] if latch else None, knockOutRealBlock=latch["realBlock"] if latch else None,
        openQuote=sig(open_price), strikeQuote=sig(strike_price), capQuote=sig(cap_price), markQuote=sig(mark_price),
        markVsOpenPct=rnd6((mark_price / open_price - 1) * 100), markAboveStrike=itm,
        lotValueAtOpenQuote=r6(lot_value_open), premiumA=prem_a, premiumB=prem_b,
        floorDelivered=out["rational"]["floorDelivered"], floorMattered=out["rational"]["floorDelivered"] > 0,
        holderA_Quote=out["rational"]["holder"]["hookA"]["netAtMarkQuote"], holderA_bp=out["rational"]["holder"]["hookA"]["netBp"],
        holderB_Quote=out["rational"]["holder"]["twinB"]["netAtMarkQuote"], holderB_bp=out["rational"]["holder"]["twinB"]["netBp"],
        writerA_vsPlain_Quote=out["rational"]["exits"]["writerAMinusPlainLPPlusHeldFloorQuote"],
        writerA_vsPlain_bp=out["rational"]["exits"]["writerAvsPlainBp"],
        writerB_vsPlain_Quote=out["rational"]["exits"]["writerBMinusPlainLPQuote"],
        writerB_vsPlain_bp=out["rational"]["exits"]["writerBvsPlainBp"])
    usd = Decimal(day_path["quoteUsd"]["decision"])
    row = out["summaryRow"]
    row["usdPerQuoteAtDecision"] = rnd6(usd)
    for k in ("holderA", "holderB", "writerA_vsPlain", "writerB_vsPlain"):
        row[f"{k}_USD"] = rnd6(Decimal(row[f"{k}_Quote"]) * usd)
    if outcome == "knockOut":
        f = out["knockOutProof"]
        out["summaryRow"].update(focalTx=f["focal"]["transaction"]["hash"], focalStock=f["focal"]["stockReceived"],
                                 focalMinusControlAtMarkQuote=f["holderVsCashOnlyTwin"]["focalMinusControlAtMarkQuote"],
                                 focalMinusControlAfterPremiumsQuote=f["holderVsCashOnlyTwin"]["focalMinusControlAfterPremiumsQuote"])
    return out


def summarize(rows):
    def mean(xs, quote_units=True):
        xs = [Decimal(x) for x in xs]
        return ((r6 if quote_units else rnd6)(sum(xs) / len(xs))) if xs else None

    sold = [r for r in rows if r["sold"]]
    counts = {}
    for r in rows:
        counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1
    res = dict(days=len(rows), outcomes=counts,
               floorMatteredDays=[r["day"] for r in rows if r["floorMattered"]],
               floorMatteredCount=sum(1 for r in rows if r["floorMattered"]))
    for name, subset in (("allDays", rows), ("soldDays", sold),
                         ("knockOutDays", [r for r in rows if r["outcome"] == "knockOut"])):
        res[name] = dict(n=len(subset), **{f"mean_{k}": mean([r[k] for r in subset], k.endswith("_Quote")) for k in (
            "holderA_Quote", "holderB_Quote", "holderA_bp", "holderB_bp",
            "writerA_vsPlain_Quote", "writerB_vsPlain_Quote", "writerA_vsPlain_bp", "writerB_vsPlain_bp",
            "holderA_USD", "holderB_USD", "writerA_vsPlain_USD", "writerB_vsPlain_USD")})
        res[name]["sum_holderA_Quote"] = r6(sum(Decimal(r["holderA_Quote"]) for r in subset))
        res[name]["sum_holderB_Quote"] = r6(sum(Decimal(r["holderB_Quote"]) for r in subset))
    res["note"] = ("holder = value at the 23:59 mark of what the right delivered minus the premium (PREREG holderRule); "
                   "writer = writer vs a plain LP at identical ticks (writer A also vs the held floor); bp of the range "
                   "lot's value at the opening price. 'allDays' counts no-sale days with holder 0 and the writer's "
                   "actual result versus the plain LP.")
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True, help="new directory for the evidence JSON files")
    ap.add_argument("--days", default="", help="comma-separated subset of days (default: the whole PREREG sample)")
    args = ap.parse_args()
    d.check(not args.out.exists(), "--out must be a new directory")
    build()
    archive = F.Archive()
    sample = P.sample(archive)
    wanted = set(filter(None, args.days.split(",")))
    days = [p for p in sample["days"] if not wanted or p["day"] in wanted]
    args.out.mkdir(parents=True)
    (args.out / "sample.json").write_text(json.dumps(dict(chainId=F.CHAIN_ID, selected=SEL, lotTokens=LOT_TOKENS,
                                                          days=[p["day"] for p in sample["days"]]), indent=2) + "\n")
    rows, forks = [], {}
    for p in days:
        if p["geometry"] is None:
            res = dict(day=p["day"], outcome="notForked", reason="the real pool has no price at the opening block",
                       marks=p["marks"])
            (args.out / f"{p['day']}.json").write_text(json.dumps(res, indent=2) + "\n")
            print(f"{p['day']} notForked", flush=True)
            continue
        with F.fork(p["boundaries"]["opening"], seed=SEED) as n:
            head = n.rpc("eth_getBlockByNumber", "latest", False)
            d.check(int(head["number"], 16) == p["boundaries"]["opening"], "Fork not at the pin")
            n.timestamp = int(head["timestamp"], 16)
            n.gas_price = max(MIN_GAS_PRICE, 2 * int(head.get("baseFeePerGas", "0x0"), 16))
            actors = [a.lower() for a in n.rpc("eth_accounts")[:6]]
            official = {k: dict(address=a, runtimeBytes=len(n.rpc("eth_getCode", a, "latest")) // 2 - 1,
                                codeKeccak=d.cast("keccak", n.rpc("eth_getCode", a, "latest"))) for k, a in OFFICIAL.items()}
            d.check(all(v["runtimeBytes"] > 0 for v in official.values()), "Missing official contract on the fork")
            d.check(n.read(STATE, "poolManager()")[0] == int(PM, 16), "StateView is not wired to the official PoolManager")
            forks[p["day"]] = dict(sourceChainId=F.CHAIN_ID, forkBlock=p["boundaries"]["opening"], forkBlockHash=head["hash"],
                                   forkTimestamp=int(head["timestamp"], 16), forkUtc=_utc(int(head["timestamp"], 16)),
                                   localChainId=F.LOCAL_CHAIN_ID, anvilPort=F.ANVIL_PORT, accountsMnemonicSeed=SEED,
                                   gasPriceWei=n.gas_price, officialContracts=official,
                                   actors=dict(zip(("admin", "writerA", "writerB", "plainLP", "trader", "safeOwner"), actors)))
            n.receipts = {}
            res = term(n, p, actors)
            res["receipts"] = n.receipts
        (args.out / f"{p['day']}.json").write_text(json.dumps(res, indent=2) + "\n")
        r = res.get("summaryRow")
        if r:
            rows.append(r)
            print(f"{r['day']} {r['outcome']:>12} mark {r['markVsOpenPct']}% vs open; holder A {r['holderA_Quote']} "
                  f"B {r['holderB_Quote']}; writer A {r['writerA_vsPlain_Quote']} B {r['writerB_vsPlain_Quote']} {QSYM}", flush=True)
        else:
            print(f"{p['day']} {res['outcome']}", flush=True)
    (args.out / "fork.json").write_text(json.dumps(forks, indent=2) + "\n")
    summary = dict(rows=rows, summary=summarize(rows))
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary["summary"], indent=2))
    print(f"Evidence: {args.out}")


if __name__ == "__main__":
    main()
