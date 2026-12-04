#!/usr/bin/env python3
"""Verifier: recount the ETH pool-selection volumes from the builder's raw log cache with an independent decoder,
and (with CHAINSTACK_RPC_1 in the environment) sample one day of the native-ETH/USDC v4 0.05% pool, which the
preregistered rule excludes, to size that exclusion.

Window: block > startBlock and <= endBlock of results/eth-provenance.json. Deduplicates by (block, logIndex).
Usage (repo root): python3 research/floor-curator/check/volume.py -> check/out/volume.json
"""
import glob
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FC = HERE.parent
sys.path.insert(0, str(HERE))


def s256(h):
    v = int(h, 16)
    return v - (1 << 256) if v >> 255 else v


def main():
    prov = json.loads((FC / "results/eth-provenance.json").read_text())
    a, b = prov["startBlock"], prov["endBlock"]
    res = {}
    for pre, slot in (("swaps-v3-88e6a0c2", 0), ("swaps-v3-e0554a47", 0), ("swaps-v3-8ad599c3", 0), ("swaps-v3-7bea3986", 0), ("swaps-v4-4f88f7c9", 0)):
        seen, vol, n = set(), 0, 0
        for f in sorted(glob.glob(str(FC / f"cache/onchain/1/{pre}-*.ndjson"))):
            with open(f) as fh:
                for line in fh:
                    l = json.loads(line)
                    bn = l["blockNumber"] if isinstance(l["blockNumber"], int) else int(l["blockNumber"], 16)
                    li = l["logIndex"] if isinstance(l["logIndex"], int) else int(l["logIndex"], 16)
                    if not (a < bn <= b) or (bn, li) in seen:
                        continue
                    seen.add((bn, li))
                    d = l["data"]
                    if pre.startswith("swaps-v4"):
                        amt0 = int(d[2:66], 16)
                        amt0 = amt0 - (1 << 256) if amt0 >> 255 else amt0  # int128 sign-extended in the ABI word
                    else:
                        amt0 = s256(d[2:66])
                    vol += abs(amt0)
                    n += 1
        res[pre] = {"swaps": n, "usdc": vol / 1e6}
        print(pre, res[pre], flush=True)
    if os.environ.get("CHAINSTACK_RPC_1"):
        import chain as C
        days = json.loads((FC / "cache/eth/days-ETH.json").read_text())
        d = days["2026-11-15"]
        x, y = d["opening"] + 1, d["nextOpening"]
        PM = "0x000000000004444c5dc75cb358380d2e3de08a90"
        T4 = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"
        native = "0x21c67e77068de97969ba93d4aab21826d33ca12bb9f565d8496e8fda8a82ca27"  # ETH/USDC 0.05% v4, no hook
        lg, z = [], x
        while z <= y:
            w = min(y, z + 999)
            lg += C.rpc(1, "eth_getLogs", [{"address": PM, "topics": [T4, native], "fromBlock": hex(z), "toBlock": hex(w)}])
            z = w + 1
        # v4 Swap data: amount0 (int128), amount1 (int128), ... currency0 = native ETH, currency1 = USDC
        vol = sum(abs(s256(l["data"][66:130])) for l in lg) / 1e6
        res["v4 native ETH/USDC 0.05% (excluded by rule), 2026-11-15"] = {"swaps": len(lg), "usdc": vol}
        print("v4 native sample day", len(lg), vol)
    (HERE / "out/volume.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
