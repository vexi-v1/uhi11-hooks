#!/usr/bin/env python3
"""V2: my own implementation of the daily RangeCall term rule (text of research/stock-replay/PREREG.json termRule),
on the cached post-swap paths (verified against raw eth_getLogs in v1) and the day blocks (verified against headers
in v1). Does not import any code from replay/ or stock-replay/. Output: results/v2-terms.json + comparison."""
import gzip
import json
import math
from bisect import bisect_right
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
RS = HERE.parent.parent
V1 = json.loads((HERE / "results/v1-chain.json").read_text())
T = 1.0001


def run(sym, days):
    pool = V1["pools"][sym]
    s0 = pool["stockIsToken0"]
    dst, dq = (pool["dec0"], pool["dec1"]) if s0 else (pool["dec1"], pool["dec0"])
    rows = json.load(gzip.open(RS / f"stock-replay/cache/swaps-{sym}.json.gz", "rt"))
    blk = [x[0] for x in rows]
    # stock "up-tick": +tick when stock is token0 (price token1/token0 = USD/stock), -tick otherwise
    up = [x[2] if s0 else -x[2] for x in rows]
    sq = [x[3] for x in rows]
    del rows

    def at(b):
        i = bisect_right(blk, b) - 1
        r = int(sq[i]) / 2 ** 96
        px = r * r if s0 else 1 / (r * r)      # stock price in raw quote/raw stock
        return i, px * 10 ** (dst - dq), up[i]  # USD per whole stock
    inside = (lambda u, b: u >= b) if s0 else (lambda u, b: u > b)  # v3: token0-stock range [lo,hi) entered at tick>=lo

    out = []
    last = date(2026, 12, 2)
    for k in sorted(days):
        d = date.fromisoformat(k)
        nk = str(d + timedelta(days=1))
        if d > last or nk not in days or "decision" not in days[k]:
            continue
        row = days[k]
        if row["opening"] < blk[0]:
            continue
        end = days[nk]["opening"]
        i0, P0, u0 = at(row["opening"])
        c = -(-u0 // 10) * 10  # ceil to 10 toward higher stock price
        lo_u, hi_u = c + 200, c + 690
        K = T ** lo_u * 10 ** (dst - dq) if s0 else T ** lo_u * 10 ** (dst - dq)
        # strike USD: stock price at up-tick lo_u. token0-stock: 1.0001^tick; token1-stock: 1/1.0001^(-u)=1.0001^u
        Kr, Cr = T ** lo_u * 10 ** (dst - dq) / P0, T ** hi_u * 10 ** (dst - dq) / P0
        rec = {"date": k}
        if row["bidTs"] >= row["midnightTs"] + 7200:
            rec["outcome"] = "auction ended"; out.append(rec); continue
        ib, PB, uB = at(row["bid"])
        if any(inside(up[j], lo_u) for j in range(i0 + 1, ib + 1)):
            rec["outcome"] = "entered before bid"; out.append(rec); continue
        if lo_u - uB < 50:
            rec["outcome"] = "too close"; out.append(rec); continue
        # range of 1 unit stock between Kr and Cr (price ratios to opening): L = 1/(1/sqrt(Kr)-1/sqrt(Cr))
        L = 1 / (1 / math.sqrt(Kr) - 1 / math.sqrt(Cr))
        capcash = L * (math.sqrt(Cr) - math.sqrt(Kr)) - Kr  # all-cash value minus paying strike on 1 unit
        res = 0.002 * Kr
        start = max(res, min(4 * res, capcash))
        el = row["bidTs"] - row["midnightTs"] - 3600
        prem = start - (start - res) * el / 3600
        ie = bisect_right(blk, end) - 1
        cap = next((blk[j] for j in range(ib + 1, ie + 1) if inside(up[j], hi_u)), None)
        E = row["decision"] + 1
        _, PE, _ = at(E)
        _, PDc, _ = at(row["decision"])
        lr = PE / P0
        outcome, gross, phys, cash, base = "lapse", 0.0, 0.0, 0.0, None
        if cap is not None:
            outcome, gross = "latch", capcash
        if E <= end and (cap is None or cap > E) and min(PDc / P0, lr) > Kr:
            base = L * (1 / math.sqrt(lr) - 1 / math.sqrt(Cr))
            usd = L * (math.sqrt(lr) - math.sqrt(Kr))
            cash = max(0.0, min(capcash, usd - Kr * (1 - base)))
            phys = min(0.75, base)
            outcome, gross = "exercise", cash + phys * (lr - Kr)
        rec.update(outcome=outcome, eligible=True, P0=P0, PB=PB, PE=PE, Kr=Kr, Cr=Cr, prem=prem, gross=gross, phys=phys,
                   cash=cash, base=base, capcash=capcash, E=E, B=row["bid"], capBlock=cap)
        out.append(rec)
    return out


def main():
    days = json.loads((RS / "stock-depth/replay/results/01-days.json").read_text())
    theirs = json.loads((RS / "stock-depth/replay/results/02-terms.json").read_text())
    res, cmp = {}, {}
    for sym in ("NVDA", "ANT", "SPCX", "QQQ"):
        mine = run(sym, days)
        res[sym] = mine
        el = [x for x in mine if x.get("eligible")]
        dl = [x for x in el if x["outcome"] == "exercise" and x["phys"] > 0]
        th = {x["date"]: x for x in theirs[sym]}
        mism = []
        for x in mine:
            t = th.get(x["date"])
            if t is None or t["outcome"] != x["outcome"]:
                mism.append((x["date"], x["outcome"], t and t["outcome"])); continue
            if x.get("eligible"):
                for a, b in (("prem", "premium"), ("gross", "gross"), ("phys", "physicalBase"), ("cash", "cash"), ("Kr", "strike")):
                    if abs(x[a] - t[b]) > 1e-9 * max(1, abs(t[b])):
                        mism.append((x["date"], a, x[a], t[b]))
                if abs(x["P0"] - t["openPriceUsd"]) > 1e-9 * t["openPriceUsd"] or x["E"] != t["lateBlock"] or x["B"] != t["bidBlock"]:
                    mism.append((x["date"], "P0/E/B"))
        cmp[sym] = {"offered": len(mine), "theirOffered": len(theirs[sym]), "eligible": len(el), "deliveries": len(dl),
                    "latches": sum(x["outcome"] == "latch" for x in el), "lapses": sum(x["outcome"] == "lapse" for x in el),
                    "skips": {o: sum(x["outcome"] == o for x in mine) for o in ("entered before bid", "too close", "auction ended")},
                    "meanPremBp": sum(x["prem"] for x in el) / len(el) * 1e4,
                    "meanGrossDeliveryBp": sum(x["gross"] for x in dl) / max(1, len(dl)) * 1e4,
                    "mismatches": mism[:10], "nMismatch": len(mism)}
        print(sym, cmp[sym])
    (HERE / "results/v2-terms.json").write_text(json.dumps({"terms": res, "compare": cmp}, default=str))


if __name__ == "__main__":
    main()
