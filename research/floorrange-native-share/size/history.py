"""Pin the running minimum of live v4 position units until each selected native lot exits."""

import argparse
import json
import os
import runpy
from pathlib import Path

HERE = Path(__file__).resolve().parent
CAP = runpy.run_path(str(HERE.parent / "capture.py"))
C = CAP["C"]


def collect(chain):
    census = C["read"](HERE.parents[1] / "floorrange-existing-ranges/results.json")
    obs = C["read"](HERE.parent / "observations.json")
    end = C["read"](HERE.parents[1] / "rangecall-existing-ranges/results.json")["history"]["lastBlock"]
    histories, digest = C["pool_history"](chain, end)
    assert digest["fullHistorySha256"] == census["historySha256"]
    dates = {}
    for d, o in zip(census["days"], obs, strict=True):
        ordered = sorted(d["terms"], key=lambda t: (-t["valueUsdcAtoms"], t["ticks"]))
        if not ordered or not o["selected"]:
            assert not ordered or ordered[0]["valueUsdcAtoms"] < 500 * 10**6
            continue
        t = ordered[0]
        (position,) = t["positions"]
        assert t["ticks"] == o["selected"]["range"] and position == o["selected"]["position"]
        desc = census["positions"][position]
        history = histories[desc["owner"], *t["ticks"], desc["salt"]]
        start, stop = d["lastBeforeFunding"], o["closingMark"][0]
        minimum = next(e[3] for e in reversed(history) if e[0] <= start)
        drops = []
        for height, index, _, units, tx in history:
            if start < height <= stop and units < minimum:
                drops.append([height, index, str(units), tx])
                minimum = units
        dates[d["date"]] = {
            "position": position,
            "unitsAtFundingParent": str(next(e[3] for e in reversed(history) if e[0] <= start)),
            "newMinimaThroughExit": drops,
        }
    return {
        "historySha256": digest["fullHistorySha256"],
        "modifications": digest["modificationCount"],
        "dates": dates,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument(
        "--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
    )
    a = p.parse_args()
    print(json.dumps(collect(CAP["V"]["Chain"](a.rpc, a.cache)), indent=2))
