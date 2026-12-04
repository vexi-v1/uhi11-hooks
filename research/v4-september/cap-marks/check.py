"""Compare registered cap marks with public swap observations and five direct archived asks."""

import argparse
import gzip
import json
from fractions import Fraction as F
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parents[1]
V4 = runpy.run_path(str(RESEARCH / "v4-term-replay/replay.py"))
QUOTES = runpy.run_path(str(RESEARCH / "rangecall-procurement-risk/capture.py"))
LP = runpy.run_path(str(RESEARCH / "rangecall-distance/replay.py"))
LOT = 750 * 10**15
TIERS = ("100", "500", "3000", "10000")
# keccak256("Swap(address,address,int256,int256,uint160,uint128,int24)")
V3_SWAP = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"


def read(path):
    with gzip.open(path, "rt") if path.suffix == ".gz" else path.open() as stream:
        return json.load(stream)


def mark(root):
    return F(10**12 * 2**192, root**2)


def signed(value):
    return value - 2**256 if value >= 2**255 else value


def raw_event(event):
    words = V4["WORDS"](event["data"])
    return dict(
        height=int(event["blockNumber"], 16),
        hash=event["blockHash"],
        logIndex=int(event["logIndex"], 16),
        transaction=event["transactionHash"],
        sqrt=words[2],
        liquidity=words[3],
        tick=signed(words[4]),
        tokens=[signed(x) for x in words[:2]],
    )


def acquire(chain, cache):
    assert int(chain.rpc("eth_chainId", []), 16) == 1
    original = read(HERE.parent / "writer.json.gz")["days"]
    selected = [d for d in original if d["outcome"] == "latch"]
    assert len(selected) == 5
    tiers = read(RESEARCH / "rangecall-fork/v3/quotes.json")["tiers"]
    addresses = {t: tiers[t]["address"] for t in TIERS}
    pool_to_tier = {p.lower(): t for t, p in addresses.items()}
    results = []
    for row in selected:
        event = row["matched"]
        h = event["block"]
        assert chain.block(h) == (event["timestamp"], event["hash"])
        logs = chain.rpc(
            "eth_getLogs",
            [
                {
                    "fromBlock": hex(h - 256),
                    "toBlock": hex(h + 256),
                    "address": V4["MANAGER"],
                    "topics": [V4["SWAP"], V4["POOL"]],
                }
            ],
        )
        assert all(
            not l["removed"]
            and l["address"].lower() == V4["MANAGER"]
            and l["topics"][:2] == [V4["SWAP"], V4["POOL"]]
            for l in logs
        )
        swaps = sorted(map(raw_event, logs), key=lambda x: (x["height"], x["logIndex"]))
        at = next(
            i for i, s in enumerate(swaps) if (s["height"], s["logIndex"]) == (h, event["logIndex"])
        )
        crossing = swaps[at]
        assert (crossing["transaction"], crossing["hash"], crossing["sqrt"], crossing["tick"]) == (
            event["transactionHash"],
            event["hash"],
            event["sqrt"],
            event["tick"],
        )
        far, near = row["ticks"]
        assert crossing["tick"] < far
        before = swaps[at - 1] if at else None
        after = swaps[at + 1] if at + 1 < len(swaps) else None
        recovered = next((x for x in swaps[at + 1 :] if x["tick"] >= far), None)
        for item in (before, crossing, after, recovered):
            if item:
                stamp, block_hash = chain.block(item["height"])
                assert block_hash == item["hash"]
                item.update(timestamp=stamp)
        v3logs = chain.rpc(
            "eth_getLogs",
            [{"blockHash": event["hash"], "address": list(addresses.values()), "topics": [V3_SWAP]}],
        )
        assert all(
            not l["removed"]
            and l["blockHash"] == event["hash"]
            and l["topics"][0] == V3_SWAP
            and l["address"].lower() in pool_to_tier
            for l in v3logs
        )
        v3_swaps = {t: [] for t in TIERS}
        for log in sorted(v3logs, key=lambda x: int(x["logIndex"], 16)):
            e = raw_event(log)
            v3_swaps[pool_to_tier[log["address"].lower()]].append(
                {k: e[k] for k in ("logIndex", "sqrt", "tick")}
            )
        blocks = {}
        for k, n in (("parent", h - 1), ("event", h), ("next", h + 1)):
            ts, bhash = chain.block(n)
            ref = {"blockHash": bhash, "requireCanonical": True}

            def slot(addr, data):
                w = V4["WORDS"](chain.rpc("eth_call", [{"to": addr, "data": data}, ref]))
                return [w[0], signed(w[1])]

            pools = {f"v3-{t}": slot(addr, "0x3850c7bd") for t, addr in addresses.items()}
            pools["v4-500"] = slot(V4["STATE"], "0xc815641c" + V4["POOL"][2:])
            anchor = dict(block=n, hash=bhash, timestamp=ts, sqrt=pools["v4-500"][0])
            path = cache / f"ask-{bhash}.json"
            if path.exists():
                sample = read(path)
            else:
                sample = QUOTES["capture"](
                    chain.url, row["date"], anchor, [("buy", "quoteExactOutputSingle", LOT)], addresses
                )
                path.write_text(json.dumps(sample))
            assert (sample["date"], sample["hash"], sample["block"], sample["timestamp"]) == (
                row["date"],
                bhash,
                n,
                ts,
            )
            book = sample["orders"]["buy"]
            assert (
                book["amount"] == LOT
                and book["method"] == "quoteExactOutputSingle"
                and set(book["venues"]) == set(pools)
            )
            blocks[k] = dict(block=n, hash=bhash, timestamp=ts, slots=pools, askUSDC6=book["venues"])
        last_v4 = blocks["parent"]["slots"]["v4-500"]
        for key in ("event", "next"):
            block = blocks[key]
            for swap in swaps:
                if swap["height"] == block["block"]:
                    assert swap["hash"] == block["hash"]
                    last_v4 = [swap["sqrt"], swap["tick"]]
            assert last_v4 == block["slots"]["v4-500"]
        results.append(
            dict(
                date=row["date"],
                crossing=crossing,
                previous=before,
                nextSwap=after,
                recovered=recovered,
                v3SwapsInEventBlock=v3_swaps,
                blocks=blocks,
            )
        )
        print(row["date"], "archive comparisons captured", flush=True)
    return dict(chainId=1, canonicalV3Pools=addresses, poolId=V4["POOL"], days=results)


def verify(observations):
    holdings = {
        r["date"]: r for r in read(HERE.parent / "writer.json.gz")["days"] if r["outcome"] == "latch"
    }
    assert observations["chainId"] == 1 and observations["poolId"] == V4["POOL"]
    assert [r["date"] for r in observations["days"]] == list(holdings)
    results = []

    def num(f):
        return f"{float(f):.8f}"

    for d in observations["days"]:
        lot = holdings[d["date"]]
        far, near = lot["ticks"]
        lo, hi = (LP["BASELINE"]["bounds"](t)[1] for t in (far, near))
        threshold = mark(lo)
        event = d["crossing"]
        known = lot["matched"]
        assert (event["height"], event["logIndex"], event["transaction"], event["hash"]) == (
            known["block"],
            known["logIndex"],
            known["transactionHash"],
            known["hash"],
        )
        blocks = d["blocks"]
        assert [blocks[k]["block"] for k in ("parent", "event", "next")] == [
            event["height"] + n for n in (-1, 0, 1)
        ]
        assert (
            event["tick"] < far
            and event["sqrt"] == lot["matched"]["sqrt"]
            and blocks["event"]["hash"] == event["hash"]
        )
        at_trigger = {}
        for t in TIERS:
            key = "v3-" + t
            loc = blocks["parent"]["slots"][key]
            last_before = loc
            for step in d["v3SwapsInEventBlock"][t]:
                loc = [step["sqrt"], step["tick"]]
                if step["logIndex"] < event["logIndex"]:
                    last_before = loc
            assert loc == blocks["event"]["slots"][key]
            at_trigger[t] = last_before[0]
        counts = sum(mark(r) >= threshold for r in at_trigger.values())
        boundaries = {}
        for phase, b in blocks.items():
            valid = {
                name: F(quote * 10**18, LOT * 10**6)
                for name, quote in b["askUSDC6"].items()
                if isinstance(quote, int)
            }
            v3 = [n for n in valid if n.startswith("v3")]
            winner = min(v3, key=valid.get) if v3 else None
            boundaries[phase] = {
                "v4Mid": num(mark(b["slots"]["v4-500"][0])),
                "v3Best": winner,
                "v3BestAsk": num(valid[winner]) if winner else None,
                "v3BestAtOrAboveCap": valid[winner] >= threshold if winner else None,
                "v4Ask": num(valid["v4-500"]) if "v4-500" in valid else None,
            }
        before = d["previous"]
        base_end, q_end = LP["principal"](lot["liquidity"], lo, hi, event["sqrt"])
        assert (q_end, base_end + lot["idleWETHWei"]) == (lot["principalUSDC6"], lot["principalWETHWei"])
        change = None
        if before:
            base_pre, q_pre = LP["principal"](lot["liquidity"], lo, hi, before["sqrt"])
            change = {"USDC6": q_end - q_pre, "WETHWei": base_end - base_pre}
        delta = event["tokens"]
        assert event["tokens"][0] < 0 and event["tokens"][1] >= 0
        ret = d["recovered"]
        results.append(
            dict(
                date=d["date"],
                capUSDCperWETH=num(threshold),
                eventPoolMark=num(mark(event["sqrt"])),
                beforePoolMark=num(mark(before["sqrt"])) if before else None,
                nextSwapPoolMark=num(mark(d["nextSwap"]["sqrt"])) if d["nextSwap"] else None,
                v3MidAtTrigger={t: num(mark(root)) for t, root in at_trigger.items()},
                v3AtOrAboveCap=counts,
                label="broad" if counts >= 3 else "mixed" if counts else "unconfirmed on four v3 pools",
                blocks=boundaries,
                returnBlocks=ret["height"] - event["height"] if ret else None,
                returnSeconds=ret["timestamp"] - event["timestamp"] if ret else None,
                recoveryInSameTransaction=ret["transaction"] == event["transaction"] if ret else None,
                observedQuoteInUSDC6=-delta[0],
                observedBaseOutWei=delta[1],
                eventAverageUSDCperWETH=num(F(-delta[0] * 10**12, delta[1])) if delta[1] else None,
                ordinaryLotChange=change,
            )
        )
    return results


def corroborate(chain, observations):
    addresses = observations["canonicalV3Pools"]
    for d in observations["days"]:
        trigger = d["crossing"]
        assert chain.block(trigger["height"]) == (trigger["timestamp"], trigger["hash"])

        def logs(address, topics):
            return chain.rpc(
                "eth_getLogs", [{"blockHash": trigger["hash"], "address": address, "topics": topics}]
            )

        event = next(
            raw_event(l)
            for l in logs(V4["MANAGER"], [V4["SWAP"], V4["POOL"]])
            if int(l["logIndex"], 16) == trigger["logIndex"]
        )
        assert all(value == trigger[key] for key, value in event.items())
        swaps = logs(list(addresses.values()), [V3_SWAP])
        for tier, address in addresses.items():
            seen = sorted(
                (raw_event(l) for l in swaps if l["address"].lower() == address.lower()),
                key=lambda e: e["logIndex"],
            )
            assert [{k: e[k] for k in ("logIndex", "sqrt", "tick")} for e in seen] == d[
                "v3SwapsInEventBlock"
            ][tier]
    print("Verified five cap events and the contemporaneous v3 swap marks.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--capture", type=Path)
    p.add_argument("--cache", type=Path)
    p.add_argument("--corroborate", action="store_true")
    p.add_argument("--rpc", default="https://gateway.tenderly.co/public/mainnet")
    a = p.parse_args()
    if a.capture:
        if not a.cache or a.capture.exists():
            p.error("choose a new output path and give --cache")
        c = V4["Chain"](a.rpc, a.cache)
        data = acquire(c, a.cache)
        verify(data)
        a.capture.write_bytes(gzip.compress(json.dumps(data, separators=(",", ":")).encode(), mtime=0))
    elif a.corroborate:
        if not a.cache:
            p.error("--corroborate requires a separate header/log cache")
        corroborate(V4["Chain"](a.rpc, a.cache), read(HERE / "observations.json.gz"))
    else:
        print(json.dumps(verify(read(HERE / "observations.json.gz")), indent=2))
