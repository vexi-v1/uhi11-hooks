#!/usr/bin/env python3
"""Re-derive premium, holder net, writer vs plain LP and token conservation from the raw receipts of the
verifier's own fork re-runs (out/rerun/<SYMBOL>/<day>.raw.json.gz), and compare with run1 and with the README.

Own arithmetic only. Prices: the 23:59 mark is the archive slot0 at the decision block read by archive.py
(out/classify.json), not a number from the builder's evidence. Writes out/derive.json.

  python3 research/stock-floor-everyday/check/derive.py
"""
from decimal import Decimal, getcontext
import gzip
import json
from pathlib import Path

getcontext().prec = 80
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PREREG = json.loads((ROOT / "PREREG.json").read_text())
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
STOCK = {s: PREREG["pools"][s]["stock"] for s in ("NVDA", "SPCX")}
PM = "0x8366a39cc670b4001a1121b8f6a443a643e40951"
ZERO = "0x" + "00" * 20
T20 = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
SOLD = "0x2938a0a3a4a7c19c3a1fe6ef25340b7acd26dfac11de87836084d42fccc18656"
EXERCISED = "0xc603b0c02638e2a42c87318c53b18aec328aa5a527dd36dc5b55d3f5c650a64e"
CLAIM_PAID = "0xaf3c8fdd75d667f71d36d7840b8ef9086c516c9b047ad6a83a5a66151342123a"
KNOCKED = "0xcc871e0c45a61a8daadb525c8f2b6b779c1a65cdda954770370386f353bcc04d"
CLASSIFY = {(c["symbol"], c["day"]): c for c in json.loads((HERE / "out/classify.json").read_text())["days"]}


def words(data):
    h = data[2:]
    return [int(h[i:i + 64], 16) for i in range(0, len(h), 64)]


def addr(topic):
    return "0x" + topic[-40:]


def transfers(rc, tokens):
    return [(l["address"].lower(), addr(l["topics"][1]), addr(l["topics"][2]), int(l["data"], 16))
            for l in rc["logs"] if l["topics"] and l["topics"][0] == T20 and len(l["topics"]) == 3
            and l["address"].lower() in tokens]


def net(moves, who, token):
    return sum(v for t, f, to, v in moves if t == token and to == who) - sum(v for t, f, to, v in moves if t == token and f == who)


def r6(x):
    return str(Decimal(x).quantize(Decimal("0.000001")))


def day(sym, path):
    raw = json.load(gzip.open(path, "rt"))
    d = raw["day"]
    stock, tokens = STOCK[sym], (STOCK[sym], USDG)
    admin, writer_a, writer_b, plain_lp, trader, owner = raw["actors"]
    final = {b["number"]: b for b in raw["finalChain"]}
    stream = [e for e in raw["stream"] if e["event"] == "tx"]

    def on_final(e):
        n = int(e["receipt"]["blockNumber"], 16)
        return n in final and final[n]["hash"] == e["receipt"]["blockHash"] and e["hash"] in final[n]["transactions"]

    chain = [e for e in stream if on_final(e)]
    by_label = {}
    for e in stream:
        by_label.setdefault(e["label"], []).append(e)
    hook_a = by_label["writerA.deposit"][0]["tx"]["to"].lower()
    hook_b = by_label["writerB.deposit"][0]["tx"]["to"].lower()
    safe = by_label["safe.approvals"][0]["tx"]["to"].lower()
    P = Decimal(CLASSIFY[(sym, d)]["decisionUSDG"])  # archive slot0 at the decision block
    res = dict(symbol=sym, day=d, markUSDG_archive=r6(P), finalChainTxs=len(chain), streamTxs=len(stream),
               revertedBranchTxs=len(stream) - len(chain))

    def val(stock_raw, usdg_raw):
        return Decimal(stock_raw) / 10**18 * P + Decimal(usdg_raw) / 10**6

    # ---- premium (Sold logs and the Safe's USDG outflow in the bid transaction) -----------------------------------
    bids = [e for e in chain if e["label"] == "safe.bids"]
    prem = {hook_a: 0, hook_b: 0}
    if bids:
        rc = bids[0]["receipt"]
        for l in rc["logs"]:
            if l["topics"][0] == SOLD:
                prem[l["address"].lower()] = words(l["data"])[0]
        out_usdg = -net(transfers(rc, tokens), safe, USDG)
        res["premiumSafeOutflowEqualsSoldSum"] = out_usdg == prem[hook_a] + prem[hook_b]
    res["sold"] = bool(bids)
    res["premiumA"], res["premiumB"] = prem[hook_a], prem[hook_b]

    # ---- holder: the Safe's token moves in its transactions after the bid, split by the hook that logged them ----
    after_bid = chain[chain.index(bids[0]) + 1:] if bids else []
    holder = {hook_a: [0, 0], hook_b: [0, 0]}
    holder_txs = []
    lens = []
    for e in after_bid:
        mv = transfers(e["receipt"], tokens)
        if not any(safe in (f, to) for _, f, to, _ in mv):
            continue
        hooks = {l["address"].lower() for l in e["receipt"]["logs"]} & {hook_a, hook_b}
        assert len(hooks) == 1, f"{sym} {d} {e['label']}: holder tx touches {hooks}"
        h = hooks.pop()
        holder[h][0] += net(mv, safe, stock)
        holder[h][1] += net(mv, safe, USDG)
        holder_txs.append(dict(label=e["label"], hash=e["hash"], gasUsed=int(e["receipt"]["gasUsed"], 16),
                               hook="A" if h == hook_a else "B", stock=net(mv, safe, stock), usdg=net(mv, safe, USDG)))
        for l in e["receipt"]["logs"]:
            if l["topics"][0] == EXERCISED and l["address"].lower() == h:
                bought, strike, claim, sq = words(l["data"])
                lens.append(dict(label=e["label"], baseBought=bought, strikePaid=strike, claimAmount=claim,
                                 safeStock=net(mv, safe, stock), safeUsdg=net(mv, safe, USDG)))
    ha = val(*holder[hook_a]) - Decimal(prem[hook_a]) / 10**6
    hb = val(*holder[hook_b]) - Decimal(prem[hook_b]) / 10**6
    res.update(holderTxs=holder_txs, holderA_USDG=r6(ha), holderB_USDG=r6(hb), exercisedLogs=lens)

    # ---- writers and the plain LP: every move of their tokens on the final chain --------------------------------
    allmoves = [m for e in chain for m in transfers(e["receipt"], tokens)]
    w = {k: [net(allmoves, a, stock), net(allmoves, a, USDG)] for k, a in
         (("writerA", writer_a), ("writerB", writer_b), ("plainLP", plain_lp))}
    wa = val(*w["writerA"]) - val(*w["plainLP"])
    wb = val(*w["writerB"]) - val(*w["plainLP"])
    res.update(writerNet=w, writerA_vsPlain_USDG=r6(wa), writerB_vsPlain_USDG=r6(wb),
               writerAminusB=r6(wa - wb), holderAminusB=r6(ha - hb),
               # mirror in token units (exact): writer A - writer B = -(holder A - holder B), premiums included
               mirror=[w["writerA"][0] - w["writerB"][0], w["writerA"][1] - w["writerB"][1]]
               == [-(holder[hook_a][0] - holder[hook_b][0]),
                   -(holder[hook_a][1] - holder[hook_b][1] - prem[hook_a] + prem[hook_b])])

    # ---- conservation per transaction and over the lifecycle ---------------------------------------------------
    per_tx_ok, mint_burn = True, []
    for e in stream:
        mv = transfers(e["receipt"], tokens)
        for t in tokens:
            for a, (b0, b1) in e["balances"].get(t, {}).items():
                if int(b1) - int(b0) != net(mv, a, t):
                    per_tx_ok = False
            if any(a not in e["balances"].get(t, {}) for _, f, to, _ in mv for a in (f, to) if a != ZERO):
                per_tx_ok = False
        mint_burn += [(e["label"], m) for m in mv if ZERO in (m[1], m[2])]
    start = next(i for i, e in enumerate(chain) if e["label"] == "approve")
    life = chain[start:]
    lm = [m for e in life for m in transfers(e["receipt"], tokens)]
    first_bal, last_bal = {}, {}
    for e in life:
        for t in tokens:
            for a, (b0, b1) in e["balances"].get(t, {}).items():
                first_bal.setdefault((t, a), int(b0))
                last_bal[(t, a)] = int(b1)
    # a party whose balance was first read late did not move before: its first "before" is its start balance
    life_ok = all(last_bal[k] - first_bal[k] == net(lm, k[1], k[0]) for k in last_bal)
    sums = {("USDG" if t == USDG else sym): sum(last_bal[k] - first_bal[k] for k in last_bal if k[0] == t) for t in tokens}
    known = {admin, writer_a, writer_b, plain_lp, trader, owner, safe, hook_a, hook_b, PM}
    others = sorted({a for _, f, to, _ in lm for a in (f, to)} - known - {ZERO})
    res.update(perTxBalanceDeltasEqualLogs=per_tx_ok, mintOrBurnTransfers=len(mint_burn),
               lifecycleTransferLogs=len(lm), lifecycleDeltasEqualLogs=life_ok, lifecycleSumOfDeltas=sums,
               lifecycleAddressesOutsideKnownParties=others)
    # knock-out swap and failing transactions
    ko = [e for e in chain if any(l["topics"][0] == KNOCKED for l in e["receipt"]["logs"])]
    res["knockOutTxs"] = [dict(label=e["label"], hash=e["hash"], gasUsed=int(e["receipt"]["gasUsed"], 16)) for e in ko]
    res["failedTxs"] = [dict(label=e["label"], hash=e["hash"], logs=len(e["receipt"]["logs"]),
                             balancesUnchanged=all(b[0] == b[1] for t in e["balances"].values() for b in t.values()))
                        for e in stream if int(e["receipt"]["status"], 16) == 0]
    res["labelHashes"] = {e["label"]: e["hash"] for e in stream}
    res["labelGas"] = {e["label"]: int(e["receipt"]["gasUsed"], 16) for e in stream}
    return res


def compare(r):
    e = json.loads((ROOT / "evidence/run1" / r["symbol"] / f"{r['day']}.json").read_text())
    row = e["summaryRow"]
    diffs = []
    for k in ("premiumA", "premiumB"):
        if row[k] != r[k]:
            diffs.append(f"{k}: run1 {row[k]} here {r[k]}")
    for k in ("holderA_USDG", "holderB_USDG", "writerA_vsPlain_USDG", "writerB_vsPlain_USDG"):
        if Decimal(row[k]) != Decimal(r[k]):
            diffs.append(f"{k}: run1 {row[k]} here {r[k]} (diff {Decimal(r[k]) - Decimal(row[k])})")
    if r6(row["markUSDG"]) != r["markUSDG_archive"]:
        diffs.append(f"mark: run1 {row['markUSDG']} archive {r['markUSDG_archive']}")
    # transaction hashes and gas of every labelled transaction
    run1 = e["receipts"]
    for lab, h in r["labelHashes"].items():
        if lab in run1 and (run1[lab]["hash"] != h or run1[lab]["gasUsed"] != r["labelGas"][lab]):
            diffs.append(f"tx {lab}: run1 {run1[lab]['hash'][:10]}/{run1[lab]['gasUsed']} here {h[:10]}/{r['labelGas'][lab]}")
    missing = sorted(set(run1) - set(r["labelHashes"]))
    if missing:
        diffs.append(f"labels in run1 but not re-run: {missing}")
    for t in row["focalTransactions"]:
        if t["hash"] not in r["labelHashes"].values():
            diffs.append(f"focal tx {t['hash'][:10]} not in the re-run")
    return diffs


def main():
    out = []
    for sym in ("NVDA", "SPCX"):
        for p in sorted((HERE / "out/rerun" / sym).glob("*.raw.json.gz")):
            r = day(sym, p)
            r["diffsVsRun1"] = compare(r)
            r["lensEqualsExecution"] = None
            ev = json.loads((HERE / "out/rerun" / sym / f"{r['day']}.json").read_text())
            quotes = []
            if ev["outcome"] == "liveExercise":
                quotes = [ev["rational"]["exerciseHookA"]["lensQuote"], ev["rational"]["exerciseTwinB"]["lensQuote"]]
                logs = [x for x in r["exercisedLogs"] if x["label"].startswith("live.exercise")]
            elif ev["outcome"] == "knockOut":
                quotes = [ev["knockOutProof"]["focal"]["lensQuote"]]
                logs = [x for s in [json.load(gzip.open(HERE / "out/rerun" / sym / f"{r['day']}.raw.json.gz", "rt"))["stream"]]
                        for x in []]  # filled below from the stream (the focal tx may be on a reverted branch)
                raw = json.load(gzip.open(HERE / "out/rerun" / sym / f"{r['day']}.raw.json.gz", "rt"))
                logs = []
                for e in raw["stream"]:
                    if e["event"] == "tx" and e["label"] == "focal.exerciseFloorAfterKnockOut":
                        for l in e["receipt"]["logs"]:
                            if l["topics"][0] == EXERCISED:
                                b, s_, c, _ = words(l["data"])
                                logs.append(dict(baseBought=b, strikePaid=s_, claimAmount=c))
                        r["focalTx"] = dict(hash=e["hash"], gasUsed=int(e["receipt"]["gasUsed"], 16))
            if quotes:
                r["lensEqualsExecution"] = len(quotes) == len(logs) and all(
                    (q["baseBought"], q["strikePaid"], q["claimAmount"]) == (x["baseBought"], x["strikePaid"], x["claimAmount"])
                    for q, x in zip(quotes, logs))
            r["outcomeRerun"] = ev["outcome"]
            out.append(r)
            print(sym, r["day"], ev["outcome"], "holder", r["holderA_USDG"], r["holderB_USDG"], "writer",
                  r["writerA_vsPlain_USDG"], r["writerB_vsPlain_USDG"], "mirror", r["mirror"], "lens", r["lensEqualsExecution"],
                  "cons", r["perTxBalanceDeltasEqualLogs"], r["lifecycleDeltasEqualLogs"], r["lifecycleSumOfDeltas"],
                  "diffs", r["diffsVsRun1"])
    slim = [{k: v for k, v in r.items() if k not in ("labelHashes", "labelGas")} for r in out]
    (HERE / "out/derive.json").write_text(json.dumps(slim, indent=1) + "\n")


if __name__ == "__main__":
    main()
