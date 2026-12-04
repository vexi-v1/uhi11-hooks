#!/usr/bin/env python3
"""Recompute the floor-btc claims from the raw capture (capture.py) and an Ethereum archive node.

  CHAINSTACK_RPC_1=<archive endpoint> FOUNDRY_OUT=<capture's forge out> \
    python3 research/floor-btc/check/verify.py --raw <capture file> --evidence <run dir> --data <data_check json> \
      --out <new json file>

Everything is decoded here from raw receipts, raw logs, call traces and balanceOf reads; the run's JSON is only
compared at the end. Each check is recorded as true / false with the numbers behind it.
"""
import argparse
from fractions import Fraction
import json
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import chainio as C  # noqa: E402

PM = "0x000000000004444c5dc75cb358380d2e3de08a90"
WBTC = "0x2260fac5e5542a773aa44fbcfedf7c193bc2c599"
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
STATE = "0x7ffe42c4a5deea5b0fec41c94c136cf115597227"
DEPLOYER = "0x4e59b44847b379578588920ca78fbf26c0b4956c"
FORK_BLOCK = 26_294_679
T20 = C.keccak_text("Transfer(address,address,uint256)")
T6909 = C.keccak_text("Transfer(address,address,address,uint256,uint256)")
EXERCISED = C.keccak_text("Exercised(uint256,address,uint256,uint256,uint256,uint160)")
FLOOR = C.keccak_text("FloorSettled(uint256,uint256,uint256)")
CLAIMPAID = C.keccak_text("ClaimPaid(uint256,address,uint256)")
KNOCKED = C.keccak_text("KnockedOut(uint256,uint256,uint160)")
SOLD = C.keccak_text("Sold(uint256,address,address,uint256,uint256,uint256)")
V4SWAP = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"
EXEC_OK = C.keccak_text("ExecutionSuccess(bytes32,uint256)")
EX_SEL = C.selector("exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)")
SAFE_SEL = C.selector("execTransaction(address,uint256,bytes,uint8,uint256,uint256,uint256,address,address,bytes)")
CHECKS = {}


def check(name, ok, **info):
    CHECKS[name] = dict(ok=bool(ok), **info)
    return ok


def find(raw, suffix):
    (t,) = [t for t in raw["txs"] if t["label"] and t["label"].endswith(suffix)]
    return t


def safe_inner(tx):
    """Decode execTransaction(to, value, data, operation, ...) from the Safe tx input."""
    inp = tx["tx"]["input"]
    assert inp[:10] == SAFE_SEL
    b = bytes.fromhex(inp[10:])
    w = lambda i: int.from_bytes(b[32 * i:32 * i + 32], "big")
    to, value, off, op, safe_gas, base_gas, gas_price = "0x%040x" % w(0), w(1), w(2), w(3), w(4), w(5), w(6)
    ln = int.from_bytes(b[off:off + 32], "big")
    return dict(to=to, value=value, data="0x" + b[off + 32:off + 32 + ln].hex(), operation=op, safeTxGas=safe_gas,
                baseGas=base_gas, gasPrice=gas_price)


def erc20_moves(rc):
    return [(lg["address"].lower(), C.topic_addr(lg["topics"][1]), C.topic_addr(lg["topics"][2]), int(lg["data"], 16))
            for lg in rc["logs"] if lg["address"].lower() in (WBTC, USDC) and lg["topics"][0] == T20 and len(lg["topics"]) == 3]


def pm6909(rc):
    out = []
    for lg in rc["logs"]:
        if lg["address"].lower() == PM and lg["topics"][0] == T6909:
            w = C.words(lg["data"])
            out.append(dict(frm=C.topic_addr(lg["topics"][1]), to=C.topic_addr(lg["topics"][2]),
                            token="0x%040x" % int(lg["topics"][3], 16), amount=w[1]))
    return out


def events(rc, addr, topic):
    return [lg for lg in rc["logs"] if lg["address"].lower() == addr and lg["topics"][0] == topic]


def conservation(t):
    """Per token: sum of balance deltas of touched addresses = 0, every delta = net of the tx's Transfer logs,
    no Transfer touches an address outside the touched set, supply unchanged."""
    b, a = t["before"], t["after"]
    res = {}
    moves = erc20_moves(t["receipt"])
    for i, tok in enumerate((WBTC, USDC)):
        deltas = {x: a["erc20"][x][i] - b["erc20"][x][i] for x in b["erc20"]}
        net = {x: 0 for x in deltas}
        outside = []
        for tk, f, to, v in moves:
            if tk != tok:
                continue
            for x, s in ((f, -1), (to, 1)):
                if x in net:
                    net[x] += s * v
                elif int(x, 16):
                    outside.append(x)
        res[tok] = dict(sum=sum(deltas.values()), matches=all(deltas[x] == net[x] for x in deltas), outside=outside,
                        supplySame=b["supply"][tok] == a["supply"][tok], nonzero={k: v for k, v in deltas.items() if v})
    ok = all(r["sum"] == 0 and r["matches"] and not r["outside"] and r["supplySame"] for r in res.values())
    return ok, res


def deepest_error(trace, path=()):
    best = None
    if trace.get("error"):
        best = (len(path), trace.get("to", "").lower(), trace.get("output", ""), trace.get("error"))
    for i, c in enumerate(trace.get("calls") or []):
        r = deepest_error(c, path + (i,))
        if r and (best is None or r[0] > best[0]):
            best = r
    return best


def gs_reason(out):
    if not out or not out.startswith("0x08c379a0"):
        return out
    b = bytes.fromhex(out[10:])
    ln = int.from_bytes(b[32:64], "big")
    return b[64:64 + ln].decode()


def usd(x):
    return str(round(float(x), 6))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True, type=Path)
    ap.add_argument("--evidence", required=True, type=Path)
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    raw = json.loads(a.raw.read_text())
    ev = json.loads((a.evidence / "WBTC.json").read_text())
    fork = json.loads((a.evidence / "fork.json").read_text())
    data = json.loads(a.data.read_text())
    A_ = C.Archive()
    hooks = {k: v["address"] for k, v in raw["hooks"].items()}
    HA, HB = hooks["A"], hooks["B"]
    safe = ev["contracts"] and ev["focal"]["transaction"]["sender"]  # Safe owner EOA; the Safe address comes from the tx

    # ---- 0. no state edits other than ERC-20 funding --------------------------------------------------------------
    methods = {w["method"] for w in raw["anvilWrites"]}
    check("onlyAnvilDealERC20", methods == {"anvil_dealERC20"} and not any(
        m in raw["rpcMethods"] for m in ("anvil_setStorageAt", "anvil_setCode", "anvil_impersonateAccount", "hardhat_setStorageAt")),
        writes=len(raw["anvilWrites"]), methods=sorted(raw["rpcMethods"]))
    check("oneTxPerBlockAndLocalChain", all(t["txCountInBlock"] == 1 for t in raw["txs"]) and all(
        int(t["tx"].get("chainId", "0x7a69"), 16) == 31337 for t in raw["txs"]), txs=len(raw["txs"]))

    # ---- 1. fork header and official code vs the archive -----------------------------------------------------------
    hdr = A_.rpc("eth_getBlockByNumber", hex(FORK_BLOCK), False)
    nxt = A_.rpc("eth_getBlockByNumber", hex(FORK_BLOCK + 1), False)
    check("forkHeaderMatchesArchive", raw["forkHeader"]["hash"] == hdr["hash"] and raw["forkHead"] == FORK_BLOCK,
          forkBlock=FORK_BLOCK, ts=int(hdr["timestamp"], 16), nextTs=int(nxt["timestamp"], 16),
          lastBeforeMidnight=int(hdr["timestamp"], 16) < 1793232000 <= int(nxt["timestamp"], 16))
    code = {}
    for k, local_code in raw["officialCode"].items():
        addr = {"PoolManager": PM, "StateView": STATE, "USDC": USDC, "WBTC": WBTC}.get(k) or \
               fork["officialContracts"][k]["address"]
        arch = A_.rpc("eth_getCode", addr, hex(FORK_BLOCK))
        code[k] = dict(address=addr, bytes=len(arch) // 2 - 1, keccak=C.keccak_hex(arch), equalLocal=arch == local_code,
                       equalRunJson=fork["officialContracts"][k]["codeKeccak"] == C.keccak_hex(arch))
    sv_pm = "0x%040x" % C.words(A_.call(STATE, C.selector("poolManager()"), FORK_BLOCK))[0]
    usdc_impl = A_.rpc("eth_getStorageAt", USDC, "0x7050c9e0f4ca769c69bd3a8ef740bc37934f8e2c036e5a723fd8ee048ed3f8c3",
                       hex(FORK_BLOCK))
    meta = {}
    for name, t in (("WBTC", WBTC), ("USDC", USDC)):
        meta[name] = dict(decimals=C.words(A_.call(t, C.selector("decimals()"), FORK_BLOCK))[0])
    check("officialCodeOnFork", all(v["equalLocal"] and v["equalRunJson"] and v["bytes"] > 0 for v in code.values())
          and sv_pm == PM and meta["WBTC"]["decimals"] == 8 and meta["USDC"]["decimals"] == 6,
          code=code, stateViewPoolManager=sv_pm, usdcImplementation="0x" + usdc_impl[-40:], decimals=meta)

    # ---- 2. hooks: CREATE2, suffix, flags, runtime vs artifact -----------------------------------------------------
    art = json.loads((Path(os.environ["FOUNDRY_OUT"]) / "RangeCallHook.sol" / "RangeCallHook.json").read_text())
    exp = bytes.fromhex(art["deployedBytecode"]["object"][2:])
    imm = [(int(r["start"]), int(r["length"])) for refs in art["deployedBytecode"]["immutableReferences"].values() for r in refs]
    hk = {}
    for tag in ("A", "B"):
        h = raw["hooks"][tag]
        dep = find(raw, f".deploy.hook{tag}")
        inp = bytes.fromhex(dep["tx"]["input"][2:])
        salt, init = inp[:32], inp[32:]
        ih = bytes.fromhex(C.keccak_hex("0x" + init.hex())[2:])
        addr = "0x" + C.keccak_hex("0x" + (b"\xff" + bytes.fromhex(DEPLOYER[2:]) + salt + ih).hex())[-40:]
        rt = bytearray(bytes.fromhex(h["runtime"][2:]))
        ref = bytearray(exp)
        for s, ln in imm:
            rt[s:s + ln] = ref[s:s + ln]
        ctor_tail = C.words("0x" + init[-10 * 32:].hex())
        hk[tag] = dict(address=h["address"], create2Address=addr, to=dep["tx"]["to"].lower(), flags=hex(int(h["address"], 16) & 0x3FFF),
                       runtimeBytes=len(h["runtime"]) // 2 - 1, runtimeEqualsArtifactOutsideImmutables=rt == ref,
                       floorBpsRead=h["floorBps"], ctorFloorBps=ctor_tail[-1], ctorPoolManager="0x%040x" % ctor_tail[0],
                       ctorFee=ctor_tail[3], ctorSpacing=ctor_tail[4], ctorSqrt=ctor_tail[5], immutableRanges=len(imm))
    check("hooks", all(v["address"] == v["create2Address"] and v["to"] == DEPLOYER and v["flags"] == "0x2040"
                       and v["address"].endswith("2040") and v["runtimeEqualsArtifactOutsideImmutables"]
                       and v["ctorPoolManager"] == PM for v in hk.values())
          and hk["A"]["floorBpsRead"] == hk["A"]["ctorFloorBps"] == 2500 and hk["B"]["floorBpsRead"] == hk["B"]["ctorFloorBps"] == 0
          and hk["A"]["runtimeBytes"] == hk["B"]["runtimeBytes"], hooks=hk,
          flagMeaning="0x2040 = beforeInitialize (1<<13) | afterSwap (1<<6)")

    # ---- 3. deposits, escrow, premiums --------------------------------------------------------------------------
    dA, dB, dP = find(raw, ".writerA.deposit"), find(raw, ".writerB.deposit"), find(raw, ".plain.deposit")
    wa, wb, pl = (t["tx"]["from"].lower() for t in (dA, dB, dP))
    paid = lambda t, who: [t["before"]["erc20"][who][i] - t["after"]["erc20"][who][i] for i in (0, 1)]
    pA, pB, pP = paid(dA, wa), paid(dB, wb), paid(dP, pl)
    rng = pP[0]
    floor = -((-rng * 2500) // 10_000)
    escrow_claims = dA["after"]["pm6909"][HA][0] - dA["before"]["pm6909"][HA][0]
    check("depositsAndEscrow", pB == pP and pA == [rng + floor, 0] and escrow_claims == floor and rng * 2500 % 10_000 == 0,
          rangeBase=rng, floor=floor, writerAPaid=pA, writerBPaid=pB, plainPaid=pP, hookAClaimsMinted=escrow_claims)
    bids = find(raw, ".safe.bids")
    sold = {h: C.words(lg["data"]) for h in (HA, HB) for lg in events(bids["receipt"], h, SOLD)}
    SAFE = bids["tx"]["to"].lower()
    prem = {k: sold[h][0] for k, h in (("A", HA), ("B", HB))}
    usdc_spent = bids["before"]["erc20"][SAFE][1] - bids["after"]["erc20"][SAFE][1]
    check("bids", usdc_spent == prem["A"] + prem["B"] and sold[HA][1] == sold[HB][1] == rng - 1,
          premiumA=prem["A"], premiumB=prem["B"], lotBase0=sold[HA][1], notional=sold[HA][2],
          bpsA=float(Fraction(prem["A"] * 10000, sold[HA][2])), bpsB=float(Fraction(prem["B"] * 10000, sold[HB][2])),
          gas=int(bids["receipt"]["gasUsed"], 16), hash=bids["hash"], localTs=bids["timestamp"])

    # ---- 4. the path: every replay swap lands on the real mark; no KnockedOut except in the CONSTRUCTED sweep -------
    term_marks = {m["kind"]: m for m in json.loads((HERE.parent / "results" / "term.json").read_text())["marks"]}
    path = [t for t in raw["txs"] if t["label"] and ".path." in t["label"]]
    bad, kos, maxtick = [], [], -10**9
    for t in path:
        kind = t["label"].split(".")[3]
        (sw,) = [C.words(lg["data"]) for lg in events(t["receipt"], PM, V4SWAP)]
        tick = C.s256(sw[4])
        maxtick = max(maxtick, tick)
        if sw[2] != int(term_marks[kind]["sqrtPriceX96"]) or tick != term_marks[kind]["tick"]:
            bad.append(kind)
        kos += [t["label"] for lg in t["receipt"]["logs"] if lg["topics"][0] == KNOCKED]
    sweep = [t for t in raw["txs"] if t["label"] and ".CONSTRUCTED.sweep." in t["label"]]
    sweep_ko = {t["label"]: [C.words(lg["data"]) for lg in t["receipt"]["logs"] if lg["topics"][0] == KNOCKED] for t in sweep}
    sweep_tick = [C.s256(C.words(lg["data"])[4]) for t in sweep for lg in events(t["receipt"], PM, V4SWAP)]
    dec_block = max(t["block"] for t in path if ".decision." in t["label"])
    check("pathReal", not bad and not kos and maxtick < 67190 and len(path) == 66,
          replaySwaps=len(path), perPool=len(path) // 3, maxReplayTick=maxtick, strikeTick=67190, capTick=67680,
          markMismatch=bad, knockOutsOnRealPath=kos)
    check("knockOutIsConstructed", set(sweep_tick) == {67690} and [len(v) for v in sweep_ko.values()] == [1, 1, 0]
          and all(t["block"] == dec_block + 1 + i for i, t in enumerate(sweep)),
          sweepTicks=sweep_tick, knockOutsPerSweepTx={k.split(".")[-1]: len(v) for k, v in sweep_ko.items()},
          claimFunded=[v[0][0] for v in sweep_ko.values() if v], sweepGas=[int(t["receipt"]["gasUsed"], 16) for t in sweep],
          sweepUSDC=usd(C.usdc_per_btc(C.sqrt_at(67690))), sweepHashA=sweep[0]["hash"],
          note="sweep blocks follow the real decision replay directly; tick 67690 = cap 67680 + 10")

    # ---- 5. REAL live exercise at the decision mark ----------------------------------------------------------------
    dec_sqrt = int(term_marks["decision"]["sqrtPriceX96"])
    mark = C.usdc_per_btc(dec_sqrt)
    live = {}
    for tag, h in (("A", HA), ("B", HB)):
        t = find(raw, f".REAL.liveExercise.hook{tag}")
        inner = safe_inner(t)
        (ex,) = [C.words(lg["data"]) for lg in events(t["receipt"], h, EXERCISED)]
        ok, cons = conservation(t)
        dW = t["after"]["erc20"][SAFE][0] - t["before"]["erc20"][SAFE][0]
        dU = t["after"]["erc20"][SAFE][1] - t["before"]["erc20"][SAFE][1]
        live[tag] = dict(hash=t["hash"], gas=int(t["receipt"]["gasUsed"], 16), innerTo=inner["to"], baseBought=ex[0], strike=ex[1],
                         claim=ex[2], sqrtAtExercise=ex[3], safeWBTC=dW, safeUSDC=dU, conservation=ok,
                         value=Fraction(dW, 10**8) * mark + Fraction(dU, 10**6), parent=t["parentHash"],
                         calldataMaxStrike=C.words("0x" + inner["data"][10:])[4])
    check("liveExerciseReal", live["A"]["baseBought"] == live["B"]["baseBought"] + floor and live["A"]["parent"] == live["B"]["parent"]
          and live["A"]["sqrtAtExercise"] == live["B"]["sqrtAtExercise"] == dec_sqrt and live["A"]["conservation"] and live["B"]["conservation"]
          and all(v["safeWBTC"] == v["baseBought"] and v["safeUSDC"] == v["claim"] - v["strike"] and v["innerTo"] == h
                  for v, h in ((live["A"], HA), (live["B"], HB))),
          markUSDC=usd(mark), A={k: (usd(v) if isinstance(v, Fraction) else v) for k, v in live["A"].items()},
          B={k: (usd(v) if isinstance(v, Fraction) else v) for k, v in live["B"].items()},
          AminusB=usd(live["A"]["value"] - live["B"]["value"]),
          strikeABreakdown=dict(rangeStrike=C.mul_div_up(C.mul_div_up(live["B"]["baseBought"], C.sqrt_at(67190), C.Q96), C.sqrt_at(67190), C.Q96)))

    # ---- 6. REAL lapse: writer vs plain LP at the decision mark -----------------------------------------------------
    def payouts(prefix):
        r = {}
        for who, lab in ((wa, "writerA.redeem"), (wb, "writerB.redeem"), (pl, "plainLP.withdraw")):
            t = find(raw, f"{prefix}.{lab}")
            r[lab.split(".")[0]] = [t["after"]["erc20"][who][i] - t["before"]["erc20"][who][i] for i in (0, 1)]
            r[lab.split(".")[0] + "Cons"] = conservation(t)[0]
        return r
    val = lambda v, m: Fraction(v[0], 10**8) * m + Fraction(v[1], 10**6)
    lp = payouts(".realLapse")
    netA, netB, netP = ([lp[k][i] - p[i] for i in (0, 1)] for k, p in (("writerA", pA), ("writerB", pB), ("plainLP", pP)))
    check("realLapse", val(netA, mark) - val(netP, mark) == Fraction(prem["A"], 10**6)
          and val(netB, mark) - val(netP, mark) == Fraction(prem["B"], 10**6) and lp["writerACons"] and lp["writerBCons"] and lp["plainLPCons"],
          received=dict(A=lp["writerA"], B=lp["writerB"], plain=lp["plainLP"]),
          AminusPlainPlusFloor=usd(val(netA, mark) - val(netP, mark)), BminusPlain=usd(val(netB, mark) - val(netP, mark)))

    # ---- 7. CONSTRUCTED decision branches ------------------------------------------------------------------------
    cmark = C.usdc_per_btc(C.sqrt_at(67690))
    focal = find(raw, ".focal.exerciseFloorAfterKnockOut")
    fail = find(raw, ".fail.maxStrikeOneAtomLow")
    pend = find(raw, ".fail.redeemWhileFloorPending")
    ctrl = find(raw, ".control.claimTwinB")
    cla = find(raw, ".control.claimHookA")
    lapse = find(raw, ".lapse.writerA.redeem")
    parents = {t["label"].split(".")[-1]: t["parentHash"] for t in (focal, fail, pend, ctrl, cla, lapse)}
    fi = safe_inner(focal)
    args_ = C.words("0x" + fi["data"][10:])  # id, minBase, maxBase, minClaim, maxStrike, offset
    (ex,) = [C.words(lg["data"]) for lg in events(focal["receipt"], HA, EXERCISED)]
    fs = [C.words(lg["data"]) for lg in events(focal["receipt"], HA, FLOOR)]
    ok_f, cons_f = conservation(focal)
    mv = erc20_moves(focal["receipt"])
    claims_f = pm6909(focal["receipt"])
    sL = C.sqrt_at(67190)
    strike_re = C.mul_div_up(C.mul_div_up(floor, sL, C.Q96), sL, C.Q96)
    safe_ok = events(focal["receipt"], SAFE, EXEC_OK)
    check("focal", fi["data"][:10] == EX_SEL and fi["to"] == HA and args_[:3] == [1, floor, floor] and ex[0] == floor
          and fs == [[floor, 0]] and ok_f and len(safe_ok) == 1
          and focal["after"]["erc20"][SAFE][0] - focal["before"]["erc20"][SAFE][0] == floor
          and focal["after"]["erc20"][SAFE][1] - focal["before"]["erc20"][SAFE][1] == ex[2] - ex[1]
          and ex[1] == strike_re and args_[4] == ex[1] and args_[3] == ex[2]
          and focal["before"]["pm6909"][HA][0] == floor and focal["after"]["pm6909"][HA][0] == 0,
          hash=focal["hash"], gas=int(focal["receipt"]["gasUsed"], 16), baseBought=ex[0], strike=ex[1], claim=ex[2],
          strikeRederived=strike_re, calldataMinClaim=args_[3], calldataMaxStrike=args_[4],
          erc20=[(("WBTC" if t == WBTC else "USDC"), f, to, v) for t, f, to, v in mv], pm6909=claims_f,
          conservation=cons_f, floorSettled=fs, sqrtAtExercise=ex[3], sqrtIsSweep=ex[3] == C.sqrt_at(67690),
          naiveStrike=usd(Fraction(floor, 10**8) * C.usdc_per_btc(sL)), safeBefore=focal["before"]["erc20"][SAFE],
          safeAfter=focal["after"]["erc20"][SAFE], hookAClaims=[focal["before"]["pm6909"][HA], focal["after"]["pm6909"][HA]])
    # lens = execution: the lens wrote maxStrike and minClaim into the calldata; execution paid exactly maxStrike and
    # received exactly minClaim; and the same call with maxStrike - 1 reverts.
    fin = safe_inner(fail)
    fargs = C.words("0x" + fin["data"][10:])
    err = deepest_error(fail["callTrace"])
    check("failingMaxStrike", fail["receipt"]["status"] == "0x0" and fail["receipt"]["logs"] == []
          and fargs[:4] == args_[:4] and fargs[4] == args_[4] - 1 and fin["safeTxGas"] == 0 and fin["gasPrice"] == 0
          and err and err[1] == HA and err[2] == C.selector("StrikeAboveMax()")
          and gs_reason(fail["callTrace"].get("output")) == "GS013"
          and fail["before"]["erc20"] == fail["after"]["erc20"] and fail["before"]["pm6909"] == fail["after"]["pm6909"],
          hash=fail["hash"], gas=int(fail["receipt"]["gasUsed"], 16), innerRevert=err and err[2], innerTo=err and err[1],
          safeRevert=gs_reason(fail["callTrace"].get("output")), maxStrikeSent=fargs[4])
    perr = pend["callTrace"].get("output")
    check("failingRedeemPending", pend["receipt"]["status"] == "0x0" and pend["receipt"]["logs"] == []
          and perr == C.selector("FloorPending()") and pend["tx"]["to"].lower() == HA and pend["tx"]["from"].lower() == wa
          and pend["before"]["erc20"] == pend["after"]["erc20"],
          hash=pend["hash"], gas=int(pend["receipt"]["gasUsed"], 16), revert=perr,
          sameHashAsLapseRedeem=pend["hash"] == lapse["hash"])
    ok_c, cons_c = conservation(ctrl)
    cp = [C.words(lg["data"])[0] for lg in events(ctrl["receipt"], HB, CLAIMPAID)]
    dWc = ctrl["after"]["erc20"][SAFE][0] - ctrl["before"]["erc20"][SAFE][0]
    dUc = ctrl["after"]["erc20"][SAFE][1] - ctrl["before"]["erc20"][SAFE][1]
    check("controlClaimB", safe_inner(ctrl)["to"] == HB and cp == [ex[2]] and dWc == 0 and dUc == ex[2] and ok_c
          and not [m for m in erc20_moves(ctrl["receipt"]) if m[0] == WBTC],
          hash=ctrl["hash"], gas=int(ctrl["receipt"]["gasUsed"], 16), claimPaid=cp, safeWBTC=dWc, safeUSDC=dUc)
    fsa = [C.words(lg["data"]) for lg in events(cla["receipt"], HA, FLOOR)]
    check("claimOnA", fsa == [[0, floor]] and conservation(cla)[0]
          and cla["after"]["erc20"][SAFE][1] - cla["before"]["erc20"][SAFE][1] == ex[2], hash=cla["hash"], floorSettled=fsa)
    fsl = [C.words(lg["data"]) for lg in events(lapse["receipt"], HA, FLOOR)]
    check("lapseReleasesFloor", fsl == [[0, floor]] and conservation(lapse)[0], hash=lapse["hash"], floorSettled=fsl,
          writerAReceived=[lapse["after"]["erc20"][wa][i] - lapse["before"]["erc20"][wa][i] for i in (0, 1)])
    check("branchesShareParent", len(set(parents.values())) == 1, parents=parents)
    gain = val([floor, ex[2] - ex[1]], cmark) - val([0, dUc], cmark)
    check("holderVsCashOnly", True, markUSDC=usd(cmark), focalMinusControl=usd(gain),
          afterPremiums=usd(gain - Fraction(prem["A"] - prem["B"], 10**6)), premiumDiff=prem["A"] - prem["B"],
          formula=usd(Fraction(floor, 10**8) * cmark - Fraction(ex[1], 10**6)))
    cp_ = payouts(".CONSTRUCTED.expiry")
    nA, nB, nP = ([cp_[k][i] - p[i] for i in (0, 1)] for k, p in (("writerA", pA), ("writerB", pB), ("plainLP", pP)))
    check("writersVsPlainConstructed", cp_["writerA"][0] == cp_["writerB"][0]
          and cp_["writerA"][1] - cp_["writerB"][1] == prem["A"] - prem["B"] + ex[1]
          and cp_["writerACons"] and cp_["writerBCons"] and cp_["plainLPCons"],
          received=dict(A=cp_["writerA"], B=cp_["writerB"], plain=cp_["plainLP"]),
          AminusPlainPlusFloor=usd(val(nA, cmark) - val(nP, cmark)), BminusPlain=usd(val(nB, cmark) - val(nP, cmark)),
          AminusB=usd(val(nA, cmark) - val(nB, cmark)))

    # ---- 8. whole-lifecycle conservation from raw logs and balanceOf ------------------------------------------------
    ce = raw["chainEnd"]
    life = {}
    for i, tok in enumerate((WBTC, USDC)):
        net = {x: 0 for x in ce["balances"]}
        n_logs = 0
        for lg in ce["transferLogs"]:
            if lg["address"].lower() != tok:
                continue
            n_logs += 1
            f, to, v = C.topic_addr(lg["topics"][1]), C.topic_addr(lg["topics"][2]), int(lg["data"], 16)
            net[f] -= v
            net[to] += v
        deltas = {x: b["end"][i] - b["start"][i] for x, b in ce["balances"].items()}
        life[tok] = dict(logs=n_logs, sumDeltas=sum(deltas.values()), match=all(deltas[x] == net[x] for x in deltas),
                         supply=ce["supply"][tok], addresses=len(deltas))
    known = set(hooks.values()) | {PM, SAFE, ev["contracts"]["PoolSwapTest"], ev["contracts"]["PoolModifyLiquidityTest"]} | \
        {x.lower() for x in ce["actors"]}
    outside = sorted(set(ce["balances"]) - known)
    check("lifecycleConservation", all(v["sumDeltas"] == 0 and v["match"] and v["supply"][0] == v["supply"][1] for v in life.values())
          and not outside, blocks=[ce["startBlock"] + 1, ce["head"]], transferLogs=len(ce["transferLogs"]),
          perToken=life, outsideAddresses=outside)

    # ---- 9. compare with the run's own JSON -------------------------------------------------------------------------
    cmp = dict(
        focalHash=ev["focal"]["transaction"]["hash"] == focal["hash"],
        focalStrike=ev["focal"]["executed"]["strike"] == ex[1],
        controlHash=ev["controlClaimTwinB"]["transaction"]["hash"] == ctrl["hash"],
        failHash=ev["failing"]["maxStrikeOneAtomLow"]["transaction"]["hash"] == fail["hash"],
        lensQuote=[ev["decision"]["lensQuoteFocal"][k] for k in ("baseBought", "claimAmount", "strikePaid", "minClaim", "maxStrike")]
        == [ex[0], ex[2], ex[1], args_[3], args_[4]],
        liveA=ev["liveExercise"]["hookA"]["transaction"]["hash"] == live["A"]["hash"],
        liveAminusB=ev["liveExercise"]["hookAMinusTwinBAtMarkUSDC"] == CHECKS["liveExerciseReal"]["AminusB"],
        holder=ev["holderVsCashOnlyTwin"]["focalMinusControlAtMarkUSDC"] == CHECKS["holderVsCashOnly"]["focalMinusControl"],
        holderAfterPrem=ev["holderVsCashOnlyTwin"]["focalMinusControlAfterPremiumsUSDC"] == CHECKS["holderVsCashOnly"]["afterPremiums"],
        writerA=ev["writerVsPlainLP"]["writerAMinusPlainLPPlusHeldFloorAtMarkUSDC"] == CHECKS["writersVsPlainConstructed"]["AminusPlainPlusFloor"],
        writerB=ev["writerVsPlainLP"]["writerBMinusPlainLPAtMarkUSDC"] == CHECKS["writersVsPlainConstructed"]["BminusPlain"],
        realLapseA=ev["realNoExerciseExpiry"]["writerAMinusPlainLPPlusHeldFloorAtMarkUSDC"] == CHECKS["realLapse"]["AminusPlainPlusFloor"],
        knockOutLabel=ev["knockOut"]["pathKind"] == "CONSTRUCTED" and ev["pricePath"]["realKnockOut"] is False,
        lifecycleLogs=ev["lifecycleConservation"]["transferLogs"] == len(ce["transferLogs"]),
        hookA=ev["contracts"]["hookA"]["address"] == HA, hookB=ev["contracts"]["hookB"]["address"] == HB)
    check("runJsonAgrees", all(cmp.values()), fields=cmp)
    check("dataCheckAgrees", not data["ranking"]["mismatchesVsResults"] and not data["ranking"]["theirsNotFoundHere"]
          and data["winner"] == "0x99ac8ca7087fa4a2a1fb6357269965a2014abc35" and data["days"]["chosen"] == "2026-10-29"
          and not data["days"]["mismatchesVsResults"] and not data["marks"]["mismatchesVsTerm"] and data["marks"]["allFold"]
          and data["days"]["daysWithPostBidSwapBeyondCap"] == 0 and not data["marks"]["postBidBeyondCap"],
          winner=data["winner"], chosen=data["days"]["chosen"], beyondCapDays=data["days"]["daysWithSwapBeyondCap"],
          inRangeDays=data["days"]["daysWithSwapInRange"])

    if a.out.exists():
        raise SystemExit("--out must be new")
    res = dict(allOk=all(c["ok"] for c in CHECKS.values()), failed=[k for k, c in CHECKS.items() if not c["ok"]], checks=CHECKS)
    a.out.write_text(json.dumps(res, indent=2, default=str) + "\n")
    for k, c in CHECKS.items():
        print(("OK  " if c["ok"] else "FAIL"), k)
    print("allOk", res["allOk"])


if __name__ == "__main__":
    main()
