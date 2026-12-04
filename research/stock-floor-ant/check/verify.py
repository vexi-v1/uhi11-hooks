#!/usr/bin/env python3
"""Adversarial check of research/stock-floor-ant: recompute the headline from raw chain data.

  python3 -B research/stock-floor-ant/check/verify.py --rpc-var CHAINSTACK_RPC_4663 \
      --raw <capture.py raw dir> --scan research/stock-floor-ant/check/evidence/scan.json \
      --claimed research/stock-floor-ant/evidence/run1 --rerun research/stock-floor-ant/check/evidence/run3 \
      --out research/stock-floor-ant/check/evidence/verify.json

Inputs: the raw capture (receipts, traces, balances at parent and child blocks, written by capture.py over its own
client), scan.json (this folder's own archive scan of the real pool), read-only archive calls to 4663, and the
claimed evidence only for the numbers being checked. All arithmetic is here, in exact integers and fractions.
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
import chain as C  # noqa: E402

FOLDER = HERE.parent
Q96 = 2**96
# Official addresses. Uniswap: the deployments feed of developers.uniswap.org (records for chainId 4663, fetched
# 2026-12-04): PoolManager, StateView, UniswapV3Factory. Robinhood: docs.robinhood.com/chain/contracts (USDG) and the
# public asset registry api.robinhood.com/rhj/assets (ANT = "Anthropic, PBC Class A Common Stock", 18 decimals).
PM = "0x8366a39cc670b4001a1121b8f6a443a643e40951"
STATE = "0xf3334192d15450cdd385c8b70e03f9a6bd9e673b"
V3_FACTORY = "0x1f7d7550b1b028f7571e69a784071f0205fd2efa"
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
ANT = "0xbbb6c29bcc3a1028a2b54310df73f4f7a3bcb373"
NVDA = "0xd0601ce157db5bdc3162bbac2a2c8af5320d9eec"
POOL = "0x75ae79fd767a7cc410ab4eed13f8d3498e878d6a"
SAFE = dict(SafeL2="0x29fcb43b46531bca003ddc8fcb67ffe91900c762", SafeProxyFactory="0x4e1dcf7ad4e460cfd30791ccc4f9c8a4f820ec67",
            MultiSendCallOnly="0x9641d764fc13c8b624c04430c7356c1c7c8102e2")
TOK = [ANT, USDG]
IMPL = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"
BEACON = "0xa3f0ad74e5423aebfd80d3ef4346578335a9a72aeaee59ff6cb3582b35133d50"
PHASE = ["None", "Open", "Auction", "Void", "Live", "Lapsed", "Exercised", "KnockedOut", "Expired", "Unsold"]

T = {k: C.keccak_text(v) for k, v in dict(
    transfer="Transfer(address,address,uint256)",
    exercised="Exercised(uint256,address,uint256,uint256,uint256,uint160)",
    floor="FloorSettled(uint256,uint256,uint256)", knocked="KnockedOut(uint256,uint256,uint160)",
    claimPaid="ClaimPaid(uint256,address,uint256)", sold="Sold(uint256,address,address,uint256,uint256,uint256)",
    entered="RangeEntered(uint256,int24)",
    execOk="ExecutionSuccess(bytes32,uint256)", execFail="ExecutionFailure(bytes32,uint256)").items()}
SEL = {k: C.selector(v) for k, v in dict(
    exec="execTransaction(address,uint256,bytes,uint8,uint256,uint256,uint256,address,address,bytes)",
    exMin="exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)", claim="claim(uint256)",
    redeem="redeem(uint256)", bid="bid(uint256,uint256,address)", multiSend="multiSend(bytes)").items()}
ERR = {C.selector(e): e for e in ("StrikeAboveMax()", "FloorPending()", "AuctionVoid()", "TooCloseToStrike()")}

REPORT = dict(checks=[], mismatches=[], days={}, numbers={})


def check(name, ok, **detail):
    REPORT["checks"].append(dict(name=name, ok=bool(ok), **detail))
    if not ok:
        REPORT["mismatches"].append(dict(name=name, **detail))
        print("FAIL " + name + "  " + json.dumps(detail, default=str)[:500])


def a40(t):
    return "0x" + t[-40:]


def moves(rc):
    return [(lg["address"].lower(), a40(lg["topics"][1]), a40(lg["topics"][2]), int(lg["data"], 16)) for lg in rc["logs"]
            if lg["address"].lower() in TOK and lg["topics"][0] == T["transfer"] and len(lg["topics"]) == 3]


def ev(rc, emitter, topic):
    return [C.words(lg["data"]) for lg in rc["logs"] if lg["address"].lower() == emitter and lg["topics"][0] == topic]


def decode_exec(inp):
    raw = bytes.fromhex(inp[10:])
    w = [int.from_bytes(raw[i:i + 32], "big") for i in range(0, 320, 32)]
    off = w[2]
    ln = int.from_bytes(raw[off:off + 32], "big")
    return "0x%040x" % w[0], w[3], "0x" + raw[off + 32:off + 32 + ln].hex(), w[4]


def price(sqrt):  # USDG per ANT (ANT currency1, 18 dec; USDG currency0, 6 dec)
    return Fraction(10**12 * Q96 * Q96, sqrt * sqrt)


def val(stock, usdg, mark):
    return Fraction(stock, 10**18) * mark + Fraction(usdg, 10**6)


def r6(x):
    x = Fraction(x)
    q = round(x * 10**6)
    s = "-" if q < 0 else ""
    q = abs(q)
    return f"{s}{q // 10**6}.{q % 10**6:06d}"


def conservation(name, e, idx_tok):
    tok = TOK[idx_tok]
    b, a = e["before"], e["after"]
    net = {}
    for t, f, to, v in moves(e["receipt"]):
        if t != tok:
            continue
        net[f] = net.get(f, 0) - v
        net[to] = net.get(to, 0) + v
    zero = "0x" + "00" * 20
    missing = [x for x in net if x not in a["erc20"] and x != zero]
    deltas = {x: a["erc20"][x][idx_tok] - b["erc20"][x][idx_tok] for x in a["erc20"]}
    each = all(deltas.get(x, 0) == net.get(x, 0) for x in set(deltas) | (set(net) - {zero}))
    supply = a["supply"][tok] == b["supply"][tok]
    ok = each and supply and not missing and sum(deltas.values()) == 0
    check(f"{name}: balanceOf deltas == Transfer logs, sum 0, supply unchanged ({'ANT' if idx_tok == 0 else 'USDG'})", ok,
          sumDeltas=sum(deltas.values()), missing=missing, supplyUnchanged=supply)
    return deltas


def find_calls(node, to, out):
    if (node.get("to") or "").lower() == to:
        out.append(node)
    for c in node.get("calls", []) or []:
        find_calls(c, to, out)
    return out


def prestate_changed(diff):
    if not isinstance(diff, dict) or "pre" not in diff:
        return None
    pre, post = diff["pre"], diff["post"]
    out = {}
    for acct in set(pre) | set(post):
        p, q = pre.get(acct, {}), post.get(acct, {})
        ch = sorted(k for k in set(q) if p.get(k) != q.get(k))
        if ch:
            out[acct.lower()] = ch
    return out


def verify_day(day, rec, claimed, scan, arc):
    D = REPORT["days"].setdefault(day, {})
    by = {}
    for t in rec["txs"]:
        by.setdefault(t["label"], []).append(t)

    def one(label):
        xs = by.get(label, [])
        check(f"{day}: exactly one tx labelled {label}", len(xs) == 1, n=len(xs))
        return xs[0] if xs else None

    actors = rec["actors"]
    admin, writer_a, writer_b, plain_lp, trader, owner = actors
    A, B, safe = rec["hooks"]["A"], rec["hooks"]["B"], rec["safe"]
    # ---- code and setup -----------------------------------------------------------------------------------------
    cl = claimed
    check(f"{day}: hook A/B addresses equal the claimed ones", [A, B] == [cl["contracts"]["hookA"]["address"],
                                                                         cl["contracts"]["hookB"]["address"]])
    check(f"{day}: floorBps A=2500, B=0 read on the fork", [rec["hookInfo"]["A"]["floorBps"], rec["hookInfo"]["B"]["floorBps"]] == [2500, 0])
    check(f"{day}: hook runtime keccak equals the claimed run", rec["hookInfo"]["A"]["runtimeKeccak"] == cl["contracts"]["hookA"]["runtimeKeccak"]
          and rec["hookInfo"]["B"]["runtimeKeccak"] == cl["contracts"]["hookB"]["runtimeKeccak"])
    D["hookRuntimeBytes"] = rec["hookInfo"]["A"]["runtimeBytes"]
    ob = scan["days"][day] and cl["pricePath"]["boundaries"]["opening"]
    for addr, c in rec["forkCode"].items():
        real = arc.rpc("eth_getCode", addr, hex(ob))
        check(f"{day}: fork code of {addr} equals the archive code at the opening block",
              c["keccak"] == (C.keccak_hex(real) if real != "0x" else None) and c["bytes"] > 0)
    methods = sorted({w["method"] for w in rec["writes"]})
    deal_targets = sorted({(w["params"][1].lower()) for w in rec["writes"] if w["method"] == "anvil_dealERC20"})
    check(f"{day}: the only anvil state write is anvil_dealERC20 on ANT/USDG (no impersonation, no setStorage/setCode)",
          methods == ["anvil_dealERC20"] and deal_targets == sorted(TOK), methods=methods)
    senders = {t["tx"]["from"].lower() for t in rec["txs"]}
    check(f"{day}: every tx is sent by a local mnemonic account", senders <= set(actors), outside=sorted(senders - set(actors)))
    check(f"{day}: every tx carries the local chain id 31337",
          all(int(t["tx"].get("chainId", "0x7a69"), 16) == 31337 for t in rec["txs"]))

    # ---- path replay: knock-out and entry events ----------------------------------------------------------------
    ko = [(t["label"], h) for t in rec["txs"] for h in (A, B) if ev(t["receipt"], h, T["knocked"])]
    ent = [(t["label"], h) for t in rec["txs"] for h in (A, B) if ev(t["receipt"], h, T["entered"])]
    sd = scan["days"][day]
    D["realSwapImplied"] = sd["impliedOutcomeFromRealSwaps"]
    D["knockOutEvents"] = ko
    D["rangeEnteredEvents"] = ent
    if cl["outcome"] == "knockOut":
        labels = sorted({x[0] for x in ko})
        check(f"{day}: KnockedOut emitted on both hooks only in the capSwap path swap",
              len(ko) == 2 and len(labels) == 2 and all(".capSwap." in x for x in labels), ko=ko)
        cap_mark = next(m for m in cl["pricePath"]["marks"] if m["kind"] == "capSwap")
        cs = sd["capSwapAfterBid"]
        check(f"{day}: knock-out mark is the first real Swap after the bid beyond the cap (own archive scan)",
              cs is not None and [cs["block"], cs["logIndex"], cs["tick"]] == [cap_mark["block"], cap_mark["logIndex"], cap_mark["tick"]],
              scan=cs, claimed=[cap_mark["block"], cap_mark["logIndex"], cap_mark["tick"]])
        tx = [t for t in rec["txs"] if ".capSwap.A" in t["label"]][0]
        D["knockOut"] = dict(realBlock=cs["block"], realLogIndex=cs["logIndex"], realTx=cs["tx"], realUtc=cs["utc"],
                             localTxHookA=tx["hash"], localGasHookA=int(tx["receipt"]["gasUsed"], 16))
    else:
        check(f"{day}: no KnockedOut event on a {cl['outcome']} day", not ko, ko=ko)
    check(f"{day}: outcome implied by the real swap sequence == claimed outcome", sd["outcomeMatches"],
          implied=sd["impliedOutcomeFromRealSwaps"], claimed=cl["outcome"])

    # ---- auction --------------------------------------------------------------------------------------------------
    prem = [0, 0]
    if cl["auction"]["sold"]:
        bids = one("safe.bids")
        rc = bids["receipt"]
        sold = {h: ev(rc, h, T["sold"]) for h in (A, B)}
        check(f"{day}: one Sold event per hook in the bid tx", all(len(v) == 1 for v in sold.values()))
        prem = [sold[A][0][0], sold[B][0][0]]
        d = conservation(f"{day} safe.bids", bids, 1)
        check(f"{day}: Safe USDG delta == -(premium A + premium B)", d[safe] == -(prem[0] + prem[1]))
        check(f"{day}: premiums equal the claim", prem == [cl["auction"]["hookA"]["premiumPaid"], cl["auction"]["hookB"]["premiumPaid"]])
        check(f"{day}: Safe holds one right on each hook after the bid",
              [bids["after"]["hooks"]["A"].get("safeRight"), bids["after"]["hooks"]["B"].get("safeRight")] == [1, 1])
    else:
        check(f"{day}: no bid tx on a no-sale day", "safe.bids" not in by)
        check(f"{day}: no-sale day is void with AuctionVoid() and the real path entered before the bid",
              cl["auction"]["bidRevertError"] == "AuctionVoid()" and sd["entrySwap"] is not None and len(ent) >= 1,
              err=cl["auction"].get("bidRevertError"), entered=ent)
        D["entrySwap"] = sd["entrySwap"]
    D["premium"] = prem

    # ---- deposits ---------------------------------------------------------------------------------------------------
    pdep = one("plain.deposit")
    range_base = -conservation(f"{day} plain.deposit", pdep, 0)[plain_lp]
    adep = one("writerA.deposit")
    a_in = -conservation(f"{day} writerA.deposit", adep, 0)[writer_a]
    e_floor = -((-range_base * 2500) // 10000)
    check(f"{day}: writer A deposit = range base + ceil(base x 2500/10000)", a_in == range_base + e_floor,
          a_in=a_in, rangeBase=range_base)
    check(f"{day}: hook A holds the escrow as PoolManager claims", adep["after"]["pm6909"][A][0] == e_floor)

    # ---- mark --------------------------------------------------------------------------------------------------------
    dec = next(m for m in cl["pricePath"]["marks"] if m["kind"] == "decision")
    real = C.words(arc.call(POOL, C.selector("slot0()"), dec["block"]))
    mark = price(real[0])
    opn = next(m for m in cl["pricePath"]["marks"] if m["kind"] == "opening")
    open_p = price(C.words(arc.call(POOL, C.selector("slot0()"), opn["block"]))[0])
    lot = Fraction(range_base, 10**18) * open_p
    check(f"{day}: local decision mark == real slot0 at the 23:59 block", cl["decision"]["markSqrtPriceX96"] == real[0])
    tu = cl["range"]["tickUpper"]
    D.update(markUSDG=r6(mark), openUSDG=r6(open_p), strikeUSDG=r6(price(C.sqrt_at_tick(tu))),
             markAboveStrike=C.signed(real[1]) < tu)

    # ---- holder deliveries -------------------------------------------------------------------------------------------
    stock_a = usdg_a = stock_b = usdg_b = 0
    if cl["outcome"] == "knockOut":
        f = one("focal.exerciseFloorAfterKnockOut")
        rc = f["receipt"]
        to, op, inner, safe_gas = decode_exec(f["tx"]["input"])
        args = C.words(inner[10:]) if inner[:10] == SEL["exMin"] else []
        check(f"{day}: focal = Safe.execTransaction -> hook A exerciseWithMinBase(1, e, e, minClaim, maxStrike, '')",
              f["tx"]["input"][:10] == SEL["exec"] and f["tx"]["to"].lower() == safe and to == A and op == 0
              and inner[:10] == SEL["exMin"] and args[:3] == [1, e_floor, e_floor] and args[6] == 0, to=to, args=args[:6])
        (x,) = ev(rc, A, T["exercised"]) or [[None] * 4]
        bought, strike, claim_amt = x[0], x[1], x[2]
        check(f"{day}: focal status 1, ExecutionSuccess, Exercised(base=e)", int(rc["status"], 16) == 1
              and ev(rc, safe, T["execOk"]) and bought == e_floor)
        check(f"{day}: lens quote == execution (calldata minClaim == claim, maxStrike == strike, exact)",
              args[3] == claim_amt and args[4] == strike)
        check(f"{day}: FloorSettled(1, e, 0) on the focal tx", ev(rc, A, T["floor"]) == [[e_floor, 0]])
        dA = conservation(f"{day} focal", f, 0)
        dU = conservation(f"{day} focal", f, 1)
        check(f"{day}: Safe receives e ANT and pays strike - claim USDG", dA[safe] == e_floor and dU[safe] == claim_amt - strike)
        check(f"{day}: hook A phase stays KnockedOut after the focal tx", PHASE[f["after"]["hooks"]["A"]["phase"]] == "KnockedOut"
              and f["after"]["hooks"]["A"]["safeRight"] == 0)
        c = one("control.claimTwinB")
        to_c, _, inner_c, _ = decode_exec(c["tx"]["input"])
        check(f"{day}: control = Safe -> twin B claim(1)", to_c == B and inner_c == SEL["claim"] + C.word(1))
        cdA = conservation(f"{day} control", c, 0)
        cdU = conservation(f"{day} control", c, 1)
        cp = ev(c["receipt"], B, T["claimPaid"])
        check(f"{day}: control pays the same cash and 0 ANT", cdA[safe] == 0 and cdU[safe] == claim_amt and cp == [[claim_amt]])
        check(f"{day}: control and focal share the same parent block", c["parentHash"] == f["parentHash"] or c["block"] == f["block"],
              note="sibling branches from one snapshot")
        ca = one("control.claimHookA")
        check(f"{day}: claim() on hook A forfeits the floor: FloorSettled(1, 0, e)", ev(ca["receipt"], A, T["floor"]) == [[0, e_floor]])
        # failing transactions
        fl = one("fail.maxStrikeOneAtomLow")
        to_f, _, inner_f, _ = decode_exec(fl["tx"]["input"])
        fargs = C.words(inner_f[10:])
        calls = find_calls(fl.get("callTrace", {}), A, [])
        out = calls[0].get("output", "") if calls else ""
        changed = prestate_changed(fl.get("prestateDiff"))
        coinbase_like = {k for k in (changed or {}) if k not in (fl["tx"]["from"].lower(),)}
        check(f"{day}: failing tx: same call with maxStrike - 1, status 0, no logs, inner revert StrikeAboveMax()",
              int(fl["receipt"]["status"], 16) == 0 and fl["receipt"]["logs"] == [] and to_f == A
              and fargs[:4] == args[:4] and fargs[4] == args[4] - 1 and ERR.get(out[:10]) == "StrikeAboveMax()",
              inner=out[:10])
        check(f"{day}: failing tx leaves balances/claims/phases unchanged", fl["before"]["erc20"] == fl["after"]["erc20"]
              and fl["before"]["pm6909"] == fl["after"]["pm6909"] and fl["before"]["hooks"] == fl["after"]["hooks"])
        # Anvil's prestateTracer(diffMode) returns {} for a reverted top-level tx; a top-level revert (status 0) undoes
        # every state write except gas and nonce by EVM rules, and the balance/claim/phase snapshots above confirm it.
        diff_raw = fl.get("prestateDiff")
        check(f"{day}: failing tx: top-level revert; prestate diff empty or only balance/nonce",
              int(fl["receipt"]["status"], 16) == 0 and (diff_raw == {} or (changed is not None and all(
                  set(v) <= {"balance", "nonce"} for v in changed.values()) and len(coinbase_like) <= 1)),
              diff=diff_raw if diff_raw == {} else changed)
        D["failTxPrestateDiff"] = "empty ({} from anvil)" if diff_raw == {} else changed
        pr = one("fail.redeemWhileFloorPending")
        tr = pr.get("callTrace", {})
        check(f"{day}: writer A redeem before expiry reverts FloorPending(), no logs, state unchanged",
              int(pr["receipt"]["status"], 16) == 0 and pr["receipt"]["logs"] == [] and pr["tx"]["from"].lower() == writer_a
              and pr["tx"]["input"] == SEL["redeem"] + C.word(1) and ERR.get((tr.get("output") or "")[:10]) == "FloorPending()"
              and pr["before"]["erc20"] == pr["after"]["erc20"] and pr["before"]["pm6909"] == pr["after"]["pm6909"]
              and pr["before"]["hooks"] == pr["after"]["hooks"])
        stock_a, usdg_a, stock_b, usdg_b = dA[safe], dU[safe], 0, cdU[safe]
        fb = one("focalBranch.claimTwinB")
        check(f"{day}: twin B claim in the focal branch pays the same", conservation(f"{day} focalBranch.claimTwinB", fb, 1)[safe] == claim_amt)
        hold_ab = val(stock_a, usdg_a - usdg_b, mark)
        D["proof"] = dict(focalTx=f["hash"], focalGas=int(rc["gasUsed"], 16), stock=bought, strike=strike, claim=claim_amt,
                          controlTx=c["hash"], failTx=fl["hash"], pendingRedeemTx=pr["hash"],
                          holderAminusBAtMark=r6(hold_ab), afterPremiums=r6(hold_ab - Fraction(prem[0] - prem[1], 10**6)))
        cp_ = cl["knockOutProof"]
        check(f"{day}: proof numbers equal the claim", [f["hash"], bought, strike, claim_amt, int(rc["gasUsed"], 16)] ==
              [cp_["focal"]["transaction"]["hash"], cp_["focal"]["executed"]["baseBought"], cp_["focal"]["executed"]["strike"],
               cp_["focal"]["executed"]["claim"], cp_["focal"]["transaction"]["gasUsed"]]
              and r6(hold_ab) == cp_["holderVsCashOnlyTwin"]["focalMinusControlAtMarkUSDG"]
              and D["proof"]["afterPremiums"] == cp_["holderVsCashOnlyTwin"]["focalMinusControlAfterPremiumsUSDG"])
        check(f"{day}: rational branch is the focal one (mark above strike)", D["markAboveStrike"])
    elif cl["outcome"] == "liveExercise":
        xa, xb = one("live.exercise.hookA"), one("live.exercise.hookB")
        res = []
        for x, h, nm in ((xa, A, "A"), (xb, B, "B")):
            to, _, inner, _ = decode_exec(x["tx"]["input"])
            args = C.words(inner[10:])
            (exv,) = ev(x["receipt"], h, T["exercised"])
            dA, dU = conservation(f"{day} live {nm}", x, 0), conservation(f"{day} live {nm}", x, 1)
            check(f"{day}: live exercise {nm}: lens calldata minClaim/maxStrike == executed claim/strike, Safe deltas match",
                  to == h and args[3] == exv[2] and args[4] == exv[1] and dA[safe] == exv[0] and dU[safe] == exv[2] - exv[1])
            res.append((dA[safe], dU[safe], exv))
        (stock_a, usdg_a, ea), (stock_b, usdg_b, eb) = res
        check(f"{day}: A takes remainder + floor, B the remainder, same claim", stock_a == stock_b + e_floor and ea[2] == eb[2])
        D["live"] = dict(stockA=stock_a, stockB=stock_b, floor=e_floor, txA=xa["hash"], txB=xb["hash"])
    # ---- lifecycle on the final branch ---------------------------------------------------------------------------
    ce = rec["chainEnd"]
    net = {}
    for lg in ce["transferLogs"]:
        t, f_, to_, v = lg["address"].lower(), a40(lg["topics"][1]), a40(lg["topics"][2]), int(lg["data"], 16)
        i = TOK.index(t)
        net.setdefault(f_, [0, 0])[i] -= v
        net.setdefault(to_, [0, 0])[i] += v
    bal = ce["balances"]
    life_ok = all(bal[x]["end"][i] - bal[x]["start"][i] == net.get(x, [0, 0])[i] for x in bal for i in (0, 1))
    sums = [sum(bal[x]["end"][i] - bal[x]["start"][i] for x in bal) for i in (0, 1)]
    supply_same = all(v[0] == v[1] for v in ce["supply"].values())
    check(f"{day}: lifecycle (final branch): every balanceOf change == Transfer logs, sums 0, supply unchanged",
          life_ok and sums == [0, 0] and supply_same, sums=sums)
    claimed_life = cl["rational"]["lifecycleConservation"]
    D["lifecycleTransferLogs"] = len(ce["transferLogs"])
    check(f"{day}: lifecycle Transfer-log count equals the claim", len(ce["transferLogs"]) == claimed_life["transferLogs"],
          mine=len(ce["transferLogs"]), claimed=claimed_life["transferLogs"])
    wa = [bal[writer_a]["end"][i] - bal[writer_a]["start"][i] for i in (0, 1)]
    wb = [bal[writer_b]["end"][i] - bal[writer_b]["start"][i] for i in (0, 1)]
    pl = [bal[plain_lp]["end"][i] - bal[plain_lp]["start"][i] for i in (0, 1)]
    hold_a = val(stock_a, usdg_a, mark) - Fraction(prem[0], 10**6)
    hold_b = val(stock_b, usdg_b, mark) - Fraction(prem[1], 10**6)
    w_a = val(*wa, mark) - val(*pl, mark)
    w_b = val(*wb, mark) - val(*pl, mark)
    row = dict(outcome=cl["outcome"], sold=cl["auction"]["sold"], holderA=hold_a, holderB=hold_b, writerA=w_a, writerB=w_b,
               lot=lot, floorDelivered=stock_a - stock_b if cl["outcome"] in ("knockOut", "liveExercise") else 0)
    sr = cl["summaryRow"]
    mine = [r6(hold_a), r6(hold_b), r6(w_a), r6(w_b)]
    theirs = [sr["holderA_USDG"], sr["holderB_USDG"], sr["writerA_vsPlain_USDG"], sr["writerB_vsPlain_USDG"]]
    check(f"{day}: holder A/B and writer A/B vs plain recomputed from balances == claim", mine == theirs, mine=mine, claimed=theirs)
    check(f"{day}: writer A - writer B == -(holder A - holder B)", w_a - w_b == -(hold_a - hold_b),
          diff=r6(w_a - w_b + hold_a - hold_b))
    D.update(holderA=mine[0], holderB=mine[1], writerA=mine[2], writerB=mine[3], floorDelivered=row["floorDelivered"],
             outcome=cl["outcome"])
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rpc-var", required=True)
    ap.add_argument("--raw", required=True, type=Path)
    ap.add_argument("--scan", required=True, type=Path)
    ap.add_argument("--claimed", required=True, type=Path)
    ap.add_argument("--rerun", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    arc = C.Archive(a.rpc_var)
    scan = json.loads(a.scan.read_text())
    days = scan["sample"]["days"]
    head = int(arc.rpc("eth_blockNumber"), 16)

    # ---- official contracts, tokens, decimals on 4663 -------------------------------------------------------------
    words = lambda to, sig, blk="latest": C.words(arc.call(to, C.selector(sig), blk))
    def text(to, sig):
        raw = bytes.fromhex(arc.call(to, C.selector(sig))[2:])
        ln = int.from_bytes(raw[32:64], "big")
        return raw[64:64 + ln].decode()
    off = {}
    for nm, ad in dict(PoolManager=PM, StateView=STATE, UniswapV3Factory=V3_FACTORY, USDG=USDG, ANT=ANT, pool=POOL, **SAFE).items():
        code = arc.rpc("eth_getCode", ad, "latest")
        off[nm] = dict(address=ad, runtimeBytes=len(code) // 2 - 1, codeKeccak=C.keccak_hex(code))
    check("official contracts have code on 4663", all(v["runtimeBytes"] > 0 for v in off.values()))
    check("StateView.poolManager() == official PoolManager", words(STATE, "poolManager()")[0] == int(PM, 16))
    t0, t1, fee = words(POOL, "token0()")[0], words(POOL, "token1()")[0], words(POOL, "fee()")[0]
    fac = words(POOL, "factory()")[0]
    gp = C.words(arc.call(V3_FACTORY, C.selector("getPool(address,address,uint24)") + C.addr_word(USDG) + C.addr_word(ANT) + C.word(500)))[0]
    check("v3 pool: token0 USDG, token1 ANT, fee 500, factory = official v3 factory, getPool == pool",
          [t0, t1, fee, fac, gp] == [int(USDG, 16), int(ANT, 16), 500, int(V3_FACTORY, 16), int(POOL, 16)])
    dec = dict(ANT=words(ANT, "decimals()")[0], USDG=words(USDG, "decimals()")[0])
    names = dict(ANT=[text(ANT, "symbol()"), text(ANT, "name()")], USDG=[text(USDG, "symbol()"), text(USDG, "name()")])
    check("decimals: ANT 18, USDG 6", dec == dict(ANT=18, USDG=6), dec=dec)
    slots = {}
    for nm, ad in (("ANT", ANT), ("NVDA", NVDA)):
        slots[nm] = dict(impl=arc.rpc("eth_getStorageAt", ad, IMPL, "latest"), beacon=arc.rpc("eth_getStorageAt", ad, BEACON, "latest"),
                         codeKeccak=C.keccak_hex(arc.rpc("eth_getCode", ad, "latest")))
    same_family = (slots["ANT"]["beacon"] == slots["NVDA"]["beacon"] and int(slots["ANT"]["beacon"], 16) != 0) or \
                  (slots["ANT"]["impl"] == slots["NVDA"]["impl"] and int(slots["ANT"]["impl"], 16) != 0) or \
                  slots["ANT"]["codeKeccak"] == slots["NVDA"]["codeKeccak"]
    check("ANT shares the proxy implementation/beacon or code with the registry's NVDA token", same_family, slots=slots)
    REPORT["numbers"]["official"] = dict(contracts=off, decimals=dec, names=names, proxySlots=slots,
                                         sources=["developers.uniswap.org/deployments.json records chainId 4663",
                                                  "docs.robinhood.com/chain/contracts (USDG)",
                                                  "api.robinhood.com/rhj/assets: ANT -> " + ANT + ", 18 decimals"])

    # ---- sample / first full day ------------------------------------------------------------------------------------
    check("first swap of the pool and first full day equal the claim (own archive scan)",
          scan["firstFullDay"] == "2026-11-20" and scan["firstSwap"]["block"] == scan["sample"]["first"]["firstSwapBlock"]
          and scan["poolCodeBeforeCreation"] == "0x")
    check("sample = every UTC day 2026-11-20 .. 2026-12-02 (13 days)", days == [f"2026-11-{d}" for d in range(20, 31)] + ["2026-12-01", "2026-12-02"])
    for day in days:
        sd = scan["days"][day]
        check(f"{day}: boundaries (opening/hours/bid/decision) hold against archive headers", all(sd["headerChecks"].values()))
        check(f"{day}: every end-of-block mark equals archive slot0/liquidity", sd["marksAllEqual"], n=sd["marksChecked"])
        check(f"{day}: entrySwap/capSwap marks equal own scan of real Swap events", sd["entrySwapEqualsClaim"] and sd["capSwapEqualsClaim"])
        check(f"{day}: geometry equals PREREG rule from archive opening tick", sd["geometryEqualsClaim"] is not False)
    highs = [d for d in days if scan["days"][d]["highAbove714"]]
    REPORT["numbers"]["daysHighAbove714"] = highs

    # ---- per day -------------------------------------------------------------------------------------------------
    rows = {}
    for day in days:
        rec = json.loads((a.raw / f"{day}.json").read_text())
        claimed = json.loads((a.claimed / f"{day}.json").read_text())
        rows[day] = verify_day(day, rec, claimed, scan, arc)

    # ---- summary ------------------------------------------------------------------------------------------------
    def mean(xs):
        return sum(xs, Fraction(0)) / len(xs)
    counts = {}
    for r in rows.values():
        counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1
    sold = [r for r in rows.values() if r["sold"]]
    allr = list(rows.values())
    mine = dict(outcomes=counts, floorMattered=sorted(d for d, r in rows.items() if r["floorDelivered"] > 0),
                allDays={k: r6(mean([r[k] for r in allr])) for k in ("holderA", "holderB", "writerA", "writerB")},
                soldDays={k: r6(mean([r[k] for r in sold])) for k in ("holderA", "holderB", "writerA", "writerB")},
                allDaysBp={k: r6(mean([r[k] * 10000 / r["lot"] for r in allr])) for k in ("holderA", "holderB", "writerA", "writerB")})
    cs = json.loads((a.claimed / "summary.json").read_text())["summary"]
    theirs = dict(outcomes=cs["outcomes"], floorMattered=sorted(cs["floorMatteredDays"]),
                  allDays=dict(holderA=cs["allDays"]["mean_holderA_USDG"], holderB=cs["allDays"]["mean_holderB_USDG"],
                               writerA=cs["allDays"]["mean_writerA_vsPlain_USDG"], writerB=cs["allDays"]["mean_writerB_vsPlain_USDG"]),
                  soldDays=dict(holderA=cs["soldDays"]["mean_holderA_USDG"], holderB=cs["soldDays"]["mean_holderB_USDG"],
                                writerA=cs["soldDays"]["mean_writerA_vsPlain_USDG"], writerB=cs["soldDays"]["mean_writerB_vsPlain_USDG"]),
                  allDaysBp=dict(holderA=cs["allDays"]["mean_holderA_bp"], holderB=cs["allDays"]["mean_holderB_bp"],
                                 writerA=cs["allDays"]["mean_writerA_vsPlain_bp"], writerB=cs["allDays"]["mean_writerB_vsPlain_bp"]))
    for k in mine:
        check(f"summary {k} recomputed == claim", mine[k] == theirs[k], mine=mine[k], claimed=theirs[k])
    REPORT["numbers"]["summaryRecomputed"] = mine
    # the claim's means of per-day rounded values vs exact means (rounding note)
    REPORT["numbers"]["meansFromRoundedRows"] = dict(holderA=r6(mean([Fraction(r["holderA_USDG"]) for r in json.loads((a.claimed / "summary.json").read_text())["rows"]])))

    # ---- repeat run: my rerun vs the claimed run ---------------------------------------------------------------------
    def walk(x, y, path, out):
        if isinstance(x, dict) and isinstance(y, dict):
            for k in set(x) | set(y):
                if k in x and k in y:
                    walk(x[k], y[k], f"{path}.{k}", out)
                else:
                    out.append(path + "." + k)
        elif isinstance(x, list) and isinstance(y, list) and len(x) == len(y):
            for i, (p, q) in enumerate(zip(x, y)):
                walk(p, q, f"{path}[{i}]", out)
        elif x != y:
            out.append(path)
    rep = {}
    for f in sorted(p.name for p in a.claimed.glob("*.json")):
        diffs = []
        walk(json.loads((a.claimed / f).read_text()), json.loads((a.rerun / f).read_text()), f, diffs)
        hashes = [d for d in diffs if d.rsplit(".", 1)[-1] in ("blockHash", "parentBlockHash")]
        port = [d for d in diffs if d.endswith(".anvilPort")]
        other = [d for d in diffs if d not in hashes and d not in port]
        rep[f] = dict(localBlockHashDiffs=len(hashes), anvilPortDiffs=len(port), other=other)
    check("rerun on another port: only local block hashes and the anvilPort field differ from the claimed run1",
          all(not v["other"] for v in rep.values()))
    REPORT["numbers"]["rerunVsClaimed"] = rep

    REPORT["numbers"]["archiveHead"] = head
    REPORT["summary"] = dict(checks=len(REPORT["checks"]), failed=len(REPORT["mismatches"]))
    a.out.write_text(json.dumps(REPORT, indent=2, default=str) + "\n")
    print(json.dumps(dict(summary=REPORT["summary"], recomputed=mine, highs=highs), indent=2))
    return 0 if not REPORT["mismatches"] else 1


if __name__ == "__main__":
    sys.exit(main())
