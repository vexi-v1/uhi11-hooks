#!/usr/bin/env python3
"""V1: raw chain facts, independent of research/stock-depth/replay code.
 - pool token order, fee, tickSpacing, token decimals, factory; QuoterV2 factory()/WETH9()
 - every day-boundary block of replay/results/01-days.json checked against its own and neighbour headers
 - raw Swap logs (eth_getLogs) around the exercise and bid blocks of sampled delivery terms vs the cached swap path
 - slot0 at those blocks vs the cached path
Output: results/v1-chain.json"""
import gzip
import json
from pathlib import Path

from vd_rpc import Rpc

HERE = Path(__file__).resolve().parent
RS = HERE.parent.parent
POOLS = {"NVDA": "0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3", "ANT": "0x75ae79fd767a7cc410ab4eed13f8d3498e878d6a",
         "SPCX": "0xc61284332117c3fb23a2a56cceffd07f7af60029", "QQQ": "0xd60a5d14db690b7afad71f76b108071d7175597d"}
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
QUOTER = "0x33e885ed0ec9bf04ecfb19341582aadcb4c8a9e7"
FACTORY = "0x1f7d7550b1b028f7571e69a784071f0205fd2efa"
HEAD = 129185073
SWAP = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"


def addr(h):
    return "0x" + h[-40:].lower()


def i256(h):
    v = int(h, 16)
    return v - (1 << 256) if v >= 1 << 255 else v


def main():
    r = Rpc()
    out = {"pools": {}, "quoter": {}}
    for sym, p in POOLS.items():
        res = r.many([r.eth_call(p, s, HEAD) for s in ("0x0dfe1681", "0xd21220a7", "0xddca3f43", "0xd0c93a7c", "0xc45a0155")])
        t0, t1 = addr(res[0]), addr(res[1])
        d0, d1 = (int(x, 16) for x in r.many([r.eth_call(t, "0x313ce567", HEAD) for t in (t0, t1)]))
        stock = t1 if t0 == USDG else t0
        gp = r.call(*r.eth_call(FACTORY, "0x1698ee82" + t0[2:].rjust(64, "0") + t1[2:].rjust(64, "0") + hex(500)[2:].rjust(64, "0"), HEAD))
        out["pools"][sym] = {"token0": t0, "token1": t1, "fee": int(res[2], 16), "tickSpacing": int(res[3], 16),
                             "factory": addr(res[4]), "dec0": d0, "dec1": d1, "stock": stock,
                             "stockIsToken0": t0 == stock, "factoryGetPoolMatches": addr(gp) == p}
        print(sym, out["pools"][sym])
    q = r.many([r.eth_call(QUOTER, s, HEAD) for s in ("0xc45a0155", "0x4aa4a4fc")])
    out["quoter"] = {"factory": addr(q[0]), "WETH9": addr(q[1])}
    print("quoter", out["quoter"])

    days = json.loads((RS / "stock-depth/replay/results/01-days.json").read_text())
    blocks = set()
    for row in days.values():
        blocks |= {row["opening"], row["opening"] + 1, row["bid"], row["bid"] - 1}
        if "decision" in row:
            blocks |= {row["decision"], row["decision"] + 1}
    bl = sorted(blocks)
    hs = r.many([("eth_getBlockByNumber", [hex(b), False]) for b in bl])
    ts = {b: int(h["timestamp"], 16) for b, h in zip(bl, hs)}
    bad = []
    for k, row in days.items():
        m = row["midnightTs"]
        ok = ts[row["opening"]] < m <= ts[row["opening"] + 1] and ts[row["bid"] - 1] < m + 7140 <= ts[row["bid"]]
        ok = ok and ts[row["bid"]] == row["bidTs"]
        if "decision" in row:
            ok = ok and ts[row["decision"]] < m + 86340 <= ts[row["decision"] + 1]
        if not ok:
            bad.append(k)
    out["days"] = {"checked": len(days), "bad": bad}
    print("days checked", len(days), "bad", bad)

    # raw swap logs vs cached path at sampled delivery terms
    terms = json.loads((RS / "stock-depth/replay/results/02-terms.json").read_text())
    sample = []
    for sym, n in (("NVDA", 3), ("SPCX", 3), ("ANT", 1), ("QQQ", 1)):
        dl = [x for x in terms[sym] if x.get("eligible") and x["outcome"] == "exercise" and x["physicalBase"] > 0]
        step = max(1, len(dl) // n)
        sample += [(sym, x) for x in dl[::step][:n]]
    checks = []
    for sym, x in sample:
        rows = json.load(gzip.open(RS / f"stock-replay/cache/swaps-{sym}.json.gz", "rt"))
        for tag, blk in (("exercise", x["lateBlock"]), ("bid", x["bidBlock"])):
            lo = blk - 3000
            logs = r.call("eth_getLogs", [{"address": POOLS[sym], "topics": [SWAP], "fromBlock": hex(lo), "toBlock": hex(blk)}])
            raw = []
            for lg in logs:
                w = [lg["data"][2 + 64 * i: 2 + 64 * (i + 1)] for i in range(5)]
                raw.append([int(lg["blockNumber"], 16), int(lg["logIndex"], 16), i256(w[4]), str(int(w[2], 16))])
            cached = [c[:4] for c in rows if lo <= c[0] <= blk]
            s0 = r.call(*r.eth_call(POOLS[sym], "0x3850c7bd", blk))
            sq = int(s0[2:66], 16)
            last = [c for c in rows if c[0] <= blk][-1]
            amts = [(i256(lg["data"][2:66]), i256(lg["data"][66:130])) for lg in logs]
            checks.append({"sym": sym, "date": x["date"], "at": tag, "block": blk, "rawLogs": len(raw),
                           "cachedRows": len(cached), "identical": raw == [list(c) for c in cached],
                           "slot0EqualsLastCached": str(sq) == last[3], "sampleAmounts": amts[:3]})
            print(checks[-1])
        del rows
    out["swapChecks"] = checks
    out["rpcRequests"] = r.n
    (HERE / "results/v1-chain.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
