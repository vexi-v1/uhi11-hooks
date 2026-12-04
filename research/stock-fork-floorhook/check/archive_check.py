#!/usr/bin/env python3
"""Verifier (key v-port): read-only checks against the Robinhood Chain 4663 archive, with the verifier's own client.

  CHAINSTACK_RPC_4663=<archive endpoint> python3 research/stock-fork-floorhook/check/archive_check.py <out.json>

Checks the pin, both real v3 pools (code, token0/token1/fee, factory.getPool), token decimals, re-reads sampled
hourly marks (slot0, liquidity, header) and compares them with the cached marks the fork run replayed, recomputes
the sample blocks and the path selection over all 169 marks, and recounts sampled 10,000-block Swap windows against
research/stock-pools/cache aggregates. Only eth_call / eth_getCode / eth_getBlockByNumber / eth_getLogs. The endpoint
is read from the environment only and never printed or written.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.request

HERE = Path(__file__).resolve().parent
D = HERE.parent
ROOT = D.parents[1]
URL = os.environ["CHAINSTACK_RPC_4663"].strip().strip('"').strip("'")
ALLOWED = {"eth_call", "eth_getCode", "eth_getBlockByNumber", "eth_getLogs", "eth_chainId"}
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
POOLS = {"NVDA": ("0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3", "0xd0601ce157db5bdc3162bbac2a2c8af5320d9eec"),
         "SPCX": ("0xc61284332117c3fb23a2a56cceffd07f7af60029", "0x4a0e65a3eccec6dbe60ae065f2e7bb85fae35eea")}
V3SWAP = subprocess.check_output(["cast", "keccak", "Swap(address,address,int256,int256,uint160,uint128,int24)"],
                                 text=True).strip()


def rpc(method, *params):
    assert method in ALLOWED
    body = json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=list(params))).encode()
    for attempt in range(5):
        try:
            req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=90) as r:
                rep = json.load(r)
            if "error" in rep:
                raise RuntimeError(re.sub(r"https?://\S+", "<url>", str(rep["error"])).replace(URL, "<url>"))
            return rep["result"]
        except (OSError, json.JSONDecodeError) as e:
            if attempt == 4:
                raise RuntimeError(f"{method} failed: {type(e).__name__}") from None


def sel(sig):
    return subprocess.check_output(["cast", "calldata", sig], text=True).strip()


def ecall(to, data, block):
    return rpc("eth_call", {"to": to, "data": data}, hex(block))


def words(h):
    b = bytes.fromhex(h[2:])
    return [int.from_bytes(b[i:i + 32], "big") for i in range(0, len(b), 32)]


def sgn(x):
    return x - 2**256 if x >= 2**255 else x


def main():
    out = {}
    pin = json.loads((ROOT / "research/stock-pools/results/pin.json").read_text())
    head, ts, b7, ts7 = pin["head"], pin["headTs"], pin["block7d"], pin["block7dTs"]
    hh = rpc("eth_getBlockByNumber", hex(head), False)
    h7 = rpc("eth_getBlockByNumber", hex(b7), False)
    h7m = rpc("eth_getBlockByNumber", hex(b7 - 1), False)
    out["chainId"] = int(rpc("eth_chainId"), 16)
    out["pin"] = dict(head=head, headTsMatches=int(hh["timestamp"], 16) == ts, block7dTsMatches=int(h7["timestamp"], 16) == ts7,
                      block7dIsFirstAfter7d=int(h7["timestamp"], 16) >= ts - 7 * 86400 > int(h7m["timestamp"], 16))
    fork = json.loads((D / "evidence/floor2500-run1/fork.json").read_text())
    out["forkBlockHashMatchesArchive"] = fork["forkBlock"] == head and fork["forkBlockHash"] == hh["hash"]
    rate = (head - b7) / (ts - ts7)
    for sym, (pool, stock) in POOLS.items():
        r = {}
        code = rpc("eth_getCode", pool, hex(head))
        t0 = "0x" + ecall(pool, sel("token0()"), head)[-40:]
        t1 = "0x" + ecall(pool, sel("token1()"), head)[-40:]
        fee = words(ecall(pool, sel("fee()"), head))[0]
        sp = sgn(words(ecall(pool, sel("tickSpacing()"), head))[0])
        fac = "0x" + ecall(pool, sel("factory()"), head)[-40:]
        got = "0x" + ecall(fac, subprocess.check_output(["cast", "calldata", "getPool(address,address,uint24)", t0, t1, str(fee)],
                                                       text=True).strip(), head)[-40:]
        dec = [words(ecall(t, sel("decimals()"), head))[0] for t in (stock, USDG)]
        r["pool"] = dict(address=pool, codeBytes=len(code) // 2 - 1, token0=t0, token1=t1, fee=fee, tickSpacing=sp,
                         factory=fac, factoryGetPoolMatches=got.lower() == pool, decimalsStockUSDG=dec,
                         stockIsToken0=t0.lower() == stock, pairIsStockUSDG={t0.lower(), t1.lower()} == {stock, USDG})
        cache = sorted((D / "cache").glob(f"marks-{pool[:12]}-*.json"))
        marks = json.loads(cache[0].read_text())
        r["marksCount"] = len(marks)
        r["markBlocksFollowRule"] = all(m["block"] == min(b7 + round(m["hour"] * 3600 * rate), head) for m in marks)
        # own selection over all marks: stock price up = tick up if stock is token0, tick down otherwise
        s = 1 if t0.lower() == stock else -1
        best = None
        for i, a in enumerate(marks):
            for b in marks[i + 1:i + 97]:
                rise = s * (b["tick"] - a["tick"])
                if best is None or rise > best[0]:
                    best = (rise, a["hour"], b["hour"])
        ev = json.loads((D / f"evidence/floor2500-run1/{sym}.json").read_text())
        pp = ev["pricePath"]
        r["ownSelection"] = dict(riseTicks=best[0], startHour=best[1], peakHour=best[2],
                                 matchesEvidence=(best[1], best[2], best[0]) == (pp["startHour"], pp["peakHour"], pp["riseTicks"]))
        # sampled marks re-read from the archive
        sample = sorted({0, 42, 84, 126, 168, pp["startHour"], pp["peakHour"], pp["startHour"] + 1, pp["peakHour"] - 1})
        rows = []
        for h in sample:
            m = marks[h]
            hdr = rpc("eth_getBlockByNumber", hex(m["block"]), False)
            s0 = words(ecall(pool, sel("slot0()"), m["block"]))
            liq = words(ecall(pool, sel("liquidity()"), m["block"]))[0]
            rows.append(dict(hour=h, block=m["block"], ok=(s0[0] == m["sqrtPriceX96"] and sgn(s0[1]) == m["tick"] and liq == m["liquidity"]
                                                         and int(hdr["timestamp"], 16) == m["timestamp"] and hdr["hash"] == m["blockHash"]),
                             sqrtPriceX96=s0[0], tick=sgn(s0[1]), liquidity=liq))
        r["sampledMarks"] = rows
        # the replay hit exactly the cached marks
        steps = {x["hour"]: x for x in ev["pathReplay"]["detail"] if not x.get("skipped")}
        r["replayHitsMarks"] = all(steps[h]["sqrtPriceX96"] == marks[h]["sqrtPriceX96"] for h in steps)
        r["replaySteps"] = len(steps)
        r["pathStartLiquidityIsBackground"] = ev["range"]["backgroundLiquidity"] == marks[pp["startHour"]]["liquidity"]
        # volume recount on sampled 10,000-block windows
        aggdir = ROOT / "research/stock-pools/cache/agg-v3-123682590-129185073"
        files = sorted(aggdir.glob("*.json"), key=lambda p: int(p.stem.split("-")[0]))
        pick = [f for f in files if int(f.stem.split("-")[0]) <= pp["startBlock"] <= int(f.stem.split("-")[1])]
        pick += [f for f in files if int(f.stem.split("-")[0]) <= pp["peakBlock"] <= int(f.stem.split("-")[1])]
        pick += [files[-1]]
        vol = []
        for f in pick:
            lo, hi = map(int, f.stem.split("-"))
            agg = json.loads(f.read_text())["pools"].get(pool)
            logs = rpc("eth_getLogs", dict(fromBlock=hex(lo), toBlock=hex(hi), address=pool, topics=[V3SWAP]))
            n_ = len(logs)
            txs = len({l["transactionHash"] for l in logs})
            a0 = sum(abs(sgn(words(l["data"])[0])) for l in logs)
            a1 = sum(abs(sgn(words(l["data"])[1])) for l in logs)
            q = a0 if t0.lower() == USDG else a1
            vol.append(dict(window=[lo, hi], recount=dict(n=n_, tx=txs, a0=str(a0), a1=str(a1), usdgVolume=q / 1e6),
                            cached=None if agg is None else dict(n=agg["n"], tx=agg["tx"], a0=agg["a0"], a1=agg["a1"]),
                            ok=agg is not None and (n_, txs, str(a0), str(a1)) == (agg["n"], agg["tx"], agg["a0"], agg["a1"])))
        r["volumeWindows"] = vol
        vrow = [x for x in json.loads((ROOT / "research/stock-pools/results/02-volume.json").read_text())["rows"]
                if x.get("pool") == pool][0]
        tot7 = 0
        for f in files:
            agg = json.loads(f.read_text())["pools"].get(pool)
            if agg:
                tot7 += int(agg["a0"] if t0.lower() == USDG else agg["a1"])
        r["volume7dFromAggregates"] = round(tot7 / 1e6, 2)
        r["volume7dReported"] = vrow["volume7dUsd"]
        out[sym] = r
        print(sym, json.dumps({k: v for k, v in r.items() if k not in ("sampledMarks", "volumeWindows")}))
        print("  marks", [(x["hour"], x["ok"]) for x in rows])
        print("  volume", [(x["window"], x["recount"]["n"], x["ok"]) for x in vol])
    Path(sys.argv[1]).write_text(json.dumps(out, indent=1) + "\n")


if __name__ == "__main__":
    main()
