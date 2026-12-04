#!/usr/bin/env python3
"""Recount the 30-day Swap volume of every v3 PEPE/SHIB x USDC/WETH pool on Ethereum (canonical factory getPool at
fees 100/500/3000/10000) and of the v4 PEPE/SHIB pools the builder lists, at the same pin (read-only archive).

  CHAINSTACK_RPC_1=... python3 -B research/floor-meme/check/eth_rank_check.py --out <json>
"""
import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ck  # noqa: E402

F = "0x1f98431c8ad98523631ae4a59f267346ea31f984"
PM = "0x000000000004444c5dc75cb358380d2e3de08a90"
TOK = dict(PEPE="0x6982508145454ce325ddbe47a25d4ec3d2311933", SHIB="0x95ad61b0a150d79219dcf64e1e6cc01f0b64c4ce")
Q = dict(WETH=("0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2", 18), USDC=("0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48", 6))
HEAD, START, STEP = 26545881, 26330541, 5000
V3SWAP = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
V4SWAP = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"
REF = "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    r = ck.Rpc(env="CHAINSTACK_RPC_1")
    ws = list(range(START, HEAD + 1, STEP))
    eth = {}
    for b in ws:
        sp = ck.word(r.call(REF, "0x3850c7bd", b), 0)
        eth[b] = Decimal(10) ** 12 / (Decimal(sp) ** 2 / Decimal(2) ** 192)
    rows = []
    for sym, t in TOK.items():
        for qn, (q, qd) in Q.items():
            a0, a1 = sorted([t, q])
            for fee in (100, 500, 3000, 10000):
                data = "0x1698ee82" + a0[2:].rjust(64, "0") + a1[2:].rjust(64, "0") + hex(fee)[2:].rjust(64, "0")
                pool = "0x" + r.call(F, data, HEAD)[-40:]
                if int(pool, 16) == 0:
                    continue
                lg = [ck.v3swap(x) for x in r.logs(pool, [V3SWAP], START, HEAD, STEP)]
                qi = 1 if a1 == q else 0
                usd = Decimal(0)
                for x in lg:
                    amt = Decimal(abs(x["amount1"] if qi else x["amount0"])) / Decimal(10) ** qd
                    w = START + (x["block"] - START) // STEP * STEP
                    usd += amt * (eth[w] if qn == "WETH" else 1)
                rows.append(dict(venue="v3", symbol=sym, quote=qn, fee=fee, pool=pool, swaps=len(lg), usd=float(round(usd, 2))))
    # v4 pools listed by the builder (ids only; currencies re-read from their Initialize logs is not possible
    # without the creation block, so the swap counts are recounted from PoolManager Swap logs by id)
    vb = json.loads((HERE.parent / "results/volume-1.json").read_text())["rows"]
    for row in vb:
        if row["venue"] != "v4":
            continue
        lg = r.logs(PM, [V4SWAP, row["id"]], START, HEAD, STEP)
        rows.append(dict(venue="v4", symbol=row["symbol"], quote=row["quote"], fee=row["fee"], pool=row["id"],
                         swaps=len(lg), builderSwaps=row["swaps30d"], builderUsd=row["volume30dUsd"]))
    rows.sort(key=lambda x: -(x.get("usd") or 0))
    Path(a.out).write_text(json.dumps(rows, indent=1))
    for x in rows:
        print(x)


if __name__ == "__main__":
    main()
