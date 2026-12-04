#!/usr/bin/env python3
"""Independent archive reads for checking research/stock-floor-ant (read-only, own client, own cache).

  python3 -B research/stock-floor-ant/check/scan.py --rpc-var CHAINSTACK_RPC_4663 --claimed research/stock-floor-ant/evidence/run1 \
      --cache <scratch dir> --out research/stock-floor-ant/check/evidence/scan.json

For every day of the claimed sample, using only chain data and the PREREG rule:
  * day boundaries: each claimed block (opening, hour01..23, bid, decision) must be the unique block with
    ts(b - 1) < T <= ts(b) (opening and decision: ts(b) < T <= ts(b + 1));
  * every claimed end-of-block mark: slot0 and liquidity of the real pool at that block, re-read;
  * every Swap event of the real pool in (opening, decision], fetched in this script's own block windows, from
    which entrySwap, capSwap, the intraday high and the outcome class implied by the real swap sequence follow;
  * the first Swap of the pool since its creation (first full day) and that 2026-12-02 was complete.
The claimed files are used only to know which blocks to re-check. The endpoint URL is never printed or written.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chain as C  # noqa: E402

POOL = "0x75ae79fd767a7cc410ab4eed13f8d3498e878d6a"
V3_SWAP = C.keccak_text("Swap(address,address,int256,int256,uint160,uint128,int24)")
S_SLOT0 = C.selector("slot0()")
S_LIQ = C.selector("liquidity()")
WIN = 9_973  # deliberately not the builder's 10,000-block alignment


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rpc-var", required=True)
    ap.add_argument("--claimed", required=True, type=Path)
    ap.add_argument("--cache", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    arc = C.Archive(a.rpc_var)
    a.cache.mkdir(parents=True, exist_ok=True)
    hdr_path = a.cache / "headers.json"
    hdr = {int(k): v for k, v in json.loads(hdr_path.read_text()).items()} if hdr_path.exists() else {}

    def ts(b):
        if b not in hdr:
            h = arc.rpc("eth_getBlockByNumber", hex(b), False)
            hdr[b] = int(h["timestamp"], 16)
        return hdr[b]

    def logs(lo, hi):
        p = a.cache / f"logs-{lo}-{hi}.json"
        if p.exists():
            return json.loads(p.read_text())
        raw = arc.rpc("eth_getLogs", dict(address=POOL, topics=[V3_SWAP], fromBlock=hex(lo), toBlock=hex(hi)))
        rows = []
        for lg in raw:
            assert lg["address"].lower() == POOL and not lg.get("removed")
            w = C.words(lg["data"])
            rows.append([int(lg["blockNumber"], 16), int(lg["logIndex"], 16), w[2], C.signed(w[4]), lg["transactionHash"]])
        p.write_text(json.dumps(rows))
        return rows

    def swaps(lo, hi):
        wins = [(x, min(hi, x + WIN - 1)) for x in range(lo, hi + 1, WIN)]
        with ThreadPoolExecutor(10) as ex:
            parts = list(ex.map(lambda w: logs(*w), wins))
        rows = [r for part in parts for r in part]
        rows.sort(key=lambda r: (r[0], r[1]))
        return rows

    sample = json.loads((a.claimed / "sample.json").read_text())
    res = dict(days={}, sample=sample)
    # first swap since pool creation (creation block from the claim; re-checked by code presence)
    created = 116710132
    res["poolCodeBeforeCreation"] = arc.rpc("eth_getCode", POOL, hex(created - 1))
    res["poolCodeAtCreation"] = len(arc.rpc("eth_getCode", POOL, hex(created))) // 2 - 1
    first = None
    x = created
    while first is None:
        rows = swaps(x, x + 20 * WIN - 1)
        if rows:
            first = rows[0]
        x += 20 * WIN
    res["firstSwap"] = dict(block=first[0], logIndex=first[1], tx=first[4], timestamp=ts(first[0]),
                            utc=datetime.fromtimestamp(ts(first[0]), timezone.utc).isoformat())
    first_full = (datetime.fromtimestamp(ts(first[0]), timezone.utc).date() + timedelta(days=1)).isoformat()
    res["firstFullDay"] = first_full
    head = int(arc.rpc("eth_blockNumber"), 16)
    res["archiveHeadUtc"] = datetime.fromtimestamp(ts(head), timezone.utc).isoformat()

    for day in sample["days"]:
        ev = json.loads((a.claimed / f"{day}.json").read_text())
        marks = ev["pricePath"]["marks"]
        bnd = ev["pricePath"]["boundaries"]
        mid = int(datetime.fromisoformat(day + "T00:00:00+00:00").timestamp())
        chk = {}
        ob = bnd["opening"]
        chk["opening"] = ts(ob) < mid <= ts(ob + 1)
        chk["bid"] = ts(bnd["bid"] - 1) < mid + 7140 <= ts(bnd["bid"])
        chk["decision"] = ts(bnd["decision"]) < mid + 86340 <= ts(bnd["decision"] + 1)
        chk["hours"] = all(ts(b - 1) < mid + int(k[4:]) * 3600 <= ts(b) for k, b in bnd["hours"].items()) \
            and sorted(bnd["hours"]) == [f"hour{h:02d}" for h in range(1, 24)]
        # marks: re-read slot0 + liquidity at every end-of-block mark
        mres = []
        for m in marks:
            if m["source"] != "end-of-block slot0":
                continue
            s0 = C.words(arc.call(POOL, S_SLOT0, m["block"]))
            liq = C.words(arc.call(POOL, S_LIQ, m["block"]))[0]
            mres.append(dict(kind=m["kind"], block=m["block"], sqrtOk=s0[0] == m["sqrtPriceX96"],
                             tickOk=C.signed(s0[1]) == m["tick"], liqOk=liq == m["liquidity"]))
        open_tick = C.words(arc.call(POOL, S_SLOT0, ob))[1]
        open_tick = C.signed(open_tick)
        open_sqrt = C.words(arc.call(POOL, S_SLOT0, ob))[0]
        u = -open_tick
        center = -((-u) // 10) * 10
        tu, tl = -(center + 200), -(center + 690)
        rows = swaps(ob + 1, bnd["decision"])
        entry = next((r for r in rows if r[0] <= bnd["bid"] and r[3] < tu), None)
        cap_any = next((r for r in rows if r[3] < tl), None)
        cap = next((r for r in rows if r[0] > bnd["bid"] and r[3] < tl), None)
        # mark at the bid: distance to the strike (hook: tick - tickUpper for currency1)
        bid_tick = next(m["tick"] for m in marks if m["kind"] == "bid")
        dec = next(m for m in marks if m["kind"] == "decision")
        dec_s0 = C.words(arc.call(POOL, S_SLOT0, dec["block"]))
        if entry is not None:
            implied = "void"
        elif bid_tick - tu < 50:
            implied = "unsold(TooCloseToStrike)"
        elif cap is not None:
            implied = "knockOut"
        elif C.signed(dec_s0[1]) < tu:
            implied = "liveExercise"
        else:
            implied = "lapse"
        # intraday high from the swap sequence and slot0 at the opening (price of ANT = 1e12 / (s/Q96)^2)
        min_sqrt = min([r[2] for r in rows] + [open_sqrt])
        hi_pct = ((open_sqrt / min_sqrt) ** 2 - 1) * 100
        claimed_entry = next((m for m in marks if m["kind"] == "entrySwap"), None)
        claimed_cap = next((m for m in marks if m["kind"] == "capSwap"), None)

        def same(claim, r):
            if claim is None or r is None:
                return claim is None and r is None
            return [claim["block"], claim["logIndex"], claim["sqrtPriceX96"], claim["tick"]] == r[:4]
        res["days"][day] = dict(
            headerChecks=chk, marksChecked=len(mres), marksAllEqual=all(x["sqrtOk"] and x["tickOk"] and x["liqOk"] for x in mres),
            markMismatches=[x for x in mres if not (x["sqrtOk"] and x["tickOk"] and x["liqOk"])],
            openTick=open_tick, tickUpper=tu, tickLower=tl,
            geometryEqualsClaim=[tl, tu] == [ev["range"]["tickLower"], ev["range"]["tickUpper"]] if "range" in ev else None,
            swaps=len(rows), firstSwapBlock=rows[0][0] if rows else None, lastSwapBlock=rows[-1][0] if rows else None,
            entrySwap=entry and dict(block=entry[0], logIndex=entry[1], tick=entry[3], tx=entry[4],
                                     utc=datetime.fromtimestamp(ts(entry[0]), timezone.utc).isoformat(),
                                     ticksInsideStrike=tu - entry[3]),
            firstSwapBeyondCapAnyTime=cap_any and dict(block=cap_any[0], logIndex=cap_any[1], tick=cap_any[3],
                                                       utc=datetime.fromtimestamp(ts(cap_any[0]), timezone.utc).isoformat()),
            capSwapAfterBid=cap and dict(block=cap[0], logIndex=cap[1], tick=cap[3], tx=cap[4],
                                         utc=datetime.fromtimestamp(ts(cap[0]), timezone.utc).isoformat()),
            entrySwapEqualsClaim=same(claimed_entry, entry), capSwapEqualsClaim=same(claimed_cap, cap),
            bidTick=bid_tick, bidDistanceToStrike=bid_tick - tu, decisionTick=C.signed(dec_s0[1]),
            intradayHighPctFromOpen=round(hi_pct, 4), highAbove714=hi_pct > 7.14,
            impliedOutcomeFromRealSwaps=implied, claimedOutcome=ev["outcome"],
            outcomeMatches=implied.split("(")[0] == ev["outcome"] or (implied.startswith("unsold") and ev["outcome"] == "unsold"))
        hdr_path.write_text(json.dumps(hdr))
        print(day, json.dumps({k: res["days"][day][k] for k in ("swaps", "impliedOutcomeFromRealSwaps", "claimedOutcome",
                                                                 "marksAllEqual", "entrySwapEqualsClaim", "capSwapEqualsClaim",
                                                                 "intradayHighPctFromOpen")}), flush=True)
    res["archiveCalls"] = arc.calls
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(res, indent=2) + "\n")


if __name__ == "__main__":
    main()
