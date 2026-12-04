#!/usr/bin/env python3
"""Verifier (key v-port): rerun the builder's run.py as a transaction driver and re-derive every headline number
from raw receipts and raw eth_call on the live fork, with the verifier's own math (check/mathlib.py).

  UHI_FLOOR_ANVIL_PORT=18666 FOUNDRY_OUT=<scratch>/out FOUNDRY_CACHE_PATH=<scratch>/cache \
    python3 research/stock-fork-floorhook/check/verify_raw.py --floor-bps 2500 --out research/stock-fork-floorhook/check/out/rerun-floor2500

Only addresses, labels, the series id and block ranges are taken from the builder's bookkeeping, to know which
transaction is which. Every amount is decoded here from logs. Writes <out>/ (the builder's run.py evidence for this
rerun) and <out>-raw.json (this verifier's raw derivation). Never prints or writes the archive endpoint.
"""
from decimal import Decimal, getcontext
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
os.environ.setdefault("UHI_FLOOR_ANVIL_PORT", "18666")
HERE = Path(__file__).resolve().parent
BUILDER = HERE.parent
sys.path.insert(0, str(HERE))
import mathlib as M  # noqa: E402

spec = importlib.util.spec_from_file_location("builder_run", BUILDER / "run.py")
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)  # driver only
F = R.F
getcontext().prec = 80

PM = "0x8366a39cc670b4001a1121b8f6a443a643e40951"
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
ZERO = "0x" + "00" * 20


def keccak(sig):
    return subprocess.check_output(["cast", "keccak", sig], text=True).strip()


T_ERC20 = keccak("Transfer(address,address,uint256)")
T_6909 = keccak("Transfer(address,address,address,uint256,uint256)")
T_SWAP = keccak("Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
T_EXER = keccak("Exercised(uint256,address,uint256,uint256,uint256,uint160)")
T_SOLD = keccak("Sold(uint256,address,address,uint256,uint256,uint256)")
RAW = {}
RES = {}

_orig_tx = F.Fork.tx


def _tx(self, sender, data, to=None, expected_status=1, label=None, **kw):
    rc = _orig_tx(self, sender, data, to, expected_status, label, **kw)
    if label:
        RAW[label] = rc  # full raw receipt, captured before the builder reverts any branch
    return rc


F.Fork.tx = _tx


def words(hexdata):
    b = bytes.fromhex(hexdata[2:])
    return [int.from_bytes(b[i:i + 32], "big") for i in range(0, len(b), 32)]


def sgn(x, bits=256):
    return x - (1 << bits) if x >= 1 << (bits - 1) else x


def a(topic):
    return "0x" + topic[-40:]


def erc20_moves(rc, tokens):
    out = []
    for l in rc["logs"]:
        if l["address"].lower() in tokens and l["topics"][0] == T_ERC20:
            out.append((l["address"].lower(), a(l["topics"][1]).lower(), a(l["topics"][2]).lower(), int(l["data"], 16)))
    return out


def net(moves, token, who):
    who = who.lower()
    return sum(v for t, f, to, v in moves if t == token and to == who) - sum(v for t, f, to, v in moves if t == token and f == who)


def call(n, to, data, block="latest"):
    return n.rpc("eth_call", {"to": to, "data": data}, block)


def cd(sig, *args):
    return subprocess.check_output(["cast", "calldata", sig, *map(str, args)], text=True).strip()


def bal(n, tok, who, block):
    return int(call(n, tok, cd("balanceOf(address)", who), hex(block)), 16)


def price(sqrt, base0):
    p = (Decimal(sqrt) / Decimal(2**96)) ** 2
    return p * Decimal(10) ** 12 if base0 else Decimal(10) ** 12 / p


def derive(n, sym, out, actors):
    stock = out["token"].lower()
    base0 = int(stock, 16) < int(USDG, 16)
    admin, writer, plain, trader, owner = actors
    hook = out["contracts"]["hook"].lower()
    safe = out["funding"] and [k for k, v in out["funding"]["raw"].items() if v[0] == 0][0].lower()
    r = dict(stockIsCurrency0=base0)
    r["decimals"] = [int(call(n, t, cd("decimals()")), 16) for t in (stock, USDG)]
    # --- hook code ---
    code = n.rpc("eth_getCode", hook, "latest")
    art = json.loads((Path(os.environ["FOUNDRY_OUT"]) / "RangeCallHook.sol/RangeCallHook.json").read_text())
    dep = bytes.fromhex(art["deployedBytecode"]["object"][2:])
    got = bytearray(bytes.fromhex(code[2:]))
    for refs in art["deployedBytecode"]["immutableReferences"].values():
        for x in refs:
            s, ln = int(x["start"]), int(x["length"])
            got[s:s + ln] = dep[s:s + ln]
    r["hook"] = dict(address=hook, endsWith2040=hook.endswith("2040"), flags14=hex(int(hook, 16) & 0x3FFF),
                     runtimeBytes=len(code) // 2 - 1, equalsArtifactOutsideImmutables=bytes(got) == dep,
                     artifactSha256=hashlib.sha256(dep).hexdigest(),
                     floorBps=int(call(n, hook, cd("floorBps()")), 16))
    bps = r["hook"]["floorBps"]
    # --- series parameters from the raw openSeries calldata ---
    txo = n.rpc("eth_getTransactionByHash", RAW[f"{sym}.series.open"]["transactionHash"])
    w = words("0x" + txo["input"][10:])
    tl, tu = sgn(w[0]), sgn(w[1])
    a0, a1, expiry, reserve_bps = w[2], w[3], w[4], w[5]
    sL, sU = M.sqrt_at_tick(tl), M.sqrt_at_tick(tu)
    r["series"] = dict(tickLower=tl, tickUpper=tu, auctionStart=a0, auctionEnd=a1, reserveBps=reserve_bps,
                       K1USDGPerToken=str(round(Decimal(M.strike_quote(10**18, sL, sU, base0)) / 10**6, 6)))
    # --- deposits ---
    wd, pdp = RAW[f"{sym}.writer.deposit"], RAW[f"{sym}.plain.deposit"]
    toks = (stock, USDG)
    w_in = -net(erc20_moves(wd, toks), stock, writer)
    p_in = -net(erc20_moves(pdp, toks), stock, plain)
    mints = [l for l in wd["logs"] if l["address"].lower() == PM and l["topics"][0] == T_6909]
    mint = [(a(l["topics"][1]), a(l["topics"][2]).lower(), int(l["topics"][3], 16), words(l["data"])[1]) for l in mints]
    floor_mint = sum(v for f, to, i, v in mint if f == ZERO and to == hook and i == int(stock, 16))
    floor_expected = M.div_up(p_in * bps, 10_000)
    r["deposit"] = dict(writerStockIn=w_in, plainStockIn=p_in, floorMintToHook=floor_mint, floorExpected=floor_expected,
                        ok=(w_in == p_in + floor_expected and floor_mint == floor_expected
                            and net(erc20_moves(wd, toks), USDG, writer) == 0))
    floor = floor_mint
    # --- bid ---
    bid = RAW[f"{sym}.safe.bid"]
    (sold,) = [l for l in bid["logs"] if l["address"].lower() == hook and l["topics"][0] == T_SOLD]
    premium, lot_base0, notional = words(sold["data"])
    paid = -net(erc20_moves(bid, toks), USDG, safe)
    t_bid = int(n.rpc("eth_getBlockByNumber", bid["blockNumber"], False)["timestamp"], 16)
    mine = M.auction_price(notional + M.strike_quote(floor, sL, sU, base0), M.cap_quote(lot_base0 + floor, sL, sU, base0),
                           reserve_bps, 4, a0, a1, t_bid)
    no_floor = M.auction_price(notional, M.cap_quote(lot_base0, sL, sU, base0), reserve_bps, 4, a0, a1, t_bid)
    r["bid"] = dict(premiumFromTransfer=paid, premiumSold=premium, base0=lot_base0, notional=notional, bidTimestamp=t_bid,
                    ownAuctionPrice=mine, ownAuctionPriceWithoutFloor=no_floor,
                    premiumBpsOfNotional=str(round(Decimal(premium) * 10000 / notional, 6)), ok=paid == premium == mine)
    # --- focal ---
    fc = RAW[f"{sym}.safe.exerciseAndTopUp"]
    mv = erc20_moves(fc, toks)
    (ex,) = [l for l in fc["logs"] if l["address"].lower() == hook and l["topics"][0] == T_EXER]
    bought, strike, claim, close_sqrt = words(ex["data"])
    sw = [l for l in fc["logs"] if l["address"].lower() == PM and l["topics"][0] == T_SWAP]
    twin_key = subprocess.check_output(["cast", "abi-encode", "f((address,address,uint24,int24,address))",
                                        f"({out['currency0']},{out['currency1']},500,{out['range']['tickSpacing']},{ZERO})"],
                                       text=True).strip()
    twin_id = keccak(twin_key)
    (s1,) = sw
    sa0, sa1 = (sgn(x, 256) for x in words(s1["data"])[:2])
    spot_in, spot_out = (-sa1, sa0) if base0 else (-sa0, sa1)
    blk = int(fc["blockNumber"], 16)
    safe_stock = net(mv, stock, safe)
    safe_usdg = -net(mv, USDG, safe)
    bal_ok = (bal(n, stock, safe, blk) - bal(n, stock, safe, blk - 1) == safe_stock
              and bal(n, USDG, safe, blk - 1) - bal(n, USDG, safe, blk) == safe_usdg)
    range_part = bought - floor
    strike_range = M.strike_quote(range_part, sL, sU, base0)
    r["focal"] = dict(tx=fc["transactionHash"], block=blk, gasUsed=int(fc["gasUsed"], 16), swapOnTwin=s1["topics"][1] == twin_id,
                      swapsInTx=len(sw), baseBought=bought, strike=strike, claim=claim, closeSqrtPriceX96=close_sqrt,
                      ownStrikeOfBought=M.strike_quote(bought, sL, sU, base0), rangePart=range_part, floorPart=floor,
                      ownStrikeRangePart=strike_range, floorStrikePart=strike - strike_range,
                      ownStrikeFloorAlone=M.strike_quote(floor, sL, sU, base0), spotUSDGIn=spot_in, spotStockOut=spot_out,
                      safeStockIn=safe_stock, safeUSDGOut=safe_usdg, balanceOfMatchesLogs=bal_ok,
                      netEqualsStrikeMinusClaimPlusSpot=safe_usdg == strike - claim + spot_in,
                      mark=str(round(price(close_sqrt, base0), 6)))
    if floor:
        r["focal"]["floorStrikePerToken"] = str(round(Decimal(r["focal"]["floorStrikePart"]) * 10**18 / floor / 10**6, 6))
    # --- control (cash + spot), captured before the revert ---
    cc = RAW[f"{sym}.safe.cashThenSpot"]
    cmv = erc20_moves(cc, toks)
    exc = [l for l in cc["logs"] if l["address"].lower() == hook and l["topics"][0] == T_EXER]
    cw = words(exc[0]["data"]) if exc else None
    csw = [l for l in cc["logs"] if l["address"].lower() == PM and l["topics"][0] == T_SWAP]
    c0_, c1_ = (sgn(x) for x in words(csw[0]["data"])[:2])
    r["control"] = dict(tx=cc["transactionHash"], gasUsed=int(cc["gasUsed"], 16), safeStockIn=net(cmv, stock, safe),
                        safeUSDGOut=-net(cmv, USDG, safe), exercised=cw, spotUSDGIn=(-c1_ if base0 else -c0_),
                        sameParentAsFocal=int(cc["blockNumber"], 16) == blk)
    r["saving"] = r["control"]["safeUSDGOut"] - safe_usdg
    # --- failing ---
    r["failing"] = {k.split(".")[-1]: dict(status=int(v["status"], 16), logs=len(v["logs"]), gasUsed=int(v["gasUsed"], 16))
                    for k, v in RAW.items() if k.startswith(f"{sym}.fail.")}
    # --- plain withdraw and writer redeem ---
    pw, rd = RAW[f"{sym}.plain.withdraw"], RAW[f"{sym}.writer.redeem"]
    plain_out = [net(erc20_moves(pw, toks), t, plain) for t in toks]
    writer_out = [net(erc20_moves(rd, toks), t, writer) for t in toks]
    mark = price(close_sqrt, base0)
    wvp = Decimal(writer_out[0] - plain_out[0] - floor) / 10**18 * mark + Decimal(writer_out[1] - plain_out[1]) / 10**6
    r["writer"] = dict(writerOut=writer_out, plainOut=plain_out,
                       identity=writer_out == [plain_out[0] + floor - bought, plain_out[1] + premium + strike - claim],
                       writerMinusPlainPlusHeldFloorUSDG=str(round(wvp, 6)))
    # --- lifecycle conservation (own fold of raw logs) ---
    lo, hi = out["lifecycleConservation"]["blocks"]
    logs = n.rpc("eth_getLogs", dict(fromBlock=hex(lo), toBlock=hex(hi), address=[stock, USDG], topics=[T_ERC20]))
    fold = {}
    for l in logs:
        t = l["address"].lower()
        v = int(l["data"], 16)
        for who, s_ in ((a(l["topics"][1]).lower(), -1), (a(l["topics"][2]).lower(), 1)):
            fold.setdefault(who, {stock: 0, USDG: 0})[t] += s_ * v
    cons = {}
    for t in toks:
        mism = [w_ for w_ in fold if w_ != ZERO and bal(n, t, w_, hi) - bal(n, t, w_, lo - 1) != fold[w_][t]]
        cons["stock" if t == stock else "USDG"] = dict(sumOverAddresses=sum(fold[w_][t] for w_ in fold),
                                                        mintOrBurn=fold.get(ZERO, {}).get(t, 0), balanceMismatches=mism)
    known = {admin, writer, plain, trader, owner, safe, hook, PM, out["contracts"]["PoolSwapTest"],
             out["contracts"]["PoolModifyLiquidityTest"], out["contracts"]["RangeCallExerciseLens"]}
    r["lifecycle"] = dict(blocks=[lo, hi], transferLogs=len(logs), addresses=sorted(fold),
                          unexpectedAddresses=sorted(set(fold) - {k.lower() for k in known}), conservation=cons)
    return r


_orig_life = R.lifecycle


def _life(n, archive, sym, actors):
    out = _orig_life(n, archive, sym, actors)
    RES[sym] = derive(n, sym, out, actors)
    return out


R.lifecycle = _life


def main():
    args = sys.argv[1:]
    outdir = Path(args[args.index("--out") + 1])
    sys.argv = [str(BUILDER / "run.py"), *args]
    R.main()
    Path(str(outdir) + "-raw.json").write_text(json.dumps(RES, indent=1) + "\n")
    print(json.dumps({k: dict(saving=v["saving"], focal=v["focal"]["safeUSDGOut"], writer=v["writer"]) for k, v in RES.items()}))


if __name__ == "__main__":
    main()
