#!/usr/bin/env python3
"""RangeCall floor hook (floorBps 2500) on real Robinhood stock tokens on a private 4663 fork: the premium against
the curator's reserve (reserveBps of openSeries), on a rising (UP) and a falling (DOWN) real hourly path.

  CHAINSTACK_RPC_4663=<archive endpoint> python3 research/stock-fork-reserve/run.py --path up --reserve-bps 20 \
      --out research/stock-fork-reserve/evidence/up-r20-run1

Copied from research/stock-fork-floorhook/run.py. Changes: reserveBps, the path (up/down) and floorBps (default
2500) come from the command line; the DOWN path uses the mirror rule of path.py; the holder exercises only if the
decision mark is above the strike K1, otherwise it buys its quantity on the hookless twin and lets the right lapse
(close at expiry, then the writer redeems); with --two-bids a second local account bids after the Safe, at the
committed bid time, and must revert. New fields are under the top-level key "reserveStudy".
Every write goes to the local fork only (chain id 31337). The archive endpoint is never printed or written.
"""
import argparse
from decimal import Decimal, getcontext
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import os

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import forklib as F  # noqa: E402
import path as P  # noqa: E402

d = F.demo
getcontext().prec = 60
Q96 = 2**96
MAX = 2**256 - 1

PM = "0x8366a39cc670b4001a1121b8f6a443a643e40951"
STATE = "0xf3334192d15450cdd385c8b70e03f9a6bd9e673b"
QUOTER = "0x8dc178efb8111bb0973dd9d722ebeff267c98f94"
UR = "0x204faca1764b154221e35c0d20abb3c525710498"  # Universal Router 2.1.2
PERMIT2 = "0x000000000022d473030f116ddee9f6b43ac78ba3"
SAFE_L2 = "0x29fcb43b46531bca003ddc8fcb67ffe91900c762"  # SafeL2 1.4.1
SAFE_FACTORY = "0x4e1dcf7ad4e460cfd30791ccc4f9c8a4f820ec67"  # SafeProxyFactory 1.4.1
MULTISEND = "0x9641d764fc13c8b624c04430c7356c1c7c8102e2"  # MultiSendCallOnly 1.4.1
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
OFFICIAL = dict(PoolManager=PM, StateView=STATE, V4Quoter=QUOTER, UniversalRouter=UR, Permit2=PERMIT2,
                SafeL2=SAFE_L2, SafeProxyFactory=SAFE_FACTORY, MultiSendCallOnly=MULTISEND, USDG=USDG,
                Create2Deployer=d.FACTORY)

TOKENS = {
    "NVDA": dict(token="0xd0601ce157db5bdc3162bbac2a2c8af5320d9eec", pool="0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3"),
    "SPCX": dict(token="0x4a0e65a3eccec6dbe60ae065f2e7bb85fae35eea", pool="0xc61284332117c3fb23a2a56cceffd07f7af60029"),
}
FLOOR_BPS = 2500  # set by --floor-bps
PATH_KIND = "up"  # set by --path
TWO_BIDS = False  # set by --two-bids
BIDDER_B = None  # set in main (sixth local account)
EARLY_BID_AFTER_START = 600  # two-bid cell: the Safe bids this many seconds after the auction start
RECEIPT_FIELDS = ("status", "curator", "tickLower", "tickUpper", "expiry", "liquidity", "base0", "notionalQuote",
                  "premium", "claimFunded", "claimPaid", "baseBought", "strikePaid", "lpBase", "lpQuote", "feeBase",
                  "feeQuote", "closeSqrtPriceX96", "closedAt", "lpVsPlain", "escrow")
OUT_DIR = Path(os.environ.get("FOUNDRY_OUT") or F.CACHE / "forge-out")
SOURCES = ["src/rangecall/RangeCallHook.sol", "src/rangecall/RangeCallExerciseLens.sol",
           "lib/v4-periphery/lib/v4-core/src/test/PoolSwapTest.sol",
           "lib/v4-periphery/lib/v4-core/src/test/PoolModifyLiquidityTest.sol"]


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
FEE = 500  # same 0.05 % as the real v3 pools
LOT_TOKENS = 100  # target lot: 100 stock tokens (the hook fixes the exact base0 from the liquidity)
NEAR_TICKS, WIDTH_TICKS = 120, 960  # rule fixed before the run: strike edge 120 ticks above the open price, max width
RESERVE_BPS = 20  # set by --reserve-bps
GAS_PRICE = 10**8  # 0.1 gwei, above the fork's base fee
SEED = 4663011  # deterministic local accounts (anvil --mnemonic-seed-unsafe)
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
SWAP_TOPIC = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"
EXERCISED = d.cast("keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)")
SOLD = d.cast("keccak", "Sold(uint256,address,address,uint256,uint256,uint256)")
SAFE_TX = "execTransaction(address,uint256,bytes,uint8,uint256,uint256,uint256,address,address,bytes)"
SAFE_FIELDS = [("to", "address"), ("value", "uint256"), ("data", "bytes"), ("operation", "uint8"),
               ("safeTxGas", "uint256"), ("baseGas", "uint256"), ("gasPrice", "uint256"), ("gasToken", "address"),
               ("refundReceiver", "address"), ("nonce", "uint256")]


def _utc(ts):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def signed(x):
    return x - 2**256 if x >= 2**255 else x


def sqrt_at(tick):
    # Float sizing only; every executed amount below comes from the chain.
    return int(Decimal(10001 / 10000) ** (Decimal(tick) / 2) * Q96)


def price_usdg(sqrt_price, base_is_c0):
    """USDG per stock token from sqrtPriceX96 (stock 18 decimals, USDG 6)."""
    p = (Decimal(sqrt_price) / Q96) ** 2
    return p * Decimal(10) ** 12 if base_is_c0 else Decimal(10) ** 12 / p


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


def usdg(x):
    return str(Decimal(x) / 10**6)


def cell_summary(out, premium, saving, writer_vs_plain, focal_tx, quoteEqualsExecution, conservation):
    """The numbers the README tables use, in one place per token."""
    ok = all(v[t]["sumOfDeltas"] == 0 and v[t]["deltasMatchTransferLogs"] and not v[t]["addressesOutsideParties"]
             for v in conservation.values() if v for t in ("stock", "USDG"))
    return dict(premiumUSDG=usdg(premium),
                premiumBpsOfRangeNotional=str(round(Decimal(premium) * 10000 / out["auction"]["lotNotionalUSDG"], 4)),
                holderNetVsAlternativeUSDG=usdg(saving), holderNetAfterOwnPremiumUSDG=usdg(saving - premium),
                writerMinusComparatorUSDG=str(round(writer_vs_plain, 6)),
                quoteEqualsExecution=quoteEqualsExecution, conservationHolds=ok,
                focalTx=focal_tx["hash"], focalGas=focal_tx["gasUsed"])


def lapse_branch(L):
    """Decision mark below the strike: the holder does not exercise. It buys its quantity on the hookless twin and
    lets the right lapse; at expiry anyone closes the series and the writer redeems. Executed from the same parent:
    the cash-only + spot batch (must revert: the claim is 0), the exercise-everything branch (not the holder's
    choice; recorded to show what the floor would have cost), and the plain LP's withdrawal."""
    n, d_, symbol = L["n"], d, L["symbol"]
    safe, hook, writer, admin, plain_lp = L["safe"], L["hook"], L["writer"], L["admin"], L["plain_lp"]
    bal, all_bal, state, transfers, conservation = L["bal"], L["all_bal"], L["state"], L["transfers"], L["conservation"]
    router, receipt, position = L["router"], L["receipt"], L["position"]
    want, inventory, split_q, split_call, cash_call = L["want"], L["inventory"], L["split_q"], L["split_call"], L["cash_call"]
    all_quote, same_qty_quote, deadline, s0 = L["all_quote"], L["rem_quote"], L["deadline"], L["s0"]
    premium, floor_in, out, study, mark = L["premium"], L["floor_in"], L["out"], L["study"], L["mark_dec"]
    twin, lo, hi, lot_liquidity, expiry = L["twin"], L["lo"], L["hi"], L["lot_liquidity"], L["expiry"]
    base_is_c0, base, buy_zero_for_one = L["base_is_c0"], L["base"], L["buy_zero_for_one"]
    parent = L["parent"]
    d_.check(L["q_hook"][1] == 0, "Expected a zero claim below the strike")

    # (a) The cash-plus-spot alternative: the cash-only exercise reverts (claim 0), so the whole Safe tx reverts.
    n.revert(parent)
    parent = n.snapshot()
    rc = safe.batch(f"{symbol}.safe.cashThenSpot", [(hook, cash_call), (UR, router(want, all_quote, deadline))],
                    expected_status=0)
    d_.check(state() == s0 and rc["logs"] == [], "The reverting cash-only batch changed state")
    cash_attempt = dict(transaction=n.receipts[f"{symbol}.safe.cashThenSpot"], status=0, logs=0, stateUnchanged=True,
                        reason="claim is 0 and baseToBuy is 0: the hook reverts NothingToExercise, the Safe reverts")
    n.revert(parent)
    parent = n.snapshot()

    # (b) Not the holder's choice: exercise everything the hook offers (range + floor) below the strike.
    before = all_bal()
    rc = safe.batch(f"{symbol}.safe.exerciseAllBelowStrike", [(hook, split_call)])
    (ex,) = [l for l in rc["logs"] if l["address"].lower() == hook and l["topics"][0] == EXERCISED]
    bought, strike, claim, close_sqrt = d_.words(ex["data"])
    s_x = state()
    irr = dict(transaction=n.receipts[f"{symbol}.safe.exerciseAllBelowStrike"],
               lensQuoted=dict(baseBought=split_q[0], claim=split_q[1], strike=split_q[2]),
               executed=dict(baseBought=bought, claim=claim, strike=strike),
               quoteEqualsExecution=[bought, claim, strike] == split_q[:3],
               netUSDGPaid=s0["safe"][1] - s_x["safe"][1], stockReceived=s_x["safe"][0] - s0["safe"][0],
               v4QuoterSameQuantityAmountIn=same_qty_quote,
               costVsSpotSameQuantityUSDG=usdg(strike - claim - same_qty_quote),
               conservation=conservation(before, all_bal(), transfers(rc)),
               note="spot comparison is the V4Quoter amount for the same quantity on the twin (read, not executed)")
    d_.check(irr["quoteEqualsExecution"] and irr["stockReceived"] == inventory and irr["netUSDGPaid"] == strike - claim,
             "Below-strike exercise differs from the lens quote")
    n.revert(parent)
    parent = n.snapshot()

    # (c) Plain LP withdraws from the twin at the decision mark.
    pb = bal(plain_lp)
    position(f"{symbol}.plain.withdraw", plain_lp, twin, lo, hi, -lot_liquidity)
    plain_out = [a - b for a, b in zip(bal(plain_lp), pb)]
    n.revert(parent)
    parent = n.snapshot()
    d_.check(state() == s0, "Parent not restored")

    # (d) Focal (the holder's rule): all-spot buy of want on the twin, one Safe transaction.
    focal_before = all_bal()
    rc = safe.batch(f"{symbol}.safe.allSpot", [(UR, router(want, all_quote, deadline))])
    s_f = state()
    swaps_in_tx = [l for l in rc["logs"] if l["address"].lower() == PM and l["topics"][0] == SWAP_TOPIC]
    d_.check(len(swaps_in_tx) == 1 and swaps_in_tx[0]["topics"][1] == L["twin_id"], "Expected one swap on the twin")
    a0, a1 = (signed(x) for x in d_.words(swaps_in_tx[0]["data"])[:2])
    spot_in, spot_out = (-a0, a1) if buy_zero_for_one else (-a1, a0)
    d_.check(spot_in == all_quote and spot_out == want and s_f["safe"] == [s0["safe"][0] + want, s0["safe"][1] - all_quote]
             and s_f["right"] == 1, "All-spot amounts differ from the V4Quoter quote")
    focal = dict(transaction=n.receipts[f"{symbol}.safe.allSpot"], parentBlockHash=parent[2], safeBefore=s0["safe"],
                 safeAfter=s_f["safe"], rightAfter=s_f["right"],
                 topUp=dict(v4QuoterAmountIn=all_quote, executedAmountIn=spot_in, amountOut=spot_out, pool=L["twin_id"]),
                 netUSDGPaid=s0["safe"][1] - s_f["safe"][1], stockReceived=s_f["safe"][0] - s0["safe"][0],
                 conservation=conservation(focal_before, all_bal(), transfers(rc)))

    # (e) Lapse: at expiry anyone closes the series (burns the right), then the writer redeems (floor released).
    n.timestamp = expiry - 1
    lapse_before = all_bal()
    rc_close = n.send(f"{symbol}.series.close", admin, hook, "close(uint256)", 1)
    lapse_mid = all_bal()
    d_.check(n.read(hook, "balanceOf(address,uint256)", safe.address, 1)[0] == 0, "Right not burned at close")
    r_close = receipt()
    wb = bal(writer)
    n.send(f"{symbol}.writer.redeem", writer, hook, "redeem(uint256)", 1)
    writer_out = [a - b for a, b in zip(bal(writer), wb)]
    lapse = dict(closeTx=n.receipts[f"{symbol}.series.close"], redeemTx=n.receipts[f"{symbol}.writer.redeem"],
                 lensReceiptAfterClose=r_close, lensReceiptAfterRedeem=receipt(),
                 conservation=conservation(lapse_before, lapse_mid, transfers(rc_close)))
    expected = [plain_out[0] + floor_in, plain_out[1] + premium]
    identity = writer_out == expected
    writer_vs_plain = (Decimal(writer_out[0] - plain_out[0] - floor_in) / 10**18 * mark
                       + Decimal(writer_out[1] - plain_out[1]) / 10**6)
    writer_res = dict(writerRedeemedStockUSDG=writer_out, plainWithdrewStockUSDG=plain_out, closingMarkUSDG=str(round(mark, 6)),
                      identity="writer = (plain stock + floorIn, plain USDG + premium)", identityHolds=identity,
                      identityDifference=[a - b for a, b in zip(writer_out, expected)],
                      writerMinusPlainAtMarkUSDG=str(round(writer_vs_plain, 6)),
                      comparisonBasis="writer redemption after the lapse vs plain LP withdrawal at the decision mark + "
                                      "floorIn stock held in the wallet; no swap touches the hooked pool after the mark",
                      decomposition=dict(premiumUSDG=premium, strikeUSDG=0, claimUSDG=0, stockSold=0))
    d_.check(identity, "Writer identity fails on the lapse branch")

    life_end = all_bal()
    end_block = int(n.rpc("eth_blockNumber"), 16)
    logs = n.rpc("eth_getLogs", dict(fromBlock=hex(L["life_block"] + 1), toBlock=hex(end_block), address=[base, USDG],
                                     topics=[TRANSFER]))
    moves = [(l["address"].lower(), "0x" + l["topics"][1][-40:], "0x" + l["topics"][2][-40:], int(l["data"], 16)) for l in logs]
    life = conservation(L["life_start"], life_end, moves)
    life["blocks"] = [L["life_block"] + 1, end_block]
    life["transferLogs"] = len(logs)

    saving = 0  # the alternative is the same all-spot buy (cash-only exercise reverts)
    out.update(decision=L["decision"], failing={}, cashClaimPlusAllSpot=dict(revertedAttempt=cash_attempt,
               effectiveAlternative="all-spot buy of want, which is the focal transaction itself",
               netUSDGPaid=focal["netUSDGPaid"]),
               focal=focal, writerVsPlainLP=writer_res, lifecycleConservation=life, port=L["port"],
               belowStrikeExerciseBranch=irr, lapse=lapse,
               holderComparison=dict(focalNetUSDG=focal["netUSDGPaid"], cashPlusSpotNetUSDG=focal["netUSDGPaid"],
                                     focalSavesUSDG=saving, focalSavesUSDGHuman="0",
                                     focalGas=focal["transaction"]["gasUsed"], premiumPaidEarlierUSDG=premium))
    out["reserveStudy"] = study
    study["cell"] = cell_summary(out, premium, saving, writer_vs_plain, focal["transaction"],
                                 quoteEqualsExecution=irr["quoteEqualsExecution"] and spot_in == all_quote,
                                 conservation=dict(focal=focal["conservation"], belowStrikeExercise=irr["conservation"],
                                                   close=lapse["conservation"], lifecycle=life))
    return out


def lifecycle(n, archive, symbol, actors):
    cfg = TOKENS[symbol]
    base = cfg["token"]
    base_is_c0 = int(base, 16) < int(USDG, 16)
    c0, c1 = (base, USDG) if base_is_c0 else (USDG, base)
    s = 1 if base_is_c0 else -1  # tick direction in which the stock price rises
    buy_zero_for_one = not base_is_c0  # buying the stock pays USDG in
    admin, writer, plain_lp, trader, owner = actors
    head = n.rpc("eth_getBlockByNumber", "latest", False)
    out = dict(symbol=symbol, token=base, quote=USDG, stockIsCurrency0=base_is_c0, currency0=c0, currency1=c1,
               realPool=cfg["pool"], feePips=FEE)
    meta = {}
    for name, a in (("stock", base), ("quote", USDG)):
        meta[name] = dict(address=a, decimals=n.read(a, "decimals()")[0],
                          symbol=d.cast("call", "--rpc-url", "http://127.0.0.1:%d" % F.ANVIL_PORT, a, "symbol()(string)").strip('"'),
                          name=d.cast("call", "--rpc-url", "http://127.0.0.1:%d" % F.ANVIL_PORT, a, "name()(string)").strip('"'))
    d.check(meta["stock"]["decimals"] == 18 and meta["quote"]["decimals"] == 6, "Unexpected decimals")
    out["tokenMeta"] = meta

    # ---- Real price path (archive reads, cached) ---------------------------------------------------------------
    marks = P.hourly_marks(archive, cfg["pool"])
    sel = P.select(marks, base_is_c0, PATH_KIND)
    path = sel["marks"]
    start, peak = path[0], path[-1]
    pin_slot0 = n.read(cfg["pool"], "slot0()")
    out["pricePath"] = dict(rule=P.__doc__.split("Rule fixed before the fork run (same rule for every token):")[1].strip(),
                            startHour=sel["startHour"], peakHour=sel["peakHour"], riseTicks=sel["riseTicks"],
                            startBlock=start["block"], startTimestamp=start["timestamp"],
                            peakBlock=peak["block"], peakTimestamp=peak["timestamp"],
                            startUtc=_utc(start["timestamp"]), peakUtc=_utc(peak["timestamp"]),
                            startPriceUSDG=str(round(price_usdg(start["sqrtPriceX96"], base_is_c0), 4)),
                            peakPriceUSDG=str(round(price_usdg(peak["sqrtPriceX96"], base_is_c0), 4)),
                            pinPriceUSDG=str(round(price_usdg(pin_slot0[0], base_is_c0), 4)),
                            realPoolLiquidityAtStart=start["liquidity"], marks=path)

    # ---- Ticks and sizes (rule fixed before the run) -------------------------------------------------------------
    t0 = start["tick"]
    spacing = None
    for cand in (10, 5, 20, 2, 1, 50):
        twin_key = f"({c0},{c1},{FEE},{cand},{d.ZERO})"
        pid = d.cast("keccak", d.cast("abi-encode", f"pool({d.KEY})", twin_key))
        if n.read(STATE, "getSlot0(bytes32)", pid)[0] == 0:
            spacing = cand
            break
    d.check(spacing is not None, "No free hookless spacing for the twin")
    near_raw = t0 + s * NEAR_TICKS
    near = (math.ceil(near_raw / spacing) if s > 0 else math.floor(near_raw / spacing)) * spacing
    far = near + s * WIDTH_TICKS
    lo, hi = min(near, far), max(near, far)
    path_ticks = [m["tick"] for m in path]
    bg_lo = (min(path_ticks + [lo]) - 2000) // spacing * spacing
    bg_hi = -((-(max(path_ticks + [hi]) + 2000)) // spacing) * spacing
    sL, sU = sqrt_at(lo), sqrt_at(hi)
    lot_liquidity = (LOT_TOKENS * 10**18 * Q96 // (sU - sL) if not base_is_c0
                     else LOT_TOKENS * 10**18 * sU // (sU - sL) * sL // Q96)
    bg_liquidity = start["liquidity"]
    peak_inside = (lo <= peak["tick"] < hi)
    above_strike = s * (peak["tick"] - near) > 0  # stock price at the last mark above the strike K1
    d.check(peak_inside if PATH_KIND == "up" else not above_strike,
            "The UP path must end inside the range; the DOWN path must end below the strike")
    out["range"] = dict(tickLower=lo, tickUpper=hi, strikeEdgeTick=near, capTick=far, tickSpacing=spacing,
                        openTick=t0, peakTick=peak["tick"], widthTicks=WIDTH_TICKS, strikeDistanceAtOpenTicks=abs(near - t0),
                        lotLiquidity=lot_liquidity, backgroundTicks=[bg_lo, bg_hi], backgroundLiquidity=bg_liquidity)

    # ---- Local contracts ---------------------------------------------------------------------------------------------
    def deploy(name, sig, *args):
        return n.tx(admin, initcode(name, sig, *args), None, label=f"{symbol}.deploy.{name}")["contractAddress"].lower()

    modify = deploy("PoolModifyLiquidityTest", "address", PM)
    swaps = deploy("PoolSwapTest", "address", PM)
    lens = deploy("RangeCallExerciseLens", "")
    code = initcode("RangeCallHook", "address,address,address,uint24,int24,uint160,bool,address,uint256,uint16",
                    PM, c0, c1, FEE, spacing, start["sqrtPriceX96"], str(base_is_c0).lower(), admin, 10**6, FLOOR_BPS)
    mined = d.cast("create2", "--no-random", "--threads", 1, "--deployer", d.FACTORY, "--ends-with", "2040",
                   "--init-code-hash", d.cast("keccak", code))
    hook = re.search(r"Address:\s*(0x[0-9a-fA-F]{40})", mined).group(1).lower()
    salt = re.search(r"Salt:\s*(0x[0-9a-fA-F]{64})", mined).group(1)
    d.check(n.rpc("eth_getCode", hook, "latest") == "0x", "Hook address already occupied")
    n.tx(admin, salt + code[2:], d.FACTORY, label=f"{symbol}.deploy.RangeCallHook")
    runtime = n.rpc("eth_getCode", hook, "latest")
    art = artifact("RangeCallHook")
    expected_runtime = art["deployedBytecode"]["object"]
    # Immutables are the only bytes that differ from the compiled artifact.
    imm = [(int(r["start"]), int(r["length"])) for refs in art["deployedBytecode"]["immutableReferences"].values()
           for r in refs]
    raw, ref = bytearray(bytes.fromhex(runtime[2:])), bytearray(bytes.fromhex(expected_runtime[2:]))
    for a, ln in imm:
        raw[a:a + ln] = ref[a:a + ln]
    d.check(raw == ref, "Deployed hook runtime differs from the compiled artifact outside immutables")
    key = f"({c0},{c1},{FEE},{spacing},{hook})"
    twin = f"({c0},{c1},{FEE},{spacing},{d.ZERO})"
    pid = lambda k: d.cast("keccak", d.cast("abi-encode", f"pool({d.KEY})", k))
    hook_id, twin_id = pid(key), pid(twin)
    n.send(f"{symbol}.twin.initialize", admin, PM, f"initialize({d.KEY},uint160)", twin, start["sqrtPriceX96"])
    slot = lambda i: n.read(STATE, "getSlot0(bytes32)", i)
    liq = lambda i: n.read(STATE, "getLiquidity(bytes32)", i)[0]
    d.check(slot(hook_id)[0] == slot(twin_id)[0] == start["sqrtPriceX96"], "Pools not at the real start price")
    d.check(n.read(hook, "poolManager()")[0] == int(PM, 16) and n.read(hook, "baseIsCurrency0()")[0] == int(base_is_c0)
            and n.read(hook, "floorBps()")[0] == FLOOR_BPS, "Hook wiring differs")
    port = dict(floorBps=FLOOR_BPS, hookAddressEndsWith2040=hook.endswith("2040"), hookRuntimeKeccak=d.cast("keccak", runtime),
                hookArtifactDeployedBytecodeBytes=len(expected_runtime) // 2 - 1,
                hookArtifactSha256=__import__("hashlib").sha256(bytes.fromhex(expected_runtime[2:])).hexdigest(),
                constructor="RangeCallHook(PoolManager, currency0, currency1, 500, spacing, startSqrtPriceX96, "
                            "baseIsCurrency0, admin, 1e6, floorBps)")

    def receipt():
        w = d.words(n.call(d.ZERO, lens, "receipt(address,uint256)", hook, 1))
        r = dict(zip(RECEIPT_FIELDS, w))
        for k in ("tickLower", "tickUpper", "lpVsPlain"):
            r[k] = signed(r[k])
        r["curator"] = "0x%040x" % r["curator"]
        return r
    out["contracts"] = dict(hook=hook, hookSalt=salt, hookRuntimeBytes=len(runtime) // 2 - 1,
                            hookRuntimeMatchesArtifactOutsideImmutables=True, hookPoolId=hook_id, twinPoolId=twin_id,
                            hookedKey=key, twinKey=twin, PoolSwapTest=swaps, PoolModifyLiquidityTest=modify,
                            RangeCallExerciseLens=lens)

    # ---- Funding (anvil_dealERC20 writes the balance slot on the fork; no holder is impersonated) ----------------
    safe = Safe(n, owner, int(base, 16) % 10**9)
    far_price = price_usdg(sqrt_at(far), base_is_c0)
    safe_usdg = int(far_price * LOT_TOKENS * 3) * 10**6
    funding = {admin: (10**7 * 10**18, 10**10 * 10**6), trader: (10**7 * 10**18, 10**10 * 10**6),
               writer: (2 * LOT_TOKENS * 10**18, 0), plain_lp: (2 * LOT_TOKENS * 10**18, 0), safe.address: (0, safe_usdg)}
    if TWO_BIDS:
        funding[BIDDER_B] = (0, safe_usdg)
    for who, (b, q) in funding.items():
        n.rpc("anvil_dealERC20", who, base, hex(b))
        n.rpc("anvil_dealERC20", who, USDG, hex(q))
    out["funding"] = dict(method="anvil_dealERC20 (sets the token's balance storage on the local fork)",
                          raw={k: list(v) for k, v in funding.items()})
    parties = dict(admin=admin, writer=writer, plainLP=plain_lp, trader=trader, safeOwner=owner, safe=safe.address,
                   hook=hook, PoolManager=PM, PoolSwapTest=swaps, PoolModifyLiquidityTest=modify, lens=lens,
                   UniversalRouter=UR, Permit2=PERMIT2, MultiSendCallOnly=MULTISEND)
    if TWO_BIDS:
        parties["bidderB"] = BIDDER_B

    def bal(a):
        return [n.read(t, "balanceOf(address)", a)[0] for t in (base, USDG)]

    def all_bal():
        return {k: bal(a) for k, a in parties.items()}

    life_start = all_bal()
    life_block = int(n.rpc("eth_blockNumber"), 16)

    for who, tok, spender in [(admin, base, modify), (admin, USDG, modify), (trader, base, swaps), (trader, USDG, swaps),
                              (writer, base, hook), (plain_lp, base, modify)] + ([(BIDDER_B, USDG, hook)] if TWO_BIDS else []):
        n.send(f"{symbol}.approve", who, tok, "approve(address,uint256)", spender, MAX)
    n.timestamp += 1
    expiration = n.timestamp + 30 * 86400
    safe.batch(f"{symbol}.safe.approvals", [(USDG, d.calldata("approve(address,uint256)", hook, safe_usdg)),
                                            (USDG, d.calldata("approve(address,uint256)", PERMIT2, safe_usdg)),
                                            (PERMIT2, d.calldata("approve(address,address,uint160,uint48)", USDG, UR,
                                                                 safe_usdg, expiration))])

    def position(label, who, k, a, b, liquidity):
        return n.send(label, who, modify, d.MODIFY, k, f"({a},{b},{liquidity},{d.ZERO_WORD})", "0x")

    before = bal(admin)
    position(f"{symbol}.background.hook", admin, key, bg_lo, bg_hi, bg_liquidity)
    mid = bal(admin)
    position(f"{symbol}.background.twin", admin, twin, bg_lo, bg_hi, bg_liquidity)
    bg_paid = [a - b for a, b in zip(before, mid)]
    d.check(bg_paid == [a - b for a, b in zip(mid, bal(admin))], "Background deposits differ")
    d.check(liq(hook_id) == liq(twin_id) == bg_liquidity, "Active liquidity differs from the real pool's")

    # ---- Series, deposits, auction ---------------------------------------------------------------------------------
    T0 = n.timestamp + 60
    n.timestamp = T0 - 1
    auction_start, auction_end = T0 + 60, T0 + 3660
    expiry = auction_start + 5 * 86400
    span = peak["timestamp"] - start["timestamp"]
    d.check(span + 60 < expiry - T0, "Path longer than the term")
    n.send(f"{symbol}.series.open", admin, hook, "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)",
           lo, hi, auction_start, auction_end, expiry, RESERVE_BPS, 2 * LOT_TOKENS * 10**18)
    w0, p0 = bal(writer), bal(plain_lp)
    n.send(f"{symbol}.writer.deposit", writer, hook, "deposit(uint256,uint128,uint256)", 1, lot_liquidity, MAX)
    position(f"{symbol}.plain.deposit", plain_lp, twin, lo, hi, lot_liquidity)
    writer_in = [a - b for a, b in zip(w0, bal(writer))]
    plain_in = [a - b for a, b in zip(p0, bal(plain_lp))]
    floor_in = -((-plain_in[0] * FLOOR_BPS) // 10_000)  # ceil(rangeBase * floorBps / 10000), the hook's rounding
    escrow0 = receipt()["escrow"]
    d.check(writer_in == [plain_in[0] + floor_in, plain_in[1]] and writer_in[1] == 0 and writer_in[0] > 0
            and escrow0 == floor_in, "LP deposits or escrow differ")
    out["deposits"] = dict(liquidity=lot_liquidity, writerPaidStockUSDG=writer_in, plainLPPaidStockUSDG=plain_in,
                           backgroundPerPoolStockUSDG=bg_paid)
    port.update(rangeBase=plain_in[0], floorEscrowed=floor_in, floorFormula="ceil(rangeBase * floorBps / 10000)",
                lensReceiptAfterDeposit=receipt())

    study = dict(reserveBps=RESERVE_BPS, floorBps=FLOOR_BPS, path=PATH_KIND, twoBids=TWO_BIDS)

    def price_at(ts):
        """Auction price the hook quotes in a block at time ts (read on a throw-away branch)."""
        snap = n.snapshot()
        n.rpc("evm_setNextBlockTimestamp", ts)
        n.rpc("evm_mine")
        v = n.read(hook, "quote(uint256)", 1)[0]
        n.revert(snap)
        return v

    committed_bid_ts = T0 + 1860  # the block of the committed single bid
    study["auctionQuotes"] = dict(atAuctionStart=price_at(auction_start), atCommittedBidTime=price_at(committed_bid_ts),
                                  atLastSecond=price_at(auction_end - 1),
                                  rule="linear from S = max(R, min(capQuote(base0 + escrow), 4 R)) at auctionStart "
                                       "to R = ceil((notional + strikeQuote(escrow)) * reserveBps / 10000) at auctionEnd")
    bid_ts = auction_start + EARLY_BID_AFTER_START if TWO_BIDS else committed_bid_ts
    # Single-bid cells: bid half-way through the auction (T0+1860), at the unchanged opening mark.
    n.timestamp = bid_ts - 2
    n.rpc("evm_setNextBlockTimestamp", bid_ts - 1)
    n.rpc("evm_mine")
    n.timestamp = bid_ts - 1
    quoted = n.read(hook, "quote(uint256)", 1)
    sb = bal(safe.address)
    r = safe.exec(f"{symbol}.safe.bid", hook, d.calldata("bid(uint256,uint256,address)", 1, quoted[0], safe.address))
    (sold,) = [l for l in r["logs"] if l["address"].lower() == hook and l["topics"][0] == SOLD]
    sold_w = d.words(sold["data"])
    premium = sb[1] - bal(safe.address)[1]
    d.check(premium == sold_w[0] and 0 < premium <= quoted[0] and n.read(hook, "balanceOf(address,uint256)", safe.address, 1)[0] == 1,
            "Premium or right mint differs")
    if TWO_BIDS:
        # Bidder B waits for the price it is willing to pay (the single bidder's price at the committed bid time)
        # and submits then; the series is already sold, so the bid must revert and move nothing.
        b_limit = study["auctionQuotes"]["atCommittedBidTime"]
        bb = bal(BIDDER_B)
        n.timestamp = committed_bid_ts - 1
        rb = n.send(f"{symbol}.bidderB.bid", BIDDER_B, hook, "bid(uint256,uint256,address)", 1, b_limit, BIDDER_B,
                    expected_status=0)
        d.check(bal(BIDDER_B) == bb and rb["logs"] == [] and
                n.read(hook, "balanceOf(address,uint256)", BIDDER_B, 1)[0] == 0, "Bidder B's late bid changed state")
        try:  # the revert data of the same call on the same state (eth_call; the receipt carries no reason)
            n.call(BIDDER_B, hook, "bid(uint256,uint256,address)", 1, b_limit, BIDDER_B)
            b_revert = None
        except RuntimeError as exc:
            m = re.search(r"0x[0-9a-fA-F]{8,}", str(exc))
            b_revert = m.group(0) if m else "unparsed"
        study["bidderBRevertData"] = dict(ethCallSameState=b_revert,
                                          wrongPhaseSelector=d.cast("sig", "WrongPhase(uint8)"),
                                          phaseLiveIs=4)
        study["twoBids"] = dict(
            bidderA=dict(who="safe", timestamp=bid_ts, secondsAfterAuctionStart=EARLY_BID_AFTER_START,
                         maxPrice=quoted[0], premiumPaid=premium, tx=n.receipts[f"{symbol}.safe.bid"]),
            bidderB=dict(who=BIDDER_B, timestamp=committed_bid_ts, maxPrice=b_limit,
                         tx=n.receipts[f"{symbol}.bidderB.bid"], logs=0, balancesUnchanged=True, rightMinted=False),
            reserveQuoteAtLastSecond=study["auctionQuotes"]["atLastSecond"],
            premiumOverSingleBidPrice=premium - b_limit,
            premiumOverLastSecondQuote=premium - study["auctionQuotes"]["atLastSecond"])
    port["lensReceiptAfterBid"] = receipt0 = receipt()
    d.check(receipt0["premium"] == premium and receipt0["base0"] == sold_w[1] and receipt0["escrow"] == floor_in,
            "Lens receipt after the bid differs from the Sold event")
    out["auction"] = dict(auctionStart=auction_start, auctionEnd=auction_end, expiry=expiry, bidTimestamp=bid_ts,
                          quotedPremiumOneSecondEarlier=quoted[0], premiumPaid=premium, lotBase0=sold_w[1],
                          lotNotionalUSDG=sold_w[2], premiumBpsOfNotional=str(Decimal(premium) * 10000 / sold_w[2]),
                          bidGas=n.receipts[f"{symbol}.safe.bid"]["gasUsed"])

    # ---- Ordinary traders replay the real hourly path on both pools ------------------------------------------------
    steps = []
    for m in path[1:]:
        target = m["sqrtPriceX96"]
        t_local = T0 + (m["timestamp"] - start["timestamp"])
        cur = slot(twin_id)[0]
        if target == cur:
            steps.append(dict(hour=m["hour"], skipped=True))
            continue
        zfo = target < cur
        n.timestamp = t_local - 2
        deltas = []
        for which, k, i in (("hook", key, hook_id), ("twin", twin, twin_id)):
            rc = n.send(f"{symbol}.path.{m['hour']}.{which}", trader, swaps, d.SWAP, k,
                        f"({str(zfo).lower()},{-10**30},{target})", "(false,false)", "0x")
            (log,) = [l for l in rc["logs"] if l["address"].lower() == PM and l["topics"][0] == SWAP_TOPIC]
            deltas.append([signed(x) for x in d.words(log["data"])[:2]])
        d.check(deltas[0] == deltas[1] and slot(hook_id)[0] == slot(twin_id)[0] == target,
                f"Path step {m['hour']} differs between the twins")
        steps.append(dict(hour=m["hour"], realBlock=m["block"], localTimestamp=t_local, sqrtPriceX96=target,
                          tick=m["tick"], amount0=deltas[0][0], amount1=deltas[0][1]))
    out["pathReplay"] = dict(steps=len(steps), swapsPerPool=sum(1 for x in steps if not x.get("skipped")),
                             localStart=T0, localEnd=n.timestamp, detail=steps)
    d.check(slot(hook_id)[0] == peak["sqrtPriceX96"] and n.read(hook, "phase(uint256)", 1)[0] == 4, "Not live at peak")

    # ---- Decision at the peak mark ----------------------------------------------------------------------------------
    q_hook = n.read(hook, "quote(uint256)", 1)
    lot = sold_w[1]
    inventory = q_hook[2]
    d.check((0 < inventory < lot) if above_strike else inventory > lot,
            "Expected a partly filled range above the strike, or an untouched range plus floor below it")
    want = lot  # the holder needs the full lot quantity
    rem = want - inventory

    def lens_call(buy):
        enc = n.call(safe.address, lens, "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)",
                     hook, 1, buy, buy, 0, "0x")
        w = d.words(enc)
        rawb = bytes.fromhex(enc[2:])
        ln = int.from_bytes(rawb[w[7]:w[7] + 32], "big")
        return w[:7], "0x" + rawb[w[7] + 32:w[7] + 32 + ln].hex()

    def v4quote(amount):
        return n.read(QUOTER, f"quoteExactOutputSingle(({d.KEY},bool,uint128,bytes))",
                      f"({twin},{str(buy_zero_for_one).lower()},{amount},0x)")

    def router(amount, maximum, deadline):
        enc = lambda sig, *a: d.cast("abi-encode", "x(" + sig + ")", *a)
        # Universal Router 2.1.2 on 4663 decodes ExactOutputSingleParams with a sixth uint256 field before hookData
        # (a per-hop price limit in the newer v4-periphery; 0 = unused). The 5-field v4-periphery 1.0 layout reverts.
        swap = enc(f"({d.KEY},bool,uint128,uint128,uint256,bytes)",
                   f"({twin},{str(buy_zero_for_one).lower()},{amount},{maximum},0,0x)")
        plan = enc("bytes,bytes[]", "0x080c0f", f"[{swap},{enc('address,uint256', USDG, maximum)},{enc('address,uint256', base, amount)}]")
        return d.calldata("execute(bytes,bytes[],uint256)", "0x10", f"[{plan}]", deadline)

    split_q, split_call = lens_call(inventory)
    if above_strike:
        cash_q, cash_call = lens_call(0)
    else:
        # Below the strike the claim is 0; the lens refuses (NothingToExercise), so the cash-only calldata is
        # encoded directly. It must revert in the hook too.
        cash_q = [0, 0, 0, 0, 0, 0, 0]
        cash_call = d.calldata("exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)", 1, 0, 0, 0, 0, "0x")
    r_dec = receipt()
    escrow_dec = r_dec["escrow"]
    range_part = inventory - escrow_dec
    d.check(escrow_dec == floor_in and range_part > 0, "Escrow at the decision differs")
    range_only_q = lens_call(range_part)[0]  # quote only: the strike of the range remainder alone
    port["decision"] = dict(
        lensReceiptAtDecision=r_dec, offeredBase=inventory, rangeRemainder=range_part, floor=escrow_dec,
        strikeOfRangeRemainderAloneLensQuote=range_only_q[2], strikeOfFloorPart=split_q[2] - range_only_q[2],
        holderRule="want = lot base0 (range only); exercise everything offered (range remainder + floor); top up "
                   "want - offered on the hookless twin")
    rem_quote, rem_quote_gas = v4quote(rem) if above_strike else v4quote(inventory)  # below: same quantity as the hook offers
    all_quote, all_quote_gas = v4quote(want)
    deadline = n.timestamp + 600
    parent = n.snapshot()

    def state():
        return dict(safe=bal(safe.address), right=n.read(hook, "balanceOf(address,uint256)", safe.address, 1)[0],
                    safeNonce=safe.nonce(), phase=n.read(hook, "phase(uint256)", 1)[0], writer=bal(writer),
                    hookSlot0=slot(hook_id)[:2], twinSlot0=slot(twin_id)[:2], hookLiq=liq(hook_id), twinLiq=liq(twin_id),
                    pm=bal(PM), hookBal=bal(hook))

    s0 = state()
    decision = dict(localTimestamp=n.timestamp + 1, wantStock=want, inventoryInRange=inventory, topUpStock=rem,
                    hookQuote=dict(claimNow=q_hook[1], baseNow=q_hook[2], strikeForAll=q_hook[3]),
                    lensSplit=dict(zip(("baseBought", "claim", "strike", "quoteDue", "quoteReceived", "minClaim", "maxStrike"), split_q)),
                    lensCash=dict(zip(("baseBought", "claim", "strike", "quoteDue", "quoteReceived", "minClaim", "maxStrike"), cash_q)),
                    v4QuoterTopUp=dict(amountIn=rem_quote, gasEstimate=rem_quote_gas),
                    v4QuoterAllSpot=dict(amountIn=all_quote, gasEstimate=all_quote_gas),
                    markUSDG=str(round(price_usdg(slot(twin_id)[0], base_is_c0), 6)), stateBefore=s0)

    def transfers(rc):
        moves = []
        for l in rc["logs"]:
            if l["address"].lower() in (base, USDG) and l["topics"][0] == TRANSFER and len(l["topics"]) == 3:
                moves.append((l["address"].lower(), "0x" + l["topics"][1][-40:], "0x" + l["topics"][2][-40:], int(l["data"], 16)))
        return moves

    def conservation(before, after, moves):
        names = {a.lower(): k for k, a in parties.items()}
        res = {}
        for i, tok in enumerate((base, USDG)):
            deltas = {k: after[k][i] - before[k][i] for k in parties}
            net = {k: 0 for k in parties}
            outside = []
            for t, f, to, v in moves:
                if t != tok:
                    continue
                for addr, sgn in ((f, -1), (to, 1)):
                    if addr in names:
                        net[names[addr]] += sgn * v
                    elif addr != d.ZERO:
                        outside.append(addr)
            res["stock" if i == 0 else "USDG"] = dict(sumOfDeltas=sum(deltas.values()),
                                                      nonzeroDeltas={k: v for k, v in deltas.items() if v},
                                                      deltasMatchTransferLogs=all(deltas[k] == net[k] for k in parties),
                                                      addressesOutsideParties=sorted(set(outside)))
            d.check(sum(deltas.values()) == 0 and not outside and all(deltas[k] == net[k] for k in parties),
                    f"Token conservation fails for {tok}")
        return res

    mark_dec = price_usdg(slot(hook_id)[0], base_is_c0)
    study["decision"] = dict(markUSDG=str(round(mark_dec, 6)), strikeEdgeTick=near, markTick=signed(slot(hook_id)[1]),
                             strikePerTokenUSDG=str(round(Decimal(split_q[2]) * 10**12 / inventory, 6)),
                             markAboveStrike=above_strike,
                             branch="exercise range remainder + floor, top up on the twin" if above_strike
                             else "no exercise: buy want on the twin, right lapses at expiry")
    if not above_strike:
        return lapse_branch(locals())

    # (1) Failing cases: one atom too tight. The whole Safe transaction reverts (GS013).
    failing = {}
    for name, calls in (("routerMaxOneAtomBelowQuote", [(hook, split_call), (UR, router(rem, rem_quote - 1, deadline))]),
                        ("exerciseMaxStrikeOneAtomBelow", [(hook, d.calldata(
                            "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)", 1, inventory, inventory,
                            split_q[5], split_q[2] - 1, "0x")), (UR, router(rem, rem_quote, deadline))]),
                        ("exerciseMinBaseOneAtomAbove", [(hook, d.calldata(
                            "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)", 1, inventory, inventory + 1,
                            split_q[5], split_q[6], "0x")), (UR, router(rem, rem_quote, deadline))])):
        n.revert(parent)
        parent = n.snapshot()
        owner_wei = int(n.rpc("eth_getBalance", owner, "latest"), 16)
        rc = safe.batch(f"{symbol}.fail.{name}", calls, expected_status=0)
        gas = int(rc["gasUsed"], 16)
        unchanged = state() == s0
        d.check(unchanged and rc["logs"] == [], f"Failing case {name} changed state")
        failing[name] = dict(status=0, gasUsed=gas, logs=len(rc["logs"]), stateUnchanged=unchanged,
                             ownerGasPaidWei=owner_wei - int(n.rpc("eth_getBalance", owner, "latest"), 16))
    n.revert(parent)
    parent = n.snapshot()

    # (2) Control: cash claim only + all-spot Universal Router buy, in one Safe transaction, from the same parent.
    life_mid = all_bal()
    rc = safe.batch(f"{symbol}.safe.cashThenSpot", [(hook, cash_call), (UR, router(want, all_quote, deadline))])
    s_cash = state()
    cash_moves = transfers(rc)
    cash = dict(transaction=n.receipts[f"{symbol}.safe.cashThenSpot"], safeBefore=s0["safe"], safeAfter=s_cash["safe"],
                stockReceived=s_cash["safe"][0] - s0["safe"][0], netUSDGPaid=s0["safe"][1] - s_cash["safe"][1],
                claim=cash_q[1], spotPaidUSDG=all_quote, right=s_cash["right"],
                conservation=conservation(life_mid, all_bal(), cash_moves))
    d.check(cash["stockReceived"] == want and cash["netUSDGPaid"] == all_quote - cash_q[1] and s_cash["right"] == 0,
            "Cash+spot amounts differ from the quotes")
    n.revert(parent)
    parent = n.snapshot()

    # (3) Plain LP withdraws from the twin at the same closing mark.
    pb = bal(plain_lp)
    position(f"{symbol}.plain.withdraw", plain_lp, twin, lo, hi, -lot_liquidity)
    plain_out = [a - b for a, b in zip(bal(plain_lp), pb)]
    n.revert(parent)
    parent = n.snapshot()
    d.check(state() == s0, "Parent not restored")

    # (4) Focal: exercise for the remaining inventory + top-up on the ordinary twin, ONE Safe transaction.
    focal_before = all_bal()
    rc = safe.batch(f"{symbol}.safe.exerciseAndTopUp", [(hook, split_call), (UR, router(rem, rem_quote, deadline))])
    focal_after = all_bal()
    s_f = state()
    (ex,) = [l for l in rc["logs"] if l["address"].lower() == hook and l["topics"][0] == EXERCISED]
    bought, strike, claim, close_sqrt = d.words(ex["data"])
    swaps_in_tx = [l for l in rc["logs"] if l["address"].lower() == PM and l["topics"][0] == SWAP_TOPIC]
    d.check(len(swaps_in_tx) == 1 and swaps_in_tx[0]["topics"][1] == twin_id, "Expected one swap on the twin")
    a0, a1 = (signed(x) for x in d.words(swaps_in_tx[0]["data"])[:2])
    spot_in, spot_out = (-a0, a1) if buy_zero_for_one else (-a1, a0)
    d.check([bought, claim, strike] == split_q[:3] and spot_in == rem_quote and spot_out == rem, "Quote vs execution differs")
    d.check(s_f["safe"] == [s0["safe"][0] + want, s0["safe"][1] - (strike - claim) - rem_quote] and s_f["right"] == 0,
            "Focal Safe balances differ")
    focal = dict(transaction=n.receipts[f"{symbol}.safe.exerciseAndTopUp"], parentBlockHash=parent[2],
                 safeBefore=s0["safe"], safeAfter=s_f["safe"], rightAfter=s_f["right"],
                 exercise=dict(lensQuoted=dict(baseBought=split_q[0], claim=split_q[1], strike=split_q[2]),
                               executed=dict(baseBought=bought, claim=claim, strike=strike, closeSqrtPriceX96=close_sqrt)),
                 topUp=dict(v4QuoterAmountIn=rem_quote, executedAmountIn=spot_in, amountOut=spot_out, pool=twin_id),
                 netUSDGPaid=s0["safe"][1] - s_f["safe"][1], stockReceived=s_f["safe"][0] - s0["safe"][0],
                 conservation=conservation(focal_before, focal_after, transfers(rc)))

    # Writer redemption on the focal branch.
    r_focal = receipt()
    port["focal"] = dict(
        quoteEqualsExecution=[bought, claim, strike] == split_q[:3], topUpQuoteEqualsExecution=spot_in == rem_quote,
        split=dict(rangeBase=bought - escrow_dec, floorBase=escrow_dec, spotBase=spot_out, total=bought + spot_out,
                   strikeTotal=strike, strikeRangePartLensQuote=range_only_q[2],
                   strikeFloorPart=strike - range_only_q[2], claim=claim, spotUSDGIn=spot_in),
        lensReceiptAfterFocal=r_focal)
    d.check(r_focal["escrow"] == 0 and r_focal["baseBought"] == bought and r_focal["strikePaid"] == strike
            and r_focal["claimFunded"] == claim, "Lens receipt after the focal exercise differs")
    wb = bal(writer)
    n.send(f"{symbol}.writer.redeem", writer, hook, "redeem(uint256)", 1)
    writer_out = [a - b for a, b in zip(bal(writer), wb)]
    d.check(writer_out == [plain_out[0] + floor_in - bought, plain_out[1] + premium + strike - claim],
            "Writer identity fails")
    mark = price_usdg(close_sqrt, base_is_c0)
    # With a floor the writer also put in floor_in stock: the plain LP is credited with holding that stock
    # (valued at the same mark). At floorBps 0 this is exactly the committed (writer - plain) value.
    writer_vs_plain = (Decimal(writer_out[0] - plain_out[0] - floor_in) / 10**18 * mark
                       + Decimal(writer_out[1] - plain_out[1]) / 10**6)
    port["writer"] = dict(identity="writer = (plain stock + floorIn - bought, plain USDG + premium + strike - claim)",
                          floorIn=floor_in, writerPaidIn=writer_in, plainPaidIn=plain_in,
                          comparisonBasis="writer redemption vs plain LP withdrawal + floorIn stock held in the wallet, "
                                          "valued at the closing mark", lensReceiptAfterRedeem=receipt())
    writer = dict(writerRedeemedStockUSDG=writer_out, plainWithdrewStockUSDG=plain_out, closingMarkUSDG=str(round(mark, 6)),
                  identity=("writer = (plain stock - bought, plain USDG + premium + strike - claim)" if not floor_in else
                            "writer = (plain stock + floorIn - bought, plain USDG + premium + strike - claim)"),
                  identityHolds=True,
                  writerMinusPlainAtMarkUSDG=str(round(writer_vs_plain, 6)),
                  decomposition=dict(premiumUSDG=premium, strikeUSDG=strike, claimUSDG=claim, stockSold=bought,
                                     stockSoldValueAtMarkUSDG=str(round(Decimal(bought) / 10**18 * mark, 6))))

    # Lifecycle conservation, from after funding to the end of the focal branch (local Transfer logs).
    life_end = all_bal()
    end_block = int(n.rpc("eth_blockNumber"), 16)
    logs = n.rpc("eth_getLogs", dict(fromBlock=hex(life_block + 1), toBlock=hex(end_block), address=[base, USDG],
                                     topics=[TRANSFER]))
    moves = [(l["address"].lower(), "0x" + l["topics"][1][-40:], "0x" + l["topics"][2][-40:], int(l["data"], 16)) for l in logs]
    life = conservation(life_start, life_end, moves)
    life["blocks"] = [life_block + 1, end_block]
    life["transferLogs"] = len(logs)

    saving = cash["netUSDGPaid"] - focal["netUSDGPaid"]
    gas_saving = cash["transaction"]["gasUsed"] - focal["transaction"]["gasUsed"]
    out["routerEncoding"] = ("Universal Router 2.1.2 V4_SWAP (0x10) with actions SWAP_EXACT_OUT_SINGLE (0x08), SETTLE_ALL "
                             "(0x0c), TAKE_ALL (0x0f); ExactOutputSingleParams = (PoolKey, bool, uint128 amountOut, uint128 "
                             "amountInMaximum, uint256 (set to 0), bytes hookData). Found empirically: the 5-field layout reverts.")
    out.update(decision=decision, failing=failing, cashClaimPlusAllSpot=cash, focal=focal, writerVsPlainLP=writer,
               lifecycleConservation=life, port=port,
               holderComparison=dict(focalNetUSDG=focal["netUSDGPaid"], cashPlusSpotNetUSDG=cash["netUSDGPaid"],
                                     focalSavesUSDG=saving, focalSavesUSDGHuman=str(Decimal(saving) / 10**6),
                                     focalGas=focal["transaction"]["gasUsed"], cashPlusSpotGas=cash["transaction"]["gasUsed"],
                                     gasSaved=gas_saving, premiumPaidEarlierUSDG=premium,
                                     focalPlusPremiumVsAllSpotAtDecisionUSDG=str(Decimal(all_quote - focal["netUSDGPaid"] - premium) / 10**6)))
    out["reserveStudy"] = study
    study["cell"] = cell_summary(out, premium, saving, writer_vs_plain, focal["transaction"],
                                 quoteEqualsExecution=[bought, claim, strike] == split_q[:3] and spot_in == rem_quote,
                                 conservation=dict(focal=focal["conservation"], alternative=cash["conservation"], lifecycle=life))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True, help="new directory for the evidence JSON files")
    ap.add_argument("--tokens", default="NVDA,SPCX")
    ap.add_argument("--path", choices=("up", "down"), required=True, help="price path rule of path.py")
    ap.add_argument("--reserve-bps", type=int, required=True, help="reserveBps passed to openSeries (hook bounds 10..200)")
    ap.add_argument("--floor-bps", type=int, default=2500, help="the hook's floorBps (default 2500)")
    ap.add_argument("--two-bids", action="store_true", help="the Safe bids 600 s into the auction; a second account "
                    "bids at the committed bid time and must revert")
    args = ap.parse_args()
    d.check(not args.out.exists(), "--out must be a new directory")
    d.check(0 <= args.floor_bps <= 10_000, "--floor-bps must be 0..10000")
    global FLOOR_BPS, RESERVE_BPS, PATH_KIND, TWO_BIDS, BIDDER_B
    FLOOR_BPS, RESERVE_BPS, PATH_KIND, TWO_BIDS = args.floor_bps, args.reserve_bps, args.path, args.two_bids
    build()
    archive = F.Archive()
    pin = P.pin()
    results = {}
    with F.fork(pin["block"], seed=SEED) as n:
        head = n.rpc("eth_getBlockByNumber", "latest", False)
        d.check(int(head["number"], 16) == pin["block"] and int(head["timestamp"], 16) == pin["ts"], "Fork not at the pin")
        n.timestamp = pin["ts"]
        n.gas_price = GAS_PRICE
        accounts = [a.lower() for a in n.rpc("eth_accounts")]
        actors = accounts[:5]
        BIDDER_B = accounts[5]
        official = {k: dict(address=a, runtimeBytes=len(n.rpc("eth_getCode", a, "latest")) // 2 - 1,
                            codeKeccak=d.cast("keccak", n.rpc("eth_getCode", a, "latest"))) for k, a in OFFICIAL.items()}
        d.check(all(v["runtimeBytes"] > 0 for v in official.values()), "Missing official contract on the fork")
        for a in (STATE, QUOTER, UR):
            d.check(n.read(a, "poolManager()")[0] == int(PM, 16), "Periphery is not wired to the official PoolManager")
        fork_info = dict(sourceChainId=4663, forkBlock=pin["block"], forkBlockHash=head["hash"], forkTimestamp=pin["ts"],
                         localChainId=F.LOCAL_CHAIN_ID, anvilPort=F.ANVIL_PORT, accountsMnemonicSeed=SEED,
                         gasPriceWei=GAS_PRICE, officialContracts=official, actors=dict(zip(
                             ("admin", "writer", "plainLP", "trader", "safeOwner"), actors)),
                         cell=dict(path=PATH_KIND, reserveBps=RESERVE_BPS, floorBps=FLOOR_BPS, twoBids=TWO_BIDS,
                                   bidderB=BIDDER_B if TWO_BIDS else None))
        for sym in args.tokens.split(","):
            n.receipts = {}
            res = lifecycle(n, archive, sym, actors)
            res["receipts"] = n.receipts
            results[sym] = res
    args.out.mkdir(parents=True)
    (args.out / "fork.json").write_text(json.dumps(fork_info, indent=2) + "\n")
    for sym, res in results.items():
        (args.out / f"{sym}.json").write_text(json.dumps(res, indent=2) + "\n")
    for sym, r in results.items():
        c, st = r["reserveStudy"]["cell"], r["reserveStudy"]
        print(f"{sym} {PATH_KIND} reserve {RESERVE_BPS} bp floor {FLOOR_BPS}: h{r['pricePath']['startHour']}->"
              f"h{r['pricePath']['peakHour']} ${r['pricePath']['startPriceUSDG']}->${r['pricePath']['peakPriceUSDG']}; "
              f"{st['decision']['branch']}")
        print(f"  premium {c['premiumUSDG']} ({c['premiumBpsOfRangeNotional']} bp); holder vs alternative "
              f"{c['holderNetVsAlternativeUSDG']}, after premium {c['holderNetAfterOwnPremiumUSDG']}; writer - comparator "
              f"{c['writerMinusComparatorUSDG']}; quote==exec {c['quoteEqualsExecution']}; conservation {c['conservationHolds']}; "
              f"focal {c['focalTx']} gas {c['focalGas']}")
        if TWO_BIDS:
            t = st["twoBids"]
            print(f"  two bids: A paid {usdg(t['bidderA']['premiumPaid'])} at +{EARLY_BID_AFTER_START}s; B status "
                  f"{t['bidderB']['tx']['status']} gas {t['bidderB']['tx']['gasUsed']}; last-second quote {usdg(t['reserveQuoteAtLastSecond'])}")
    print(f"Evidence: {args.out.name}")


if __name__ == "__main__":
    main()
