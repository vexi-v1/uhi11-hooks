#!/usr/bin/env python3
"""RangeCall escrowed floor on real WBTC (8 decimals), real USDC and the official Uniswap v4 PoolManager, on an
Ethereum mainnet fork.

  CHAINSTACK_RPC_1=<archive endpoint> python3 research/floor-btc/run.py --out research/floor-btc/evidence/run1

Inputs: results/term.json, written by data.mjs under PREREG.json (pool ranking, day rule, real marks).
One private Anvil fork of Ethereum pinned at the selected day's opening block (last block before 00:00 UTC):
  deploy hook A (floorBps 2500) and twin hook B (floorBps 0), each with its own hooked pool, plus a hookless plain
  pool, all at the real opening price -> identical background liquidity (the real pool's active liquidity) ->
  one series per hook on the same ticks (stock-floor geometry: strike edge 200 ticks, cap 690 ticks above the
  opening price) -> writer A deposits range + floor, writer B the same range, a plain LP the same range ->
  one Safe wins both Dutch auctions at the real 01:59 UTC bid block -> a trader replays the REAL price marks of
  the real pool on all three pools.
  If a real mark is beyond the cap, both series knock out inside the trader's swap (REAL knock-out). Otherwise
  (PREREG ifNoKnockOut): a REAL live exercise at the pre-registered mark (A takes range remainder + floor, B the
  remainder), the REAL no-exercise expiry (writers vs plain LP), and then a CONSTRUCTED sweep to 10 ticks beyond
  the cap that knocks both series out.
  After the knock-out, from one parent block: failing tx (maxStrike one atom low), failing LP redeem while the
  floor is pending, control claim() on B, claim() on A, the floor lapsing to the LPs at expiry, and the focal
  exerciseWithMinBase on A with minBase = the escrowed floor, then writer redemptions and the plain LP's
  withdrawal after expiry.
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

d = F.demo
getcontext().prec = 60
Q96 = 2**96
MAX = 2**256 - 1
MAX128 = 2**128 - 1
HERE = Path(__file__).resolve().parent

PM = "0x000000000004444c5dc75cb358380d2e3de08a90"  # official Uniswap v4 PoolManager, Ethereum
STATE = "0x7ffe42c4a5deea5b0fec41c94c136cf115597227"  # official v4 StateView, Ethereum
SAFE_L2 = "0x29fcb43b46531bca003ddc8fcb67ffe91900c762"  # SafeL2 1.4.1
SAFE_FACTORY = "0x4e1dcf7ad4e460cfd30791ccc4f9c8a4f820ec67"  # SafeProxyFactory 1.4.1
MULTISEND = "0x9641d764fc13c8b624c04430c7356c1c7c8102e2"  # MultiSendCallOnly 1.4.1
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
TERM = json.loads((HERE / "results" / "term.json").read_text())
BASE = TERM["tokens"]["btc"]["address"]
BASE_SYMBOL = TERM["pool"]["btc"]
REAL_POOL = TERM["pool"]
FORK_BLOCK = TERM["day"]["opening"]
OFFICIAL = dict(PoolManager=PM, StateView=STATE, SafeL2=SAFE_L2, SafeProxyFactory=SAFE_FACTORY,
                MultiSendCallOnly=MULTISEND, USDC=USDC, **{BASE_SYMBOL: BASE}, Create2Deployer=d.FACTORY)

FEE = 500  # PREREG term.hooks
LOT = 1  # target range lot: 1 BTC (the hook fixes the exact base0 from the liquidity)
FLOOR_BPS = 2500
RESERVE_BPS = 20
SEED = 1023  # deterministic local accounts (anvil --mnemonic-seed-unsafe)
MIN_GAS_PRICE = 10**8  # 0.1 gwei, raised to 2x the fork's base fee if that is higher
SWEEP_BEYOND_CAP = 10  # CONSTRUCTED sweep target: u = cap + 10 ticks (PREREG ifNoKnockOut)
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
SWAP_TOPIC = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"
T6909 = d.cast("keccak", "Transfer(address,address,address,uint256,uint256)")
EXERCISED = d.cast("keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)")
SOLD = d.cast("keccak", "Sold(uint256,address,address,uint256,uint256,uint256)")
KNOCKED = d.cast("keccak", "KnockedOut(uint256,uint256,uint160)")
FLOOR_SETTLED = d.cast("keccak", "FloorSettled(uint256,uint256,uint256)")
CLAIM_PAID = d.cast("keccak", "ClaimPaid(uint256,address,uint256)")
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
BD, QD = 8, 6  # expected decimals, checked on the fork against decimals() of both tokens

_TICK_CONST = [0xfff97272373d413259a46990580e213a, 0xfff2e50f5f656932ef12357cf3c7fdcc,
               0xffe5caca7e10e4e61c3624eaa0941cd0, 0xffcb9843d60f6159c9db58835c926644,
               0xff973b41fa98c081472e6896dfb254c0, 0xff2ea16466c96a3843ec78b326b52861,
               0xfe5dee046a99a2a811c461f1969c3053, 0xfcbe86c7900a88aedcffc83b479aa3a4,
               0xf987a7253ac413176f2b074cf7815e54, 0xf3392b0822b70005940c7a398e4b70f3,
               0xe7159475a2c29b7443b29c7fa6e889d9, 0xd097f3bdfd2022b8845ad8f792aa5825,
               0xa9f746462d870fdf8a65dc1f90e061e5, 0x70d869a156d2a1b890bb3df62baf32f7,
               0x31be135f97d08fd981231505542fcfa6, 0x9aa508b5b7a84e1c677de54f3e99bc9,
               0x5d6af8dedb81196699c329225ee604, 0x2216e584f5fa1ea926041bedfe98, 0x48a170391f7dc42444e8fa2]


def sqrt_at(tick):
    """Exact port of v4-core TickMath.getSqrtPriceAtTick."""
    a = abs(tick)
    price = 0xfffcb933bd6fad37aa2d162d1a594001 if a & 1 else 1 << 128
    for i, c in enumerate(_TICK_CONST, start=1):
        if a & (1 << i):
            price = (price * c) >> 128
    if tick > 0:
        price = MAX // price
    return (price + (1 << 32) - 1) >> 32


def mul_div_up(a, b, c):
    return -((-a * b) // c)


def strike_quote(n, sL, sU, b0):
    """RangeCallMath.strikeQuote, re-derived in Python for the decimals check."""
    if b0:
        return mul_div_up(mul_div_up(n, sL, Q96), sL, Q96)
    return mul_div_up(mul_div_up(n, Q96, sU), Q96, sU)


def _utc(ts):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def signed(x):
    return x - 2**256 if x >= 2**255 else x


def price_usdc(sqrt_price, base_is_c0):
    """USDC per BTC from sqrtPriceX96 (BTC 8 decimals, USDC 6)."""
    p = (Decimal(sqrt_price) / Q96) ** 2
    shift = Decimal(10) ** (BD - QD)
    return p * shift if base_is_c0 else shift / p


def human(v, dec):
    return str(Decimal(v) / Decimal(10) ** dec)


def geometry(open_tick, b0):
    """research/stock-floor path.geometry (stock-replay PREREG)."""
    u_open = open_tick if b0 else -open_tick
    center = -((-u_open) // 10) * 10
    near, far = center + 200, center + 690
    if b0:
        return dict(uOpen=u_open, center=center, nearU=near, farU=far, tickLower=near, tickUpper=far)
    return dict(uOpen=u_open, center=center, nearU=near, farU=far, tickLower=-far, tickUpper=-near)


def capped(tick, g, b0):
    """The hook's latch condition on the cap tick and the stock-replay's capped(u)."""
    return tick >= g["tickUpper"] if b0 else tick < g["tickLower"]


def entered(tick, g, b0):
    return tick >= g["tickLower"] if b0 else tick < g["tickUpper"]


def build():
    """Compile the hook, the lens and the two v4 test routers with the default profile (optimizer runs 800)."""
    env = {**os.environ, "FOUNDRY_PROFILE": "default", "FOUNDRY_OUT": str(OUT_DIR)}
    env.setdefault("FOUNDRY_CACHE_PATH", str(F.CACHE / "forge-cache"))
    subprocess.run(["forge", "build", "--offline", "--quiet", *SOURCES], cwd=F.ROOT, env=env, check=True,
                   stdout=subprocess.DEVNULL)


def artifact(name):
    return json.loads((OUT_DIR / f"{name}.sol" / f"{name}.json").read_text())


def initcode(name, signature, *args):
    creation = artifact(name)["bytecode"]["object"]
    return creation + (d.cast("abi-encode", "ctor(" + signature + ")", *args)[2:] if signature else "")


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


def deploy_hook(n, admin, symbol, tag, args, floor_bps):
    code = initcode("RangeCallHook", "address,address,address,uint24,int24,uint160,bool,address,uint256,uint16",
                    *args, floor_bps)
    mined = d.cast("create2", "--no-random", "--threads", 1, "--deployer", d.FACTORY, "--ends-with", "2040",
                   "--init-code-hash", d.cast("keccak", code))
    hook = re.search(r"Address:\s*(0x[0-9a-fA-F]{40})", mined).group(1).lower()
    salt = re.search(r"Salt:\s*(0x[0-9a-fA-F]{64})", mined).group(1)
    d.check(hook.endswith("2040") and n.rpc("eth_getCode", hook, "latest") == "0x", "Hook address unusable")
    n.tx(admin, salt + code[2:], d.FACTORY, label=f"{symbol}.deploy.hook{tag}")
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
    flags = int(hook, 16) & 0x3FFF
    return dict(address=hook, salt=salt, floorBps=floor_bps, runtimeBytes=len(runtime) // 2 - 1,
                runtimeMatchesArtifactOutsideImmutables=True, addressEndsWith2040=hook.endswith("2040"),
                permissionBits=hex(flags), permissions="beforeInitialize (bit 13) + afterSwap (bit 6)",
                runtimeKeccak=d.cast("keccak", runtime),
                artifactDeployedBytecodeKeccak=d.cast("keccak", expected))


def real_slot0(n, pool):
    if pool["venue"] == "v3":
        w = n.read(pool["pool"], "slot0()")
        return w[0], signed(w[1])
    w = n.read(STATE, "getSlot0(bytes32)", pool["pool"])
    return w[0], signed(w[1])


def lifecycle(n, actors):
    base = BASE
    symbol = BASE_SYMBOL
    b0 = int(base, 16) < int(USDC, 16)
    d.check(b0 == TERM["btcIsCurrency0"], "Token order differs from term.json")
    c0, c1 = (base, USDC) if b0 else (USDC, base)
    admin, writer_a, writer_b, plain_lp, trader, owner = actors
    out = dict(symbol=symbol, token=base, quote=USDC, baseIsCurrency0=b0, currency0=c0, currency1=c1, feePips=FEE,
               floorBps=FLOOR_BPS)
    rpc_url = "http://127.0.0.1:%d" % F.ANVIL_PORT
    meta = {}
    for name, a in (("base", base), ("quote", USDC)):
        meta[name] = dict(address=a, decimals=n.read(a, "decimals()")[0],
                          symbol=d.cast("call", "--rpc-url", rpc_url, a, "symbol()(string)").strip('"'),
                          name=d.cast("call", "--rpc-url", rpc_url, a, "name()(string)").strip('"'))
    d.check(meta["base"]["decimals"] == BD and meta["quote"]["decimals"] == QD, "Unexpected decimals")
    out["tokenMeta"] = meta

    # ---- Real term path (results/term.json, from data.mjs) -------------------------------------------------------
    marks = [dict(m, sqrtPriceX96=int(m["sqrtPriceX96"]), liquidity=int(m["liquidity"])) for m in TERM["marks"]]
    open_mark = marks[0]
    d.check(open_mark["kind"] == "opening" and open_mark["block"] == FORK_BLOCK, "Path does not start at the fork block")
    rs = real_slot0(n, REAL_POOL)
    d.check(rs == (open_mark["sqrtPriceX96"], open_mark["tick"]), "Fork state differs from the archive mark at the fork block")
    g = geometry(open_mark["tick"], b0)
    lo, hi = g["tickLower"], g["tickUpper"]
    day = TERM["day"]
    bid_idx = next(i for i, m in enumerate(marks) if m["kind"] == "bid")
    d.check(not any(entered(m["tick"], g, b0) for m in marks[:bid_idx + 1]), "Range entered before the bid")
    d.check(marks[-1]["kind"] == "decision", "Last mark is not the decision block")
    cap_idx = next((i for i, m in enumerate(marks) if i > bid_idx and capped(m["tick"], g, b0)), None)
    u = (lambda t: t) if b0 else (lambda t: -t)
    if cap_idx is not None:
        ins = [i for i in range(bid_idx + 1, cap_idx) if entered(marks[i]["tick"], g, b0)]
        live_idx = max(ins) if ins else cap_idx - 1
        live_rule = "last in-range mark before the real knock-out"
    else:
        ins = [i for i in range(bid_idx + 1, len(marks)) if entered(marks[i]["tick"], g, b0)]
        live_idx = max(ins, key=lambda i: (u(marks[i]["tick"]), i)) if ins else len(marks) - 1
        live_rule = ("highest-price mark after the bid inside or above the strike edge" if ins else
                     "no mark after the bid is inside or above the strike edge, so the decision mark (PREREG)")
    out["pricePath"] = dict(
        label="REAL path (not constructed): end-of-block slot0 of the real pool at the listed real blocks",
        realPool=REAL_POOL, day={k: day[k] for k in ("date", "opening", "bid", "decision", "end", "openUSDC", "highUSDC",
                                                     "highBlock", "highTx", "risePct", "riseRank", "swaps")},
        geometry=g, realKnockOut=cap_idx is not None,
        firstMarkBeyondCap=None if cap_idx is None else dict(kind=marks[cap_idx]["kind"], block=marks[cap_idx]["block"]),
        liveExerciseMark=dict(kind=marks[live_idx]["kind"], block=marks[live_idx]["block"], tick=marks[live_idx]["tick"],
                              rule=live_rule),
        openPriceUSDC=str(round(price_usdc(open_mark["sqrtPriceX96"], b0), 6)),
        strikePriceUSDC=str(round(price_usdc(sqrt_at(lo if b0 else hi), b0), 6)),
        capPriceUSDC=str(round(price_usdc(sqrt_at(hi if b0 else lo), b0), 6)),
        realPoolLiquidityAtOpen=open_mark["liquidity"],
        marks=[dict(m, utc=_utc(m["timestamp"]), entered=entered(m["tick"], g, b0), beyondCap=capped(m["tick"], g, b0),
                    priceUSDC=str(round(price_usdc(m["sqrtPriceX96"], b0), 6))) for m in marks])

    # ---- Ticks, spacing, sizes ---------------------------------------------------------------------------------
    spacing = None
    for cand in (10, 5, 2, 1):  # every candidate divides the geometry's multiples of 10
        pid0 = d.cast("keccak", d.cast("abi-encode", f"pool({d.KEY})", f"({c0},{c1},{FEE},{cand},{d.ZERO})"))
        if n.read(STATE, "getSlot0(bytes32)", pid0)[0] == 0:
            spacing = cand
            break
    d.check(spacing is not None and lo % spacing == 0 and hi % spacing == 0, "No usable free hookless spacing")
    path_ticks = [m["tick"] for m in marks] + [hi + SWEEP_BEYOND_CAP if b0 else lo - SWEEP_BEYOND_CAP]
    bg_lo = (min(path_ticks + [lo]) - 2000) // spacing * spacing
    bg_hi = -((-(max(path_ticks + [hi]) + 2000)) // spacing) * spacing
    sL, sU = sqrt_at(lo), sqrt_at(hi)
    lot_raw = LOT * 10**BD
    lot_liquidity = (lot_raw * Q96 // (sU - sL) if not b0 else lot_raw * sU // (sU - sL) * sL // Q96)
    bg_liquidity = open_mark["liquidity"]
    out["range"] = dict(tickLower=lo, tickUpper=hi, tickSpacing=spacing, widthTicks=hi - lo, openTick=open_mark["tick"],
                        lotLiquidity=lot_liquidity, backgroundTicks=[bg_lo, bg_hi], backgroundLiquidity=bg_liquidity)

    # ---- Local contracts ---------------------------------------------------------------------------------------
    def deploy(name, sig, *args):
        return n.tx(admin, initcode(name, sig, *args), None, label=f"{symbol}.deploy.{name}")["contractAddress"].lower()

    modify = deploy("PoolModifyLiquidityTest", "address", PM)
    swaps = deploy("PoolSwapTest", "address", PM)
    lens = deploy("RangeCallExerciseLens", "")
    ctor = (PM, c0, c1, FEE, spacing, open_mark["sqrtPriceX96"], str(b0).lower(), admin, 10**6)
    hook_a = deploy_hook(n, admin, symbol, "A", ctor, FLOOR_BPS)
    hook_b = deploy_hook(n, admin, symbol, "B", ctor, 0)
    A, B = hook_a["address"], hook_b["address"]
    pid = lambda k: d.cast("keccak", d.cast("abi-encode", f"pool({d.KEY})", k))
    keys = dict(A=f"({c0},{c1},{FEE},{spacing},{A})", B=f"({c0},{c1},{FEE},{spacing},{B})",
                plain=f"({c0},{c1},{FEE},{spacing},{d.ZERO})")
    ids = {k: pid(v) for k, v in keys.items()}
    n.send(f"{symbol}.plain.initialize", admin, PM, f"initialize({d.KEY},uint160)", keys["plain"], open_mark["sqrtPriceX96"])
    slot = lambda i: n.read(STATE, "getSlot0(bytes32)", i)
    liq = lambda i: n.read(STATE, "getLiquidity(bytes32)", i)[0]
    d.check(all(slot(i)[0] == open_mark["sqrtPriceX96"] for i in ids.values()), "Pools not at the real opening price")
    for h in (A, B):
        d.check(n.read(h, "poolManager()")[0] == int(PM, 16) and n.read(h, "baseIsCurrency0()")[0] == int(b0),
                "Hook wiring differs")
    out["contracts"] = dict(hookA=hook_a, hookB=hook_b, poolIds=ids, poolKeys=keys, PoolSwapTest=swaps,
                            PoolModifyLiquidityTest=modify, RangeCallExerciseLens=lens)

    # ---- Funding (anvil_dealERC20 writes the balance slot on the fork; no holder is impersonated) ---------------
    safe = Safe(n, owner, int(base, 16) % 10**9)
    far_price = price_usdc(sqrt_at(hi if b0 else lo), b0)
    safe_usdc = int(far_price * LOT * 3) * 10**QD
    funding = {admin: (10**6 * 10**BD, 10**11 * 10**QD), trader: (10**6 * 10**BD, 10**11 * 10**QD),
               writer_a: (2 * lot_raw, 0), writer_b: (2 * lot_raw, 0), plain_lp: (2 * lot_raw, 0),
               safe.address: (0, safe_usdc)}
    for who, (bq, qq) in funding.items():
        n.rpc("anvil_dealERC20", who, base, hex(bq))
        n.rpc("anvil_dealERC20", who, USDC, hex(qq))
    d.check(all([n.read(t, "balanceOf(address)", w)[0] for t in (base, USDC)] == list(v) for w, v in funding.items()),
            "Funding did not land")
    out["funding"] = dict(method="anvil_dealERC20 (sets the token's balance storage on the local fork)",
                          raw={k: list(v) for k, v in funding.items()})
    parties = dict(admin=admin, writerA=writer_a, writerB=writer_b, plainLP=plain_lp, trader=trader, safeOwner=owner,
                   safe=safe.address, hookA=A, hookB=B, PoolManager=PM, PoolSwapTest=swaps,
                   PoolModifyLiquidityTest=modify, lens=lens, MultiSendCallOnly=MULTISEND)
    names = {a.lower(): k for k, a in parties.items()}
    names[d.ZERO] = "zero (mint/burn)"
    tok_name = {base: symbol, USDC: "USDC"}

    def bal(a):
        return [n.read(t, "balanceOf(address)", a)[0] for t in (base, USDC)]

    def claims(a):
        return [n.read(PM, "balanceOf(address,uint256)", a, int(t, 16))[0] for t in (base, USDC)]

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

    def val(v, mark):
        return Decimal(v[0]) / 10**BD * mark + Decimal(v[1]) / 10**QD

    life_start = all_bal()
    life_block = int(n.rpc("eth_blockNumber"), 16)
    for who, tok, spender in [(admin, base, modify), (admin, USDC, modify), (trader, base, swaps), (trader, USDC, swaps),
                              (writer_a, base, A), (writer_b, base, B), (plain_lp, base, modify)]:
        n.send(f"{symbol}.approve", who, tok, "approve(address,uint256)", spender, MAX)
    safe.batch(f"{symbol}.safe.approvals", [(USDC, d.calldata("approve(address,uint256)", A, safe_usdc)),
                                            (USDC, d.calldata("approve(address,uint256)", B, safe_usdc))])

    def position(label, who, k, a, b, liquidity):
        return n.send(label, who, modify, d.MODIFY, k, f"({a},{b},{liquidity},{d.ZERO_WORD})", "0x")

    paid = []
    for name in ("A", "B", "plain"):
        before = bal(admin)
        position(f"{symbol}.background.{name}", admin, keys[name], bg_lo, bg_hi, bg_liquidity)
        paid.append([x - y for x, y in zip(before, bal(admin))])
    d.check(paid[0] == paid[1] == paid[2], "Background deposits differ")
    d.check(all(liq(i) == bg_liquidity for i in ids.values()), "Active liquidity differs from the real pool's")

    # ---- Series, deposits ----------------------------------------------------------------------------------------
    mid = day["midnightTs"]
    auction_start, auction_end, expiry = mid + 3600, mid + 7200, mid + 86400
    d.check(n.timestamp + 40 < auction_start - 1800, "Setup ran past the deposit window")
    for h in (A, B):
        n.send(f"{symbol}.series.open.{h[-4:]}", admin, h, "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)",
               lo, hi, auction_start, auction_end, expiry, RESERVE_BPS, 2 * lot_raw)
    wa0, wb0, p0 = bal(writer_a), bal(writer_b), bal(plain_lp)
    n.send(f"{symbol}.writerA.deposit", writer_a, A, "deposit(uint256,uint128,uint256)", 1, lot_liquidity, MAX)
    n.send(f"{symbol}.writerB.deposit", writer_b, B, "deposit(uint256,uint128,uint256)", 1, lot_liquidity, MAX)
    position(f"{symbol}.plain.deposit", plain_lp, keys["plain"], lo, hi, lot_liquidity)
    wa_in = [x - y for x, y in zip(wa0, bal(writer_a))]
    wb_in = [x - y for x, y in zip(wb0, bal(writer_b))]
    p_in = [x - y for x, y in zip(p0, bal(plain_lp))]
    range_base = p_in[0]
    floor_in = -((-range_base * FLOOR_BPS) // 10_000)  # ceil
    escrow0 = receipt(A)["escrow"]
    d.check(wb_in == p_in and p_in[1] == 0 and wa_in == [range_base + floor_in, 0] and escrow0 == floor_in
            and claims(A) == [floor_in, 0] and claims(B) == [0, 0], "LP deposits or escrow differ")
    out["deposits"] = dict(liquidity=lot_liquidity, rangeBase=range_base, rangeBaseBTC=human(range_base, BD),
                           floorEscrowed=floor_in, floorEscrowedBTC=human(floor_in, BD),
                           floorFormula="ceil(rangeBase * 2500 / 10000) in 8-decimal units",
                           floorRoundedUpBy=floor_in * 10_000 - range_base * FLOOR_BPS,
                           writerAPaidBaseUSDC=wa_in, writerBPaidBaseUSDC=wb_in, plainLPPaidBaseUSDC=p_in,
                           backgroundPerPoolBaseUSDC=paid[0], hookAClaimsInPoolManager=claims(A))

    def swap_all(label, target):
        cur = slot(ids["plain"])[0]
        zfo = target < cur
        deltas, knocked = {}, {}
        for name in ("A", "B", "plain"):
            rc = n.send(f"{label}.{name}", trader, swaps, d.SWAP, keys[name],
                        f"({str(zfo).lower()},{-10**30},{target})", "(false,false)", "0x")
            (log,) = [l for l in rc["logs"] if l["address"].lower() == PM and l["topics"][0] == SWAP_TOPIC]
            deltas[name] = [signed(x) for x in d.words(log["data"])[:2]]
            knocked[name] = [d.words(l["data"]) for l in rc["logs"] if l["topics"][0] == KNOCKED]
        d.check(all(slot(x)[0] == target for x in ids.values()), f"Pools off the mark at {label}")
        d.check(deltas["A"] == deltas["B"], f"Hook A and twin B swaps differ at {label}")
        return zfo, deltas, knocked

    def make_latch(label, i_kind, real_block, real_utc, knocked, deltas, path_kind):
        ra, rb = receipt(A), receipt(B)
        lt = dict(pathKind=path_kind, mark=i_kind, realBlock=real_block, realUtc=real_utc,
                  txHookA=n.receipts[f"{label}.A"], txHookB=n.receipts[f"{label}.B"], txPlain=n.receipts[f"{label}.plain"],
                  swapper=trader, claimFundedA=knocked["A"][0][0], claimFundedB=knocked["B"][0][0],
                  closeSqrtPriceX96=knocked["A"][0][1], phaseA=phase(A), phaseB=phase(B),
                  escrowAfterKnockOutA=ra["escrow"], escrowAfterKnockOutB=rb["escrow"],
                  hookAClaimsAfter=claims(A), hookBClaimsAfter=claims(B),
                  swapDeltaHookedEqualsPlain=deltas["A"] == deltas["plain"], deltaHooked=deltas["A"],
                  deltaPlain=deltas["plain"], receiptA=ra, receiptB=rb)
        d.check(lt["phaseA"] == lt["phaseB"] == "KnockedOut" and ra["escrow"] == floor_in
                and rb["escrow"] == 0 and ra["claimFunded"] == rb["claimFunded"], "Knock-out state differs")
        return lt

    # ---- Path replay; bids at the real bid mark; live-exercise branch; real knock-out if any ----------------------
    steps, live, latch, auction = [], None, None, None
    for i, m in enumerate(marks[1:], start=1):
        n.timestamp = max(n.timestamp, m["timestamp"] - 3)
        target = m["sqrtPriceX96"]
        cur = slot(ids["plain"])[0]
        step = dict(kind=m["kind"], realBlock=m["block"], realUtc=_utc(m["timestamp"]), sqrtPriceX96=target,
                    realTick=m["tick"])
        if target != cur:
            label = f"{symbol}.path.{i:02d}.{m['kind']}"
            zfo, deltas, knocked = swap_all(label, target)
            if latch is None:
                d.check(deltas["A"] == deltas["plain"], f"Hooked and plain swaps differ before the knock-out at {m['kind']}")
            step.update(localTick=signed(slot(ids["plain"])[1]), localTickEqualsReal=signed(slot(ids["plain"])[1]) == m["tick"],
                        localTimestamp=n.timestamp, zeroForOne=zfo,
                        deltaHooked=deltas["A"], deltaPlain=deltas["plain"], hookedEqualsPlain=deltas["A"] == deltas["plain"])
            if knocked["A"] or knocked["B"]:
                d.check(latch is None and len(knocked["A"]) == len(knocked["B"]) == 1 and i == cap_idx,
                        "Unexpected knock-out")
                latch = make_latch(label, m["kind"], m["block"], _utc(m["timestamp"]), knocked, deltas, "REAL")
        else:
            step["skipped"] = True
        if cap_idx is not None and i == cap_idx:
            d.check(latch is not None, "The path reached the cap mark but did not knock the series out")
        steps.append(step)

        if m["kind"] == "bid":
            n.rpc("evm_setNextBlockTimestamp", n.timestamp + 1)
            n.rpc("evm_mine")
            n.timestamp += 1
            qa, qb = n.read(A, "quote(uint256)", 1), n.read(B, "quote(uint256)", 1)
            sb = bal(safe.address)
            rc = safe.batch(f"{symbol}.safe.bids", [(A, d.calldata("bid(uint256,uint256,address)", 1, qa[0], safe.address)),
                                                    (B, d.calldata("bid(uint256,uint256,address)", 1, qb[0], safe.address))])
            sold = {h: d.words(l["data"]) for l in rc["logs"] for h in (A, B)
                    if l["address"].lower() == h and l["topics"][0] == SOLD}
            spent = sb[1] - bal(safe.address)[1]
            d.check(spent == sold[A][0] + sold[B][0] and sold[A][1] == sold[B][1] and sold[A][2] == sold[B][2]
                    and sold[A][0] <= qa[0] and sold[B][0] <= qb[0]
                    and [n.read(h, "balanceOf(address,uint256)", safe.address, 1)[0] for h in (A, B)] == [1, 1],
                    "Bids differ from the quotes")
            auction = dict(auctionStart=auction_start, auctionEnd=auction_end, expiry=expiry,
                           expiryUtc=_utc(expiry), bidLocalTimestamp=n.timestamp, bidUtc=_utc(n.timestamp),
                           transaction=n.receipts[f"{symbol}.safe.bids"],
                           hookA=dict(quotedOneSecondEarlier=qa[0], premiumPaid=sold[A][0], lotBase0=sold[A][1],
                                      lotNotionalUSDC=sold[A][2],
                                      premiumBpsOfNotional=str(round(Decimal(sold[A][0]) * 10000 / sold[A][2], 4))),
                           hookB=dict(quotedOneSecondEarlier=qb[0], premiumPaid=sold[B][0], lotBase0=sold[B][1],
                                      lotNotionalUSDC=sold[B][2],
                                      premiumBpsOfNotional=str(round(Decimal(sold[B][0]) * 10000 / sold[B][2], 4))),
                           note="Hook A's auction bounds include the floor: reserve on notional + strikeQuote(escrow), "
                                "start capped at capQuote(base0 + escrow); base0 and notional are range-only.")

        if i == live_idx:
            live = live_exercise(n, symbol, safe, A, B, lens, b0, receipt, phase, bal, claims, all_bal, names, tok_name,
                                 base, floor_in, m, live_rule, sL, sU)

    d.check(auction is not None and live is not None, "Lifecycle incomplete")
    out.update(auction=auction, pathReplay=dict(steps=len(steps), swapsPerPool=sum(1 for s in steps if not s.get("skipped")),
                                                everyLocalTickEqualsReal=all(s.get("localTickEqualsReal", True) for s in steps),
                                                detail=steps), liveExercise=live)
    prem_a, prem_b = auction["hookA"]["premiumPaid"], auction["hookB"]["premiumPaid"]

    def transfers(rc):
        res = []
        for l in rc["logs"]:
            a, t = l["address"].lower(), l["topics"]
            if a in (base, USDC) and t[0] == TRANSFER and len(t) == 3:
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
        for k_i, tok in enumerate((base, USDC)):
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
            res[tok_name[tok]] = dict(sumOfDeltas=sum(deltas.values()), nonzeroDeltas={k: v for k, v in deltas.items() if v},
                                      deltasMatchTransferLogs=all(deltas[k] == net[k] for k in parties),
                                      addressesOutsideParties=sorted(set(outside)))
            d.check(sum(deltas.values()) == 0 and not outside and all(deltas[k] == net[k] for k in parties),
                    f"Token conservation fails for {tok_name[tok]}")
        return res

    def moves_of(rc_list):
        return [(l["address"].lower(), "0x" + l["topics"][1][-40:], "0x" + l["topics"][2][-40:], int(l["data"], 16))
                for rc in rc_list for l in rc["logs"]
                if l["address"].lower() in (base, USDC) and l["topics"][0] == TRANSFER and len(l["topics"]) == 3]

    def expiry_payouts(prefix, closers):
        """After expiry: optional close() calls, then writer A and B redeem and the plain LP withdraws."""
        n.timestamp = max(n.timestamp, expiry - 1)
        before = all_bal()
        rcs, outs = [], {}
        for h, who in closers:
            rcs.append(n.send(f"{prefix}.close.{h[-4:]}", who, h, "close(uint256)", 1))
        for who, label, fn in ((writer_a, "writerA", lambda: n.send(f"{prefix}.writerA.redeem", writer_a, A, "redeem(uint256)", 1)),
                               (writer_b, "writerB", lambda: n.send(f"{prefix}.writerB.redeem", writer_b, B, "redeem(uint256)", 1)),
                               (plain_lp, "plainLP", lambda: position(f"{prefix}.plainLP.withdraw", plain_lp, keys["plain"], lo, hi, -lot_liquidity))):
            bb = bal(who)
            rc = fn()
            rcs.append(rc)
            outs[label] = dict(received=[x - y for x, y in zip(bal(who), bb)], transfers=transfers(rc),
                               transaction=n.receipts[[k for k in n.receipts if k.startswith(f"{prefix}.{label}")][0]])
        return outs, _conserve(before, all_bal(), moves_of(rcs))

    def writer_table(outs, mark_price, extra):
        wa_out, wb_out, pl_out = outs["writerA"]["received"], outs["writerB"]["received"], outs["plainLP"]["received"]
        net_a = [wa_out[0] - wa_in[0], wa_out[1] - wa_in[1]]
        net_b = [wb_out[0] - wb_in[0], wb_out[1] - wb_in[1]]
        net_p = [pl_out[0] - p_in[0], pl_out[1] - p_in[1]]
        return dict(
            markUSDC=str(round(mark_price, 6)),
            writerA=dict(paidIn=wa_in, received=wa_out, net=net_a, transaction=outs["writerA"]["transaction"],
                         transfers=outs["writerA"]["transfers"]),
            writerB=dict(paidIn=wb_in, received=wb_out, net=net_b, transaction=outs["writerB"]["transaction"],
                         transfers=outs["writerB"]["transfers"]),
            plainLP=dict(paidIn=p_in, received=pl_out, net=net_p, transaction=outs["plainLP"]["transaction"],
                         transfers=outs["plainLP"]["transfers"]),
            writerAMinusPlainLPPlusHeldFloorAtMarkUSDC=str(round(val(net_a, mark_price) - val(net_p, mark_price), 6)),
            writerBMinusPlainLPAtMarkUSDC=str(round(val(net_b, mark_price) - val(net_p, mark_price), 6)),
            writerAMinusWriterBAtMarkUSDC=str(round(val(net_a, mark_price) - val(net_b, mark_price), 6)),
            comparisonBasis="writer A put in range + floor; it is compared with a plain LP of the same range that keeps "
                            "the floor amount of BTC in its wallet (value change counted at the mark)", **extra)

    # ---- REAL no-knock-out: the holder does nothing and the right lapses at expiry ----------------------------------
    real_expiry = None
    if latch is None:
        parent = n.snapshot()
        mark_sqrt = slot(ids["plain"])[0]
        mark_price = price_usdc(mark_sqrt, b0)
        d.check(phase(A) == phase(B) == "Live", "Series not live at the decision mark")
        outs, cons = expiry_payouts(f"{symbol}.realLapse", [(A, writer_a), (B, writer_b)])
        wa_out, wb_out = outs["writerA"]["received"], outs["writerB"]["received"]
        d.check(wa_out[0] == wb_out[0] + floor_in and wa_out[1] - wb_out[1] == prem_a - prem_b,
                "Real lapse: writer A should get writer B's payout + the floor + the premium difference")
        real_expiry = writer_table(outs, mark_price, dict(
            pathKind="REAL", markRule="the plain pool's price at expiry = the real decision (23:59) mark",
            phasesAfterCloseAB=[phase(A), phase(B)], conservation=cons,
            identity="writer A = writer B + floor (BTC) + (premium A - premium B) (USDC)", identityHolds=True))
        n.revert(parent)

        # ---- CONSTRUCTED sweep beyond the cap (PREREG ifNoKnockOut) --------------------------------------------------
        t_tick = hi + SWEEP_BEYOND_CAP if b0 else lo - SWEEP_BEYOND_CAP
        target = sqrt_at(t_tick)
        n.timestamp += 1
        label = f"{symbol}.CONSTRUCTED.sweep"
        zfo, deltas, knocked = swap_all(label, target)
        d.check(len(knocked["A"]) == len(knocked["B"]) == 1, "The constructed sweep did not knock both series out")
        latch = make_latch(label, "CONSTRUCTED sweep", None, None, knocked, deltas, "CONSTRUCTED")
        latch.update(targetTick=t_tick, targetSqrtPriceX96=target, localTick=signed(slot(ids["plain"])[1]),
                     targetUSDC=str(round(price_usdc(target, b0), 6)), localTimestamp=n.timestamp,
                     localUtc=_utc(n.timestamp),
                     note="CONSTRUCTED: no real mark reached the cap; one trader swap per pool to 10 ticks beyond the "
                          "cap, right after the real decision mark")
    else:
        latch["note"] = "REAL knock-out inside the trader's swap to a real mark beyond the cap"
    out.update(realNoExerciseExpiry=real_expiry, knockOut=latch)
    kind = latch["pathKind"]

    # ---- Decision branches after the knock-out --------------------------------------------------------------------
    d.check(phase(A) == phase(B) == "KnockedOut", "Not knocked out at the decision")
    mark_sqrt = slot(ids["plain"])[0]
    mark_price = price_usdc(mark_sqrt, b0)
    ra = receipt(A)
    e = ra["escrow"]
    prep = n.call(safe.address, lens, PREP_SIG, A, 1, e, e, 0, "0x")
    w = d.words(prep)
    rawp = bytes.fromhex(prep[2:])
    q = dict(zip(QUOTE_FIELDS, w[:7]))
    ln = int.from_bytes(rawp[w[7]:w[7] + 32], "big")
    focal_call = "0x" + rawp[w[7] + 32:w[7] + 32 + ln].hex()
    d.check(focal_call == d.calldata(EX_SIG, 1, e, e, q["minClaim"], q["maxStrike"], "0x") and q["baseBought"] == e
            and q["claimAmount"] == ra["claimFunded"], "Lens calldata differs from the expected focal call")
    parent = n.snapshot()

    def state():
        return dict(safe=bal(safe.address), safeNonce=safe.nonce(),
                    rights=[n.read(h, "balanceOf(address,uint256)", safe.address, 1)[0] for h in (A, B)],
                    phases=[phase(A), phase(B)], receiptA=receipt(A), receiptB=receipt(B),
                    writers=[bal(writer_a), bal(writer_b)], hookClaims=[claims(A), claims(B)], hookERC20=[bal(A), bal(B)],
                    pm=bal(PM), slots=[slot(i)[:2] for i in ids.values()])

    s0 = state()
    decision = dict(pathKind=kind, localTimestamp=n.timestamp, utc=_utc(n.timestamp), parentBlockHash=parent[2],
                    markSqrtPriceX96=mark_sqrt, markUSDC=str(round(mark_price, 6)), escrow=e,
                    lensQuoteFocal=q, focalCalldata=focal_call, stateBefore=s0)

    def holder_tx(label, to, data, expected_status=1):
        before, cb = all_bal(), [claims(A), claims(B)]
        rc = safe.exec(label, to, data, expected_status=expected_status)
        after = all_bal()
        ev = dict(transaction=n.receipts[label], transfers=transfers(rc),
                  safeBefore=before["safe"], safeAfter=after["safe"],
                  hookAERC20=[before["hookA"], after["hookA"]], hookBERC20=[before["hookB"], after["hookB"]],
                  hookAPoolManagerClaims=[cb[0], claims(A)], hookBPoolManagerClaims=[cb[1], claims(B)],
                  poolManagerERC20=[before["PoolManager"], after["PoolManager"]])
        if expected_status == 1:
            ev["conservation"] = _conserve(before, after, moves_of([rc]))
        return rc, ev

    def restore():
        nonlocal parent
        n.revert(parent)
        parent = n.snapshot()
        d.check(state() == s0, "Parent not restored")

    # (1) Failing: the focal call with maxStrike one atom low. The Safe transaction reverts (GS013) as a whole.
    owner_wei = int(n.rpc("eth_getBalance", owner, "latest"), 16)
    bad = d.calldata(EX_SIG, 1, e, e, q["minClaim"], q["maxStrike"] - 1, "0x")
    rc, ev = holder_tx(f"{symbol}.{kind}.fail.maxStrikeOneAtomLow", A, bad, expected_status=0)
    unchanged = state() == s0
    d.check(unchanged and rc["logs"] == [], "Failing tx changed state")
    inner = revert_data(n, safe.address, A, EX_SIG, 1, e, e, q["minClaim"], q["maxStrike"] - 1, "0x")
    d.check(inner == d.cast("sig", "StrikeAboveMax()"), "The inner exercise does not revert StrikeAboveMax()")
    failing = dict(maxStrikeOneAtomLow=dict(ev, status=0, logs=len(rc["logs"]), stateUnchanged=unchanged,
                                            maxStrikeSent=q["maxStrike"] - 1, strikeDue=q["strikePaid"],
                                            innerCallRevertData=inner, innerCallError="StrikeAboveMax()",
                                            ownerGasPaidWei=owner_wei - int(n.rpc("eth_getBalance", owner, "latest"), 16)))
    restore()
    # (1b) Failing: writer A redeems while the floor is pending before expiry.
    pending = revert_data(n, writer_a, A, "redeem(uint256)", 1)
    d.check(pending == d.cast("sig", "FloorPending()"), "redeem does not revert FloorPending()")
    rc = n.send(f"{symbol}.{kind}.fail.redeemWhileFloorPending", writer_a, A, "redeem(uint256)", 1, expected_status=0)
    unchanged = state() == s0
    d.check(unchanged and rc["logs"] == [], "Pending-floor redeem changed state")
    failing["redeemWhileFloorPending"] = dict(transaction=n.receipts[f"{symbol}.{kind}.fail.redeemWhileFloorPending"],
                                              revertData=pending, error="FloorPending()", stateUnchanged=unchanged)
    restore()

    # (2) Control: claim() on twin B, cash only.
    rc, ctrl = holder_tx(f"{symbol}.{kind}.control.claimTwinB", B, d.calldata("claim(uint256)", 1))
    ctrl.update(claimPaid=[d.words(l["data"])[0] for l in rc["logs"] if l["topics"][0] == CLAIM_PAID],
                baseReceived=ctrl["safeAfter"][0] - ctrl["safeBefore"][0],
                usdcReceived=ctrl["safeAfter"][1] - ctrl["safeBefore"][1], phaseB=phase(B))
    d.check(ctrl["baseReceived"] == 0 and ctrl["usdcReceived"] == ra["claimFunded"], "Control differs")
    restore()
    # (2b) claim() on A: same cash, the floor is forfeited to the LPs.
    rc, claim_a = holder_tx(f"{symbol}.{kind}.control.claimHookA", A, d.calldata("claim(uint256)", 1))
    claim_a.update(floorSettled=[d.words(l["data"]) for l in rc["logs"] if l["topics"][0] == FLOOR_SETTLED],
                   baseReceived=claim_a["safeAfter"][0] - claim_a["safeBefore"][0],
                   usdcReceived=claim_a["safeAfter"][1] - claim_a["safeBefore"][1], escrowAfter=receipt(A)["escrow"])
    d.check(claim_a["baseReceived"] == 0 and claim_a["usdcReceived"] == ctrl["usdcReceived"]
            and claim_a["floorSettled"] == [[0, e]] and claim_a["escrowAfter"] == 0, "claim() on A differs")
    restore()
    # (2c) The holder does nothing: at expiry the first redeem releases the floor to writer A.
    n.timestamp = max(n.timestamp, expiry - 1)
    wb = bal(writer_a)
    rc = n.send(f"{symbol}.{kind}.lapse.writerA.redeem", writer_a, A, "redeem(uint256)", 1)
    lapse = dict(transaction=n.receipts[f"{symbol}.{kind}.lapse.writerA.redeem"], transfers=transfers(rc),
                 writerAReceived=[x - y for x, y in zip(bal(writer_a), wb)],
                 floorSettled=[d.words(l["data"]) for l in rc["logs"] if l["topics"][0] == FLOOR_SETTLED])
    d.check(lapse["floorSettled"] == [[0, e]] and lapse["writerAReceived"][0] == ra["feeBase"] + e, "Lapse differs")
    restore()

    # (3) Focal: exerciseWithMinBase on A for the escrowed floor, lens calldata, one Safe transaction.
    rc, focal = holder_tx(f"{symbol}.{kind}.focal.exerciseFloorAfterKnockOut", A, focal_call)
    (ex,) = [d.words(l["data"]) for l in rc["logs"] if l["address"].lower() == A and l["topics"][0] == EXERCISED]
    settled = [d.words(l["data"]) for l in rc["logs"] if l["address"].lower() == A and l["topics"][0] == FLOOR_SETTLED]
    bought, strike, claim, ex_sqrt = ex
    focal.update(pathKind=kind, lensQuoted=dict(baseBought=q["baseBought"], claim=q["claimAmount"], strike=q["strikePaid"]),
                 executed=dict(baseBought=bought, claim=claim, strike=strike, sqrtPriceX96AtExercise=ex_sqrt),
                 quoteEqualsExecution=[bought, claim, strike] == [q["baseBought"], q["claimAmount"], q["strikePaid"]],
                 floorSettled=settled, baseReceived=focal["safeAfter"][0] - focal["safeBefore"][0],
                 usdcNet=focal["safeAfter"][1] - focal["safeBefore"][1],
                 rightAfter=n.read(A, "balanceOf(address,uint256)", safe.address, 1)[0],
                 phaseAfter=phase(A), receiptAfter=receipt(A))
    d.check(focal["quoteEqualsExecution"] and bought == e and settled == [[e, 0]] and focal["baseReceived"] == e
            and focal["usdcNet"] == claim - strike and focal["rightAfter"] == 0 and focal["phaseAfter"] == "KnockedOut"
            and focal["receiptAfter"]["escrow"] == 0 and claim == ctrl["usdcReceived"], "Focal amounts differ")
    # Decimals end to end: the 8-decimal floor priced at the strike edge in 6-decimal USDC, re-derived here.
    expect_strike = strike_quote(e, sL, sU, b0)
    strike_price = price_usdc(sL if b0 else sU, b0)
    focal["decimalsCheck"] = dict(
        baseDecimals=BD, quoteDecimals=QD, floorRaw=e, floorBTC=human(e, BD), strikePaidRaw=strike,
        strikePaidUSDC=human(strike, QD), strikeQuoteRederived=expect_strike, strikeEqualsRederived=strike == expect_strike,
        strikePriceUSDCPerBTC=str(round(strike_price, 6)),
        floorTimesStrikePriceUSDC=str(round(Decimal(e) / 10**BD * strike_price, 6)),
        note="strikeQuote(e) = ceil(ceil(e * sL / 2^96) * sL / 2^96) for base = currency0; raw BTC units in, raw USDC "
             "units out; equals e/1e8 x strike price x 1e6 up to rounding")
    d.check(focal["decimalsCheck"]["strikeEqualsRederived"]
            and abs(Decimal(strike) / 10**QD - Decimal(e) / 10**BD * strike_price) < Decimal("0.01"), "Decimals check")

    # (4) After expiry: writer A and writer B redeem, the plain LP withdraws the identical range, same block time.
    outs, exp_cons = expiry_payouts(f"{symbol}.{kind}.expiry", [])
    d.check(all(slot(i)[0] == mark_sqrt for i in ids.values()), "Pools moved between decision and expiry")
    rb = receipt(B)
    wa_out, wb_out = outs["writerA"]["received"], outs["writerB"]["received"]
    ident = (wa_out[0] == wb_out[0] and wa_out[1] - wb_out[1] == prem_a - prem_b + strike)
    d.check(ident, "Writer A vs writer B identity fails")
    writer = writer_table(outs, mark_price, dict(
        pathKind=kind, markRule=f"the plain pool's price at expiry = the {kind} post-knock-out mark",
        identityWriterAMinusWriterB="BTC equal; USDC differs by (premiumA - premiumB) + strike paid for the floor",
        identityHolds=ident, conservation=exp_cons,
        decompositionA=dict(premiumA=prem_a, strikeForFloor=strike, claimFunded=claim, floorSold=bought,
                            floorValueAtMarkUSDC=str(round(Decimal(bought) / 10**BD * mark_price, 6)), receiptA=receipt(A)),
        decompositionB=dict(premiumB=prem_b, claimFunded=rb["claimFunded"], receiptB=rb)))

    # Lifecycle conservation, from after funding to the end of the focal branch (local Transfer logs).
    life_end = all_bal()
    end_block = int(n.rpc("eth_blockNumber"), 16)
    logs = n.rpc("eth_getLogs", dict(fromBlock=hex(life_block + 1), toBlock=hex(end_block), address=[base, USDC],
                                     topics=[TRANSFER]))
    moves = [(l["address"].lower(), "0x" + l["topics"][1][-40:], "0x" + l["topics"][2][-40:], int(l["data"], 16))
             for l in logs]
    life = _conserve(life_start, life_end, moves)
    life.update(blocks=[life_block + 1, end_block], transferLogs=len(logs))

    gain = val([focal["baseReceived"], focal["usdcNet"] - ctrl["usdcReceived"]], mark_price)
    holder = dict(
        pathKind=kind, markUSDC=str(round(mark_price, 6)),
        focalHookA=dict(base=focal["baseReceived"], usdc=focal["usdcNet"],
                        valueAtMarkUSDC=str(round(val([focal["baseReceived"], focal["usdcNet"]], mark_price), 6))),
        controlTwinB=dict(base=ctrl["baseReceived"], usdc=ctrl["usdcReceived"],
                          valueAtMarkUSDC=str(round(val([0, ctrl["usdcReceived"]], mark_price), 6))),
        focalMinusControlAtMarkUSDC=str(round(gain, 6)), premiumA=prem_a, premiumB=prem_b,
        focalMinusControlAfterPremiumsUSDC=str(round(gain - Decimal(prem_a - prem_b) / 10**QD, 6)),
        btcDeliveredAfterKnockOut=dict(hookA=human(focal["baseReceived"], BD), twinB="0"),
        note="Both rights were bought by the same Safe in one transaction; both series knocked out in the same trader "
             "swap; the claim is the same cash on both hooks. The floor is bought at the strike, so its value to the "
             "holder is floor x (mark - strike), positive only when the mark is above the strike.")
    out.update(decision=decision, failing=failing, controlClaimTwinB=ctrl, claimOnHookA=claim_a, floorLapsesAtExpiry=lapse,
               focal=focal, holderVsCashOnlyTwin=holder, writerVsPlainLP=writer, lifecycleConservation=life)
    return out


def revert_data(n, sender, to, signature, *args):
    """Revert data of an eth_call that must revert (the selector of a custom error)."""
    try:
        n.call(sender, to, signature, *args)
    except RuntimeError as exc:
        m = re.search(r"'data': '(0x[0-9a-fA-F]*)'", str(exc))
        return m.group(1) if m else F.redact(exc)[:200]
    return "did not revert"


def live_exercise(n, symbol, safe, A, B, lens, b0, receipt, phase, bal, claims, all_bal, names, tok_name, base, floor_in,
                  m, rule, sL, sU):
    """REAL live exercise from one parent: A takes range remainder + floor, twin B the remainder."""
    d.check(phase(A) == phase(B) == "Live", "Live-exercise mark is not live")
    parent = n.snapshot()
    res = dict(pathKind="REAL", mark=m["kind"], rule=rule, realBlock=m["block"], realUtc=_utc(m["timestamp"]),
               localTimestamp=n.timestamp, parentBlockHash=parent[2])
    mark_price = price_usdc(m["sqrtPriceX96"], b0)
    strike_price = price_usdc(sL if b0 else sU, b0)
    res.update(markUSDC=str(round(mark_price, 6)), strikeUSDC=str(round(strike_price, 6)),
               markAboveStrike=mark_price > strike_price)
    for tag, h in (("hookA", A), ("hookB", B)):
        hq = n.read(h, "quote(uint256)", 1)
        prep = n.call(safe.address, lens, PREP_SIG, h, 1, MAX128, hq[2], 0, "0x")
        w = d.words(prep)
        rawp = bytes.fromhex(prep[2:])
        q = dict(zip(QUOTE_FIELDS, w[:7]))
        ln = int.from_bytes(rawp[w[7]:w[7] + 32], "big")
        call = "0x" + rawp[w[7] + 32:w[7] + 32 + ln].hex()
        before, cb = all_bal(), claims(h)
        rc = safe.exec(f"{symbol}.REAL.liveExercise.{tag}", h, call)
        after = all_bal()
        (ex,) = [d.words(l["data"]) for l in rc["logs"] if l["address"].lower() == h and l["topics"][0] == EXERCISED]
        moves = [(l["address"].lower(), "0x" + l["topics"][1][-40:], "0x" + l["topics"][2][-40:], int(l["data"], 16))
                 for l in rc["logs"] if l["address"].lower() in (base, USDC) and l["topics"][0] == TRANSFER and len(l["topics"]) == 3]
        cons = {}
        for k_i, tok in enumerate((base, USDC)):
            deltas = {k: after[k][k_i] - before[k][k_i] for k in after}
            net = {k: 0 for k in after}
            for t, f, to, v in moves:
                if t == tok:
                    for addr, sgn in ((f, -1), (to, 1)):
                        if addr in names and names[addr] in net:
                            net[names[addr]] += sgn * v
            cons[tok_name[tok]] = dict(sumOfDeltas=sum(deltas.values()), nonzeroDeltas={k: v for k, v in deltas.items() if v},
                                       deltasMatchTransferLogs=all(deltas[k] == net[k] for k in after))
            d.check(sum(deltas.values()) == 0 and cons[tok_name[tok]]["deltasMatchTransferLogs"], "Live-exercise conservation fails")
        got = [after["safe"][0] - before["safe"][0], after["safe"][1] - before["safe"][1]]
        res[tag] = dict(hookQuote=dict(claimNow=hq[1], baseNow=hq[2], strikeForAll=hq[3]), lensQuote=q,
                        executed=dict(baseBought=ex[0], strike=ex[1], claim=ex[2], sqrtPriceX96=ex[3]),
                        quoteEqualsExecution=[ex[0], ex[2], ex[1]] == [q["baseBought"], q["claimAmount"], q["strikePaid"]],
                        transaction=n.receipts[f"{symbol}.REAL.liveExercise.{tag}"],
                        transfers=[dict(token=tok_name[t], **{"from": names.get(f, f)}, to=names.get(to, to), amount=v)
                                   for t, f, to, v in moves],
                        safeDelta=got, hookPoolManagerClaims=[cb, claims(h)], conservation=cons,
                        escrowAfter=receipt(h)["escrow"], phaseAfter=phase(h),
                        valueAtMarkUSDC=str(round(Decimal(got[0]) / 10**BD * mark_price + Decimal(got[1]) / 10**QD, 6)))
        d.check(res[tag]["quoteEqualsExecution"] and got == [ex[0], ex[2] - ex[1]] and res[tag]["escrowAfter"] == 0,
                "Live exercise differs from the quote")
        n.revert(parent)
        parent = n.snapshot()
    a, b = res["hookA"], res["hookB"]
    remainder = b["executed"]["baseBought"]
    d.check(a["executed"]["baseBought"] == remainder + floor_in and a["executed"]["claim"] == b["executed"]["claim"],
            "Live exercise: A should take remainder + floor and the same claim as B")
    res.update(rangeRemainder=remainder, floor=floor_in, hookATakes=a["executed"]["baseBought"],
               hookAMinusTwinBAtMarkUSDC=str(round(Decimal(a["valueAtMarkUSDC"]) - Decimal(b["valueAtMarkUSDC"]), 6)),
               note="The holder pays the strike for every unit bought, so each unit is worth (mark - strike) at the "
                    "mark: a loss when the mark is below the strike.")
    n.revert(parent)
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True, help="new directory for the evidence JSON files")
    args = ap.parse_args()
    d.check(not args.out.exists(), "--out must be a new directory")
    build()
    with F.fork(FORK_BLOCK, seed=SEED) as n:
        head = n.rpc("eth_getBlockByNumber", "latest", False)
        d.check(int(head["number"], 16) == FORK_BLOCK, "Fork not at the pin")
        n.timestamp = int(head["timestamp"], 16)
        n.gas_price = max(MIN_GAS_PRICE, 2 * int(head.get("baseFeePerGas", "0x0"), 16))
        actors = [a.lower() for a in n.rpc("eth_accounts")[:6]]
        official = {k: dict(address=a, runtimeBytes=len(n.rpc("eth_getCode", a, "latest")) // 2 - 1,
                            codeKeccak=d.cast("keccak", n.rpc("eth_getCode", a, "latest"))) for k, a in OFFICIAL.items()}
        d.check(all(v["runtimeBytes"] > 0 for v in official.values()), "Missing official contract on the fork")
        d.check(n.read(STATE, "poolManager()")[0] == int(PM, 16), "StateView is not wired to the official PoolManager")
        fork = dict(sourceChainId=1, forkBlock=FORK_BLOCK, forkBlockHash=head["hash"],
                    forkBlockHashMatchesArchive=head["hash"] == TERM["marks"][0]["blockHash"],
                    forkTimestamp=int(head["timestamp"], 16), forkUtc=_utc(int(head["timestamp"], 16)),
                    localChainId=F.LOCAL_CHAIN_ID, anvilPort=F.ANVIL_PORT, accountsMnemonicSeed=SEED,
                    gasPriceWei=n.gas_price, officialContracts=official,
                    actors=dict(zip(("admin", "writerA", "writerB", "plainLP", "trader", "safeOwner"), actors)))
        d.check(fork["forkBlockHashMatchesArchive"], "Fork block hash differs from the archive header")
        n.receipts = {}
        res = lifecycle(n, actors)
        res["receipts"] = n.receipts
    args.out.mkdir(parents=True)
    (args.out / "fork.json").write_text(json.dumps(fork, indent=2) + "\n")
    (args.out / f"{BASE_SYMBOL}.json").write_text(json.dumps(res, indent=2) + "\n")
    r = res
    f, h, w, lv, k = r["focal"], r["holderVsCashOnlyTwin"], r["writerVsPlainLP"], r["liveExercise"], r["knockOut"]
    print(f"{BASE_SYMBOL}: base is currency{0 if r['baseIsCurrency0'] else 1}; hook A {r['contracts']['hookA']['address']} "
          f"{r['contracts']['hookA']['runtimeBytes']} B; knock-out {k['pathKind']} at {k['mark']}")
    print(f"  live exercise (REAL, {lv['mark']} ${lv['markUSDC']}, strike ${lv['strikeUSDC']}): A takes "
          f"{human(lv['hookATakes'], BD)} = remainder {human(lv['rangeRemainder'], BD)} + floor {human(lv['floor'], BD)}; "
          f"A - B at mark {lv['hookAMinusTwinBAtMarkUSDC']} USDC")
    if r["realNoExerciseExpiry"]:
        x = r["realNoExerciseExpiry"]
        print(f"  REAL lapse: writer A vs plain LP + held floor {x['writerAMinusPlainLPPlusHeldFloorAtMarkUSDC']} USDC; "
              f"writer B vs plain LP {x['writerBMinusPlainLPAtMarkUSDC']} USDC")
    print(f"  focal ({f['pathKind']}) {f['transaction']['hash']} gas {f['transaction']['gasUsed']}: "
          f"{human(f['baseReceived'], BD)} {BASE_SYMBOL} at strike {human(f['executed']['strike'], QD)} USDC + claim "
          f"{human(f['executed']['claim'], QD)}; twin B claim() 0 {BASE_SYMBOL} and {human(r['controlClaimTwinB']['usdcReceived'], QD)} USDC")
    print(f"  holder A minus twin B at mark ${h['markUSDC']}: {h['focalMinusControlAtMarkUSDC']} USDC "
          f"(after premiums {h['focalMinusControlAfterPremiumsUSDC']})")
    print(f"  writer A vs plain LP + held floor: {w['writerAMinusPlainLPPlusHeldFloorAtMarkUSDC']} USDC; "
          f"writer B vs plain LP: {w['writerBMinusPlainLPAtMarkUSDC']} USDC")
    print(f"Evidence: {args.out}")


if __name__ == "__main__":
    main()
