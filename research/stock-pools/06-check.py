#!/usr/bin/env python3
"""Step 6: independent re-count of the 7-day volume of the top USDG-quoted pools, on a different endpoint.

Bar fixed before running: for each checked pool the swap count must be equal and the USDG volume must agree to
within $1 (both sum the same events; any difference means a missed or duplicated window in 02-swaps.py).
Endpoint: keyless public Robinhood RPC (not Chainstack), raw logs (not per-window aggregates), windows of 200,000
blocks split on the 10,000-log cap, exact 7-day boundary pin.block7d .. pin.head (same as 02).
Writes results/06-check.json.
"""
import sys

from common import *  # noqa: F401,F403

N = int(sys.argv[1]) if len(sys.argv) > 1 else 2


def main():
    pub = public_rpc_4663()
    V = read_json(RESULTS / "02-volume.json")
    lo, hi = V["pin"]["block7d"], V["pin"]["head"]
    rows = [r for r in V["rows"] if r["quote"] == USDG]
    pick = [r for r in rows if r["venue"] == "uniswap-v3"][:N] + [r for r in rows if r["venue"] == "uniswap-v4"][:N]
    out = []
    for r in pick:
        key = r.get("pool") or r["poolId"]
        if r["venue"] == "uniswap-v3":
            logs = get_logs(pub, f"check-v3-{key[2:12]}-{lo}-{hi}", key, [T_V3_SWAP], lo, hi, window=200_000, workers=2, progress=False)
            c0 = r["token0"]
        else:
            logs = get_logs(pub, f"check-v4-{key[2:12]}-{lo}-{hi}", PM, [T_V4_SWAP, key], lo, hi, window=200_000, workers=2, progress=False)
            c0 = r["currency0"]
        i = 0 if c0 == USDG else 1
        vol = sum(abs(sint(words(l["d"])[i])) for l in logs) / 1e6
        ok = len(logs) == r["swaps7d"] and abs(vol - r["volume7dUsd"]) <= 1.0
        out.append({"symbol": r["symbol"], "venue": r["venue"], "pool": key, "swaps7dPublic": len(logs),
                    "swaps7dChainstack": r["swaps7d"], "volume7dUsdPublic": round(vol, 2),
                    "volume7dUsdChainstack": r["volume7dUsd"], "pass": ok})
        print(out[-1])
    write_json(RESULTS / "06-check.json", {"bar": __doc__.split("Bar fixed before running:")[1].split("Endpoint:")[0].strip(),
                                           "range": [lo, hi], "rows": out, "allPass": all(x["pass"] for x in out),
                                           "publicRpcRequests": pub.n})


if __name__ == "__main__":
    sys.exit(main())
