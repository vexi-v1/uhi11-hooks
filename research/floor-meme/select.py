#!/usr/bin/env python3
"""Credibility tests, token checks and pool selection under PREREG.json (read-only archive reads + a local fork).

  CHAINSTACK_RPC_4663=<archive endpoint> python3 research/floor-meme/select.py 4663
  CHAINSTACK_RPC_1=<archive endpoint> python3 research/floor-meme/select.py 1

Walks the eligible pools of results/volume-<chainId>.json in descending 30-day volume:
  memecoin? (classification table below, PREREG ranking4663.memecoin) -> >= 200 distinct tx senders in the sample
  -> a second pool that prices the token consistently -> token checks on a fork (decimals, exact funding, no transfer
  tax, no rebasing). The first pool that passes is selected. Writes results/ranking-<chainId>.json (the walk, every
  skip with its reason) and results/target-<chainId>.json (the pool, the days and the lot for path.py / run.py).
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, getcontext
import os
import statistics
import sys

sys.dont_write_bytecode = True
CHAIN = int(sys.argv[1]) if len(sys.argv) > 1 else 4663
os.environ["UHI_MEME_CHAIN"] = str(CHAIN)
from rpc import *  # noqa: E402,F401,F403
import forklib as F  # noqa: E402

getcontext().prec = 60
DAYS = [(date(2026, 11, 19) + timedelta(days=i)).isoformat() for i in range(14)]
LOT_USD = 10_000
TOP_CLASSIFIED = 30
MIN_SENDERS = 200
SECOND_MIN_SWAPS = 50
SECOND_MAX_MEDIAN_DEV = Decimal("0.03")
SECOND_MIN_CHECKPOINTS = 10

CHAINS = {
    4663: dict(poolManager="0x8366a39cc670b4001a1121b8f6a443a643e40951",
               stateView="0xf3334192d15450cdd385c8b70e03f9a6bd9e673b", logWindow=10_000,
               usdRef=dict(pool="0x52e65b17fb6e5ba00ed806f37afcd2daa50271ca", wethIsCurrency0=True,
                           note="v3 WETH/USDG 0.01%"),
               stable="0x5fc5360d0400a0fd4f2af552add042d716f1d168", weth="0x0bd7d308f8e1639fab988df18a8011f41eacad73"),
    1: dict(poolManager="0x000000000004444c5dc75cb358380d2e3de08a90",
            stateView="0x7ffe42c4a5deea5b0fec41c94c136cf115597227", logWindow=2_000,
            usdRef=dict(pool="0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640", wethIsCurrency0=False,
                        note="v3 USDC/WETH 0.05%"),
            stable="0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48", weth="0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"),
}
C = CHAINS[CHAIN]
ETH = "0x0000000000000000000000000000000000000000"

# PREREG ranking4663.memecoin: every token in the top 30 by volume is classified here from its on-chain name() and
# symbol(). True = memecoin; otherwise the reason it is not one. Filled in after the volume ranking, before any
# credibility test or price path.
CLASS = {
    "0x0b7c6c138dc75622f4200d157b13fb93e6bd94fa": True,  # MowCat (MOW)
    "0x020bfc650a365f8bb26819deaabf3e21291018b4": True,  # Cash Cat (CASHCAT)
    "0xd167df6670106e9292177144beb70d9a376b6010": True,  # Hood Phone (HPHONE)
    # 'Anthropic' (symbol 'Anthropic'): not the official ANT stock token (no Robinhood Token name, not in the stock
    # list); the rule's exclusions (stablecoin, wrapped major, LST, named protocol asset) do not apply -> counted.
    "0x4cf2b1ba1e453a20795371b9b75d2b337c002b07": True,
    "0x83a9146affcd4e45ec584f2b710a66f2d13782c8": True,  # Pons (PONS)
    "0xaad9b76769481ea1c1c9979a9d61c94ccf32144c": True,  # Pons (PONS), a second contract
}
# The other 24 of the top 30 are copies named 'Artificial Inu' (AI) or 'Cash Cat' (CASHCAT): memecoins by name.
CLASS_BY_NAME = {"Artificial Inu": True, "Cash Cat": True}


def usd_per_weth(rpc, block):
    s0 = words(cached(f"ref-{CHAIN}/{block}", lambda: rpc.call("eth_call", [
        {"to": C["usdRef"]["pool"], "data": "0x3850c7bd"}, hex(block)])))
    p = (Decimal(int(s0[0], 16)) / 2**96) ** 2
    return p * Decimal(10) ** 12 if C["usdRef"]["wethIsCurrency0"] else Decimal(10) ** 12 / p


def pool_price(rpc, row, block):
    """USD per whole token at the end of `block` (None if the pool has no price there)."""
    if block < row.get("createdBlock", 0):
        return None
    if row["venue"] == "v3":
        res = cached(f"px-{CHAIN}/{row['id']}-{block}", lambda: rpc.call("eth_call", [
            {"to": row["id"], "data": "0x3850c7bd"}, hex(block)]))
    else:
        res = cached(f"px-{CHAIN}/{row['id'][:22]}-{block}", lambda: rpc.call("eth_call", [
            {"to": C["stateView"], "data": "0xc815641c" + row["id"][2:]}, hex(block)]))
    sp = int(words(res)[0], 16) if res and res != "0x" else 0
    if sp == 0:
        return None
    p = (Decimal(sp) / 2**96) ** 2
    b0 = row["currency0"] == row["token"]
    qd = 6 if row["quoteAddress"] == C["stable"] else 18
    q = p * Decimal(10) ** (row["decimals"] - qd) if b0 else Decimal(10) ** (row["decimals"] - qd) / p
    return q if row["quoteAddress"] == C["stable"] else q * usd_per_weth(rpc, block)


def openings(rpc, pin):
    out = {}
    for dday in DAYS:
        mid = int(datetime.fromisoformat(dday).replace(tzinfo=timezone.utc).timestamp())
        out[dday] = cached(f"opening-{CHAIN}-{dday}", lambda: last_before(rpc, mid, pin["start"], pin["head"]))
    save_headers(CHAIN)
    return out


def raw_swaps(rpc, row, pin):
    """Every Swap log of the pool in the 30-day window (cached raw logs)."""
    if row["venue"] == "v3":
        address, topics = row["id"], [T_V3_SWAP]
    else:
        address, topics = C["poolManager"], [T_V4_SWAP, row["id"]]
    name = f"rawswaps-{CHAIN}-{row['id'][:22]}-{pin['start']}-{pin['head']}"
    if "swapWindows" in row:  # 4663: read only the aligned windows in which the whole-chain scan saw a Swap
        from concurrent.futures import ThreadPoolExecutor
        base, w = row["windowBase"], row["windowSize"]
        spans = [(max(pin["start"], base + i * w), min(pin["head"], base + (i + 1) * w - 1)) for i in row["swapWindows"]]
        with ThreadPoolExecutor(12) as ex:
            parts = list(ex.map(lambda sp: logs_window(rpc, name, address, topics, sp[0], sp[1], raw_slim), spans))
    else:
        parts = scan(rpc, name, address, topics, pin["start"], pin["head"], C["logWindow"], workers=12, label="raw swaps")
    return [l for part in parts for l in part if pin["start"] <= l["b"] <= pin["head"]]


def topup(rpc, name, frm):
    """Re-read transactions a batch answered with an error (rate limit), 10 per batch, until none is left or 5 passes."""
    import time
    for _ in range(5):
        miss = [h for h, v in frm.items() if not v]
        if not miss:
            break
        for i in range(0, len(miss), 10):
            ch = miss[i:i + 10]
            res = rpc.batch([("eth_getTransactionByHash", [h]) for h in ch])
            for h, r in zip(ch, res):
                if r:
                    frm[h] = r["from"].lower()
            time.sleep(0.05)
    f = CACHE / f"{name}.json"
    f.write_text(json.dumps(frm, separators=(",", ":")))
    return frm


def senders(rpc, row, pin):
    f = CACHE / f"sample-{CHAIN}" / f"{row['id']}.json"
    if f.exists():  # Ethereum: written by rank_eth.py (first 3 transactions of every 2,000-block window)
        sample = read_json(f)
    else:  # 4663 (amendment 2): first 3 distinct transactions of every aligned 10,000-block window
        per = {}
        for l in raw_swaps(rpc, row, pin):
            w = per.setdefault(l["b"] // 10_000, [])
            if l["h"] not in w and len(w) < 3:
                w.append(l["h"])
        sample = [h for k in sorted(per) for h in per[k]]

    def fetch():
        frm = {}
        for i in range(0, len(sample), 100):
            ch = sample[i:i + 100]
            res = rpc.batch([("eth_getTransactionByHash", [h]) for h in ch])
            for h, r in zip(ch, res):
                frm[h] = r["from"].lower() if r else None
        return frm
    frm = topup(rpc, f"senders-{CHAIN}/{row['id'][:42]}", cached(f"senders-{CHAIN}/{row['id'][:42]}", fetch))
    vals = [v for v in frm.values() if v]
    distinct = set(vals)
    top = max(((v, vals.count(v)) for v in distinct), key=lambda x: x[1], default=(None, 0))
    complete = len(sample) == row["txs30d"]
    return dict(sampledTxs=len(sample), txs30d=row["txs30d"], sampleIsComplete=complete, missing=len(sample) - len(vals),
                distinctSenders=len(distinct), topSender=top[0], topSenderShare=round(top[1] / max(1, len(vals)), 4),
                passes=len(distinct) >= MIN_SENDERS,
                note=("exact" if complete else ("lower bound" if len(distinct) >= MIN_SENDERS else
                      f"fewer than {MIN_SENDERS} among {len(sample)} sampled of {row['txs30d']}")))


def exact_senders(rpc, row, pin):
    """PREREG amendment 1: every Swap transaction of the pool in the 30-day window, and its sender."""
    logs = raw_swaps(rpc, row, pin)
    hashes = sorted({l["h"] for l in logs})
    swaps = len(logs)

    def fetch():
        frm = {}
        for i in range(0, len(hashes), 100):
            ch = hashes[i:i + 100]
            res = rpc.batch([("eth_getTransactionByHash", [h]) for h in ch])
            for h, r in zip(ch, res):
                frm[h] = r["from"].lower() if r else None
        return frm
    frm = topup(rpc, f"senders-exact-{CHAIN}/{row['id'][:42]}", cached(f"senders-exact-{CHAIN}/{row['id'][:42]}", fetch))
    vals = [v for v in frm.values() if v]
    distinct = set(vals)
    top = max(((v, vals.count(v)) for v in distinct), key=lambda x: x[1], default=(None, 0))
    return dict(swaps=swaps, transactions=len(hashes), missing=len(hashes) - len(vals), distinctSenders=len(distinct),
                topSender=top[0], topSenderShare=round(top[1] / max(1, len(vals)), 4),
                swapCountMatchesVolumeScan=swaps == row["swaps30d"], passes=len(distinct) >= MIN_SENDERS)


def second_pool(rpc, row, rows, checkpoints):
    others = [r for r in rows if r["token"] == row["token"] and r["id"] != row["id"] and r["swaps30d"] >= SECOND_MIN_SWAPS]
    tried = []
    for o in others[:6]:
        devs = []
        pts = []
        for name, b in checkpoints.items():
            p1, p2 = pool_price(rpc, row, b), pool_price(rpc, o, b)
            pts.append(dict(checkpoint=name, block=b, usd1=str(p1) if p1 else None, usd2=str(p2) if p2 else None))
            if p1 and p2:
                devs.append(abs(p2 / p1 - 1))
        med = statistics.median(devs) if devs else None
        ok = med is not None and len(devs) >= SECOND_MIN_CHECKPOINTS and med <= SECOND_MAX_MEDIAN_DEV
        tried.append(dict(id=o["id"], venue=o["venue"], quote=o["quote"], fee=o["fee"], hooks=o.get("hooks"),
                          swaps30d=o["swaps30d"], volume30dUsd=o["volume30dUsd"], checkpoints=len(devs),
                          medianAbsDeviation=str(round(med, 6)) if med is not None else None,
                          maxAbsDeviation=str(round(max(devs), 6)) if devs else None, passes=ok, points=pts))
        if ok:
            break
    return dict(candidates=len(others), tried=tried, passes=any(t["passes"] for t in tried))


def token_checks(row, opening_block, lot_raw):
    """PREREG tokenChecks on a fork at the opening block of the first sampled day."""
    d = F.demo
    t = row["token"]
    res = dict(forkBlock=opening_block)
    try:
        with F.fork(opening_block, seed=4663099) as n:
            head = n.rpc("eth_getBlockByNumber", "latest", False)
            n.timestamp = int(head["timestamp"], 16)
            n.gas_price = max(10**8, 2 * int(head.get("baseFeePerGas", "0x0"), 16))
            a = [x.lower() for x in n.rpc("eth_accounts")[:4]]
            res["decimals"] = n.read(t, "decimals()")[0]
            res["symbol"] = d.cast("call", "--rpc-url", "http://127.0.0.1:%d" % F.ANVIL_PORT, t, "symbol()(string)").strip('"')
            supply0 = n.read(t, "totalSupply()")[0]
            n.rpc("anvil_dealERC20", a[0], t, hex(3 * lot_raw))
            bal = lambda x: n.read(t, "balanceOf(address)", x)[0]
            res["dealExact"] = bal(a[0]) == 3 * lot_raw
            supply1 = n.read(t, "totalSupply()")[0]
            b = [bal(x) for x in a]
            n.send("transfer", a[0], t, "transfer(address,uint256)", a[1], lot_raw)
            b2 = [bal(x) for x in a]
            res["transferExact"] = b2[0] == b[0] - lot_raw and b2[1] == b[1] + lot_raw
            n.send("approve", a[1], t, "approve(address,uint256)", a[2], lot_raw)
            n.send("transferFrom", a[2], t, "transferFrom(address,address,uint256)", a[1], a[3], lot_raw // 2)
            b3 = [bal(x) for x in a]
            res["transferFromExact"] = b3[1] == b2[1] - lot_raw // 2 and b3[3] == b2[3] + lot_raw // 2
            res["totalSupplyUnchangedByTransfers"] = n.read(t, "totalSupply()")[0] == supply1
            res["totalSupplyBeforeDeal"], res["totalSupplyAfterDeal"] = supply0, supply1
            n.rpc("evm_increaseTime", 86400)
            n.rpc("evm_mine")
            res["noRebaseAfterOneDay"] = [bal(x) for x in a] == b3
    except Exception as exc:  # reported, then the next pool is taken
        res["error"] = F.redact(exc)[:300]
    res["passes"] = all(res.get(k) is True for k in ("dealExact", "transferExact", "transferFromExact",
                                                     "totalSupplyUnchangedByTransfers", "noRebaseAfterOneDay")) \
        and res.get("decimals") == row["decimals"]
    return res


def main():
    rpc = Rpc(CHAIN)
    full = CACHE / f"volume-{CHAIN}-full.json"
    vol = read_json(full if full.exists() else RESULTS / f"volume-{CHAIN}.json")
    pin = vol["pin"]
    rows = vol["rows"]
    for r in rows:  # normalise the two volume files
        r.setdefault("quote", r.get("quoteSymbol"))
        r.setdefault("createdBlock", r.get("createdBlock") or 0)
        if "quoteAddress" not in r:
            r["quoteAddress"] = r["quote"] if r["quote"].startswith("0x") else r["quoteAddress"]
    if CHAIN == 1:
        for r in rows:
            r["quoteAddress"] = r["quote"] if str(r["quote"]).startswith("0x") else r["quoteAddress"]
            r["quote"] = r["quoteSymbol"]
    tokens_ranked = []
    for r in rows:
        if r["token"] not in tokens_ranked:
            tokens_ranked.append(r["token"])
    top_tokens = tokens_ranked[:TOP_CLASSIFIED]
    if CHAIN == 4663:
        for t in top_tokens:
            nm = next(r["name"] for r in rows if r["token"] == t)
            if t not in CLASS and nm in CLASS_BY_NAME:
                CLASS[t] = CLASS_BY_NAME[nm]
        missing = [(t, next(r["symbol"] for r in rows if r["token"] == t)) for t in top_tokens if t not in CLASS]
        if missing:
            raise SystemExit(f"classify these top tokens first: {missing}")
    op = openings(rpc, pin)
    checkpoints = {**{f"opening {k}": v for k, v in op.items()}, "pinnedHead": pin["head"]}
    walk, selected = [], None
    for r in rows:
        if r["quoteAddress"] == ETH or r["quote"] == "ETH":
            continue
        entry = dict(rank=len(walk) + 1, id=r["id"], venue=r["venue"], symbol=r["symbol"], token=r["token"],
                     quote=r["quote"], fee=r["fee"], hooks=r.get("hooks"), volume30dUsd=r["volume30dUsd"],
                     swaps30d=r["swaps30d"], txs30d=r["txs30d"])
        walk.append(entry)
        cls = CLASS.get(r["token"], True) if CHAIN == 4663 else True
        entry["memecoin"] = cls
        if cls is not True:
            entry["skip"] = f"not a memecoin: {cls}"
            continue
        if r["txs30d"] < MIN_SENDERS:  # distinct senders <= distinct transactions: an exact fail, no fetch needed
            entry["senders"] = dict(txs30d=r["txs30d"], passes=False, note=f"exact: only {r['txs30d']} transactions")
            entry["skip"] = f"senders: only {r['txs30d']} Swap transactions in 30 days (< {MIN_SENDERS})"
            continue
        s = senders(rpc, r, pin)
        entry["senders"] = s
        if not s["passes"] and not s["sampleIsComplete"]:
            ex = exact_senders(rpc, r, pin)
            entry["sendersExact"] = ex
            s = dict(s, passes=ex["passes"], note=f"exact count {ex['distinctSenders']} (amendment 1)")
        if not s["passes"]:
            entry["skip"] = f"senders: {s['note']}"
            continue
        sp = second_pool(rpc, r, rows, checkpoints)
        entry["secondPool"] = sp
        if not sp["passes"]:
            entry["skip"] = "no second pool prices the token consistently"
            continue
        first_open = op[DAYS[0]]
        usd = pool_price(rpc, r, first_open)
        lot_day = DAYS[0]
        if usd is None:
            lot_day = next(k for k in DAYS if pool_price(rpc, r, op[k]))
            usd = pool_price(rpc, r, op[lot_day])
        raw = Decimal(LOT_USD) / usd
        e = raw.adjusted() - 1
        lot = int((raw / Decimal(10) ** e).to_integral_value(rounding="ROUND_FLOOR")) * Decimal(10) ** e
        lot_tokens = int(lot) if lot >= 1 else None
        entry["lot"] = dict(usdPerToken=str(usd), atDay=lot_day, lotTokens=lot_tokens, lotUsd=str(round(lot * usd, 2)))
        if lot_tokens is None:
            entry["skip"] = "lot below one whole token"
            continue
        tc = token_checks(r, op[DAYS[0]], lot_tokens * 10**r["decimals"])
        entry["tokenChecks"] = tc
        if not tc["passes"]:
            entry["skip"] = "token checks failed"
            continue
        entry["selected"] = True
        selected = r
        break
    out = dict(chainId=CHAIN, pin=pin, rule="PREREG ranking4663 / ethereumCrossCheck selection", days=DAYS,
               openings=op, walk=walk, selected=selected and selected["id"],
               classification={t: CLASS.get(t) for t in top_tokens} if CHAIN == 4663 else None,
               rpcRequests=rpc.n)
    write_json(RESULTS / f"ranking-{CHAIN}.json", out)
    for w in walk:
        print(w["rank"], w["symbol"], w["quote"], w["venue"], w["fee"], f"{w['volume30dUsd']:,.0f}", w.get("skip", "SELECTED" if w.get("selected") else ""))
    if not selected:
        print("no pool selected")
        return
    sel = dict(selected, quoteIsWeth=selected["quoteAddress"] == C["weth"],
               quoteDecimals=6 if selected["quoteAddress"] == C["stable"] else 18,
               baseIsCurrency0=selected["currency0"] == selected["token"])
    write_json(RESULTS / f"target-{CHAIN}.json", dict(
        chainId=CHAIN, chain=dict(poolManager=C["poolManager"], stateView=C["stateView"], logWindow=C["logWindow"],
                                  usdRef=C["usdRef"]),
        selected=sel, days=DAYS, lotTokens=walk[-1]["lot"]["lotTokens"], lot=walk[-1]["lot"],
        source="select.py from results/volume-%d.json; walk in results/ranking-%d.json" % (CHAIN, CHAIN)))


if __name__ == "__main__":
    main()
