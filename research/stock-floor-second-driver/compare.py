#!/usr/bin/env python3
"""Compare this driver's evidence with the committed evidence of research/stock-floor-everyday (Nov days) and
research/stock-floor-everyday-full (earlier days), per token-day. No RPC.

usage: python3 compare.py evidence/run1 evidence/comparison-run1.json > evidence/comparison-run1.md
Written after evidence/run1 existed (see README). Tolerance from PREREG.json comparison.tolerance.
"""
import json, os, sys, glob
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.abspath(os.path.join(HERE, ".."))
mine_dir, out_json = sys.argv[1], sys.argv[2]


def old_path(token, day):
    a = os.path.join(RES, "stock-floor-everyday", "evidence", "run1", token, day + ".json")
    b = os.path.join(RES, "stock-floor-everyday-full", "evidence", "run1", token, day + ".json")
    return a if os.path.exists(a) else b


def price(sqrtp, stock0):
    s2 = Fraction(sqrtp * sqrtp, 1 << 192)
    return s2 if stock0 else 1 / s2


rows = []
for f in sorted(glob.glob(os.path.join(mine_dir, "*.json"))):
    m = json.load(open(f))
    tok, day = m["token"], m["day"]
    op = old_path(tok, day)
    o = json.load(open(op))
    s = o["summaryRow"]
    dS, dQ = o["tokenMeta"]["stock"]["decimals"], o["tokenMeta"]["quote"]["decimals"]
    uq = 10 ** dQ
    stock0 = m["stockIsCurrency0"] if "stockIsCurrency0" in m else o["stockIsCurrency0"]
    P = price(int(m["decisionMark"]["realSqrtPriceX96"]), o["stockIsCurrency0"])
    Pold = price(int(o["decision"]["markSqrtPriceX96"]), o["stockIsCurrency0"])
    lot = float(s["lotValueAtOpenUSDG"])
    tolU = max(0.01, 0.1e-4 * lot)
    tolT = 1e-6 * 100 * 10 ** dS
    x = m["results"]
    r = {"token": tok, "day": day, "oldFile": os.path.relpath(op, RES), "lotValueOpen_USDG": lot,
         "tolerance_USDG": tolU, "decisionPriceSame": P == Pold}
    r["outcome"] = {"mine": m["outcome"], "old": s["outcome"], "equal": m["outcome"] == s["outcome"]}
    # premiums
    for n, key in (("A", "premiumA"), ("B", "premiumB")):
        mine = int(m["premium"][n]) / uq
        old = s[key] / uq
        r["premium" + n] = {"mine": mine, "old": old, "diff_USDG": mine - old, "diff_bp": (mine - old) / lot * 1e4,
                            "agree": abs(mine - old) <= tolU}
    # holder deliveries (gross of premium) and net
    oh = o["rational"].get("holder", {})
    for n, ok in (("A", "hookA"), ("B", "twinB")):
        hm = x["holder" + n]
        ms = int(hm["stockDelta"])
        mq = int(hm["usdgDelta"]) + int(m["premium"][n])
        od = oh.get(ok, {})
        os_, oq = int(od.get("stock", 0)), int(od.get("usdg", 0))
        r["delivered" + n] = {"mine_stock": ms / 10 ** dS, "old_stock": os_ / 10 ** dS, "diff_stock": (ms - os_) / 10 ** dS,
                              "mine_usdgExPremium": mq / uq, "old_usdgExPremium": oq / uq, "diff_usdg": (mq - oq) / uq,
                              "agree": abs(ms - os_) <= tolT and abs(mq - oq) / uq <= tolU}
        mine_net, old_net = hm["net_USDG"], float(s[f"holder{n}_USDG"])
        r["holderNet" + n] = {"mine": mine_net, "old": old_net, "diff_USDG": mine_net - old_net,
                              "diff_bp": (mine_net - old_net) / lot * 1e4, "agree": abs(mine_net - old_net) <= tolU}
    amb_m, amb_o = x["holderAminusB_USDG"], float(s["holderA_USDG"]) - float(s["holderB_USDG"])
    r["holderAminusB"] = {"mine": amb_m, "old": amb_o, "diff_USDG": amb_m - amb_o, "diff_bp": (amb_m - amb_o) / lot * 1e4,
                          "agree": abs(amb_m - amb_o) <= tolU}
    # writer vs plain, and its decomposition into the writers' and the plain LP's own results
    ex = o["rational"].get("exits", {})
    def v(pair, Pr):
        return float((Fraction(int(pair[0])) * Pr + int(pair[1])) / uq)
    for n in ("A", "B"):
        mine, old = x["writer" + n]["vsPlain_USDG"], float(s[f"writer{n}_vsPlain_USDG"])
        r["writer" + n + "VsPlain"] = {"mine": mine, "old": old, "diff_USDG": mine - old, "diff_bp": (mine - old) / lot * 1e4,
                                         "agree": abs(mine - old) <= tolU}
    if ex:
        mA = x["writerA"]["value_USDG"]; mB = x["writerB"]["value_USDG"]; mP = x["plainLP"]["value_USDG"]
        oA = v(ex["netA"], Pold); oB = v(ex["netB"], Pold); oP = v(ex["netPlain"], Pold)
        r["decomposition_USDG"] = {"writerA_mine": mA, "writerA_old": oA, "writerA_diff": mA - oA,
                                   "writerB_mine": mB, "writerB_old": oB, "writerB_diff": mB - oB,
                                   "plain_mine": mP, "plain_old": oP, "plain_diff": mP - oP,
                                   "plainLP_mine_stock_usdg": [x["plainLP"]["stockDelta"], x["plainLP"]["usdgDelta"]],
                                   "plainLP_old_stock_usdg": [str(ex["netPlain"][0]), str(ex["netPlain"][1])],
                                   "writerA_mine_stock_usdg": [x["writerA"]["stockDelta"], x["writerA"]["usdgDelta"]],
                                   "writerA_old_stock_usdg": [str(ex["netA"][0]), str(ex["netA"][1])]}
    # lot and timing facts read from the old file
    r["lot"] = {"mine_liquidity": m["lotLiquidity"], "old_liquidity": str(o["range"]["lotLiquidity"]),
                "mine_tickSpacing": m["tickSpacing"], "old_tickSpacing": o["range"]["tickSpacing"],
                "mine_ticks": [m["range"]["tickLower"], m["range"]["tickUpper"]],
                "old_ticks": [o["range"]["tickLower"], o["range"]["tickUpper"]],
                "mine_background": [m["background"]["tickLower"], m["background"]["tickUpper"], m["background"]["liquidity"]],
                "old_background": o["range"]["backgroundTicks"] + [str(o["range"]["backgroundLiquidity"])]}
    r["bidTime"] = {"mine": m["bidLocalTs"], "old_tx": o["auction"]["transaction"]["timestamp"] if o["auction"].get("transaction") else None,
                    "old_recorded": o["auction"].get("bidLocalTimestamp")}
    r["boundaries"] = {"mine": [m["bounds"]["opening"], m["bounds"]["bid"], m["bounds"]["decision"]],
                       "old": [o["pricePath"]["boundaries"]["opening"], o["pricePath"]["boundaries"]["bid"], o["pricePath"]["boundaries"]["decision"]]}
    r["boundaries"]["equal"] = r["boundaries"]["mine"] == r["boundaries"]["old"]
    ko = o.get("knockOut") or {}
    r["knockOut"] = {"old_mark": s.get("knockOutMark"), "old_realBlock": s.get("knockOutRealBlock"),
                     "old_closeSqrtPriceX96": str(ko.get("closeSqrtPriceX96")) if ko else None,
                     "old_claimFunded": ko.get("claimFundedA") if ko else None}
    rows.append(r)

json.dump(rows, open(out_json, "w"), indent=1)

fmt = lambda v: f"{v:+.4f}"
print("| token | day | outcome mine/old | premium A diff | premium B diff | delivered A diff (stock / USDG) | delivered B diff | holder A diff | holder B diff | A-B diff (USDG, bp) | writer A vs plain diff | writer B vs plain diff | boundaries equal |")
print("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
for r in rows:
    print(f"| {r['token']} | {r['day']} | {r['outcome']['mine']}/{r['outcome']['old']} | {fmt(r['premiumA']['diff_USDG'])} | {fmt(r['premiumB']['diff_USDG'])} | "
          f"{r['deliveredA']['diff_stock']:+.2e} / {fmt(r['deliveredA']['diff_usdg'])} | {r['deliveredB']['diff_stock']:+.2e} / {fmt(r['deliveredB']['diff_usdg'])} | "
          f"{fmt(r['holderNetA']['diff_USDG'])} | {fmt(r['holderNetB']['diff_USDG'])} | {fmt(r['holderAminusB']['diff_USDG'])}, {r['holderAminusB']['diff_bp']:+.3f} | "
          f"{fmt(r['writerAVsPlain']['diff_USDG'])} ({r['writerAVsPlain']['diff_bp']:+.2f} bp) | {fmt(r['writerBVsPlain']['diff_USDG'])} ({r['writerBVsPlain']['diff_bp']:+.2f} bp) | {r['boundaries']['equal']} |")
