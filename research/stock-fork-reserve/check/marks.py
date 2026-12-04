#!/usr/bin/env python3
"""Verifier: (1) re-read every cached hourly mark from the 4663 archive node (read-only eth_call / headers) and
compare; (2) recompute the UP and DOWN windows with an independent implementation of the stated rule; (3) check that
the marks each evidence cell replayed are exactly the archive marks of the selected window.

The archive endpoint is read from the environment variable CHAINSTACK_RPC_4663 and is never printed or written.
Output: check/out/marks.json
"""
import json
import os
import time
import urllib.request
from decimal import Decimal, getcontext
from pathlib import Path

getcontext().prec = 60
HERE = Path(__file__).resolve().parent
BUILDER = HERE.parent
ROOT = BUILDER.parents[1]
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
POOLS = {"NVDA": ("0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3", "0xd0601ce157db5bdc3162bbac2a2c8af5320d9eec"),
         "SPCX": ("0xc61284332117c3fb23a2a56cceffd07f7af60029", "0x4a0e65a3eccec6dbe60ae065f2e7bb85fae35eea")}
URL = os.environ["CHAINSTACK_RPC_4663"].strip().strip('"').strip("'")


def rpc(method, *params):
    body = json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=list(params))).encode()
    for attempt in range(5):
        try:
            req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=60) as r:
                rep = json.load(r)
            if "error" in rep:
                raise RuntimeError(f"{method} returned an error")
            return rep["result"]
        except (OSError, ValueError):
            if attempt == 4:
                raise RuntimeError(f"{method} failed") from None
            time.sleep(1 + attempt)


def signed24(x):
    return x - 2**256 if x >= 2**255 else x


def main():
    pin = json.loads((ROOT / "research/stock-pools/results/pin.json").read_text())
    head, head_ts, b7, t7 = pin["head"], pin["headTs"], pin["block7d"], pin["block7dTs"]
    rate = Decimal(head - b7) / Decimal(head_ts - t7)
    out = {}
    for sym, (pool, stock) in POOLS.items():
        stock_is_c0 = int(stock, 16) < int(USDG, 16)
        cache = json.loads((BUILDER / "cache" / f"marks-{pool[:12]}-{b7}-{head}.json").read_text())
        mism = []
        marks = []
        for h in range(169):
            blk = min(b7 + int((Decimal(h * 3600) * rate).to_integral_value(rounding="ROUND_HALF_EVEN")), head)
            tag = hex(blk)
            hd = rpc("eth_getBlockByNumber", tag, False)
            s0 = rpc("eth_call", {"to": pool, "data": "0x3850c7bd"}, tag)
            lq = rpc("eth_call", {"to": pool, "data": "0x1a686502"}, tag)
            sqrt = int(s0[2:66], 16)
            tick = signed24(int(s0[66:130], 16))
            m = dict(hour=h, block=blk, blockHash=hd["hash"], timestamp=int(hd["timestamp"], 16), sqrtPriceX96=sqrt,
                     tick=tick, liquidity=int(lq, 16))
            marks.append(m)
            if cache[h] != m:
                mism.append(dict(hour=h, cache=cache[h], archive=m))
        # independent window search: stock-price ticks (stock price rises with tick iff stock is currency0)
        sp = [(m["tick"] if stock_is_c0 else -m["tick"]) for m in marks]
        res = {}
        for kind, sgn in (("up", 1), ("down", -1)):
            best = None
            for i in range(169):
                for j in range(i + 1, min(i + 96, 168) + 1):
                    mv = sgn * (sp[j] - sp[i])
                    if best is None or mv > best[0]:
                        best = (mv, i, j)
            mv, i, j = best
            pr = lambda k: Decimal(10) ** 12 * (Decimal(marks[k]["sqrtPriceX96"]) / Decimal(2) ** 96) ** 2 if stock_is_c0 \
                else Decimal(10) ** 12 / (Decimal(marks[k]["sqrtPriceX96"]) / Decimal(2) ** 96) ** 2
            # also by exact price instead of ticks
            bestp = None
            for a in range(169):
                for b in range(a + 1, min(a + 96, 168) + 1):
                    mvp = sgn * (pr(b) - pr(a))
                    if bestp is None or mvp > bestp[0]:
                        bestp = (mvp, a, b)
            res[kind] = dict(startHour=i, endHour=j, moveTicks=mv, startPrice=str(round(pr(i), 4)), endPrice=str(round(pr(j), 4)),
                             spanHours=j - i, byExactPriceStartEnd=[bestp[1], bestp[2]])
            # compare with evidence cells' replayed marks
            ev = []
            for d in sorted((BUILDER / "evidence").glob(f"{kind}-r*-run*")):
                e = json.loads((d / f"{sym}.json").read_text())["pricePath"]
                ev.append(dict(cell=d.name, startHour=e["startHour"], endHour=e["peakHour"],
                               marksEqualArchive=e["marks"] == marks[i:j + 1]))
            res[kind]["evidenceCells"] = ev
        out[sym] = dict(cacheEqualsArchive=not mism, mismatches=mism[:3], windows=res)
        print(sym, "cache==archive", not mism, {k: (v["startHour"], v["endHour"], v["moveTicks"], v["startPrice"], v["endPrice"],
                                                    v["byExactPriceStartEnd"], all(c["marksEqualArchive"] and c["startHour"] == v["startHour"]
                                                    and c["endHour"] == v["endHour"] for c in v["evidenceCells"]), len(v["evidenceCells"]))
                                                for k, v in res.items()})
    (HERE / "out" / "marks.json").write_text(json.dumps(out, indent=1) + "\n")


if __name__ == "__main__":
    main()
