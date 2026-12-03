#!/usr/bin/env python3
"""Cross-check this folder's ANT swap path with the independent fetch of research/stock-replay (no RPC).

  python3 research/stock-floor-ant/crosscheck.py research/stock-floor-ant/evidence/path-crosscheck.json

Compares, per day, the Swap events this folder fetched (cache/swaps-<day>.json) with research/stock-replay's
cache/swaps-ANT.json.gz over the same blocks: count, every (block, logIndex, tick, sqrtPriceX96), and therefore the
entrySwap and capSwap marks. Both caches are gitignored; run path.py and research/stock-replay/01_fetch.py first.
"""
import gzip
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def main(out):
    ref = json.load(gzip.open(ROOT / "research/stock-replay/cache/swaps-ANT.json.gz", "rt"))
    rows = ref  # [block, logIndex, tick, sqrtPriceX96, timestamp]
    res = {}
    for f in sorted((HERE / "cache").glob("swaps-*.json")):
        day = f.stem[len("swaps-"):]
        b = json.loads((HERE / "cache" / f"boundaries-{day}.json").read_text())
        mine = [(r[0], r[1], r[3], int(r[2])) for r in json.loads(f.read_text())]
        lo, hi = b["opening"] + 1, b["decision"]
        theirs = [(r[0], r[1], r[2], int(r[3])) for r in rows if lo <= r[0] <= hi]
        res[day] = dict(blocks=[lo, hi], here=len(mine), stockReplay=len(theirs), identical=mine == theirs,
                        stockReplayCoversDay=bool(theirs) and theirs[-1][0] >= hi - 20000)
    Path(out).write_text(json.dumps(res, indent=2) + "\n")
    print(json.dumps(res, indent=2))
    return 0 if all(v["identical"] for v in res.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
