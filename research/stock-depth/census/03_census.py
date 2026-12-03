#!/usr/bin/env python3
"""Step 3 (offline): impact cost, reversion class, sender concentration, time of week, size buckets.

Inputs: results/01-candidates.json, cache/logs-<SYM>.json.gz, cache/receipts.json.gz. Rules: RULES.json.
Output: results/03-census.json, results/03-buys.csv (one row per buy).
"""
import csv
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone

import cc

KNOWN = {  # labels only (from research/stock-pools/results/03-infra.json); the rule itself uses distinct-sender counts
    "0x8876789976decbfcbbbe364623c63652db8c0904": "Uniswap Universal Router 2.1.1",
    "0x204faca1764b154221e35c0d20abb3c525710498": "Uniswap Universal Router 2.1.2",
}
T_MINT = "0x7a53080ba414158be7ec69b987b5fb7d07dee101fe85488f0853ae16239d0bde"
T_BURN = "0x0c396cd989a39f4459b5fa1aed6a9a8dcdbc45908acfd67e028cd568da98982c"
PM = "0x8366a39cc670b4001a1121b8f6a443a643e40951"  # v4 PoolManager on 4663
T_V4_SWAP = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"


def addr(topic):
    return "0x" + topic[-40:]


LISTING = "2026-11-19"  # ANT first full trading day: 391 of its 705 buys, median notional 7 USD (thin new pool)


def tow(ts):
    d = datetime.fromtimestamp(ts, timezone.utc)
    if d.weekday() >= 5:
        return "weekend"
    m = d.hour * 60 + d.minute
    day = d.strftime("%Y-%m-%d")
    if day == "2026-11-26":
        return "weekday-outside"
    end = 18 * 60 if day == "2026-11-27" else 21 * 60
    return "session" if 14 * 60 + 30 <= m < end else "weekday-outside"


def med(xs):
    return round(statistics.median(xs), 2) if xs else None


cands = cc.read_json(cc.RESULTS / "01-candidates.json")["pools"]
rcpt = cc.read_json(cc.CACHE / "receipts.json.gz")
revtx = cc.read_json(cc.CACHE / "revtx.json.gz")
buys, dropped = [], Counter()
for p in cc.POOLS:
    sym = p["symbol"]
    logs = cc.read_json(cc.CACHE / f"logs-{sym}.json.gz")
    for c in cands[sym]["candidates"]:
        lg = [x for x in logs[str(c["block"])] if int(x["logIndex"], 16) == c["logIndex"]]
        if len(lg) != 1 or lg[0]["address"].lower() != p["pool"] or lg[0]["removed"]:
            dropped["log not found"] += 1
            continue
        lg = lg[0]
        w = cc.words(lg["data"])
        a0, a1, sq = cc.s256(w[0]), cc.s256(w[1]), int(w[2], 16)
        if str(sq) != c["postSqrt"]:
            dropped["sqrtPrice mismatch"] += 1
            continue
        stock_raw, quote_raw = (a0, a1) if p["base0"] else (a1, a0)
        if not (quote_raw > 0 and stock_raw < 0):
            dropped["not a stock buy"] += 1
            continue
        Q = quote_raw / 10 ** p["qdec"]
        S = -stock_raw / 10 ** p["dec"]
        P0 = cc.stock_price(c["preSqrt"], p["base0"], p["dec"], p["qdec"])
        P1 = cc.stock_price(c["postSqrt"], p["base0"], p["dec"], p["qdec"])
        impact = Q * (1 - cc.FEE) - S * P0
        r = rcpt[lg["transactionHash"]]
        frm, to = r["from"].lower(), (r["to"] or "").lower()
        # stock flows in the tx
        net_from = 0
        n_swaps = 0
        stock_into_pools = 0  # stock transferred into any address that emitted a Swap in this tx (selling the stock)
        lp_ops = sum(1 for x in r["logs"] if x["address"].lower() == p["pool"] and x["topics"]
                     and x["topics"][0] in (T_MINT, T_BURN))
        swap_emitters = {x["address"].lower() for x in r["logs"] if x["topics"] and x["topics"][0] == cc.T_V3_SWAP}
        for x in r["logs"]:
            t = x["topics"]
            if t and t[0] in (cc.T_V3_SWAP, T_V4_SWAP):
                n_swaps += 1
            if x["address"].lower() == p["token"] and t and t[0] == cc.T_TRANSFER and len(t) == 3:
                v = int(x["data"], 16)
                src, dst = addr(t[1]), addr(t[2])
                if dst == frm:
                    net_from += v
                if src == frm:
                    net_from -= v
                if dst in swap_emitters or dst == PM:
                    stock_into_pools += v
        # who sold the move back (post-hoc addendum in RULES.json)
        rt = {"revTx": None, "revSameTx": False, "revSameFrom": False, "revSharesContract": False}
        if c["revBlock"] is not None:
            rl = next(x for x in logs[str(c["revBlock"])] if int(x["logIndex"], 16) == c["revLogIndex"])
            rtx = revtx[rl["transactionHash"]]
            mine = {addr(lg["topics"][1]), addr(lg["topics"][2]), to} - set(KNOWN)
            theirs = {addr(rl["topics"][1]), addr(rl["topics"][2]), (rtx["to"] or "").lower()} - set(KNOWN)
            rt = {"revTx": rl["transactionHash"], "revSameTx": rl["transactionHash"] == lg["transactionHash"],
                  "revSameFrom": rtx["from"].lower() == frm, "revSharesContract": bool(mine & theirs)}
        rt["selfRoundTrip"] = rt["revSameTx"] or rt["revSameFrom"] or rt["revSharesContract"]
        buys.append({**rt, 
            "symbol": sym, "block": c["block"], "logIndex": c["logIndex"], "ts": c["ts"],
            "utc": datetime.fromtimestamp(c["ts"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tx": lg["transactionHash"], "from": frm, "to": to, "toLabel": KNOWN.get(to, ""),
            "swapSender": addr(lg["topics"][1]), "recipient": addr(lg["topics"][2]),
            "notionalUsd": Q, "stock": S, "prePrice": P0, "postPrice": P1, "execPrice": Q / S,
            "moveBp": c["moveBp"], "execVsPreBp": (Q / S / P0 - 1) * 1e4,
            "impactUsd": impact, "impactBp": impact / Q * 1e4,
            "reverted": c["reverted"], "revKind": c["revKind"], "resid60": c["resid60"], "resid300": c["resid300"],
            "tow": tow(c["ts"]), "swapsInTx": n_swaps, "stockSoldInTx": stock_into_pools > 0,
            "stockToFromShare": net_from / -stock_raw, "lpOpsSamePoolInTx": lp_ops,
        })

# shared contracts: tx.to called by >= 5 distinct tx.from across the whole census
senders_by_to = defaultdict(set)
for b in buys:
    senders_by_to[b["to"]].add(b["from"])
for b in buys:
    b["toDistinctFrom"] = len(senders_by_to[b["to"]])
    b["sharedTo"] = b["toDistinctFrom"] >= 5
    b["stockToEoa"] = b["stockToFromShare"] >= 0.9
    b["realBuyer"] = b["sharedTo"] and b["stockToEoa"]


def summ(rows):
    if not rows:
        return {"count": 0}
    n = sum(b["notionalUsd"] for b in rows)
    imp = sum(b["impactUsd"] for b in rows)
    return {"count": len(rows), "notionalUsd": round(n, 2), "impactUsd": round(imp, 2),
            "impactBpOfNotional": round(imp / n * 1e4, 2), "medianImpactBp": med([b["impactBp"] for b in rows]),
            "medianNotionalUsd": med([b["notionalUsd"] for b in rows]), "medianMoveBp": med([b["moveBp"] for b in rows])}


def conc(rows, key):
    cnt, nt = Counter(), Counter()
    for b in rows:
        cnt[b[key]] += 1
        nt[b[key]] += b["notionalUsd"]
    tot = sum(nt.values())
    return {"distinct": len(cnt),
            "top5ShareByCount": round(sum(v for _, v in cnt.most_common(5)) / len(rows), 4),
            "top5ShareByNotional": round(sum(v for _, v in nt.most_common(5)) / tot, 4),
            "top5": [{"address": a, "label": KNOWN.get(a, ""), "count": cnt[a], "notionalUsd": round(nt[a], 2),
                      "distinctTxFrom": len(senders_by_to[a]) if key == "to" else None} for a, _ in nt.most_common(5)]}


out = {"rules": "RULES.json", "usdgAssumedUsd": 1.0, "window": {"fromBlock": cc.BLOCK30D, "toBlock": cc.HEAD},
       "dropped": dict(dropped), "pools": {}}
for p in cc.POOLS + [{"symbol": "ALL"}]:
    sym = p["symbol"]
    rows = [b for b in buys if sym == "ALL" or b["symbol"] == sym]
    d = {"all": summ(rows)}
    if sym != "ALL":
        d["candidatesFromPath"] = len(cands[sym]["candidates"])
        d["swapsInWindow"] = cands[sym]["swapsInWindow"]
    d["reverted"] = summ([b for b in rows if b["reverted"]])
    d["revertedSameBlock"] = summ([b for b in rows if b["revKind"] == "same block"])
    d["persistent"] = summ([b for b in rows if not b["reverted"]])
    d["persistentResid60Median"] = med([b["resid60"] for b in rows if not b["reverted"]])
    d["persistentResid300Median"] = med([b["resid300"] for b in rows if not b["reverted"]])
    d["realBuyer"] = summ([b for b in rows if b["realBuyer"]])
    d["realBuyerPersistent"] = summ([b for b in rows if b["realBuyer"] and not b["reverted"]])
    d["components"] = {"sharedTo": sum(b["sharedTo"] for b in rows), "stockToEoa": sum(b["stockToEoa"] for b in rows),
                       "both": sum(b["realBuyer"] for b in rows), "multiSwapTx": sum(b["swapsInTx"] > 1 for b in rows),
                       "stockAlsoSoldInTx": sum(b["stockSoldInTx"] for b in rows),
                       "viaUniversalRouter": sum(bool(b["toLabel"]) for b in rows),
                       "mintOrBurnSamePoolInTx": sum(b["lpOpsSamePoolInTx"] > 0 for b in rows)}
    d["realBuyerShare"] = {"byCount": round(d["realBuyer"]["count"] / len(rows), 4) if rows else None,
                           "byNotional": round(d["realBuyer"].get("notionalUsd", 0) / d["all"]["notionalUsd"], 4) if rows else None,
                           "byImpactUsd": round(d["realBuyer"].get("impactUsd", 0) / d["all"]["impactUsd"], 4) if rows else None}
    d["revertedBy"] = {"sameTx": sum(b["revSameTx"] for b in rows), "sameTxFrom": sum(b["revSameFrom"] for b in rows),
                       "sharesContract": sum(b["revSharesContract"] for b in rows),
                       "selfRoundTrip": summ([b for b in rows if b["selfRoundTrip"]]),
                       "revertedByOthers": summ([b for b in rows if b["reverted"] and not b["selfRoundTrip"]])}
    d["realBuyerNoSelfRoundTrip"] = summ([b for b in rows if b["realBuyer"] and not b["selfRoundTrip"]])
    d["holdersNoSelfRoundTripNoSaleInTx"] = summ([b for b in rows if not b["selfRoundTrip"] and not b["stockSoldInTx"]])
    d["classes3"] = {
        "clearArb_stockAlsoSoldInSameTx": summ([b for b in rows if b["stockSoldInTx"]]),
        "realBuyer": summ([b for b in rows if b["realBuyer"] and not b["stockSoldInTx"]]),
        "undetermined": summ([b for b in rows if not b["realBuyer"] and not b["stockSoldInTx"]])}
    d["revertedShareWithinClass"] = {
        k: (round(sum(b["reverted"] for b in rs) / len(rs), 4) if rs else None) for k, rs in (
            ("clearArb", [b for b in rows if b["stockSoldInTx"]]),
            ("realBuyer", [b for b in rows if b["realBuyer"] and not b["stockSoldInTx"]]),
            ("undetermined", [b for b in rows if not b["realBuyer"] and not b["stockSoldInTx"]]))}
    d["excludingAntListingDay"] = summ([b for b in rows if not (b["symbol"] == "ANT" and b["utc"].startswith(LISTING))])
    d["notionalGE1k"] = summ([b for b in rows if b["notionalUsd"] >= 1000])
    d["timeOfWeek"] = {k: summ([b for b in rows if b["tow"] == k]) for k in ("session", "weekday-outside", "weekend")}
    d["sizeBuckets"] = {f">={k}k": summ([b for b in rows if b["notionalUsd"] >= k * 1000]) for k in (10, 50, 100)}
    d["sizeBucketsRealBuyer"] = {f">={k}k": summ([b for b in rows if b["realBuyer"] and b["notionalUsd"] >= k * 1000]) for k in (10, 50, 100)}
    d["concentration"] = {"txFrom": conc(rows, "from"), "txTo": conc(rows, "to")} if rows else None
    out["pools"][sym] = d

cc.write_json(cc.RESULTS / "03-census.json", out, indent=1)
cols = ["symbol", "block", "logIndex", "utc", "tx", "from", "to", "toLabel", "toDistinctFrom", "recipient",
        "notionalUsd", "stock", "prePrice", "execPrice", "moveBp", "execVsPreBp", "impactUsd", "impactBp", "reverted",
        "revKind", "resid60", "resid300", "tow", "swapsInTx", "stockSoldInTx", "stockToFromShare", "lpOpsSamePoolInTx", "sharedTo", "realBuyer", "revTx", "revSameTx", "revSameFrom", "revSharesContract", "selfRoundTrip"]
with open(cc.RESULTS / "03-buys.csv", "w", newline="") as f:
    wr = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
    wr.writeheader()
    for b in sorted(buys, key=lambda x: (x["symbol"], x["block"], x["logIndex"])):
        wr.writerow({k: (round(v, 6) if isinstance(v, float) else v) for k, v in b.items()})
for sym, d in out["pools"].items():
    print(sym, d["all"], "rev", d["reverted"].get("count"), "real", d["realBuyer"].get("count"), d["realBuyerShare"])
