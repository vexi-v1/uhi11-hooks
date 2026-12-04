"""Collect the ordinary weekly bid's swap crossings and exit gas from the existing canonical v4 history."""

import argparse
import json
import os
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
LATE = HERE.parent
RESEARCH = LATE.parents[3]
NATIVE = runpy.run_path(str(LATE / "study.py"))
V4 = NATIVE["HIST"]["V"]
SQRT = NATIVE["HIST"]["N"]["sqrt_tick"]
LOAD = NATIVE["load"]


def weeks():
    base, delta = LOAD(NATIVE["PRIMARY"]), LOAD(LATE / "observations.json.gz")
    assert delta["sourceSHA256"] == NATIVE["inputs"]()
    result = []
    for old, edit in zip(base["weeks"], delta["changes"], strict=True):
        assert old["date"] == edit["date"]
        result.append({k: v for k, v in old.items() if k not in edit["remove"]} | edit["replace"])
    return base["digests"], result


def capture(chain):
    spans, terms = weeks()
    assert int(chain.rpc("eth_chainId", []), 16) == 1
    events = {}
    for span in spans:
        logs, digest = V4["gather"](chain, [span["first"] - 1, span["last"]])
        assert digest == span["sha256"] and events.keys().isdisjoint(logs)
        events.update(logs)
    assert all(topic != V4["DONATE"] for group in events.values() for topic, _ in group)
    swaps = {h: [data for topic, data in rows if topic == V4["SWAP"]] for h, rows in sorted(events.items())}
    assert sum(map(len, swaps.values())) == 31346
    selector = "0xc815641c" + V4["POOL"][2:]

    def state(height):
        ts, block_hash = chain.block(height)
        pin = {"blockHash": block_hash, "requireCanonical": True}
        data = chain.rpc("eth_call", [{"to": V4["STATE"], "data": selector}, pin])
        p, _, _, fee = V4["WORDS"](data)
        assert fee == 500
        return dict(block=height, hash=block_hash, timestamp=ts, sqrt=str(p))

    rows = []
    for w in terms:
        fund, end = w["funding"]["block"], w["close"]["block"]
        a, b = map(SQRT, (w["tickRange"][1], w["tickRange"][1] + 10))
        start = state(fund)
        spot = int(start["sqrt"])
        assert spot <= a and start["hash"] == w["funding"]["hash"] and start["sqrt"] == w["fundGas"]["sqrt"]
        touches, ends = [], []
        inside = False
        for h, swaps_here in swaps.items():
            if not fund < h <= end or not swaps_here:
                continue
            for ev in swaps_here:
                new = ev[2]
                left, right = (max(a, min(b, p)) for p in (spot, new))
                if left != right:
                    c = int(right > left)
                    raw = ev[c]
                    gross = (2**256 - raw) if raw >= 2**255 else -raw
                    assert gross > 0 and ev[5] in (500, 625)
                    touches.append([h, str(spot), str(new), str(gross), ev[5]])
                spot = new
            if inside or spot > a:
                ends.append([h, str(spot)])
            inside = spot > a
        assert spot == int(w["close"]["sqrt"]) == int(state(end)["sqrt"])
        first = next((h for h, p in ends if int(p) >= b), None)
        removal = min(end, first + 1) if first is not None else end
        exit_point = state(removal)
        fee = chain.rpc("eth_feeHistory", ["0x1", hex(removal), [50]])
        assert int(fee["oldestBlock"], 16) == removal
        exit_point.update(base=int(fee["baseFeePerGas"][0], 16), tip=int(fee["reward"][0][0], 16))
        # Additional fixed-input diagnostic. Before the first touch this one-sided lot is
        # inactive. Count every gross WETH input across the entire pool through writer release,
        # giving the ordinary bid even the input from earlier swaps in the first touched block.
        delivery_inputs = None
        if w["signal"]:
            first_touch = touches[0][0]
            release = w["exit"]["block"]
            delivery_inputs = [
                [h, str(2**256 - ev[1])]
                for h, per_block in swaps.items()
                if first_touch <= h <= release
                for ev in per_block
                if ev[1] >= 2**255
            ]
        rows.append(
            dict(
                date=w["date"],
                funding=start,
                blockEnds=[r for r in ends if r[0] <= removal],
                crossings=[r for r in touches if r[0] <= removal],
                removal=exit_point,
                allWETHInputsToWriterExercise=delivery_inputs,
            )
        )
    return dict(pool=V4["POOL"], digestSpans=spans, sourceSwaps=sum(map(len, swaps.values())), weeks=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument(
        "--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
    )
    a = parser.parse_args()
    print(json.dumps(capture(V4["Chain"](a.rpc, a.cache)), indent=2))
