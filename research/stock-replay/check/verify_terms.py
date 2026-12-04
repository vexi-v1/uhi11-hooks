#!/usr/bin/env python3
"""Independent re-derivation of selected NVDA/USDG v3 daily RangeCall terms from raw chain data.

Own block-boundary search (block headers), own Swap-log pull for each whole term, own slot0 reads at every term
block, token decimals read on chain, and the term arithmetic in 60-digit Decimal written from PREREG.json's text
(not from 02_replay.py). Compares with results/02-terms.csv. Output: check/terms-check.json.
"""
import csv
import json
import random
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D, getcontext
from pathlib import Path

from rpcx import Rpc, RpcErr, cached, HERE

getcontext().prec = 60
POOL = "0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3"
SWAP = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
TICK = D("1.0001")
BPS = D(10000)
r = Rpc()
TS_FILE = HERE / "cache" / "ts.json"
TS = {int(k): v for k, v in json.loads(TS_FILE.read_text()).items()} if TS_FILE.exists() else {}


def ts(b):
    if b not in TS:
        TS[b] = int(r.call("eth_getBlockByNumber", [hex(b), False])["timestamp"], 16)
    return TS[b]


def first_at_or_after(t, lo, hi):
    """smallest block with ts >= t; requires ts(lo) < t <= ts(hi)."""
    while hi - lo > 1:
        tl, th = ts(lo), ts(hi)
        g = lo + int((t - tl) * (hi - lo) / max(1, th - tl))
        g = min(hi - 1, max(lo + 1, g))
        # bisect-ish: use interpolation guess but fall back to midpoint when the bracket is small
        if hi - lo < 64:
            g = (lo + hi) // 2
        if ts(g) >= t:
            hi = g
        else:
            lo = g
    return hi


def call(to, data, block):
    return r.call("eth_call", [{"to": to, "data": data}, block if isinstance(block, str) else hex(block)])


def words(h):
    h = h[2:]
    return [int(h[i:i + 64], 16) for i in range(0, len(h), 64)]


def s24(v):
    v &= (1 << 256) - 1
    return v - (1 << 256) if v >= 1 << 255 else v


def slot0(block):
    w = words(call(POOL, "0x3850c7bd", block))
    return w[0], s24(w[1])


def swaps(lo, hi):
    def pull():
        out, a, step = [], lo, 120_000
        while a <= hi:
            b = min(hi, a + step - 1)
            try:
                logs = r.call("eth_getLogs", [{"address": POOL, "topics": [SWAP], "fromBlock": hex(a), "toBlock": hex(b)}])
            except RpcErr:
                step = max(1, step // 4)
                continue
            for lg in logs:
                d = words(lg["data"])
                out.append([int(lg["blockNumber"], 16), int(lg["logIndex"], 16), str(d[2]), s24(d[4])])
            a = b + 1
            if len(logs) < 3000:
                step = min(step * 2, 400_000)
        out.sort(key=lambda x: (x[0], x[1]))
        return out
    return cached(f"swaps-{lo}-{hi}.json.gz", pull)


def main():
    # decimals and orientation, read on chain
    t0 = "0x" + call(POOL, "0x0dfe1681", "latest")[-40:]
    t1 = "0x" + call(POOL, "0xd21220a7", "latest")[-40:]
    fee = words(call(POOL, "0xddca3f43", "latest"))[0]

    def sym(t):
        h = call(t, "0x95d89b41", "latest")[2:]
        n = int(h[64:128], 16)
        return bytes.fromhex(h[128:128 + 2 * n]).decode()
    meta = {"token0": t0, "token0Symbol": sym(t0), "token0Decimals": words(call(t0, "0x313ce567", "latest"))[0],
            "token1": t1, "token1Symbol": sym(t1), "token1Decimals": words(call(t1, "0x313ce567", "latest"))[0],
            "poolFeePips": fee}
    assert meta["token1Symbol"] == "NVDA", meta  # stock is currency1 -> raw price token1/token0 = NVDA per USDG
    dec_shift = D(10) ** (meta["token1Decimals"] - meta["token0Decimals"])

    def usd(sqrt):  # USDG per NVDA
        p = D(sqrt) ** 2 / D(2) ** 192  # NVDA raw per USDG raw
        return dec_shift / p

    rows = {x["date"]: x for x in csv.DictReader(open(HERE.parent / "results/02-terms.csv")) if x["symbol"] == "NVDA"}
    dates = sorted(rows)
    latch = [d for d in dates if rows[d]["outcome"] == "latch"]
    rng = random.Random(20261204)
    thirds = [dates[i * len(dates) // 3:(i + 1) * len(dates) // 3] for i in range(3)]
    pick = sorted(set(["2026-08-25", "2026-11-17"] + latch[:1] + [rng.choice(t) for t in thirds]))
    print("terms:", pick, file=sys.stderr)

    lo_anchor, hi_anchor = 15_000_000, 129_246_646
    out = []
    for day in pick:
        mid = int(datetime.combine(date.fromisoformat(day), datetime.min.time(), timezone.utc).timestamp())
        opening = first_at_or_after(mid, lo_anchor, hi_anchor) - 1
        bid = first_at_or_after(mid + 7140, opening, hi_anchor)
        decision = first_at_or_after(mid + 86340, bid, hi_anchor) - 1
        ex = decision + 1
        end = first_at_or_after(mid + 86400, decision, hi_anchor) - 1
        assert ts(opening) < mid <= ts(opening + 1) and ts(bid - 1) < mid + 7140 <= ts(bid)
        sw = swaps(opening + 1, end)
        sq_open, tick_open = slot0(opening)

        def at(block):
            last = None
            for s in sw:
                if s[0] <= block:
                    last = s
                else:
                    break
            from_logs = (int(last[2]), last[3]) if last else (sq_open, tick_open)
            direct = slot0(block)
            return from_logs, direct

        checks = {}
        for name, b in (("bid", bid), ("decision", decision), ("exercise", ex), ("end", end)):
            fl, dr = at(b)
            checks[name] = fl == dr
        start = usd(sq_open)
        center_raw = (tick_open // 10) * 10       # toward the higher NVDA price (lower raw tick)
        near_raw, far_raw = center_raw - 200, center_raw - 690
        # NVDA price at raw tick t is 1.0001^(-t) in raw units; ratio to opening
        p_open_raw = D(2) ** 192 / D(sq_open) ** 2
        strike = TICK ** (-near_raw) / p_open_raw
        cap = TICK ** (-far_raw) / p_open_raw
        entered = any(s[0] <= bid and s[3] < near_raw for s in sw)
        sq_bid, tick_bid = slot0(bid)
        too_close = tick_bid - near_raw < 50
        res = {"date": day, "blocks": {"opening": opening, "bid": bid, "decision": decision, "exercise": ex, "end": end},
               "bidSecondsAfterMidnight": ts(bid) - mid, "swapsInTerm": len(sw), "openUSDG": float(start),
               "logsMatchSlot0": checks, "strikeRatio": float(strike), "capRatio": float(cap)}
        if entered or too_close:
            res["outcome"] = "entered before bid" if entered else "too close"
        else:
            bid_ratio = usd(sq_bid) / start
            cap_cash = (strike * cap).sqrt() - strike
            reserve = D(20) / BPS * strike
            ask = max(reserve, min(4 * reserve, cap_cash))
            prem = ask - (ask - reserve) * D(ts(bid) - mid - 3600) / D(3600)
            first_cap = next((s[0] for s in sw if s[0] > bid and s[3] < far_raw), None)
            late = usd(slot0(ex)[0]) / start
            obs = usd(slot0(decision)[0]) / start
            gross, phys, outcome = D(0), D(0), "lapse"
            if first_cap is not None:
                gross, outcome = cap_cash, "latch"
            if first_cap is None or first_cap > ex:
                if min(obs, late) > strike:
                    # one-unit range on [strike, cap] in price-ratio units: L = 1/(1/sqrt(s) - 1/sqrt(c))
                    L = 1 / (1 / strike.sqrt() - 1 / cap.sqrt())
                    base = L * (1 / late.sqrt() - 1 / cap.sqrt())
                    quote = L * (late.sqrt() - strike.sqrt())
                    cash = quote - strike * (1 - base)  # converted proceeds above the strike on the sold part
                    phys = min(D("0.75"), base)
                    gross, outcome = cash + phys * (late - strike), "exercise"
                    res["availableBase"] = float(base)
            vw = gross - prem
            ve = gross - prem * late / bid_ratio
            fs = phys * late * D(fee) / D(1_000_000)
            res.update(outcome=outcome, capBlock=first_cap, bidRatio=float(bid_ratio), lateRatio=float(late),
                       physical=float(phys), premiumBp=float(prem * BPS), grossBp=float(gross * BPS),
                       buyerVsWaitBp=float(vw * BPS), buyerVsEarlyBp=float(ve * BPS), buyerVsBothBp=float(min(vw, ve) * BPS),
                       writerVsPlainBp=float((prem - gross) * BPS), buyerVsBothFeeBp=float((min(vw, ve) + fs) * BPS))
        rep = rows[day]
        res["reported"] = {k: rep[k] for k in ("outcome", "openingBlock", "bidBlock", "lateBlock", "endBlock", "swapsInTerm",
                                                "openPriceUSDG", "premiumBp", "grossBp", "buyerVsBothBp", "writerVsPlainBp",
                                                "buyerVsBothFeeBp", "physicalBase", "capBlock")}
        diffs = {"outcome": res["outcome"] == rep["outcome"],
                 "blocks": [opening, bid, ex, end] == [int(rep[k]) for k in ("openingBlock", "bidBlock", "lateBlock", "endBlock")],
                 "swapCount": len(sw) == int(rep["swapsInTerm"])}
        if "premiumBp" in res:
            diffs["maxAbsDiffBp"] = max(abs(res[k] - float(rep[k])) for k in ("premiumBp", "grossBp", "buyerVsBothBp", "writerVsPlainBp", "buyerVsBothFeeBp"))
        res["agreement"] = diffs
        out.append(res)
        print(day, res["outcome"], diffs, checks, file=sys.stderr)
        TS_FILE.write_text(json.dumps(TS))
    (HERE / "terms-check.json").write_text(json.dumps({"tokenMeta": meta, "terms": out, "rpcCalls": r.n}, indent=1, default=str))


if __name__ == "__main__":
    main()
