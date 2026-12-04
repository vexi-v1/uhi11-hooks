#!/usr/bin/env python3
"""Adversarial check of research/stock-floor: recompute every headline from raw chain data.

  CHAINSTACK_RPC_4663=<archive> CHAINSTACK_RPC_1=<archive> python3 research/stock-floor/check/verify.py \
      --raw <capture.py raw file> --evidence <capture.py --out dir> --claimed research/stock-floor/evidence/run1 \
      --out research/stock-floor/check/evidence/verify.json

Inputs: the raw capture (receipts, traces, balances at parent and child blocks, all written by capture.py with its
own RPC client), read-only archive calls to chain 4663 and Ethereum, and the folder's evidence only to know which
real blocks the scenario says it used (each of which is re-checked against the archive). All arithmetic is here.
"""
import argparse
from decimal import Decimal, getcontext
import json
import os
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chain as C  # noqa: E402

getcontext().prec = 60
HERE = Path(__file__).resolve().parent
FOLDER = HERE.parent
ROOT = FOLDER.parents[1]

FORK_BLOCK = 120990887
# Official addresses, from the publishers' own pages (fetched 2026-12-04):
#   Uniswap v4 deployments, Robinhood Chain (4663): PoolManager and StateView.
#   Uniswap v3 Robinhood Chain deployments: UniswapV3Factory.
#   Robinhood Chain contracts page: USDG. NVDA: Robinhood's stock-token table loads dynamically; the address is the
#   one third-party guides list for NVIDIA. SPCX has no published source found; it is checked on chain instead.
PM = "0x8366a39cc670b4001a1121b8f6a443a643e40951"
STATEVIEW = "0xf3334192d15450cdd385c8b70e03f9a6bd9e673b"
V3_FACTORY = "0x1f7d7550b1b028f7571e69a784071f0205fd2efa"
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
ETH_PM = "0x000000000004444c5dc75cb358380d2e3de08a90"
STOCK = {"NVDA": "0xd0601ce157db5bdc3162bbac2a2c8af5320d9eec", "SPCX": "0x4a0e65a3eccec6dbe60ae065f2e7bb85fae35eea"}
POOLS = {"NVDA": "0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3", "SPCX": "0xc61284332117c3fb23a2a56cceffd07f7af60029"}
EIP1967_IMPL = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"
EIP1967_BEACON = "0xa3f0ad74e5423aebfd80d3ef4346578335a9a72aeaee59ff6cb3582b35133d50"
PHASE = ["None", "Open", "Auction", "Void", "Live", "Lapsed", "Exercised", "KnockedOut", "Expired", "Unsold"]

T = {k: C.keccak_text(v) for k, v in dict(
    transfer="Transfer(address,address,uint256)", t6909="Transfer(address,address,address,uint256,uint256)",
    exercised="Exercised(uint256,address,uint256,uint256,uint256,uint160)",
    floor="FloorSettled(uint256,uint256,uint256)", knocked="KnockedOut(uint256,uint256,uint160)",
    claimPaid="ClaimPaid(uint256,address,uint256)", sold="Sold(uint256,address,address,uint256,uint256,uint256)",
    execOk="ExecutionSuccess(bytes32,uint256)", execFail="ExecutionFailure(bytes32,uint256)",
    pmSwap="Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)",
    v3Swap="Swap(address,address,int256,int256,uint160,uint128,int24)").items()}
SEL = {k: C.selector(v) for k, v in dict(
    exec="execTransaction(address,uint256,bytes,uint8,uint256,uint256,uint256,address,address,bytes)",
    exMin="exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)", claim="claim(uint256)",
    redeem="redeem(uint256)", swap="swap((address,address,uint24,int24,address),(bool,int256,uint160),(bool,bool),bytes)",
    openSeries="openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)").items()}
ERR = {"StrikeAboveMax()": C.selector("StrikeAboveMax()"), "FloorPending()": C.selector("FloorPending()")}

CLAIMED = {
    "NVDA": dict(hookA="0xf7f0c59c945c09501a84a5490249570c276d2040", hookB="0x114c5ae994e3209334790127cb41dda09fdb2040",
                 ticks=[226540, 227030], escrow=25000000000033971108, rangeBase=100000000000135884431,
                 focal="0xa6c561069995cf51d3150c304b197bee28dda4228ed00e0c8977b75e3e6a4dfd", focalGas=280473,
                 strike=3456569891, claim=342910202, safeBefore=[0, 43495774524],
                 safeAfter=[25000000000033971108, 40382114835], pmDelta=[-25000000000033971108, 3113659689],
                 hookAClaims=[[25000000000033971108, 14212514277], [0, 17326173966]],
                 control="0xdcf7893469fa18bb94eeef864ad221de9290e8240298224d8bf4e7be3e496af0", controlGas=131458,
                 claimAGas=154554, failPrefix="0x7eb4e977", failSuffix="3eed", failGas=110920,
                 koMark="hour14", koRealBlock=121460230, koGasHooked=358210, koGasPlain=233370,
                 capBlock=121457952, capBlockTick=226576, premA=36236375, premB=28989101,
                 mark="165.279538", focalMinusControl="675.418550", afterPremiums="668.171276",
                 strikePrice="138.262796", capPrice="145.206046", openPrice="135.475746",
                 belowA=32350468721192838577, belowRemainder=7350468721158867469, belowClaim=293816279,
                 belowDiff="160.381728", belowGasA=415952, writerA="-982.092377", writerB="-313.921101",
                 lifeLogs=178, lifeBlocks=[120990895, 120990997]),
    "SPCX": dict(hookA="0x07f2c0bdea47af1d5b863314ed83de0226ee2040", hookB="0xa486fbdd737be523f9dfceadad3e5cf0cae32040",
                 ticks=[-227340, -226850], escrow=25000000000034013623, rangeBase=100000000000136054490,
                 focal="0x0de8ac687fcd21c4cf9ba32a1413aa91708895bd48e9330197601d2859785530", focalGas=282382,
                 strike=3351065270, claim=332443579, safeBefore=[0, 42168765396],
                 safeAfter=[25000000000034013623, 39150143705], pmDelta=None, hookAClaims=None,
                 control="0xfe2e5d3d", controlGas=131484, claimAGas=None, failPrefix="0x4dcb38c1", failSuffix="884c",
                 failGas=110820, koMark="capBlock", koRealBlock=121479555, koGasHooked=355970, koGasPlain=229972,
                 capBlock=121479555, capBlockTick=-226850, premA=35130335, premB=28104269,
                 mark="133.823796", focalMinusControl="-5.470362", afterPremiums="-12.496428",
                 strikePrice="134.042611", capPrice="140.773933", openPrice="131.358245",
                 belowA=27937067084562365987, belowRemainder=2937067084528352364, belowClaim=312974194,
                 belowDiff="163.161437", belowGasA=417078, writerA="54.902952", writerB="42.406524",
                 lifeLogs=179, lifeBlocks=[120990895, 120990997]),
}

REPORT = dict(checks=[], numbers={}, mismatches=[])


def check(name, ok, **detail):
    REPORT["checks"].append(dict(name=name, ok=bool(ok), **detail))
    if not ok:
        REPORT["mismatches"].append(dict(name=name, **detail))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  " + json.dumps(detail, default=str)[:600]))


def lower(a):
    return a.lower() if isinstance(a, str) else a


def a40(topic):
    return "0x" + topic[-40:]


def erc20_moves(rc, token):
    return [(a40(lg["topics"][1]), a40(lg["topics"][2]), int(lg["data"], 16)) for lg in rc["logs"]
            if lg["address"].lower() == token and lg["topics"][0] == T["transfer"] and len(lg["topics"]) == 3]


def logs_of(rc, emitter, topic):
    return [C.words(lg["data"]) for lg in rc["logs"] if lg["address"].lower() == emitter and lg["topics"][0] == topic]


def decode_exec(inp):
    """Safe execTransaction -> (to, operation, inner calldata)."""
    raw = bytes.fromhex(inp[10:])
    w = [int.from_bytes(raw[i:i + 32], "big") for i in range(0, 320, 32)]
    off = w[2]
    ln = int.from_bytes(raw[off:off + 32], "big")
    return "0x%040x" % w[0], w[3], "0x" + raw[off + 32:off + 32 + ln].hex(), w[4]


def usd_per_stock(sp, b0):
    p = (Decimal(sp) / Decimal(2**96)) ** 2
    return p * Decimal(10)**12 if b0 else Decimal(10)**12 / p


def r6(x):
    return str(Decimal(x).quantize(Decimal("0.000001")))


def conservation(entry, token, name):
    b, a = entry["before"], entry["after"]
    moves = erc20_moves(entry["receipt"], token)
    net = {}
    for f, t, v in moves:
        net[f] = net.get(f, 0) - v
        net[t] = net.get(t, 0) + v
    idx = 0 if token != USDG else 1
    addrs = set(a["erc20"]) | set(net)
    missing = [x for x in net if x not in a["erc20"]]
    deltas = {x: a["erc20"][x][idx] - b["erc20"][x][idx] for x in a["erc20"]}
    ok_each = all(deltas.get(x, 0) == net.get(x, 0) for x in addrs)
    supply_same = a["supply"][token] == b["supply"][token]
    total = sum(deltas.values())
    check(f"{name}: per-address balanceOf delta equals net Transfer logs, sum 0, supply unchanged ({'USDG' if idx else 'stock'})",
          ok_each and total == 0 and supply_same and not missing, sumDeltas=total, supplyUnchanged=supply_same,
          missingAddresses=missing, nonzero={k: v for k, v in deltas.items() if v})
    return deltas


def state_equal(entry):
    b, a = dict(entry["before"]), dict(entry["after"])
    b.pop("block"), a.pop("block")
    return b == a


def trace_find(node, to, out=None):
    out = [] if out is None else out
    if node.get("to", "").lower() == to:
        out.append(node)
    for c in node.get("calls", []) or []:
        trace_find(c, to, out)
    return out


def prestate_changes(diff):
    if "unsupported" in diff or "pre" not in diff:
        return None
    pre, post = diff["pre"], diff["post"]
    changed = {}
    for acct in set(pre) | set(post):
        p, q = pre.get(acct, {}), post.get(acct, {})
        keys = sorted(k for k in set(p) | set(q) if k in q and p.get(k) != q.get(k))
        if keys:
            changed[acct.lower()] = keys
    return changed


def verify_token(sym, rec, ev, claimed_dir, fork_claim, a4663, all_labelled):
    c = CLAIMED[sym]
    nums = REPORT["numbers"].setdefault(sym, {})
    token = STOCK[sym]
    b0 = int(token, 16) < int(USDG, 16)
    nums["stockIsCurrency0"] = b0
    hooks = rec["hooks"]
    A, B = hooks["A"], hooks["B"]
    admin, writer_a, writer_b, plain_lp, trader, owner = rec["actors"]
    by = {}
    for t in rec["txs"]:
        by.setdefault(t["label"], []).append(t)

    def one(label):
        (e,) = by[f"{sym}.{label}"]
        return e

    # ---- Official contracts ------------------------------------------------------------------------------------
    pm_code = a4663.rpc("eth_getCode", PM, hex(FORK_BLOCK))
    pm_k = C.keccak_hex(pm_code)
    check(f"{sym}: PoolManager address is the Uniswap-published 4663 address and the fork's code keccak equals the "
          f"archive's at the fork block", rec["forkCode"][PM]["keccak"] == pm_k == fork_claim["officialContracts"]["PoolManager"]["codeKeccak"],
          fork=rec["forkCode"][PM]["keccak"], archive=pm_k)
    nums["poolManagerCodeKeccak"] = pm_k
    nums["poolManagerRuntimeBytes"] = len(pm_code) // 2 - 1
    sv_pm = C.words(a4663.rpc("eth_call", {"to": STATEVIEW, "data": C.selector("poolManager()")}, hex(FORK_BLOCK)))[0]
    check(f"{sym}: StateView (published) points at the PoolManager", sv_pm == int(PM, 16))
    for t in (token, USDG):
        k = C.keccak_hex(a4663.rpc("eth_getCode", t, hex(FORK_BLOCK)))
        check(f"{sym}: fork code of {t} equals archive code at the fork block", rec["forkCode"][t]["keccak"] == k)
    meta = {}
    for t in (token, USDG):
        def s(sig):
            raw = a4663.rpc("eth_call", {"to": t, "data": C.selector(sig)}, hex(FORK_BLOCK))
            b = bytes.fromhex(raw[2:])
            ln = int.from_bytes(b[32:64], "big")
            return b[64:64 + ln].decode()
        meta[t] = dict(name=s("name()"), symbol=s("symbol()"),
                       decimals=C.words(a4663.rpc("eth_call", {"to": t, "data": C.selector("decimals()")}, hex(FORK_BLOCK)))[0],
                       impl=a4663.rpc("eth_getStorageAt", t, EIP1967_IMPL, hex(FORK_BLOCK)),
                       beacon=a4663.rpc("eth_getStorageAt", t, EIP1967_BEACON, hex(FORK_BLOCK)))
    nums["tokens"] = meta
    check(f"{sym}: token symbol/decimals on chain", meta[token]["symbol"] == sym and meta[token]["decimals"] == 18
          and meta[USDG]["symbol"] == "USDG" and meta[USDG]["decimals"] == 6, meta=meta)
    pool = POOLS[sym]
    pw = {k: C.words(a4663.rpc("eth_call", {"to": pool, "data": C.selector(k + "()")}, hex(FORK_BLOCK)))[0]
          for k in ("factory", "token0", "token1", "fee")}
    gp = C.words(a4663.rpc("eth_call", {"to": V3_FACTORY, "data": C.selector("getPool(address,address,uint24)")
                                         + C.addr_word("0x%040x" % pw["token0"]) + C.addr_word("0x%040x" % pw["token1"])
                                         + C.word(pw["fee"])}, hex(FORK_BLOCK)))[0]
    check(f"{sym}: price-source pool is the official v3 factory's {sym}/USDG 0.05% pool",
          pw["factory"] == int(V3_FACTORY, 16) and gp == int(pool, 16) and pw["fee"] == 500
          and {pw["token0"], pw["token1"]} == {int(token, 16), int(USDG, 16)}, pool=pw, getPool="0x%040x" % gp)

    # ---- Hooks ----------------------------------------------------------------------------------------------------
    info = rec["hookInfo"]
    check(f"{sym}: hook addresses as claimed, end in 2040, floorBps A=2500 / B=0, runtime 23,576 B",
          A == c["hookA"] and B == c["hookB"] and A.endswith("2040") and B.endswith("2040")
          and info["A"]["floorBps"] == 2500 and info["B"]["floorBps"] == 0
          and len(info["A"]["runtime"]) // 2 - 1 == 23576 == len(info["B"]["runtime"]) // 2 - 1,
          A=A, B=B, floor=[info["A"]["floorBps"], info["B"]["floorBps"]])
    out_dir = os.environ.get("FOUNDRY_OUT")
    if out_dir:
        art = json.loads((Path(out_dir) / "RangeCallHook.sol" / "RangeCallHook.json").read_text())["deployedBytecode"]
        ref = bytearray(bytes.fromhex(art["object"][2:]))
        for tag in ("A", "B"):
            raw = bytearray(bytes.fromhex(info[tag]["runtime"][2:]))
            for refs in art["immutableReferences"].values():
                for r in refs:
                    s0, ln = int(r["start"]), int(r["length"])
                    raw[s0:s0 + ln] = ref[s0:s0 + ln]
            check(f"{sym}: hook {tag} runtime equals the verifier's own build outside immutables", raw == ref)

    # ---- Series ticks from the openSeries calldata ------------------------------------------------------------------
    opens = [e for k, v in by.items() if k.startswith(f"{sym}.series.open") for e in v]
    ticks = set()
    for e in opens:
        w = C.words("0x" + e["tx"]["input"][10:])
        ticks.add((C.signed256(w[0]), C.signed256(w[1])))
    (lo, hi), = ticks
    check(f"{sym}: both series opened on ticks {c['ticks']}", [lo, hi] == c["ticks"] and len(opens) == 2)
    sL, sU = C.sqrt_price_at_tick(lo), C.sqrt_price_at_tick(hi)
    strike_px = usd_per_stock(sL if b0 else sU, b0)
    cap_px = usd_per_stock(sU if b0 else sL, b0)
    nums["strikePriceUSDG"], nums["capPriceUSDG"] = r6(strike_px), r6(cap_px)
    check(f"{sym}: strike / cap prices from exact TickMath", r6(strike_px) == c["strikePrice"] and r6(cap_px) == c["capPrice"],
          mine=[r6(strike_px), r6(cap_px)], claimed=[c["strikePrice"], c["capPrice"]])

    # ---- Deposits and escrow ----------------------------------------------------------------------------------------
    dep = {k: one(f"{k}.deposit") for k in ("writerA", "writerB", "plain")}
    paid = {}
    for k, who in (("writerA", writer_a), ("writerB", writer_b), ("plain", plain_lp)):
        e = dep[k]
        out_moves = sum(v for f, t, v in erc20_moves(e["receipt"], token) if f == who)
        bal_delta = e["before"]["erc20"][who][0] - e["after"]["erc20"][who][0]
        check(f"{sym}: {k} deposit stock paid from Transfer logs equals its balanceOf drop", out_moves == bal_delta,
              logs=out_moves, balance=bal_delta)
        paid[k] = out_moves
        conservation(e, token, f"{sym} {k} deposit")
    range_base = paid["plain"]
    escrow = paid["writerA"] - range_base
    ceil_floor = -((-range_base * 2500) // 10000)
    nums.update(rangeBase=range_base, escrowDeposited=escrow, ceilFloor=ceil_floor)
    hook_a_claim_delta = dep["writerA"]["after"]["pm6909"][A][0] - dep["writerA"]["before"]["pm6909"][A][0]
    check(f"{sym}: writer B paid the plain LP's range base; writer A paid range + ceil(base*2500/10000); hook A holds it "
          f"as PoolManager claims", paid["writerB"] == range_base and escrow == ceil_floor == c["escrow"]
          and range_base == c["rangeBase"] and hook_a_claim_delta == escrow,
          paid=paid, escrow=escrow, ceil=ceil_floor, hookAClaimDelta=hook_a_claim_delta)

    # ---- Bids --------------------------------------------------------------------------------------------------------
    bid = one("safe.bids")
    safe = bid["tx"]["to"].lower()
    sold = {h: logs_of(bid["receipt"], h, T["sold"]) for h in (A, B)}
    prem_a, prem_b = sold[A][0][0], sold[B][0][0]
    spent = bid["before"]["erc20"][safe][1] - bid["after"]["erc20"][safe][1]
    rights = [bid["after"]["hooks"][t]["rights"].get(safe) for t in ("A", "B")]
    check(f"{sym}: one Safe tx buys both rights; USDG spent = premium A + premium B", spent == prem_a + prem_b
          and [prem_a, prem_b] == [c["premA"], c["premB"]] and rights == [1, 1], premiums=[prem_a, prem_b], spent=spent)
    nums.update(premiumA=prem_a, premiumB=prem_b, bidGas=int(bid["receipt"]["gasUsed"], 16), safe=safe)

    # ---- Real path, knock-out -----------------------------------------------------------------------------------------
    marks = ev["pricePath"]["marks"]
    days = json.loads((ROOT / "research/stock-replay/results/01-days.json").read_text())["2026-11-23"]
    mid = days["midnightTs"]
    arch = {}
    for m in marks:
        blk = m["block"]
        if blk not in arch:
            hdr = a4663.rpc("eth_getBlockByNumber", hex(blk), False)
            prev = a4663.rpc("eth_getBlockByNumber", hex(blk - 1), False)
            nxt = a4663.rpc("eth_getBlockByNumber", hex(blk + 1), False)
            s0 = C.words(a4663.rpc("eth_call", {"to": pool, "data": C.selector("slot0()")}, hex(blk)))
            arch[blk] = dict(ts=int(hdr["timestamp"], 16), prevTs=int(prev["timestamp"], 16), nextTs=int(nxt["timestamp"], 16),
                             hash=hdr["hash"], sqrtP=s0[0], tick=C.signed256(s0[1]))
    bad_boundary, bad_mark = [], []
    for m in marks:
        x = arch[m["block"]]
        if m["kind"].startswith("hour"):
            target = mid + int(m["kind"][4:]) * 3600
            if not (x["prevTs"] < target <= x["ts"]):
                bad_boundary.append(m["kind"])
        if (m["sqrtPriceX96"], m["tick"], m["timestamp"], m["blockHash"]) != (x["sqrtP"], x["tick"], x["ts"], x["hash"]):
            bad_mark.append(m["kind"])
    check(f"{sym}: every one of the {len(marks)} marks equals the archive's end-of-block slot0, header and hash; hour marks "
          f"are the first block at or after each UTC hour", not bad_boundary and not bad_mark,
          badBoundary=bad_boundary, badMark=bad_mark)
    o = arch[FORK_BLOCK]
    check(f"{sym}: fork block is the last block before the term (ts < midnight <= next ts)",
          o["ts"] < mid <= o["nextTs"], ts=o["ts"], midnight=mid)
    (m,) = [m for m in marks if m["kind"] == "bid"]
    x = arch[m["block"]]
    check(f"{sym}: bid mark is the first block at or after 01:59:00 UTC", x["prevTs"] < days["bidTs"] <= x["ts"],
          block=m["block"], ts=x["ts"], prevTs=x["prevTs"])
    # stock-replay defines the decision block as the last block before 23:59:00 (01_fetch.py)
    (m,) = [m for m in marks if m["kind"] == "decision"]
    x = arch[m["block"]]
    nums["decisionBlock"] = dict(block=m["block"], ts=x["ts"], nextTs=x["nextTs"], target=days["exerciseTs"])
    check(f"{sym}: decision mark is the last block before 23:59:00 UTC (its own timestamp is 23:58:59)",
          x["ts"] < days["exerciseTs"] <= x["nextTs"], **nums["decisionBlock"])
    nums["openPriceUSDG"] = r6(usd_per_stock(o["sqrtP"], b0))
    check(f"{sym}: open price", nums["openPriceUSDG"] == c["openPrice"], mine=nums["openPriceUSDG"])

    # every path swap's limit is a real mark of its kind, and it lands on it
    kind_px = {m["kind"]: arch[m["block"]] for m in marks}
    path = [e for k, v in by.items() if k.startswith(f"{sym}.path.") for e in v]
    bad = []
    for e in path:
        kind = e["label"].split(".")[3]
        w = C.words("0x" + e["tx"]["input"][10:])
        limit = w[7]
        (sw,) = logs_of(e["receipt"], PM, T["pmSwap"])
        if limit != kind_px[kind]["sqrtP"] or sw[2] != limit or C.signed256(sw[4]) != kind_px[kind]["tick"] \
                or e["tx"]["from"].lower() != trader:
            bad.append(e["label"])
    check(f"{sym}: all {len(path)} path swaps are trader swaps whose sqrtPriceLimit is the archive slot0 of their mark and "
          f"end on the archive tick", not bad and len(path) > 0, bad=bad)
    swap_router = {e["tx"]["to"].lower() for e in path}
    end = rec["chainEnd"]
    labelled = all_labelled
    local_blocks = [b for b in end["blocks"] if b["number"] > FORK_BLOCK]
    unlabelled = [t for b in local_blocks for t in b["txs"] if t["hash"] not in labelled]
    other_swaps = [t for b in local_blocks for t in b["txs"] if t["to"] in swap_router and t["hash"] not in {e["hash"] for e in path}]
    check(f"{sym}: every transaction on the final branch is a labelled scenario tx; no swap outside the path replay",
          not unlabelled and not other_swaps, unlabelled=len(unlabelled), otherSwaps=len(other_swaps))
    # knock-out
    ko = [e for e in path if logs_of(e["receipt"], A, T["knocked"]) or logs_of(e["receipt"], B, T["knocked"])]
    ko_kinds = sorted({e["label"].split(".")[3] for e in ko})
    capped = (lambda t: t >= hi) if b0 else (lambda t: t < lo)
    bid_block = [m for m in marks if m["kind"] == "bid"][0]["block"]
    after_bid = sorted([m for m in marks if m["block"] > bid_block], key=lambda m: (m["block"], m["kind"]))
    first_cap = next(m for m in after_bid if capped(arch[m["block"]]["tick"]))
    ko_a = [e for e in ko if logs_of(e["receipt"], A, T["knocked"])]
    ko_b = [e for e in ko if logs_of(e["receipt"], B, T["knocked"])]
    plain_ko = [e for e in path if e["label"].endswith(".plain") and e["label"].split(".")[3] in ko_kinds]
    nums["knockOut"] = dict(mark=ko_kinds, realBlock=first_cap["block"], realTick=arch[first_cap["block"]]["tick"],
                            realUtcTs=arch[first_cap["block"]]["ts"], gasHookA=int(ko_a[0]["receipt"]["gasUsed"], 16),
                            gasHookB=int(ko_b[0]["receipt"]["gasUsed"], 16),
                            gasPlain=int(plain_ko[0]["receipt"]["gasUsed"], 16), txA=ko_a[0]["hash"],
                            claimFundedA=logs_of(ko_a[0]["receipt"], A, T["knocked"])[0][0],
                            claimFundedB=logs_of(ko_b[0]["receipt"], B, T["knocked"])[0][0])
    check(f"{sym}: both hooks knock out inside the trader swap to the first real mark beyond the cap "
          f"({c['koMark']}, real block {c['koRealBlock']})",
          ko_kinds == [first_cap["kind"]] == [c["koMark"]] and first_cap["block"] == c["koRealBlock"]
          and len(ko_a) == len(ko_b) == 1 and ko_a[0]["tx"]["from"].lower() == trader,
          koKinds=ko_kinds, firstCap=first_cap["kind"])
    swA = logs_of(ko_a[0]["receipt"], PM, T["pmSwap"])[0][:2]
    swP = logs_of(plain_ko[0]["receipt"], PM, T["pmSwap"])[0][:2]
    check(f"{sym}: knock-out swap gas {nums['knockOut']['gasHookA']} hooked vs {nums['knockOut']['gasPlain']} plain, and "
          f"the hooked BalanceDelta equals the plain pool's",
          [nums["knockOut"]["gasHookA"], nums["knockOut"]["gasPlain"]] == [c["koGasHooked"], c["koGasPlain"]] and swA == swP)
    cap_tick = arch[c["capBlock"]]["tick"] if c["capBlock"] in arch else None
    nums["replayCapBlock"] = dict(block=c["capBlock"], endTick=cap_tick, endsBeyondCap=capped(cap_tick))
    v3 = a4663.rpc("eth_getLogs", dict(fromBlock=hex(c["capBlock"]), toBlock=hex(c["capBlock"]), address=pool,
                                        topics=[T["v3Swap"]]))
    intra = [C.signed256(C.words(lg["data"])[4]) for lg in v3]
    nums["replayCapBlock"]["realSwapTicksInBlock"] = intra
    nums["replayCapBlock"]["anySwapEndedBeyondCap"] = any(capped(t) for t in intra)
    check(f"{sym}: replay cap block {c['capBlock']} ends at tick {c['capBlockTick']} (archive)", cap_tick == c["capBlockTick"],
          mine=cap_tick)
    nums["pathLabel"] = ("REAL path: 27 archive end-of-block marks replayed by one trader swap per pool; no constructed "
                         "sweep" if not bad and not other_swaps else "NOT confirmed")

    # ---- Decision branches -------------------------------------------------------------------------------------------
    focal = one("focal.exerciseFloorAfterKnockOut")
    ctrl = one("control.claimTwinB")
    claim_a = one("control.claimHookA")
    fail = one("fail.maxStrikeOneAtomLow")
    pend = one("fail.redeemWhileFloorPending")
    lapse = one("lapse.writerA.redeem")
    parents = {k: e["parentHash"] for k, e in (("focal", focal), ("control", ctrl), ("claimA", claim_a), ("fail", fail),
                                                ("pending", pend), ("lapse", lapse))}
    check(f"{sym}: focal, control, claim-on-A, failing, pending-redeem and lapse share one parent block",
          len(set(parents.values())) == 1, parents=parents)

    # focal
    to, op, inner, safe_tx_gas = decode_exec(focal["tx"]["input"])
    iw = C.words("0x" + inner[10:])
    ex = logs_of(focal["receipt"], A, T["exercised"])
    fs = logs_of(focal["receipt"], A, T["floor"])
    bought, strike, claim, ex_sqrt = ex[0]
    stock_to_safe = sum(v for f, t, v in erc20_moves(focal["receipt"], token) if t == safe)
    usdg_moves = erc20_moves(focal["receipt"], USDG)
    safe_before, safe_after = focal["before"]["erc20"][safe], focal["after"]["erc20"][safe]
    my_strike = C.strike_quote(bought, sL, sU, b0)
    ph_b = [PHASE[focal["before"]["hooks"][t]["phase"]] for t in ("A", "B")]
    ph_a = PHASE[focal["after"]["hooks"]["A"]["phase"]]
    nums["focal"] = dict(hash=focal["hash"], gas=int(focal["receipt"]["gasUsed"], 16), stockDelivered=stock_to_safe,
                         strike=strike, claim=claim, safeBefore=safe_before, safeAfter=safe_after,
                         pmDelta=[focal["after"]["erc20"][PM][i] - focal["before"]["erc20"][PM][i] for i in (0, 1)],
                         hookAClaims=[focal["before"]["pm6909"][A], focal["after"]["pm6909"][A]],
                         hookAERC20=[focal["before"]["erc20"][A], focal["after"]["erc20"][A]],
                         phasesBefore=ph_b, phaseAAfter=ph_a, floorSettled=fs, innerTo=to,
                         innerArgs=dict(id=iw[0], baseToBuy=iw[1], minBase=iw[2], minClaim=iw[3], maxStrike=iw[4]))
    check(f"{sym}: series A and twin B are KnockedOut at the focal parent block (eth_call phase at parent)",
          ph_b == ["KnockedOut", "KnockedOut"], phases=ph_b)
    check(f"{sym}: focal Safe tx calls hook A exerciseWithMinBase(1, e, e, ...) and succeeds",
          to == A and op == 0 and inner[:10] == SEL["exMin"] and iw[0] == 1 and iw[1] == iw[2] == escrow
          and int(focal["receipt"]["status"], 16) == 1 and logs_of(focal["receipt"], safe, T["execOk"]))
    check(f"{sym}: floor delivered = escrow = ceil(rangeBase x 25%) physically to the Safe (Transfer logs and balanceOf)",
          bought == escrow == stock_to_safe == safe_after[0] - safe_before[0] and fs == [[escrow, 0]],
          bought=bought, toSafe=stock_to_safe, balanceDelta=safe_after[0] - safe_before[0])
    check(f"{sym}: strike paid = strikeQuote(e) by exact TickMath = e x strike price (within 1 raw unit)",
          strike == my_strike and abs(Decimal(bought) / 10**18 * strike_px - Decimal(strike) / 10**6) <= Decimal("0.000001")
          and strike == iw[4], strike=strike, mine=my_strike, decimalProduct=str(Decimal(bought) / 10**18 * strike_px))
    check(f"{sym}: claim equals the knock-out's claimFunded; Safe USDG delta = claim - strike; status stays KnockedOut; "
          f"right burned", claim == nums["knockOut"]["claimFundedA"] and safe_after[1] - safe_before[1] == claim - strike
          and ph_a == "KnockedOut" and focal["before"]["hooks"]["A"]["rights"][safe] == 1
          and focal["after"]["hooks"]["A"]["rights"][safe] == 0, phaseAfter=ph_a)
    check(f"{sym}: focal headline numbers equal the claim", focal["hash"] == c["focal"]
          and nums["focal"]["gas"] == c["focalGas"] and [strike, claim] == [c["strike"], c["claim"]]
          and [safe_before, safe_after] == [c["safeBefore"], c["safeAfter"]]
          and (c["pmDelta"] is None or nums["focal"]["pmDelta"] == c["pmDelta"])
          and (c["hookAClaims"] is None or nums["focal"]["hookAClaims"] == c["hookAClaims"])
          and nums["focal"]["hookAERC20"] == [[0, 0], [0, 0]], mine=nums["focal"])
    conservation(focal, token, f"{sym} focal")
    conservation(focal, USDG, f"{sym} focal")
    nums["focal"]["usdgTransfers"] = usdg_moves

    # control
    cto, _, cinner, _ = decode_exec(ctrl["tx"]["input"])
    cp = logs_of(ctrl["receipt"], B, T["claimPaid"])
    cs_b, cs_a = ctrl["before"]["erc20"][safe], ctrl["after"]["erc20"][safe]
    nums["control"] = dict(hash=ctrl["hash"], gas=int(ctrl["receipt"]["gasUsed"], 16), stock=cs_a[0] - cs_b[0],
                           usdg=cs_a[1] - cs_b[1], stockTransfers=len(erc20_moves(ctrl["receipt"], token)))
    check(f"{sym}: control claim() on twin B delivers 0 shares (no stock Transfer, balanceOf unchanged) and the same "
          f"cash", cto == B and cinner[:10] == SEL["claim"] and nums["control"]["stock"] == 0
          and nums["control"]["stockTransfers"] == 0 and nums["control"]["usdg"] == cp[0][0] == claim
          == nums["knockOut"]["claimFundedB"], mine=nums["control"])
    check(f"{sym}: control hash/gas as claimed", ctrl["hash"].startswith(c["control"]) and nums["control"]["gas"] == c["controlGas"],
          mine=[ctrl["hash"], nums["control"]["gas"]])
    conservation(ctrl, token, f"{sym} control")
    conservation(ctrl, USDG, f"{sym} control")
    # claim() on A
    fsa = logs_of(claim_a["receipt"], A, T["floor"])
    ca = [claim_a["after"]["erc20"][safe][i] - claim_a["before"]["erc20"][safe][i] for i in (0, 1)]
    nums["claimOnA"] = dict(gas=int(claim_a["receipt"]["gasUsed"], 16), safeDelta=ca, floorSettled=fsa)
    check(f"{sym}: claim() on hook A pays the same cash, 0 shares, FloorSettled(1, 0, e)",
          ca == [0, claim] and fsa == [[0, escrow]] and (c["claimAGas"] is None or nums["claimOnA"]["gas"] == c["claimAGas"]),
          mine=nums["claimOnA"])
    # failing
    fto, _, finner, fgas = decode_exec(fail["tx"]["input"])
    fw = C.words("0x" + finner[10:])
    inner_calls = trace_find(fail["callTrace"], A) if "unsupported" not in fail["callTrace"] else []
    outs = [x.get("output", "")[:10] for x in inner_calls]
    top_err = fail["callTrace"].get("error")
    nums["failing"] = dict(hash=fail["hash"], gas=int(fail["receipt"]["gasUsed"], 16), status=int(fail["receipt"]["status"], 16),
                           logs=len(fail["receipt"]["logs"]), maxStrikeSent=fw[4], innerOutputs=outs,
                           safeTxGas=fgas, topFrameError=top_err, topFrameOutput=fail["callTrace"].get("output", "")[:140],
                           prestateTracer="anvil 1.3.5 returns {} for prestateTracer (diffMode or not); not used")
    ch_ok = bool(top_err) and fail["callTrace"]["to"].lower() == safe
    check(f"{sym}: failing tx (maxStrike = strike - 1) has status 0, no logs, inner revert StrikeAboveMax(), the top "
          f"frame reverts (so every write but gas/nonce is discarded), and every captured parent/child state is equal",
          nums["failing"]["status"] == 0 and nums["failing"]["logs"] == 0 and fw[4] == strike - 1 and fto == A
          and ERR["StrikeAboveMax()"] in outs and ch_ok and state_equal(fail), mine=nums["failing"])
    check(f"{sym}: failing hash/gas as claimed", fail["hash"].startswith(c["failPrefix"]) and fail["hash"].endswith(c["failSuffix"])
          and nums["failing"]["gas"] == c["failGas"], mine=[fail["hash"], nums["failing"]["gas"]])
    pc = trace_find(pend["callTrace"], A) if "unsupported" not in pend["callTrace"] else []
    nums["pendingRedeem"] = dict(hash=pend["hash"], status=int(pend["receipt"]["status"], 16),
                                 output=[x.get("output", "")[:10] for x in pc], topFrameError=pend["callTrace"].get("error"),
                                 sender=pend["tx"]["from"].lower())
    check(f"{sym}: writer A redeem while the floor is pending reverts FloorPending() (top frame) and every captured "
          f"state is equal", nums["pendingRedeem"]["status"] == 0 and ERR["FloorPending()"] in nums["pendingRedeem"]["output"]
          and nums["pendingRedeem"]["sender"] == writer_a and bool(nums["pendingRedeem"]["topFrameError"])
          and state_equal(pend), mine=nums["pendingRedeem"])
    # lapse
    lf = logs_of(lapse["receipt"], A, T["floor"])
    check(f"{sym}: if the holder does nothing, writer A's redeem at expiry releases e (FloorSettled(1, 0, e))",
          lf == [[0, escrow]] and lapse["timestamp"] >= ev["auction"]["expiry"])

    # ---- Holder vs twin at the decision mark -----------------------------------------------------------------------------
    dec = [m for m in marks if m["kind"] == "decision"][0]
    mark_px = usd_per_stock(arch[dec["block"]]["sqrtP"], b0)
    val = lambda s, u: Decimal(s) / 10**18 * mark_px + Decimal(u) / 10**6  # noqa: E731
    f_minus_c = val(stock_to_safe, (safe_after[1] - safe_before[1]) - nums["control"]["usdg"])
    nums["holder"] = dict(markUSDG=r6(mark_px), focalMinusControl=r6(f_minus_c),
                          afterPremiums=r6(f_minus_c - Decimal(prem_a - prem_b) / 10**6))
    check(f"{sym}: holder vs cash-only twin at the archive 23:59 mark", [nums["holder"][k] for k in
          ("markUSDG", "focalMinusControl", "afterPremiums")] == [c["mark"], c["focalMinusControl"], c["afterPremiums"]],
          mine=nums["holder"])

    # ---- Below cap ------------------------------------------------------------------------------------------------------
    ba, bb = one("belowCap.exercise.hookA"), one("belowCap.exercise.hookB")
    exa, exb = logs_of(ba["receipt"], A, T["exercised"])[0], logs_of(bb["receipt"], B, T["exercised"])[0]
    bmark = [m for m in marks if m["kind"] == ev["belowCap"]["mark"]][0]
    bpx = usd_per_stock(arch[bmark["block"]]["sqrtP"], b0)
    da = [ba["after"]["erc20"][safe][i] - ba["before"]["erc20"][safe][i] for i in (0, 1)]
    db = [bb["after"]["erc20"][safe][i] - bb["before"]["erc20"][safe][i] for i in (0, 1)]
    bdiff = Decimal(da[0] - db[0]) / 10**18 * bpx + Decimal(da[1] - db[1]) / 10**6
    nums["belowCap"] = dict(mark=bmark["kind"], realBlock=bmark["block"], markUSDG=r6(bpx), aBought=exa[0], bBought=exb[0],
                            claimA=exa[2], claimB=exb[2], strikeA=exa[1], strikeB=exb[1], aMinusB=r6(bdiff),
                            gasA=int(ba["receipt"]["gasUsed"], 16), sameParent=ba["parentHash"] == bb["parentHash"])
    check(f"{sym}: below cap, A takes remainder + floor and B the remainder, same claim, strikes = strikeQuote",
          exa[0] == exb[0] + escrow and exa[2] == exb[2] and da == [exa[0], exa[2] - exa[1]] and db == [exb[0], exb[2] - exb[1]]
          and exa[1] == C.strike_quote(exa[0], sL, sU, b0) and exb[1] == C.strike_quote(exb[0], sL, sU, b0)
          and [exa[0], exb[0], exa[2], nums["belowCap"]["gasA"]]
          == [c["belowA"], c["belowRemainder"], c["belowClaim"], c["belowGasA"]]
          and nums["belowCap"]["sameParent"], mine=nums["belowCap"])
    # the folder rounds each side to 6 dp before subtracting; the exact difference can differ in the last digit
    check(f"{sym}: below-cap A - B at the mark ({r6(bdiff)} exact vs claimed {c['belowDiff']}) within 0.000001",
          abs(bdiff - Decimal(c["belowDiff"])) <= Decimal("0.000001"), exact=str(bdiff))
    for e, nm in ((ba, "belowCap A"), (bb, "belowCap B")):
        conservation(e, token, f"{sym} {nm}")
        conservation(e, USDG, f"{sym} {nm}")

    # ---- Writers vs plain LP after expiry (same definitions as the README, recomputed) ----------------------------------
    outs = {}
    for k, who in (("writerA", writer_a), ("writerB", writer_b), ("plainLP", plain_lp)):
        (e,) = [x for lbl, v in by.items() if lbl.startswith(f"{sym}.expiry.{k}") for x in v]
        outs[k] = [e["after"]["erc20"][who][i] - e["before"]["erc20"][who][i] for i in (0, 1)]
        conservation(e, token, f"{sym} expiry {k}")
        conservation(e, USDG, f"{sym} expiry {k}")
    net = dict(writerA=[outs["writerA"][0] - paid["writerA"], outs["writerA"][1]],
               writerB=[outs["writerB"][0] - paid["writerB"], outs["writerB"][1]],
               plainLP=[outs["plainLP"][0] - paid["plain"], outs["plainLP"][1]])
    v = {k: val(*x) for k, x in net.items()}
    nums["writers"] = dict(received=outs, writerAMinusPlain=r6(v["writerA"] - v["plainLP"]),
                           writerBMinusPlain=r6(v["writerB"] - v["plainLP"]), writerAMinusB=r6(v["writerA"] - v["writerB"]),
                           identity=outs["writerA"][0] == outs["writerB"][0]
                           and outs["writerA"][1] - outs["writerB"][1] == prem_a - prem_b + strike)
    check(f"{sym}: writer vs plain LP numbers and the A-B identity", nums["writers"]["identity"]
          and [nums["writers"]["writerAMinusPlain"], nums["writers"]["writerBMinusPlain"]] == [c["writerA"], c["writerB"]]
          and nums["writers"]["writerAMinusB"] == r6(-(f_minus_c - Decimal(prem_a - prem_b) / 10**6)), mine=nums["writers"])

    # ---- Lifecycle conservation over the final branch -------------------------------------------------------------------
    start = end["startBlock"]
    logs = [lg for lg in end["transferLogs"] if int(lg["blockNumber"], 16) > start]
    res = {}
    for i, t in enumerate((token, USDG)):
        net = {}
        for lg in logs:
            if lg["address"].lower() != t or len(lg["topics"]) != 3:
                continue
            f, to_, amt = a40(lg["topics"][1]), a40(lg["topics"][2]), int(lg["data"], 16)
            net[f] = net.get(f, 0) - amt
            net[to_] = net.get(to_, 0) + amt
        deltas = {a: x["end"][i] - x["start"][i] for a, x in end["balances"].items()}
        res["USDG" if i else sym] = dict(sum=sum(deltas.values()), matches=all(deltas.get(a, 0) == net.get(a, 0) for a in set(deltas) | set(net)),
                                         supplyUnchanged=end["supply"][t][0] == end["supply"][t][1],
                                         logs=sum(1 for lg in logs if lg["address"].lower() == t),
                                         addresses=len([a for a in deltas if deltas[a]]))
    nums["lifecycle"] = dict(blocks=[start, end["head"]], firstBlockTransferLogs=sum(1 for lg in end["transferLogs"] if int(lg["blockNumber"], 16) == start), transferLogs=len(logs), perToken=res)
    check(f"{sym}: lifecycle conservation from post-funding to the end of the focal branch",
          nums["lifecycle"]["firstBlockTransferLogs"] == 0 and all(r["sum"] == 0 and r["matches"] and r["supplyUnchanged"] for r in res.values())
          and len(logs) == c["lifeLogs"] and [start, end["head"]] == c["lifeBlocks"], mine=nums["lifecycle"])


def compare_runs(a_dir, b_dir):
    out = {}
    for name in ("fork.json", "NVDA.json", "SPCX.json"):
        A = json.loads((a_dir / name).read_text())
        B = json.loads((b_dir / name).read_text())
        diffs = []

        def walk(x, y, p):
            if isinstance(x, dict) and isinstance(y, dict):
                for k in set(x) | set(y):
                    walk(x.get(k, "<missing>"), y.get(k, "<missing>"), p + "." + str(k))
            elif isinstance(x, list) and isinstance(y, list) and len(x) == len(y):
                for i, (u, w) in enumerate(zip(x, y)):
                    walk(u, w, f"{p}[{i}]")
            elif x != y:
                diffs.append(p)
        walk(A, B, "")
        kinds = {}
        for p in diffs:
            leaf = re.sub(r"\[\d+\]", "", p.rsplit(".", 1)[-1])
            kinds[leaf] = kinds.get(leaf, 0) + 1
        out[name] = dict(differingLeaves=len(diffs), byKey=kinds)
    return out


def hygiene():
    secrets = []
    for k, v in os.environ.items():
        if k.startswith("CHAINSTACK_RPC_") and v.strip():
            u = v.strip().strip('"').strip("'")
            secrets.append(u)
            m = re.match(r"https?://([^/]+)(/.*)?", u)
            if m:
                secrets.append(m.group(1))
                for seg in (m.group(2) or "").split("/"):
                    if len(seg) >= 8:
                        secrets.append(seg)
    roots = ["Users", "private", "tmp", "home", "Volumes"]
    pats = [re.compile("/" + r + "/") for r in roots] + [re.compile("http" + r"s?://(?!127\.0\.0\.1)")]
    hits = {}
    for p in sorted(FOLDER.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts:
            continue
        text = p.read_text(errors="replace")
        n_secret = sum(text.count(s) for s in secrets)
        n_path = sum(len(x.findall(text)) for x in pats)
        if n_secret or n_path:
            hits[str(p.relative_to(FOLDER))] = dict(secretHits=n_secret, pathOrUrlHits=n_path)
    return dict(secretStringsChecked=len(secrets), filesWithHits=hits)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True, type=Path)
    ap.add_argument("--evidence", required=True, type=Path)
    ap.add_argument("--claimed", required=True, type=Path)
    ap.add_argument("--rerun", type=Path, action="append", default=[])
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    raw = json.loads(a.raw.read_text())
    a4663 = C.Archive("CHAINSTACK_RPC_4663")
    a1 = C.Archive("CHAINSTACK_RPC_1")
    check("archive 4663 answers chain id 4663", int(a4663.rpc("eth_chainId"), 16) == 4663)
    check("archive 1 answers chain id 1", int(a1.rpc("eth_chainId"), 16) == 1)
    fork_claim = json.loads((a.claimed / "fork.json").read_text())
    # PoolManager bytecode against Ethereum's PoolManager, immutables aside
    rh = bytes.fromhex(a4663.rpc("eth_getCode", PM, hex(FORK_BLOCK))[2:])
    eth = bytes.fromhex(a1.rpc("eth_getCode", ETH_PM, "latest")[2:])
    diff = [i for i in range(min(len(rh), len(eth))) if rh[i] != eth[i]]
    own_rh = [m.start() for m in re.finditer(re.escape(bytes.fromhex(PM[2:])), rh)]
    own_eth = [m.start() for m in re.finditer(re.escape(bytes.fromhex(ETH_PM[2:])), eth)]
    inside = all(any(s <= i < s + 20 for s in own_rh) for i in diff) and own_rh == own_eth
    REPORT["numbers"]["poolManagerVsEthereum"] = dict(bytes4663=len(rh), bytesEthereum=len(eth), differingBytes=len(diff),
                                                      selfAddressOffsets=own_rh)
    check("4663 PoolManager runtime equals Ethereum's official PoolManager except its own-address immutable",
          len(rh) == len(eth) and inside, **REPORT["numbers"]["poolManagerVsEthereum"])
    all_labelled = {t["hash"] for rec in raw["tokens"].values() for t in rec["txs"]}
    for sym in ("NVDA", "SPCX"):
        rec = raw["tokens"][sym]
        ev = json.loads((a.evidence / f"{sym}.json").read_text())
        verify_token(sym, rec, ev, a.claimed, fork_claim[sym], a4663, all_labelled)
    # anvil state edits the scenario sent
    methods = sorted({w["method"] for w in raw["anvilWrites"]})
    deal_targets = sorted({(w["params"][0].lower(), w["params"][1].lower()) for w in raw["anvilWrites"]
                           if w["method"] == "anvil_dealERC20"})
    REPORT["numbers"]["rpcMethods"] = raw["rpcMethods"]
    REPORT["numbers"]["anvilStateEdits"] = dict(methods=methods, dealERC20Count=sum(1 for w in raw["anvilWrites"]
                                                                                    if w["method"] == "anvil_dealERC20"))
    check("the only state edit the scenario sent is anvil_dealERC20 (no setStorageAt/setCode/impersonation)",
          methods == ["anvil_dealERC20"], methods=methods, targets=len(deal_targets))
    REPORT["repeatability"] = {f"{a.claimed.name} vs {r.name}": compare_runs(a.claimed, r) for r in a.rerun + [a.evidence]}
    for k, v in REPORT["repeatability"].items():
        only_hashes = all(set(x["byKey"]) <= {"blockHash", "parentBlockHash"} for x in v.values())
        check(f"repeatability {k}: only local block-hash fields differ", only_hashes,
              counts={n: x["differingLeaves"] for n, x in v.items()})
    REPORT["hygiene"] = hygiene()
    check("hygiene: no endpoint string, absolute local path or non-local URL anywhere under research/stock-floor",
          not REPORT["hygiene"]["filesWithHits"], **REPORT["hygiene"])
    REPORT["archiveCalls"] = dict(chain4663=a4663.calls, chain1=a1.calls)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(REPORT, indent=2, default=str) + "\n")
    n_fail = len(REPORT["mismatches"])
    print(f"{len(REPORT['checks'])} checks, {n_fail} failed; archive calls {REPORT['archiveCalls']}")
    sys.exit(1 if n_fail else 0)


if __name__ == "__main__":
    main()
