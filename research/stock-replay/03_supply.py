#!/usr/bin/env python3
"""Step 3 (supply side): open LP positions that sit entirely in stock above the price, at a head pinned at run time.

Pools: ANT/USDG v3 0.05% (highest 30-day volume v3 stock pool) and NVDA/USDG v3 0.05% (recompute of the 2026-11-17
'425 of 660 owners' finding). Both have the stock as token1, so a position is all stock when the current tick >=
tickUpper. Positions are rebuilt from every Mint/Burn since pool creation; position-manager (NFT) positions are split
per tokenId by matching each pool Mint/Burn to the NPM IncreaseLiquidity/DecreaseLiquidity log of the same
transaction (equal liquidity required), and owners are ownerOf(tokenId) at the head. Check: rebuilt in-range liquidity
must equal pool.liquidity() at the head. NVDA logs before block 116,875,115 are read from the 2026-11-17 evidence cache
(read only); everything after is fetched from CHAINSTACK_RPC_4663.
Output: results/03-supply.json, results/03-stranded-<symbol>.csv.
"""
import csv
import json
import math
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import sr_common as S
from keccak import keccak256

C = S.C
NPM = "0x73991a25c818bf1f1128deaab1492d45638de0d3"
T_MINT = "0x7a53080ba414158be7ec69b987b5fb7d07dee101fe85488f0853ae16239d0bde"
T_BURN = "0x0c396cd989a39f4459b5fa1aed6a9a8dcdbc45908acfd67e028cd568da98982c"
T_INC = "0x3067048beee31b25b2f1681f88dac838c8bba36af25bfb2b7cf7473a5847e35f"
T_DEC = "0x26f6a048ee9138f2c0ce266f322cb99228e8d619ae2bff30c67f8dcf9d2377b4"
OLD = "prior-evidence/uhi11-liquidity-20261118/onchain-lp/cache/onchain/4663/pool-liq-events.ndjson"
OLD_END = 116875114
POOLS = {"ANT": ("0x75ae79fd767a7cc410ab4eed13f8d3498e878d6a", 116710132),
         "NVDA": ("0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3", 15511376)}
Q96 = 2 ** 96
RESERVE_BPS = 20
LATE_BID_FACTOR = 1.05  # 01:59 bid on the 4x Dutch curve: 4 - 3 x 3540/3600


def slim(l):
    bn = l["blockNumber"]
    li = l["logIndex"]
    return {"a": l["address"].lower(), "t": l["topics"], "d": l["data"],
            "b": bn if isinstance(bn, int) else int(bn, 16), "i": li if isinstance(li, int) else int(li, 16),
            "h": l["transactionHash"]}


def main():
    r = S.rpc()
    head = int(r.call("eth_blockNumber", []), 16) - 20
    head_ts = int(r.call("eth_getBlockByNumber", [hex(head), False])["timestamp"], 16)
    addrs = [p for p, _ in POOLS.values()]
    lo = POOLS["ANT"][1]  # NVDA logs before this block come from the 2026-11-17 cache (it covers up to OLD_END)
    logs = C.get_logs(r, f"liq-{lo}", addrs, [[T_MINT, T_BURN]], lo, head, workers=12)
    old = []
    with open(OLD) as f:
        for line in f:
            if line.strip():
                l = json.loads(line)
                if l["topics"][0] in (T_MINT, T_BURN) and l["blockNumber"] < lo:
                    old.append(slim(l))
    events = {k: [] for k in POOLS}
    seen = set()
    for l in old + [slim(x) if "blockNumber" in x else x for x in logs]:
        key = (l["b"], l["i"])
        if key in seen:
            continue
        seen.add(key)
        for sym, (pool, _) in POOLS.items():
            if l["a"] == pool:
                events[sym].append(l)
    out = {"head": head, "headUtc": S.C.time.strftime("%Y-%m-%dT%H:%M:%SZ", S.C.time.gmtime(head_ts)), "pools": {}}
    for sym, (pool, created) in POOLS.items():
        ev = sorted(events[sym], key=lambda l: (l["b"], l["i"]))
        # direct positions keyed by (owner, tl, tu); NPM positions keyed later by tokenId
        pos = defaultdict(int)
        npm_tx = defaultdict(list)
        for l in ev:
            owner = "0x" + l["t"][1][-40:]
            tl, tu = S.s32(l["t"][2]), S.s32(l["t"][3])
            w = C.words(l["d"])
            amt = int(w[1], 16) if l["t"][0] == T_MINT else int(w[0], 16)
            sign = 1 if l["t"][0] == T_MINT else -1
            pos[(owner, tl, tu)] += sign * amt
            if owner == NPM:
                npm_tx[l["h"]].append((l["b"], l["i"], tl, tu, sign * amt))
        npm_live_keys = {(tl, tu) for (o, tl, tu), L in pos.items() if o == NPM and L > 0}
        # NPM logs only for transactions that touched a live NPM key
        need_blocks = sorted({b for h, xs in npm_tx.items() for b, i, tl, tu, a in xs if (tl, tu) in npm_live_keys})
        cache_f = S.CACHE / f"npm-logs-{sym}.json.gz"
        npm_logs = S.read_json(cache_f) if cache_f.exists() else {}
        todo = [b for b in need_blocks if str(b) not in npm_logs]

        def fetch(b):
            x = r.call("eth_getLogs", [{"address": NPM, "topics": [[T_INC, T_DEC]], "fromBlock": hex(b), "toBlock": hex(b)}])
            return str(b), [[l["transactionHash"], int(l["logIndex"], 16), l["topics"][0], int(l["topics"][1], 16), int(C.words(l["data"])[0], 16)] for l in x]

        with ThreadPoolExecutor(12) as ex:
            for k, v in ex.map(fetch, todo):
                npm_logs[k] = v
        S.write_json(cache_f, npm_logs, gz=True)
        by_tx = defaultdict(list)
        for b, xs in npm_logs.items():
            for h, li, topic, tid, liq in xs:
                by_tx[h].append((li, topic, tid, liq))
        token = defaultdict(int)
        token_key = {}
        unmatched = 0
        for h, xs in npm_tx.items():
            if not any((tl, tu) in npm_live_keys for _, _, tl, tu, _ in xs):
                continue
            cand = sorted(by_tx.get(h, []))
            used = set()
            for b, i, tl, tu, a in sorted(xs, key=lambda z: z[1]):
                if a == 0:
                    continue  # burn(0) poke from NPM.collect: no Increase/Decrease log, no liquidity change
                want = T_INC if a > 0 else T_DEC
                m = next((c for c in cand if c[0] > i and c[1] == want and c[3] == abs(a) and c[0] not in used), None)
                if m is None:
                    unmatched += 1
                    continue
                used.add(m[0])
                token[m[2]] += a
                token_key[m[2]] = (tl, tu)
        # Only tokens on ranges that are live at the NPM level: a multicall can touch a dead range in the same
        # transaction as a live one, and that dead range's other events were not fetched.
        live_tokens = sorted(t for t, L in token.items() if L > 0 and token_key[t] in npm_live_keys)
        owners = {}
        calls = [("eth_call", [{"to": NPM, "data": "0x6352211e" + hex(t)[2:].rjust(64, "0")}, hex(head)]) for t in live_tokens]
        for i in range(0, len(calls), 100):
            for t, res in zip(live_tokens[i:i + 100], r.batch(calls[i:i + 100])):
                if res is None:
                    try:
                        res = r.call("eth_call", calls[live_tokens.index(t)][1], tries=2)
                    except C.RpcError:
                        res = None
                owners[t] = ("0x" + res[-40:]) if res else None
        # per-key check: NFT liquidity sums equal the NPM aggregate for every live key
        agg = defaultdict(int)
        for t in live_tokens:
            agg[token_key[t]] += token[t]
        key_mismatch = sum(1 for k in npm_live_keys if agg.get(k, 0) != pos[(NPM,) + k])
        slot0 = r.call("eth_call", [{"to": pool, "data": "0x3850c7bd"}, hex(head)])
        sqrt = int(C.words(slot0)[0], 16)
        tick = S.s32(C.words(slot0)[1])
        liq = int(r.call("eth_call", [{"to": pool, "data": "0x1a686502"}, hex(head)]), 16)
        price = (Q96 / sqrt) ** 2 * 1e12  # USDG per stock (USDG 6 dec, stock 18 dec, stock is token1)
        rows = []
        for (o, tl, tu), L in pos.items():
            if L > 0 and o != NPM:
                rows.append({"position": f"direct:{o}:{tl}:{tu}", "owner": o, "tl": tl, "tu": tu, "L": L})
        for t in live_tokens:
            tl, tu = token_key[t]
            rows.append({"position": f"nft:{t}", "owner": owners[t], "tl": tl, "tu": tu, "L": token[t]})
        # Check every live pool-level key (direct owners and the NPM aggregate per range) against pool.positions(key)
        live_keys = [k for k, L in pos.items() if L > 0]

        def pkey(o, tl, tu):
            packed = bytes.fromhex(o[2:]) + (tl & 0xFFFFFF).to_bytes(3, "big") + (tu & 0xFFFFFF).to_bytes(3, "big")
            return "0x514ea4bf" + keccak256(packed).hex()

        pcalls = [("eth_call", [{"to": pool, "data": pkey(*k)}, hex(head)]) for k in live_keys]
        onchain = []
        for i in range(0, len(pcalls), 100):
            res = r.batch(pcalls[i:i + 100])
            for j, x in enumerate(res):
                if x is None:
                    x = r.call(*pcalls[i + j])
                onchain.append(int(C.words(x)[0], 16))
        key_bad = [(k, pos[k], v) for k, v in zip(live_keys, onchain) if v != pos[k]]
        # keys the rebuild thinks are closed are not checked here; their on-chain liquidity is summed via slot check below
        in_range = sum(x["L"] for x in rows if x["tl"] <= tick < x["tu"])
        res = []
        for x in rows:
            sa, sb = math.sqrt(1.0001 ** x["tl"]), math.sqrt(1.0001 ** x["tu"])
            if tick >= x["tu"]:
                side = "above"  # all stock, NVDA/ANT price range above the current price
            elif tick < x["tl"]:
                side = "below"
            else:
                side = "in"
            stock = x["L"] * (sb - sa) / 1e18 if side == "above" else None
            near_ticks = tick - x["tu"]
            width = x["tu"] - x["tl"]
            strike = 1e12 / 1.0001 ** x["tu"]
            x.update(side=side, widthTicks=width, nearDistanceTicks=near_ticks, stockAmount=stock,
                     usd=stock * price if stock is not None else None, strikeUSD=strike,
                     fitsGeometry=side == "above" and near_ticks >= 50 and width >= 490,
                     width400to600=side == "above" and 400 <= width <= 600,
                     premiumUSDPerDay=(stock * strike * RESERVE_BPS / 1e4 * LATE_BID_FACTOR) if side == "above" else None)
            res.append(x)
        above = [x for x in res if x["side"] == "above"]
        fit = [x for x in above if x["fitsGeometry"]]
        by_owner = defaultdict(list)
        for x in res:
            by_owner[x["owner"]].append(x["side"])
        out["pools"][sym] = {
            "pool": pool, "createdBlock": created, "mintBurnLogs": len(ev), "headTick": tick,
            "headPriceUSDG": price, "poolLiquidity": str(liq), "rebuiltInRangeLiquidity": str(in_range),
            "liquidityCheck": in_range == liq,
            "positionKeyCheck": {"liveKeys": len(live_keys), "mismatches": len(key_bad),
                                 "examples": [[k[0], k[1], k[2], str(a), str(b)] for k, a, b in key_bad[:10]]}, "npmMatchUnmatched": unmatched, "npmKeyMismatches": key_mismatch,
            "npmBlocksQueried": len(need_blocks),
            "openPositions": len(res), "owners": len(by_owner),
            "positionsBySide": {s: sum(x["side"] == s for x in res) for s in ("above", "in", "below")},
            "strandedAbove": {
                "positions": len(above), "owners": len({x['owner'] for x in above}),
                "ownersAllAbove": sum(all(s == "above" for s in v) for v in by_owner.values()),
                "stockAmount": sum(x["stockAmount"] for x in above), "usd": sum(x["usd"] for x in above),
                "medianNearDistancePct": (sorted(1.0001 ** x["nearDistanceTicks"] - 1 for x in above)[len(above) // 2] * 100) if above else None,
            },
            "fitsRangeCallGeometry": {
                "rule": "near bound >= 50 ticks above the price and width >= 490 ticks",
                "positions": len(fit), "owners": len({x['owner'] for x in fit}),
                "stockAmount": sum(x["stockAmount"] for x in fit), "usd": sum(x["usd"] for x in fit),
                "premiumUSDPerDayAt20bpLateBid": sum(x["premiumUSDPerDay"] for x in fit),
                "premiumPerDayBpOfValue": (sum(x["premiumUSDPerDay"] for x in fit) / sum(x["usd"] for x in fit) * 1e4) if fit else None,
            },
            "width400to600Above": {"positions": sum(x["width400to600"] for x in res),
                                   "usd": sum(x["usd"] for x in res if x["width400to600"])},
            "premiumUSDPerDayAllAbove": sum(x["premiumUSDPerDay"] for x in above),
        }
        with open(S.RESULTS / f"03-stranded-{sym}.csv", "w", newline="") as f:
            cols = ["position", "owner", "tl", "tu", "widthTicks", "nearDistanceTicks", "stockAmount", "usd", "strikeUSD", "fitsGeometry", "premiumUSDPerDay"]
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            for x in sorted(above, key=lambda z: -(z["usd"] or 0)):
                w.writerow(x)
        print(sym, json.dumps(out["pools"][sym], indent=1, default=str), flush=True)
    out["rpcRequests"] = r.n
    S.write_json(S.RESULTS / "03-supply.json", out, indent=1)


if __name__ == "__main__":
    main()
