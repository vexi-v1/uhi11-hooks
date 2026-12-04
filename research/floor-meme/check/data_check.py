#!/usr/bin/env python3
"""Independent re-derivation from raw archive data (read-only) of the floor-meme pool selection and day outcomes.

  CHAINSTACK_RPC_4663=... CHAINSTACK_RPC_1=... python3 -B research/floor-meme/check/data_check.py <4663|1> --out <json>

Nothing is imported from ../. Builder files are read only at the end, to compare. What it recomputes:
  * the pinned head and 30-day window start (header timestamps);
  * the selected pool's identity: factory, token0/token1, fee, code, token decimals/symbol/name/supply;
  * every Swap log of the selected pool in the window: count, distinct transactions, quote volume, USD volume
    (ETH/USD from the reference pool's slot0 at each window start, a different method from the builder's);
  * distinct senders on a seeded random sample of transactions;
  * (4663) the native-ETH status of the two pools ranked above/near it, and the second-pool price agreement;
  * for every day: the boundary blocks satisfy the PREREG timestamp rule; opening slot0 -> geometry; the first
    real swap entering the range in (opening, bid]; the bid-block distance; the first real swap beyond the cap in
    (bid, decision]; the decision mark; the outcome class; every recorded mark against the chain; the ETH/USD
    price at the decision block.
"""
import argparse
import json
import random
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, getcontext

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ck  # noqa: E402

getcontext().prec = 60
BASE = HERE.parent
V3SWAP = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
V4INIT = "0xdd466e674ea557f56295e2d0218a125ea4b4f0f6f3307b95f85e6110838d6438"
V4SWAP = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"
DAYS = ["2026-11-%02d" % d for d in range(19, 31)] + ["2026-12-01", "2026-12-02"]
T_START, T_END = 1793664000, 1796256000  # 2026-11-03T00:00Z, 2026-12-03T00:00Z

CFG = {
    4663: dict(env="CHAINSTACK_RPC_4663", pool="0xd42a491087a15e5afd51feb3606066cc152d2b09",
               factory="0x1f7d7550b1b028f7571e69a784071f0205fd2efa", token="0x020bfc650a365f8bb26819deaabf3e21291018b4",
               quote="0x0bd7d308f8e1639fab988df18a8011f41eacad73", head=128552762, start=104623300, step=10000,
               ref="0x52e65b17fb6e5ba00ed806f37afcd2daa50271ca", refWethIs0=True,
               pm="0x8366a39cc670b4001a1121b8f6a443a643e40951", stateView="0xf3334192d15450cdd385c8b70e03f9a6bd9e673b",
               second="0xa92a3df27a00a276183ff7265fd8affa11df1fe8bb23ddfaf13f6c879a3f818b",
               native=[("MOW", "0x5291cfd042d8a771a510534ee31090bc4f4dc72724871e8f321aecfd12332a9a", 78355546),
                       ("HPHONE", "0x4a11435798bc4dcba6308f8c8f3bed41c9cef8f05037abc0187b1023569b98cc", None)],
               ev="4663-run1"),
    1: dict(env="CHAINSTACK_RPC_1", pool="0x11950d141ecb863f01007add7d1a342041227b58",
            factory="0x1f98431c8ad98523631ae4a59f267346ea31f984", token="0x6982508145454ce325ddbe47a25d4ec3d2311933",
            quote="0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2", head=26545881, start=26330541, step=5000,
            ref="0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640", refWethIs0=False, ev="1-run1"),
}


def addr(h):
    return "0x" + h[-40:].lower()


def s0(r, pool, block):
    d = r.call(pool, "0x3850c7bd", block)
    return ck.word(d, 0), ck.signed(ck.word(d, 1))


def strdec(r, tok, sel):
    d = r.call(tok, sel, "latest")
    try:
        n = ck.word(d, 1)
        return bytes.fromhex(d[2 + 128: 2 + 128 + 2 * n]).decode()
    except Exception:
        return d


def eth_usd(r, c, block):
    sp, _ = s0(r, c["ref"], block)
    p = Decimal(sp) ** 2 / Decimal(2) ** 192  # raw token1 per raw token0
    if c["refWethIs0"]:
        return p * Decimal(10) ** (18 - c["usdDec"])  # USDG per WETH
    return Decimal(10) ** 12 / p  # pool USDC(6)/WETH(18): token0 USDC


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("chain", type=int)
    ap.add_argument("--out", required=True)
    ap.add_argument("--sample", type=int, default=1500)
    a = ap.parse_args()
    c = CFG[a.chain]
    r = ck.Rpc(env=c["env"])
    out = {"chainId": a.chain, "checks": {}}
    chk = out["checks"]
    assert int(r.rpc("eth_chainId"), 16) == a.chain

    # pins
    h, s = c["head"], c["start"]
    tsh, tsh1, tss, tss0 = r.ts(h), r.ts(h + 1), r.ts(s), r.ts(s - 1)
    chk["pin"] = dict(head=h, headTs=tsh, nextTs=tsh1, start=s, startTs=tss, prevTs=tss0,
                      ok=tsh < T_END <= tsh1 and tss0 < T_START <= tss)

    # identity
    pool = c["pool"]
    ident = dict(code=len(r.rpc("eth_getCode", pool, "latest")) // 2 - 1,
                 factory=addr(r.call(pool, "0xc45a0155", h)), token0=addr(r.call(pool, "0x0dfe1681", h)),
                 token1=addr(r.call(pool, "0xd21220a7", h)), fee=ck.word(r.call(pool, "0xddca3f43", h), 0),
                 tickSpacing=ck.word(r.call(pool, "0xd0c93a7c", h), 0))
    # the factory's own mapping must point back at the pool
    gp = "0x1698ee82" + ident["token0"][2:].rjust(64, "0") + ident["token1"][2:].rjust(64, "0") + hex(ident["fee"])[2:].rjust(64, "0")
    ident["factoryGetPool"] = addr(r.call(c["factory"], gp, h))
    for nm, t in (("token", c["token"]), ("quote", c["quote"])):
        ident[nm] = dict(address=t, decimals=ck.word(r.call(t, "0x313ce567", h), 0), symbol=strdec(r, t, "0x95d89b41"),
                         name=strdec(r, t, "0x06fdde03"), totalSupply=str(ck.word(r.call(t, "0x18160ddd", h), 0)))
    ident["ok"] = (ident["factory"] == c["factory"] and ident["factoryGetPool"] == pool and ident["token0"] == c["token"]
                   and ident["token1"] == c["quote"] and ident["code"] > 0)
    chk["identity"] = ident
    if a.chain == 4663:
        usdg = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
        c["usdDec"] = ck.word(r.call(usdg, "0x313ce567", h), 0)
        chk["refPool"] = dict(token0=addr(r.call(c["ref"], "0x0dfe1681", h)), token1=addr(r.call(c["ref"], "0xd21220a7", h)),
                              fee=ck.word(r.call(c["ref"], "0xddca3f43", h), 0), usdgDecimals=c["usdDec"])
    else:
        chk["refPool"] = dict(token0=addr(r.call(c["ref"], "0x0dfe1681", h)), token1=addr(r.call(c["ref"], "0xd21220a7", h)),
                              fee=ck.word(r.call(c["ref"], "0xddca3f43", h), 0))

    # all swaps of the pool in the window
    cache = HERE / "cache"
    cache.mkdir(exist_ok=True)
    cf = cache / ("swaps-%d.json" % a.chain)
    if cf.exists():
        sw = json.loads(cf.read_text())
    else:
        sw = [ck.v3swap(l) for l in r.logs(pool, [V3SWAP], s, h, c["step"])]
        cf.write_text(json.dumps(sw))
    # USD volume: ETH/USD at each window start (slot0), applied to swaps in that window
    wstarts = list(range(s, h + 1, c["step"]))
    with ThreadPoolExecutor(8) as ex:
        px = dict(zip(wstarts, ex.map(lambda b: eth_usd(r, c, b), wstarts)))
    volq = Decimal(0)
    volusd = Decimal(0)
    for x in sw:
        w = s + (x["block"] - s) // c["step"] * c["step"]
        q = Decimal(abs(x["amount1"])) / Decimal(10) ** 18
        volq += q
        volusd += q * px[w]
    txs = sorted({x["tx"] for x in sw})
    chk["volume"] = dict(swaps=len(sw), distinctTxs=len(txs), volumeQuote=str(round(volq, 6)), volumeUsd=str(round(volusd, 2)),
                         ethUsdStart=str(round(px[s], 4)), ethUsdLastWindow=str(round(px[wstarts[-1]], 4)))

    # senders on a seeded random sample
    rnd = random.Random(20261204)
    smp = txs if len(txs) <= a.sample else rnd.sample(txs, a.sample)
    with ThreadPoolExecutor(8) as ex:
        froms = list(ex.map(lambda t: r.rpc("eth_getTransactionByHash", t)["from"].lower(), smp))
    cnt = {}
    for f in froms:
        cnt[f] = cnt.get(f, 0) + 1
    top = max(cnt.items(), key=lambda kv: kv[1])
    chk["senders"] = dict(sampled=len(smp), distinct=len(cnt), top=top[0], topShare=round(top[1] / len(smp), 4),
                          passes200=len(cnt) >= 200)

    if a.chain == 4663:
        # pools ranked near CASHCAT that trade native ETH: Initialize log at their creation block
        nat = []
        for sym, pid, blk in c["native"]:
            if blk is None:
                vt = json.loads((BASE / "results/volume-4663.json").read_text())["rows"]
                blk = [x for x in vt if x["id"] == pid][0]["createdBlock"]
            lg = r.rpc("eth_getLogs", {"fromBlock": hex(blk), "toBlock": hex(blk), "address": c["pm"],
                                       "topics": [V4INIT, pid]})
            nat.append(dict(symbol=sym, id=pid, initLogs=len(lg), currency0=addr(lg[0]["topics"][2]) if lg else None,
                            currency1=addr(lg[0]["topics"][3]) if lg else None))
        chk["nativeEthPools"] = nat
        # second pool: StateView points at the PoolManager, price agreement at the openings + head
        sv = c["stateView"]
        svpm = addr(r.call(sv, "0xdc4c90d3", h))
        pts = []
        ev = BASE / "evidence" / c["ev"]
        blocks = [json.loads((ev / (d + ".json")).read_text())["pricePath"]["boundaries"]["opening"] for d in DAYS] + [h]
        for b in blocks:
            sp1, _ = s0(r, pool, b)
            p1 = Decimal(sp1) ** 2 / Decimal(2) ** 192 * eth_usd(r, c, b)  # USD per CASHCAT (18/18 dec)
            d2 = r.call(sv, "0xc815641c" + c["second"][2:], b)
            sp2 = ck.word(d2, 0)
            p2 = Decimal(sp2) ** 2 / Decimal(2) ** 192 * Decimal(10) ** (18 - c["usdDec"])  # USDG per CASHCAT
            pts.append(dict(block=b, usdV3=str(round(p1, 10)), usdV4=str(round(p2, 10)), dev=float(abs(p2 / p1 - 1))))
        devs = sorted(p["dev"] for p in pts)
        chk["secondPool"] = dict(stateViewPoolManager=svpm, points=pts, median=devs[len(devs) // 2], max=devs[-1])

    # days
    ev = BASE / "evidence" / c["ev"]
    byblock = {}
    for x in sw:
        byblock.setdefault(x["block"], []).append(x)
    days = []
    for d in DAYS:
        e = json.loads((ev / (d + ".json")).read_text())
        bd = e["pricePath"]["boundaries"]
        mid = bd["midnightTs"]
        ob, bb, db = bd["opening"], bd["bid"], bd["decision"]
        rule = dict(
            opening=r.ts(ob) < mid <= r.ts(ob + 1),
            bid=r.ts(bb - 1) < mid + 7140 <= r.ts(bb),
            decision=r.ts(db) < mid + 86340 <= r.ts(db + 1),
        )
        hrs = {}
        for k, b in bd["hours"].items():
            t = mid + 3600 * int(k[4:])
            hrs[k] = r.ts(b - 1) < t <= r.ts(b)
        rule["hours"] = all(hrs.values())
        spO, tO = s0(r, pool, ob)
        center = -(-tO // 10) * 10  # ceil(u/10)*10, u = tick (base is currency0)
        near, far = center + 200, center + 690
        term = [x for x in sw if ob < x["block"] <= db]
        entry = next((x for x in term if x["block"] <= bb and x["tick"] >= near), None)
        spB, tB = s0(r, pool, bb)
        cap = next((x for x in term if x["block"] > bb and x["tick"] >= far), None)
        spD, tD = s0(r, pool, db)
        sL = ck.sqrt_at_tick(near)
        if entry:
            oc = "void"
        elif near - tB < 50:
            oc = "unsold"
        elif cap:
            oc = "knockOut"
        elif spD > sL:
            oc = "liveExercise"
        else:
            oc = "lapse"
        # marks recorded by the builder vs chain
        mk = []
        for m in e["pricePath"]["marks"]:
            if m["logIndex"] is None:
                sp, tk = s0(r, pool, m["block"])
            else:
                hit = [x for x in byblock.get(m["block"], []) if x["logIndex"] == m["logIndex"]]
                sp, tk = (hit[0]["sqrtP"], hit[0]["tick"]) if hit else (None, None)
            mk.append(dict(kind=m["kind"], block=m["block"], match=(sp == int(m["sqrtPriceX96"]) and tk == m["tick"])))
        exp = e["outcome"]
        usd = eth_usd(r, c, db)
        row = dict(day=d, boundaryRule=rule, openTick=tO, center=center, near=near, far=far,
                   geometryMatches=(e["pricePath"]["geometry"]["nearU"] == near and e["pricePath"]["geometry"]["farU"] == far
                                    and e["pricePath"]["geometry"]["uOpen"] == tO),
                   swapsInTerm=len(term), entrySwap=entry and dict(block=entry["block"], logIndex=entry["logIndex"], tick=entry["tick"]),
                   bidTick=tB, distanceAtBid=near - tB,
                   capSwap=cap and dict(block=cap["block"], logIndex=cap["logIndex"], tick=cap["tick"], tx=cap["tx"]),
                   decisionTick=tD, decisionAboveStrike=spD > sL,
                   markVsOpenPct=float((Decimal(spD) ** 2 / Decimal(spO) ** 2 - 1) * 100),
                   outcome=oc, builderOutcome=exp, outcomeMatches=(oc == exp),
                   marks=len(mk), marksMatch=sum(m["match"] for m in mk), markMismatches=[m for m in mk if not m["match"]],
                   ethUsdDecision=str(round(usd, 6)),
                   builderUsdDecision=e["summaryRow"].get("usdPerQuoteAtDecision"))
        if cap:
            rc = r.rpc("eth_getTransactionReceipt", cap["tx"])
            lg = [l for l in rc["logs"] if int(l["logIndex"], 16) == cap["logIndex"]][0]
            blk = r.block(cap["block"])
            row["capReceipt"] = dict(status=rc["status"], block=int(rc["blockNumber"], 16), poolLog=lg["address"].lower() == pool,
                                     topic=lg["topics"][0] == V3SWAP, ts=int(blk["timestamp"], 16),
                                     builderKO=e.get("knockOut", {}) and dict(block=e["knockOut"].get("realBlock"),
                                                                             logIndex=e["knockOut"].get("realLogIndex"),
                                                                             tx=e["knockOut"].get("realTransaction")))
        days.append(row)
        print(d, oc, exp, "marks %d/%d" % (row["marksMatch"], row["marks"]), "rule", all(v for v in rule.values()), flush=True)
    out["days"] = days
    out["rpcCalls"] = r.calls
    Path(a.out).write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps({k: v for k, v in chk.items() if k not in ("secondPool",)}, indent=1, default=str)[:4000])
    if "secondPool" in chk:
        print("secondPool median", chk["secondPool"]["median"], "max", chk["secondPool"]["max"], chk["secondPool"]["stateViewPoolManager"])


if __name__ == "__main__":
    main()
