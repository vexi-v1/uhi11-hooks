#!/usr/bin/env python3
"""Independent check of the NVDA/USDG v3 stranded above-price positions at block 129,246,646.

1. Every pool Mint log since pool creation (own pull) -> every (owner, tickLower, tickUpper) key ever minted.
2. pool.positions(keccak(owner, tl, tu)) read directly at the head block for every key.
3. Keys with liquidity > 0 whose whole range is above the NVDA price (raw tickUpper <= head tick, stock = currency1).
4. The NonfungiblePositionManager key is split into NFTs using the tokenIds listed in results/03-stranded-NVDA.csv;
   each tokenId is read directly (positions(tokenId), ownerOf) and the per-range NFT liquidity sums are compared with
   the NPM's pool-level liquidity, which proves no live NFT is missing from that list.
Output: check/supply-check.json.
"""
import csv
import json
import math
import sys
import urllib.request
from collections import defaultdict

from keccak_min import keccak256
from rpcx import Rpc, RpcErr, cached, HERE

POOL = "0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3"
CREATED, HEAD = 15_511_376, 129_246_646
T_MINT = "0x7a53080ba414158be7ec69b987b5fb7d07dee101fe85488f0853ae16239d0bde"
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
NVDA = "0xd0601ce157db5bdc3162bbac2a2c8af5320d9eec"
r = Rpc()


def batch(calls, size=20):
    out = []
    for i in range(0, len(calls), size):
        chunk = calls[i:i + size]
        body = json.dumps([{"jsonrpc": "2.0", "id": j, "method": m, "params": p} for j, (m, p) in enumerate(chunk)]).encode()
        for k in range(6):
            try:
                req = urllib.request.Request(r._u, data=body, headers={"Content-Type": "application/json", "User-Agent": "rpc-check"})
                with urllib.request.urlopen(req, timeout=120) as f:
                    res = json.loads(f.read())
                res = sorted(res, key=lambda x: x["id"])
                if any("error" in x for x in res):
                    raise RuntimeError("batch item error")
                out += [x["result"] for x in res]
                break
            except Exception as e:  # never include the URL
                import time
                time.sleep(2 + 2 * k)
                if k == 5:
                    raise RuntimeError(f"batch failed ({type(e).__name__})")
    return out


def s(v, bits):
    return v - (1 << bits) if v >= 1 << (bits - 1) else v


def mints():
    from concurrent.futures import ThreadPoolExecutor
    W = 10_000  # Chainstack 4663 eth_getLogs block-range limit (20,000 is refused)

    def one(a):
        b = min(HEAD, a + W - 1)
        for k in range(6):
            try:
                logs = r.call("eth_getLogs", [{"address": POOL, "topics": [T_MINT], "fromBlock": hex(a), "toBlock": hex(b)}])
                break
            except RpcErr:
                if k == 5:
                    raise
        assert len(logs) < 10_000, (a, b)
        return [[int(lg["blockNumber"], 16), "0x" + lg["topics"][1][-40:], s(int(lg["topics"][2], 16), 256),
                 s(int(lg["topics"][3], 16), 256)] for lg in logs]

    def pull():
        starts = list(range(CREATED, HEAD + 1, W))
        out = []
        with ThreadPoolExecutor(max_workers=12) as ex:
            for i, part in enumerate(ex.map(one, starts)):
                out += part
                if i % 1000 == 0:
                    print(f"  window {i}/{len(starts)} mints {len(out)}", file=sys.stderr)
        return out
    return cached("nvda-mints.json.gz", pull)


def enc_i24(v):
    return (v & 0xFFFFFF).to_bytes(3, "big")


def key(owner, tl, tu):
    return "0x" + keccak256(bytes.fromhex(owner[2:]) + enc_i24(tl) + enc_i24(tu)).hex()


def amount1(L, tl, tu):  # raw token1 (NVDA, 18 dec) of a range entirely below the current raw tick
    return L * (1.0001 ** (tu / 2) - 1.0001 ** (tl / 2))


def main():
    ms = mints()
    keys = sorted({(o, tl, tu) for _, o, tl, tu in ms})
    owners_count = defaultdict(int)
    for _, o, _, _ in ms:
        owners_count[o] += 1
    npm = max(owners_count, key=owners_count.get)
    w = batch([("eth_call", [{"to": POOL, "data": "0x3850c7bd"}, hex(HEAD)]), ("eth_call", [{"to": POOL, "data": "0x1a686502"}, hex(HEAD)])])
    sq = int(w[0][2:66], 16)
    tick = s(int(w[0][66:130], 16), 256)
    price = 1e12 / ((sq / 2 ** 96) ** 2)  # USDG per NVDA (token0 USDG 6 dec, token1 NVDA 18 dec)
    res = batch([("eth_call", [{"to": POOL, "data": "0x514ea4bf" + key(o, tl, tu)[2:]}, hex(HEAD)]) for o, tl, tu in keys])
    live = {}
    for k, h in zip(keys, res):
        L = int(h[2:66], 16)
        if L > 0:
            live[k] = L
    # rebuild in-range liquidity from the live keys and compare with pool.liquidity()
    inrange = sum(L for (o, tl, tu), L in live.items() if tl <= tick < tu)
    pool_L = int(w[1], 16)
    above = {k: L for k, L in live.items() if k[2] <= tick}
    below = {k: L for k, L in live.items() if k[1] > tick}

    # NFT split of the NPM keys, using tokenIds listed by the replay, each read directly
    rep = list(csv.DictReader(open(HERE.parent / "results/03-stranded-NVDA.csv")))
    toks = [int(x["position"].split(":")[1]) for x in rep if x["position"].startswith("nft:")]
    pos = batch([("eth_call", [{"to": npm, "data": "0x99fbab88" + hex(t)[2:].rjust(64, "0")}, hex(HEAD)]) for t in toks])
    own = batch([("eth_call", [{"to": npm, "data": "0x6352211e" + hex(t)[2:].rjust(64, "0")}, hex(HEAD)]) for t in toks])
    nfts = []
    bad = []
    for t, p, o in zip(toks, pos, own):
        wd = [int(p[2 + 64 * i:66 + 64 * i], 16) for i in range(12)]
        t0, t1, fee, tl, tu, L = "0x%040x" % wd[2], "0x%040x" % wd[3], wd[4], s(wd[5], 256), s(wd[6], 256), wd[7]
        if (t0, t1, fee) != (USDG, NVDA, 500) or L == 0:
            bad.append(t)
            continue
        nfts.append({"tokenId": t, "owner": "0x" + o[-40:], "tl": tl, "tu": tu, "L": L})
    npm_above = {(tl, tu): L for (o, tl, tu), L in above.items() if o == npm}
    sums = defaultdict(int)
    for n in nfts:
        if n["tu"] <= tick:
            sums[(n["tl"], n["tu"])] += n["L"]
    key_mismatch = [k for k in npm_above if sums.get(k, 0) != npm_above[k]]
    extra = [k for k in sums if k not in npm_above]

    # NFT-level positions: direct owners plus NFTs
    positions = [{"id": f"pool:{o}:{tl}:{tu}", "owner": o, "tl": tl, "tu": tu, "L": L} for (o, tl, tu), L in above.items() if o != npm]
    positions += [{"id": f"nft:{n['tokenId']}", **n} for n in nfts if n["tu"] <= tick]
    for p_ in positions:
        p_["nvda"] = amount1(p_["L"], p_["tl"], p_["tu"]) / 1e18
        p_["usd"] = p_["nvda"] * price
        p_["near"] = tick - p_["tu"]
        p_["width"] = p_["tu"] - p_["tl"]
        p_["strikeUSD"] = 1e12 / 1.0001 ** p_["tu"]
        p_["fits"] = p_["near"] >= 50 and p_["width"] >= 490
    fit = [p_ for p_ in positions if p_["fits"]]
    near_pct = sorted(p_["strikeUSD"] / price - 1 for p_ in positions)
    within3 = [p_ for p_ in fit if p_["strikeUSD"] / price - 1 <= 0.03]
    out = {
        "head": HEAD, "headTick": tick, "headPriceUSDG": price, "mintLogs": len(ms), "keysEverMinted": len(keys),
        "npmAddressInferred": npm, "liveKeys": len(live), "poolLiquidity": str(pool_L), "rebuiltInRangeLiquidity": str(inrange),
        "liquidityCheck": inrange == pool_L,
        "liveKeysAbove": len(above), "liveKeysBelowPriceAllUSDG": len(below),
        "npmKeysAbove": len(npm_above), "npmKeySumMismatches": len(key_mismatch), "nftsOutsideLiveNpmKeys": len(extra),
        "csvNftsNotLiveOrWrongPool": bad,
        "abovePositions": len(positions), "aboveOwners": len({p_["owner"] for p_ in positions}),
        "aboveNVDA": sum(p_["nvda"] for p_ in positions), "aboveUSD": sum(p_["usd"] for p_ in positions),
        "medianNearDistancePct": 100 * near_pct[len(near_pct) // 2] if near_pct else None,
        "fitPositions": len(fit), "fitOwners": len({p_["owner"] for p_ in fit}),
        "fitNVDA": sum(p_["nvda"] for p_ in fit), "fitUSD": sum(p_["usd"] for p_ in fit),
        "fitPremiumUSDPerDay": sum(0.0021 * p_["strikeUSD"] * p_["nvda"] for p_ in fit),
        "fitWithin3pct": {"positions": len(within3), "usd": sum(p_["usd"] for p_ in within3),
                          "premiumUSDPerDay": sum(0.0021 * p_["strikeUSD"] * p_["nvda"] for p_ in within3)},
        "csvRows": len(rep), "csvIdsMatch": sorted(x["position"] for x in rep if x["position"].startswith("nft:")) == sorted(p_["id"] for p_ in positions if p_["id"].startswith("nft:")),
        "rpcCalls": r.n,
    }
    (HERE / "supply-check.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
