#!/usr/bin/env python3
"""Step 5: the counter-arguments, measured (NOT part of the pre-registered verdict).

(a) Aggregator: on every physical-delivery term (the only terms where the buyer's route changes the comparison), the
    size order is split greedily in 10% chunks across every liquid venue of the token that answers a quote at that
    block: the study pool, other v3 USDG pools (QuoterV2), v3 stock/WETH pools (QuoterV2, WETH bought on the v3
    WETH/USDG 0.01% pool), v4 USDG and v4 native-ETH pools (V4Quoter, hooks simulated by the quoter). saved_agg replaces
    saved; buyer means are recomputed (writer unchanged).
(b) TWAP lower bound: 10 equal slices at the exercise-block state, full recovery between slices (from 03-quotes.json).
(c) Recovery evidence: on the cached swap paths, single swaps in the last 30 days before the pinned head that moved the
    stock price up by >= 20 / 50 bp; fraction of the move reverted 60 s, 600 s, 3600 s later.
(d) Range size: the writer's range of S stock as a share of the pool's active liquidity at the exercise block.
Output: results/05-counter.json
"""
import math
from bisect import bisect_right
from statistics import mean, median

import dr_common as D
from callcache import CallCache
from rpcx import Rpc

BP = 1e4
SEL_V4_QEOS = "58733073"
ETH = "0x0000000000000000000000000000000000000000"
BLOCK30D = 105259238  # first block >= head - 30 d (research/stock-pools/results/04-top.json pin)

VENUES = {
    "NVDA": [
        {"id": "v3 NVDA/WETH 0.05%", "kind": "v3", "pool": "0x62ab521f71431f78ac374cdbadc6cda3c8916b6c", "quote": D.WETH, "fee": 500},
        {"id": "v3 NVDA/WETH 0.3%", "kind": "v3", "pool": "0xc0be1cb0f674d9737c72b2a63fc542361185b807", "quote": D.WETH, "fee": 3000},
        {"id": "v3 NVDA/USDG 0.3%", "kind": "v3", "pool": "0xb944cec30bd4175855215d767adc81f39e5f7e2b", "quote": D.USDG, "fee": 3000},
        {"id": "v4 NVDA/ETH 0.05%", "kind": "v4", "key": (ETH, "0xd0601ce157db5bdc3162bbac2a2c8af5320d9eec", 500, 10, ETH), "quote": ETH},
        {"id": "v4 NVDA/USDG 0.3%", "kind": "v4", "key": (D.USDG, "0xd0601ce157db5bdc3162bbac2a2c8af5320d9eec", 3000, 60, ETH), "quote": D.USDG},
        {"id": "v4 NVDA/USDG dyn-fee hook", "kind": "v4", "key": (D.USDG, "0xd0601ce157db5bdc3162bbac2a2c8af5320d9eec", 8388608, 10, "0x66622f77b797d506e5376f7798b67ab288966080"), "quote": D.USDG},
    ],
    "ANT": [
        {"id": "v4 ANT/USDG 0.25%", "kind": "v4", "key": (D.USDG, "0xbbb6c29bcc3a1028a2b54310df73f4f7a3bcb373", 2500, 25, ETH), "quote": D.USDG},
        {"id": "v3 ANT/WETH 0.3%", "kind": "v3", "pool": "0x6505175bf96502ff5e453b00b4108151b6f093ed", "quote": D.WETH, "fee": 3000},
        {"id": "v3 ANT/USDG 0.3%", "kind": "v3", "pool": "0x0ff3e9a6114a1c1e7a6490a5d9bc250990046400", "quote": D.USDG, "fee": 3000},
    ],
    "SPCX": [
        {"id": "v3 SPCX/WETH 0.05%", "kind": "v3", "pool": "0xc3c9f0171490ef0f4536fe493f3b0ebb5ee0cb5e", "quote": D.WETH, "fee": 500},
        {"id": "v3 SPCX/USDG 0.3%", "kind": "v3", "pool": "0xeb07d9587efd1778dfb9c385ec43ef6d5f9fe401", "quote": D.USDG, "fee": 3000},
        {"id": "v4 SPCX/USDG dyn-fee hook ts60", "kind": "v4", "key": ("0x4a0e65a3eccec6dbe60ae065f2e7bb85fae35eea", D.USDG, 8388608, 60, "0xc15b155a3094934171a15625d1a80aba267b6080"), "quote": D.USDG},
        {"id": "v4 SPCX/USDG 1%", "kind": "v4", "key": ("0x4a0e65a3eccec6dbe60ae065f2e7bb85fae35eea", D.USDG, 10000, 200, ETH), "quote": D.USDG},
        {"id": "v4 SPCX/USDG dyn-fee hook ts10", "kind": "v4", "key": ("0x4a0e65a3eccec6dbe60ae065f2e7bb85fae35eea", D.USDG, 8388608, 10, "0x5eb87f69be00df39981622fd60a8de4b7837e080"), "quote": D.USDG},
    ],
    "QQQ": [
        {"id": "v3 QQQ/WETH 0.3%", "kind": "v3", "pool": "0xa40d00a55d43ba2d188039dcf88bd68f4f133e78", "quote": D.WETH, "fee": 3000},
        {"id": "v3 QQQ/USDG 0.3%", "kind": "v3", "pool": "0xebd78dcfc8a6b3a696f1e191ad1ff321f9579f79", "quote": D.USDG, "fee": 3000},
    ],
}


def int24_word(x):
    return D.uint_word(x % (1 << 256))


def v4_quote_out(key, stock, amount):
    c0, c1, fee, ts, hooks = key
    zero_for_one = stock.lower() == c1.lower()  # paying currency0 to receive the stock (currency1)
    body = (D.addr_word(c0) + D.addr_word(c1) + D.uint_word(fee) + int24_word(ts) + D.addr_word(hooks)
            + D.uint_word(1 if zero_for_one else 0) + D.uint_word(amount) + D.uint_word(8 * 32) + D.uint_word(0))
    return "0x" + SEL_V4_QEOS + D.uint_word(32) + body


def venue_call(v, stock, amount, block):
    if v["kind"] == "v3":
        return (D.QUOTER_V2, D.q_exact_output_single(v["quote"] if v["quote"] != ETH else D.WETH, stock, amount, v["fee"]), block)
    return (D.V4_QUOTER, v4_quote_out(v["key"], stock, amount), block)


def main():
    r = Rpc()
    cc = CallCache(r, "counter")
    terms = D.read_json(D.RESULTS / "02-terms.json")
    quotes = D.read_json(D.RESULTS / "03-quotes.json")["tokens"]
    pools = D.read_json(D.RESULTS / "00-quoter.json")["pools"]
    weth_fee = int(r.eth_call(D.WETH_USDG_V3, "0xddca3f43", D.HEAD), 16)
    out = {"aggregator": {}, "twap": {}, "recovery": {}, "rangeShare": {}}

    main_venue = lambda t: {"id": "study pool (v3 USDG 0.05%)", "kind": "v3", "pool": t["pool"], "quote": D.USDG, "fee": 500}
    jobs = []  # (sym, q, amountKey, amount, venues)
    for t in D.TOKENS:
        sym = t["symbol"]
        byd = {tr["date"]: tr for tr in terms[sym] if tr.get("eligible")}
        for q in quotes[sym]:
            tr = byd[q["date"]]
            if not (tr["outcome"] == "exercise" and tr["physicalBase"] > 0) or None in (q["QA_E"], q["QAue_E"], q["Qshort_E"]):
                continue
            for name, amt in (("A", q["A"]), ("short", q["short"])):
                if amt > 0:
                    jobs.append((t, tr, q, name, amt))
    items = []
    for t, tr, q, name, amt in jobs:
        E = tr["lateBlock"]
        for v in [main_venue(t)] + VENUES[t["symbol"]]:
            for k in range(1, 11):
                items.append(venue_call(v, t["token"], amt * k // 10, E))
        items.append((D.WETH_USDG_V3, "0x" + D.SEL_SLOT0, E))
        items.append((t["pool"], "0x" + D.SEL_LIQ, E))
    print("aggregator items", len(items), flush=True)
    cc.fetch(items)

    def dec_amount(v):
        if v is None or v.startswith("ERR:"):
            return None
        return int(D.words(v)[0], 16)

    weth_items, allocs = [], []
    for t, tr, q, name, amt in jobs:
        E = tr["lateBlock"]
        sq = int(D.words(cc.get(D.WETH_USDG_V3, "0x" + D.SEL_SLOT0, E))[0], 16)
        x = (sq / 2 ** 96) ** 2  # token1 per token0 raw; WETH/USDG pool: token0 = WETH? checked below
        curves = []
        for v in [main_venue(t)] + VENUES[t["symbol"]]:
            c = [0] + [dec_amount(cc.get(*venue_call(v, t["token"], amt * k // 10, E))) for k in range(1, 11)]
            if any(z is None for z in c[1:]):
                # venue usable only up to its last fillable chunk
                kmax = next((k - 1 for k in range(1, 11) if c[k] is None), 10)
                c = c[:kmax + 1]
            if len(c) > 1:
                curves.append((v, c))
        allocs.append((t, tr, q, name, amt, curves, x))

    # WETH/USDG pool orientation and price (USDG per WETH)
    t0 = "0x" + r.eth_call(D.WETH_USDG_V3, "0x0dfe1681", D.HEAD)[-40:]
    weth_is0 = t0 == D.WETH
    results = []
    for t, tr, q, name, amt, curves, x in allocs:
        usdg_per_weth = (x if weth_is0 else 1 / x) * 10 ** (18 - 6) / (1 - weth_fee / 1e6)
        def usd(v, raw):
            return raw / 1e6 if v["quote"] == D.USDG else raw / 1e18 * usdg_per_weth
        take = {id(v): 0 for v, _ in curves}
        for _ in range(10):
            best, bestc = None, None
            for v, c in curves:
                k = take[id(v)]
                if k + 1 < len(c):
                    inc = usd(v, c[k + 1]) - usd(v, c[k])
                    if bestc is None or inc < bestc:
                        best, bestc = v, inc
            if best is None:
                break
            take[id(best)] += 1
        filled = sum(take.values())
        usdg = sum(c[take[id(v)]] for v, c in curves if v["quote"] == D.USDG)
        weth = sum(c[take[id(v)]] for v, c in curves if v["quote"] != D.USDG)
        alloc = {v["id"]: take[id(v)] * 10 for v, c in curves if take[id(v)]}
        results.append({"t": t, "tr": tr, "q": q, "name": name, "amt": amt, "filled": filled, "usdg": usdg, "weth": weth,
                        "alloc": alloc, "venuesQuoted": [v["id"] for v, _ in curves]})
        if weth > 0:
            weth_items.append((D.QUOTER_V2, D.q_exact_output_single(D.USDG, D.WETH, weth, weth_fee), tr["lateBlock"]))
    cc.fetch(weth_items)
    agg = {}
    for z in results:
        cost = None
        if z["filled"] == 10:
            wq = 0
            if z["weth"] > 0:
                wq = dec_amount(cc.get(D.QUOTER_V2, D.q_exact_output_single(D.USDG, D.WETH, z["weth"], weth_fee), z["tr"]["lateBlock"]))
            cost = None if wq is None else (z["usdg"] + wq) / 1e6
        agg[(z["t"]["symbol"], z["q"]["S"], z["q"]["date"], z["name"])] = (cost, z)

    # recompute per cell: saved_agg vs saved_single, buyer means with saved_agg and with the TWAP bound
    import importlib.util
    spec = importlib.util.spec_from_file_location("score", D.HERE / "04_score.py")
    sc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sc)
    for t in D.TOKENS:
        sym = t["symbol"]
        dec = pools[sym]["stockDecimals"]
        byd = {tr["date"]: tr for tr in terms[sym] if tr.get("eligible")}
        out["aggregator"][sym], out["twap"][sym], out["rangeShare"][sym] = {}, {}, {}
        for S in D.SIZES:
            rows, dl = [], []
            for q in quotes[sym]:
                if q["S"] != S:
                    continue
                tr = byd[q["date"]]
                rec = sc.score(tr, q, pools[sym])
                if rec["unfillable"]:
                    continue
                rec["date"] = q["date"]
                rec["savedAggBp"] = rec["savedBp"]
                rec["savedTwapBpAll"] = rec.get("savedTwapBp", 0.0) if rec["delivery"] else 0.0
                rec["savedRangeAdjBp"] = 0.0
                if rec["delivery"]:
                    p = q["pEpath"]
                    cA, zA = agg.get((sym, S, q["date"], "A"), (None, None))
                    cS = 0.0
                    if q["short"] > 0:
                        cS, _ = agg.get((sym, S, q["date"], "short"), (None, None))
                    deliv = (q["A"] - q["short"]) / 10 ** dec
                    if cA is not None and cS is not None:
                        rec["savedAggBp"] = (cA - cS - deliv * p) / S * BP
                        rec["aggAllocA"] = zA["alloc"]
                    else:
                        rec["savedAggBp"] = None
                    # writer range share of active liquidity at the exercise block
                    L = int(cc.get(t["pool"], "0x" + D.SEL_LIQ, tr["lateBlock"]), 16)
                    nu, fu = tr["nearU"], tr["farU"]
                    ticks = sorted([-nu, -fu]) if not t["base0"] else sorted([nu, fu])
                    sl, su = math.sqrt(1.0001 ** ticks[0]), math.sqrt(1.0001 ** ticks[1])
                    Draw = q["D"]
                    Lw = Draw / (su - sl) if not t["base0"] else Draw / (1 / sl - 1 / su)
                    rec["rangeShareOfActiveL"] = Lw / (Lw + L)
                    # first-order: the writer's range sitting in the pool deepens it by Lw, cutting the pure-impact part
                    # of the ordinary route by the factor L / (L + Lw); the fee leg stays (approximation, labelled)
                    rec["savedRangeAdjBp"] = rec["savedFeeLegBp"] + (rec["savedBp"] - rec["savedFeeLegBp"]) * L / (L + Lw)
                    dl.append(rec)
                rows.append(rec)
            n = len(rows)
            ok_agg = [r_ for r_ in rows if r_["savedAggBp"] is not None]
            mw = mean(r_["writerBp"] for r_ in rows)
            def buyer_with(key, rs):
                return mean(r_["buyerVsBetterBp"] - r_["savedBp"] + r_[key] for r_ in rs)
            b_agg = buyer_with("savedAggBp", ok_agg)
            b_twap = buyer_with("savedTwapBpAll", rows)
            dla = [r_ for r_ in dl if r_["savedAggBp"] is not None]
            out["aggregator"][sym][str(S)] = {
                "deliveryTerms": len(dl), "deliveryTermsAggregatorFilled": len(dla),
                "meanSavedSinglePoolBpOnDeliveries": mean(r_["savedBp"] for r_ in dla) if dla else None,
                "meanSavedAggregatorBpOnDeliveries": mean(r_["savedAggBp"] for r_ in dla) if dla else None,
                "shareOfSavingRemovedByAggregator": (1 - sum(r_["savedAggBp"] for r_ in dla) / sum(r_["savedBp"] for r_ in dla)) if dla and sum(r_["savedBp"] for r_ in dla) else None,
                "cellMeanBuyerVsBetterBpWithAggregator": b_agg, "cellMeanWriterBp": mw,
                "cellPassesBarMeansWithAggregator": b_agg >= 0 and mw >= 0,
                "bothAheadWithAggregator": sum(1 for r_ in ok_agg if r_["writerBp"] > 0 and r_["buyerVsWaitBp"] - r_["savedBp"] + r_["savedAggBp"] > 0 and r_["buyerVsEarlyBp"] - r_["savedBp"] + r_["savedAggBp"] > 0),
                "examples": [{"date": r_["date"], "savedBp": r_["savedBp"], "savedAggBp": r_["savedAggBp"], "allocPctA": r_.get("aggAllocA")} for r_ in dla[:6]],
            }
            out["twap"][sym][str(S)] = {
                "meanSavedSingleBpOnDeliveries": mean(r_["savedBp"] for r_ in dl) if dl else None,
                "meanSavedTwap10BpOnDeliveries": mean(r_["savedTwapBp"] for r_ in dl if r_.get("savedTwapBp") is not None) if dl else None,
                "cellMeanBuyerVsBetterBpWithTwapBound": b_twap, "cellMeanWriterBp": mw,
                "cellPassesBarMeansWithTwapBound": b_twap >= 0 and mw >= 0,
                "note": "TWAP bound assumes full price recovery between 10 slices; the buyer then saves only fee + residual impact by taking delivery",
            }
            b_range = buyer_with("savedRangeAdjBp", rows)
            out["rangeShare"][sym][str(S)] = {
                "meanSavedRangeAdjustedBpOnDeliveries_APPROX": mean(r_["savedRangeAdjBp"] for r_ in dl) if dl else None,
                "cellMeanBuyerVsBetterBpRangeAdjusted_APPROX": b_range,
                "cellPassesBarMeansRangeAdjusted_APPROX": b_range >= 0 and mw >= 0,
                "medianWriterRangeShareOfActiveLiquidityOnDeliveries": median(r_["rangeShareOfActiveL"] for r_ in dl) if dl else None,
                "maxWriterRangeShareOfActiveLiquidityOnDeliveries": max(r_["rangeShareOfActiveL"] for r_ in dl) if dl else None,
            }
            a, w = out["aggregator"][sym][str(S)], out["twap"][sym][str(S)]
            print(f"{sym:5} S={S:>6} deliv {len(dl)} aggFilled {len(dla)} saved single {a['meanSavedSinglePoolBpOnDeliveries'] or 0:7.2f} "
                  f"agg {a['meanSavedAggregatorBpOnDeliveries'] or 0:7.2f} twap {w['meanSavedTwap10BpOnDeliveries'] or 0:6.2f} | "
                  f"buyer agg {b_agg:+6.2f} twap {b_twap:+6.2f} rangeAdj {b_range:+6.2f} writer {mw:+6.2f} | rangeShare med {out['rangeShare'][sym][str(S)]['medianWriterRangeShareOfActiveLiquidityOnDeliveries'] or 0:.2f}", flush=True)

    # (c) recovery after large single stock-buy swaps, last 30 days
    for t in D.TOKENS:
        sym = t["symbol"]
        rows = D.swaps(sym)
        b = [x[0] for x in rows]
        u = [x[2] if t["base0"] else -x[2] for x in rows]
        ts = [x[4] for x in rows]
        i0 = bisect_right(b, BLOCK30D)
        res = {}
        for thr in (20, 50):
            ev = []
            for i in range(max(1, i0), len(rows)):
                jump = u[i] - u[i - 1]
                if jump < thr:
                    continue
                fr = {}
                for lag in (60, 600, 3600):
                    j = bisect_right(ts, ts[i] + lag) - 1
                    if ts[i] + lag > ts[-1]:
                        fr = None
                        break
                    fr[lag] = (u[i] - u[j]) / jump
                if fr:
                    ev.append(fr)
            res[str(thr)] = {"events": len(ev), **{f"medianRevertedFraction_{lag}s": median(e[lag] for e in ev) if ev else None for lag in (60, 600, 3600)},
                             **{f"shareReverted>=50%_{lag}s": (sum(e[lag] >= 0.5 for e in ev) / len(ev)) if ev else None for lag in (60, 600, 3600)}}
        out["recovery"][sym] = res
        print(sym, "recovery", res, flush=True)
        del rows
    D.write_json(D.RESULTS / "05-counter.json", out, indent=1)
    print("rpc requests", r.n)


if __name__ == "__main__":
    main()
