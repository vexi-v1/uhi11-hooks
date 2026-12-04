#!/usr/bin/env python3
"""Independent re-derivation of results/ranking.json, results/days.json and results/term.json from an Ethereum
archive node (read-only), with code written from PREREG.json alone.

  CHAINSTACK_RPC_1=<archive endpoint> python3 research/floor-btc/check/data_check.py --out <new json file>

It does not read ../cache and does not import ../data.mjs. It compares its own numbers with ../results at the end.
Eligible pools only (USDC); the USDT side table is not recomputed.
"""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import chainio as C  # noqa: E402

RES = HERE.parent / "results"
WBTC = "0x2260fac5e5542a773aa44fbcfedf7c193bc2c599"
CBBTC = "0xcbb7c0000ab88b473b1f5afd9ef808440eed33bf"
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
V3F = "0x1f98431c8ad98523631ae4a59f267346ea31f984"
PM = "0x000000000004444c5dc75cb358380d2e3de08a90"
V4_FROM = 21_688_329
PIN_TS = 1796256000  # 2026-12-03T00:00:00Z
DAY = 86400
V3_SWAP = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
V4_SWAP = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"
V4_INIT = C.keccak_text("Initialize(bytes32,address,address,uint24,int24,address,uint160,int24)")

A = C.Archive()
_ts = {}


def ts(b):
    if b not in _ts:
        _ts[b] = int(A.rpc("eth_getBlockByNumber", hex(b), False)["timestamp"], 16)
    return _ts[b]


def at_or_after(t, lo=20_000_000, hi=None):
    """First block with timestamp >= t (interpolation then bisection)."""
    hi = hi or int(A.rpc("eth_blockNumber"), 16)
    while hi - lo > 1:
        tl, th = ts(lo), ts(hi)
        if tl >= t:
            return lo
        guess = lo + int((t - tl) * (hi - lo) / max(1, th - tl))
        guess = min(hi - 1, max(lo + 1, guess))
        # bracket around the guess
        if ts(guess) >= t:
            hi = guess
            g2 = max(lo + 1, guess - 3)
            if g2 < hi and ts(g2) < t:
                lo = g2
        else:
            lo = guess
            g2 = min(hi - 1, guess + 3)
            if g2 > lo and ts(g2) >= t:
                hi = g2
    return hi if ts(lo) < t else lo


def eth_call_words(to, sig, args_hex, block):
    return C.words(A.call(to, C.selector(sig) + args_hex, block))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    assert A.rpc("eth_chainId") == "0x1"
    head = int(A.rpc("eth_blockNumber"), 16)
    out = {}

    pin = at_or_after(PIN_TS, hi=head) - 1
    rank_from = at_or_after(PIN_TS - 30 * DAY, hi=pin)
    assert ts(pin) < PIN_TS <= ts(pin + 1) and ts(rank_from - 1) < PIN_TS - 30 * DAY <= ts(rank_from)
    out["pin"] = dict(block=pin, ts=ts(pin), nextTs=ts(pin + 1), rankFrom=rank_from, rankFromTs=ts(rank_from))

    # ---- candidates (USDC only) --------------------------------------------------------------------------------
    cands = []
    for btc_name, btc in (("WBTC", WBTC), ("cbBTC", CBBTC)):
        t0, t1 = sorted([btc, USDC], key=lambda x: int(x, 16))
        for fee in (100, 500, 3000, 10000):
            w = eth_call_words(V3F, "getPool(address,address,uint24)", C.addr_word(t0) + C.addr_word(t1) + C.word(fee), pin)
            p = "0x%040x" % w[0]
            if int(p, 16):
                cands.append(dict(venue="v3", btc=btc_name, fee=fee, pool=p))
    code_before = A.rpc("eth_getCode", PM, hex(V4_FROM - 1))
    code_at = A.rpc("eth_getCode", PM, hex(V4_FROM))
    out["poolManagerDeploy"] = dict(codeBytesBefore=len(code_before) // 2 - 1, codeBytesAt=len(code_at) // 2 - 1)
    inits = C.logs_adaptive(A, dict(address=PM, topics=[V4_INIT, None, ["0x" + C.addr_word(WBTC), "0x" + C.addr_word(USDC)],
                                                       ["0x" + C.addr_word(USDC), "0x" + C.addr_word(CBBTC)]]),
                            V4_FROM, pin, step=500_000)
    for lg in inits:
        c0, c1 = C.topic_addr(lg["topics"][2]), C.topic_addr(lg["topics"][3])
        w = C.words(lg["data"])
        name = "WBTC" if (c0, c1) == (WBTC, USDC) else "cbBTC" if (c0, c1) == (USDC, CBBTC) else None
        if name:
            cands.append(dict(venue="v4", btc=name, fee=w[0], tickSpacing=C.s256(w[1]), hooks="0x%040x" % w[2],
                              pool=lg["topics"][1]))
    out["v4InitLogsMatchingTopicFilter"] = len(inits)

    v3 = [c["pool"] for c in cands if c["venue"] == "v3"]
    v4 = [c["pool"] for c in cands if c["venue"] == "v4"]
    v3logs = C.logs_adaptive(A, dict(address=v3, topics=[V3_SWAP]), rank_from, pin, step=10_000)
    v4logs = C.logs_adaptive(A, dict(address=PM, topics=[V4_SWAP, v4]), rank_from, pin, step=10_000) if v4 else []
    for c in cands:
        if c["venue"] == "v3":
            ss = [C.v3_swap(l) for l in v3logs if l["address"].lower() == c["pool"]]
        else:
            ss = [C.v4_swap(l) for l in v4logs if l["topics"][1] == c["pool"]]
        usdc_is0 = int(USDC, 16) < int(WBTC if c["btc"] == "WBTC" else CBBTC, 16)
        c["swaps"] = len(ss)
        c["volumeRaw"] = sum(abs(s["amount0"] if usdc_is0 else s["amount1"]) for s in ss)
    cands.sort(key=lambda c: -c["volumeRaw"])
    theirs = {c["pool"]: c for c in json.loads((RES / "ranking.json").read_text())["candidates"] if c["stable"] == "USDC"}
    mism = [c["pool"] for c in cands if c["pool"] not in theirs or int(theirs[c["pool"]]["volumeRaw"]) != c["volumeRaw"]
            or theirs[c["pool"]]["swaps"] != c["swaps"]]
    missing_from_mine = sorted(set(theirs) - {c["pool"] for c in cands})
    out["ranking"] = dict(candidatesUSDC=len(cands), v3=len(v3), v4=len(v4), swapLogs=dict(v3=len(v3logs), v4=len(v4logs)),
                          top=[dict(c, volumeUSDC=str(Fraction(c["volumeRaw"], 10**6).__float__())) for c in cands[:8]],
                          mismatchesVsResults=mism, theirsNotFoundHere=missing_from_mine)
    win = cands[0]
    out["winner"] = win["pool"]

    # ---- day rule on the winner (expects v3, WBTC = token0) -------------------------------------------------
    assert win["venue"] == "v3"
    t0 = "0x%040x" % eth_call_words(win["pool"], "token0()", "", pin)[0]
    t1 = "0x%040x" % eth_call_words(win["pool"], "token1()", "", pin)[0]
    dec = [eth_call_words(x, "decimals()", "", pin)[0] for x in (t0, t1)]
    out["winnerTokens"] = dict(token0=t0, token1=t1, decimals=dec)
    assert t0 == WBTC and t1 == USDC and dec == [8, 6]
    mids = [PIN_TS - (60 - i) * DAY for i in range(60)]
    bounds = {}
    lo = 20_000_000
    for m in mids:
        o = at_or_after(m, lo=lo, hi=pin + 1) - 1
        bnd = dict(opening=o, bid=at_or_after(m + 7140, lo=o, hi=pin + 1), decision=at_or_after(m + 86340, lo=o, hi=pin + 1) - 1,
                   end=at_or_after(m + DAY, lo=o, hi=pin + 1) - 1)
        bounds[m] = bnd
        lo = o
    first = bounds[mids[0]]["opening"]
    swaps = [C.v3_swap(l) for l in C.logs_adaptive(A, dict(address=win["pool"], topics=[V3_SWAP]), first + 1, pin, step=10_000)]
    swaps.sort(key=lambda s: (s["block"], s["logIndex"]))
    rows = []
    for m in mids:
        b = bounds[m]
        w = eth_call_words(win["pool"], "slot0()", "", b["opening"])
        o_sqrt, o_tick = w[0], C.s256(w[1])
        day_sw = [s for s in swaps if b["opening"] < s["block"] <= b["end"]]
        hi_s = max(day_sw, key=lambda s: s["sqrt"]) if day_sw else None
        hi_sqrt = max(o_sqrt, hi_s["sqrt"]) if hi_s else o_sqrt
        rise = Fraction(hi_sqrt * hi_sqrt, o_sqrt * o_sqrt) - 1
        center = -((-o_tick) // 10) * 10
        near, far = center + 200, center + 690
        pre = [s for s in day_sw if s["block"] <= b["bid"]]
        ent_pre = any(s["tick"] >= near for s in pre)
        u_bid = pre[-1]["tick"] if pre else o_tick
        reason = "entered before bid" if ent_pre else ("too close" if near - u_bid < 50 else None)
        rows.append(dict(date=__import__("datetime").datetime.fromtimestamp(m, __import__("datetime").timezone.utc).strftime("%Y-%m-%d"), **b, swaps=len(day_sw),
                         openSqrt=o_sqrt, openTick=o_tick, highSqrt=hi_sqrt, highTx=hi_s["tx"] if hi_s and hi_s["sqrt"] > o_sqrt else None,
                         highBlock=hi_s["block"] if hi_s and hi_s["sqrt"] > o_sqrt else None,
                         risePct=float(rise * 100), near=near, far=far,
                         maxTickInDay=max([s["tick"] for s in day_sw] + [o_tick]),
                         anySwapInRange=any(s["tick"] >= near for s in day_sw),
                         anySwapBeyondCap=any(s["tick"] >= far for s in day_sw),
                         anyPostBidSwapBeyondCap=any(s["tick"] >= far and s["block"] > b["bid"] for s in day_sw),
                         skip=reason))
    ranked = sorted(rows, key=lambda r: (-r["risePct"], r["date"]))
    chosen = next(r for r in ranked if r["skip"] is None)
    theirs_days = json.loads((RES / "days.json").read_text())
    tmap = {r["date"]: r for r in theirs_days["days"]}
    day_mism = []
    for r in rows:
        t = tmap[r["date"]]
        for k_m, k_t in (("opening", "opening"), ("bid", "bid"), ("decision", "decision"), ("end", "end"), ("swaps", "swaps"),
                         ("openTick", "openTick"), ("near", "nearU"), ("far", "farU")):
            if r[k_m] != t[k_t]:
                day_mism.append((r["date"], k_m, r[k_m], t[k_t]))
        if str(r["openSqrt"]) != t["openSqrtPriceX96"] or str(r["highSqrt"]) != t["highSqrtPriceX96"]:
            day_mism.append((r["date"], "sqrt", None, None))
        if (r["skip"] is None) != t["eligible"]:
            day_mism.append((r["date"], "eligibility", r["skip"], t["skip"]))
        if abs(r["risePct"] - float(t["risePct"])) > 1e-4:
            day_mism.append((r["date"], "rise", r["risePct"], t["risePct"]))
    out["days"] = dict(n=len(rows), eligible=sum(r["skip"] is None for r in rows), chosen=chosen["date"],
                       chosenRisePct=chosen["risePct"], chosenHighTx=chosen["highTx"], chosenHighBlock=chosen["highBlock"],
                       top5=[(r["date"], round(r["risePct"], 4), r["skip"]) for r in ranked[:5]],
                       daysWithSwapInRange=sum(r["anySwapInRange"] for r in rows),
                       daysWithSwapBeyondCap=sum(r["anySwapBeyondCap"] for r in rows),
                       daysWithPostBidSwapBeyondCap=sum(r["anyPostBidSwapBeyondCap"] for r in rows),
                       maxRisePctAnyDay=max(r["risePct"] for r in rows),
                       chosenMatchesResults=chosen["date"] == theirs_days["chosen"], mismatchesVsResults=day_mism)

    # ---- chosen day: high tx, reversal, marks -----------------------------------------------------------------
    c = chosen
    hb = c["highBlock"]
    nxt = [s for s in swaps if s["block"] > hb][:1]
    out["highSpike"] = dict(block=hb, tx=c["highTx"],
                            usdcAtHigh=float(C.usdc_per_btc(c["highSqrt"])),
                            prevSwap=[float(C.usdc_per_btc(s["sqrt"])) for s in swaps if s["block"] < hb][-1:],
                            nextSwap=[dict(block=s["block"], tx=s["tx"], usdc=float(C.usdc_per_btc(s["sqrt"]))) for s in nxt],
                            swapsInHighBlock=sum(1 for s in swaps if s["block"] == hb))
    mid = next(m for m in mids if bounds[m]["opening"] == c["opening"])
    wanted = [("opening", c["opening"])] + [(f"hour{h:02d}", at_or_after(mid + h * 3600, lo=c["opening"], hi=c["end"] + 1))
                                            for h in range(1, 24)] + [("bid", c["bid"]), ("decision", c["decision"])]
    term = json.loads((RES / "term.json").read_text())
    tm = {(m["kind"], m["block"]): m for m in term["marks"]}
    mark_mism, marks = [], []
    for kind, blk in wanted:
        w = eth_call_words(win["pool"], "slot0()", "", blk)
        liq = eth_call_words(win["pool"], "liquidity()", "", blk)[0]
        h = A.rpc("eth_getBlockByNumber", hex(blk), False)
        mk = dict(kind=kind, block=blk, hash=h["hash"], ts=int(h["timestamp"], 16), sqrt=w[0], tick=C.s256(w[1]), liquidity=liq)
        last = [s for s in swaps if s["block"] <= blk][-1]
        mk["foldEqualsSlot0"] = last["sqrt"] == w[0] and last["tick"] == mk["tick"]
        marks.append(mk)
        t = tm.get((kind, blk))
        if not t or t["blockHash"] != mk["hash"] or int(t["sqrtPriceX96"]) != mk["sqrt"] or t["tick"] != mk["tick"] \
                or int(t["liquidity"]) != liq or t["timestamp"] != mk["ts"]:
            mark_mism.append(kind)
    out["marks"] = dict(count=len(marks), mismatchesVsTerm=mark_mism, termMarksCount=len(term["marks"]),
                        allFold=all(m["foldEqualsSlot0"] for m in marks),
                        postBidEnteredRange=[m["kind"] for m in marks if m["block"] > c["bid"] and m["tick"] >= c["near"]],
                        postBidBeyondCap=[m["kind"] for m in marks if m["block"] > c["bid"] and m["tick"] >= c["far"]],
                        maxPostBidMark=max(((m["tick"], m["kind"]) for m in marks if m["block"] > c["bid"])),
                        decision=dict(block=c["decision"], tick=marks[-1]["tick"], usdc=float(C.usdc_per_btc(marks[-1]["sqrt"]))),
                        strikeUSDC=float(C.usdc_per_btc(C.sqrt_at(c["near"]))), capUSDC=float(C.usdc_per_btc(C.sqrt_at(c["far"]))),
                        openUSDC=float(C.usdc_per_btc(c["openSqrt"])))
    out["rpcCalls"] = A.calls
    if a.out.exists():
        raise SystemExit("--out must be new")
    a.out.write_text(json.dumps(out, indent=2, default=str) + "\n")
    print(json.dumps({k: out[k] for k in ("pin", "winner", "days", "marks", "highSpike")}, indent=1, default=str))
    print("ranking", json.dumps({k: v for k, v in out["ranking"].items() if k != "top"}, default=str))
    for t in out["ranking"]["top"]:
        print(t["venue"], t["btc"], t["fee"], t["pool"], t["swaps"], t["volumeUSDC"])


if __name__ == "__main__":
    main()
