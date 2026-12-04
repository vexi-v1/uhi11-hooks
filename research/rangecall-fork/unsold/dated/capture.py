"""Observe role-specific Ethereum fees for the fixed 56 RangeCall listing dates."""

import argparse
import gzip
import hashlib
import json
import os
import runpy
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
V = runpy.run_path(str(ROOT / "v4-term-replay/replay.py"))
F = runpy.run_path(str(HERE.parents[1] / "fees/fees.py"))
U = runpy.run_path(str(HERE.parent / "economics.py"))
SLOT = "0xc815641c" + V["POOL"][2:]
HEADER_KEYS = ("number", "hash", "parentHash", "timestamp", "baseFeePerGas", "gasUsed")


def key(method, params):
    return hashlib.sha256(
        json.dumps([method, params], sort_keys=True).encode()
    ).hexdigest()


class Archive:
    def __init__(self, url, cache, batch_size):
        self.url = url
        self.cache = cache
        self.batch_size = batch_size
        cache.mkdir(parents=True, exist_ok=True)

    def many(self, calls):
        items = []
        answers = {}
        pending = {}
        for method, params in calls:
            k = key(method, params)
            items.append(k)
            path = self.cache / (k + ".json")
            if path.exists():
                val = json.loads(path.read_text())
                if method != "eth_getBlockByNumber" or all(
                    x in val for x in HEADER_KEYS
                ):
                    answers[k] = val
                    continue
            pending[k] = (method, params)
        pairs = list(pending.items())
        for start in range(0, len(pairs), self.batch_size):
            batch = pairs[start : start + self.batch_size]
            if self.url == "cache-only":
                raise ValueError(f"uncached archive request: {batch[0][1]}")
            packet = [
                {"jsonrpc": "2.0", "id": i, "method": m, "params": p}
                for i, (_, (m, p)) in enumerate(batch, 1)
            ]
            req = Request(
                self.url,
                data=json.dumps(packet).encode(),
                headers={"Content-Type": "application/json"},
            )
            for attempt in range(4):
                try:
                    with urlopen(req, timeout=45) as resp:
                        obs = json.load(resp)
                    break
                except HTTPError as exc:
                    if exc.code != 429 or attempt == 3:
                        raise
                    delay = max(
                        10 * (attempt + 1), int(exc.headers.get("Retry-After", "0"))
                    )
                    print(
                        f"archive HTTP 429; retrying after {delay}s",
                        file=sys.stderr,
                        flush=True,
                    )
                    time.sleep(delay)
            if not isinstance(obs, list):
                raise TypeError(f"RPC batch rejected: {obs!s:.180}")
            assert {o["id"] for o in obs} == set(range(1, len(packet) + 1)) and len(
                obs
            ) == len(packet)
            for o in obs:
                if "error" in o:
                    raise ValueError(str(o["error"])[:240])
                k, (method, params) = batch[o["id"] - 1]
                raw = o["result"]
                assert raw is not None
                if method == "eth_getBlockByNumber":
                    assert int(raw["number"], 16) == int(params[0], 16)
                    raw = {q: raw[q] for q in HEADER_KEYS}
                answers[k] = raw
                dst = self.cache / (k + ".json")
                tmp = dst.with_suffix(".part")
                tmp.write_text(json.dumps(raw, separators=(",", ":")))
                tmp.replace(dst)
            if self.batch_size > 1:
                time.sleep(0.35)
        return [answers[k] for k in items]

    def headers(self, heights):
        nums = sorted(set(heights))
        return dict(
            zip(
                nums,
                self.many([("eth_getBlockByNumber", [hex(h), False]) for h in nums]),
                strict=True,
            )
        )


def schema():
    octm = U["read"](ROOT / "v4-october/market.json.gz")
    novm = U["read"](ROOT / "rangecall-distance/market.json")
    novw = U["read"](ROOT / "rangecall-reserve/writer-buffer/observations.json.gz")[
        "days"
    ]
    octw = U["read"](ROOT / "v4-october/writer/observations.json.gz")["days"]
    result = []
    for i, (writer, published) in enumerate(
        zip([*octw, *novw], octm["days"] + novm["days"], strict=True)
    ):
        if i < 28:
            a = published["anchors"]
            opening, bid, end = (a[k] for k in ("opening", "bid", "end"))
        else:
            a = published
            opening, bid, end = (a[k] for k in ("open", "bid", "end"))
        day = writer["date"]
        midnight = (date.fromisoformat(day) - date(1970, 1, 1)).days * 86400
        assert day == published["date"]
        assert (
            opening["timestamp"]
            < midnight
            < bid["timestamp"]
            < midnight + 7200
            <= end["timestamp"]
            < midnight + 86400
        )
        result.append(
            {
                "date": day,
                "midnight": midnight,
                "open": opening["block"],
                "openHash": opening["hash"],
                "bid": bid["block"],
                "bidTime": bid["timestamp"],
                "last": end["block"],
                "lastHash": end["hash"],
                "outcome": writer["outcome"],
                "eligible": bool(writer["sold"]),
                "near": writer["ticks"][1],
                "trigger": writer["matched"]["block"]
                if writer["outcome"] in ("latch", "exercise")
                else None,
                "triggerHash": writer["matched"]["hash"]
                if writer["outcome"] in ("latch", "exercise")
                else None,
            }
        )
    return result


def observe(cache):
    states = schema()
    assert int(cache.many([("eth_chainId", [])])[0], 16) == 1
    roles = {}
    anchors = {}
    extras = {}
    # Candidate auction heights from slot cadence; bracket using actual headers even when slots were missed.
    guesses = [
        d["bid"] + (d["midnight"] + 7200 - d["bidTime"] + 11) // 12 for d in states
    ]
    while True:
        headers = cache.headers([h + j for h in guesses for j in (-1, 0)])
        nexts = []
        for h, d in zip(guesses, states):
            deadline = d["midnight"] + 7200
            a, b = (int(headers[n]["timestamp"], 16) for n in (h - 1, h))
            nexts.append(h if a < deadline <= b else h - 1 if a >= deadline else h + 1)
        if guesses == nexts:
            break
        guesses = nexts
    voids = [d for d in states if not d["eligible"]]
    assert len(voids) == 2 and all(d["outcome"] == "entered before bid" for d in voids)
    queries = [
        (
            "eth_getLogs",
            [
                {
                    "address": V["MANAGER"],
                    "topics": [V["SWAP"], V["POOL"]],
                    "fromBlock": hex(d["open"] + 1),
                    "toBlock": hex(d["bid"]),
                }
            ],
        )
        for d in voids
    ]
    for d, logs in zip(voids, cache.many(queries), strict=True):
        ordered = sorted(
            logs, key=lambda l: (int(l["blockNumber"], 16), int(l["logIndex"], 16))
        )
        assert all(
            not l["removed"]
            and l["address"].lower() == V["MANAGER"]
            and l["topics"][:2] == [V["SWAP"], V["POOL"]]
            for l in ordered
        )
        crossing = next(l for l in ordered if V["WORDS"](l["data"])[4] < d["near"])
        h = int(crossing["blockNumber"], 16)
        extras[d["date"]] = {
            "firstEntry": h,
            "hash": crossing["blockHash"],
            "tx": crossing["transactionHash"],
            "logIndex": int(crossing["logIndex"], 16),
            "tick": V["WORDS"](crossing["data"])[4],
        }
    for d, end in zip(states, guesses, strict=True):
        r = {"open": d["open"], "unsold": end}
        a = {"date": d["date"], "outcome": d["outcome"], "eligible": d["eligible"]}
        if d["eligible"]:
            r["soldExit"] = (d["trigger"] if d["trigger"] else d["last"]) + 1
        if d["date"] in extras:
            r["earlyVoidExit"] = extras[d["date"]]["firstEntry"] + 1
        roles[d["date"]] = r
        anchors[d["date"]] = a
    wanted = {h for r in roles.values() for h in r.values()}
    required = (
        wanted
        | {h - 1 for r in roles.values() for name, h in r.items() if name != "open"}
        | {d["open"] + 1 for d in states}
    )
    headers = cache.headers(required)
    for d in states:
        r = roles[d["date"]]
        midnight = d["midnight"]
        op = headers[r["open"]]
        assert op["hash"] == d["openHash"] and int(
            op["timestamp"], 16
        ) < midnight <= int(headers[r["open"] + 1]["timestamp"], 16)
        assert headers[r["open"] + 1]["parentHash"] == op["hash"]
        for name, h in r.items():
            if name == "open":
                continue
            child, parent = headers[h], headers[h - 1]
            assert child["parentHash"] == parent["hash"]
            if name == "unsold" or (name == "soldExit" and d["outcome"] == "lapse"):
                deadline = midnight + (7200 if name == "unsold" else 86400)
                assert (
                    int(parent["timestamp"], 16)
                    < deadline
                    <= int(child["timestamp"], 16)
                )
                if name == "soldExit":
                    assert parent["hash"] == d["lastHash"]
            else:
                assert parent["hash"] == (
                    extras[d["date"]]["hash"]
                    if name == "earlyVoidExit"
                    else d["triggerHash"]
                )
    nums = sorted(wanted)
    queries = []
    for h in nums:
        queries.extend(
            [
                ("eth_feeHistory", ["0x1", hex(h), [50]]),
                (
                    "eth_call",
                    [
                        {"to": V["STATE"], "data": SLOT},
                        {"blockHash": headers[h]["hash"], "requireCanonical": True},
                    ],
                ),
            ]
        )
    replies = iter(cache.many(queries))
    rates = {}
    for h in nums:
        fee, state = next(replies), V["WORDS"](next(replies))
        hdr = headers[h]
        base = int(hdr["baseFeePerGas"], 16)
        assert (
            int(fee["oldestBlock"], 16) == h
            and int(fee["baseFeePerGas"][0], 16) == base
            and len(fee["reward"]) == len(fee["reward"][0]) == 1
        )
        assert len(state) == 4 and state[0] > 0 and state[3] == 500
        parent = headers.get(h - 1)
        rates[str(h)] = {
            "hash": hdr["hash"],
            "parentHash": hdr["parentHash"],
            "timestamp": int(hdr["timestamp"], 16),
            "baseWei": base,
            "p50TipWei": int(fee["reward"][0][0], 16),
            "sqrtPriceX96": str(state[0]),
        }
        if parent:
            rates[str(h)]["parentTimestamp"] = int(parent["timestamp"], 16)
    samples = {}
    ex = U["read"](HERE.parents[1] / "example.json")
    for i in (0, 14, 28, 42):
        d = states[i]["date"]
        role = "unsold" if i % 28 == 0 else "soldExit"
        h = roles[d][role]
        path = cache.cache / f"dated-full-receipts-{h}.json"
        if path.exists():
            obs = json.loads(path.read_text())
        else:
            assert cache.url != "cache-only"
            obs = F["observe"](ex, cache.url, h)
            path.write_text(json.dumps(obs, separators=(",", ":")))
        tips = F["weight_tips"](obs)
        rt = rates[str(h)]
        assert (
            obs["hash"],
            obs["stateViewSqrtPriceX96"],
            obs["baseFeeWei"],
            tips[1],
        ) == (rt["hash"], rt["sqrtPriceX96"], rt["baseWei"], rt["p50TipWei"])
        weights = Counter()
        for _, gas, price in obs["receipts"]:
            weights[price - obs["baseFeeWei"]] += gas
        samples[str(h)] = {
            "receipts": len(obs["receipts"]),
            "totalGas": obs["gasUsed"],
            "tipsByGas": sorted(weights.items()),
            "receiptDigest": hashlib.sha256(
                json.dumps(obs["receipts"], separators=(",", ":")).encode()
            ).hexdigest(),
        }
    pilot = U["gas_rates"](HERE.parent / "auction-end-fees.json.gz")
    for role, k in [("open", "opening"), ("unsold", "auctionEnd")]:
        h = roles["2026-11-15"][role]
        a = rates[str(h)]
        b = pilot[k]
        assert a["hash"] == b["hash"] and a["baseWei"] + a["p50TipWei"] == b["p50Wei"]
    return {
        "chainId": 1,
        "pool": V["POOL"],
        "stateView": V["STATE"],
        "blocks": rates,
        "receiptChecks": samples,
        "earlyEntries": extras,
        "days": [anchors[d["date"]] | {"roles": roles[d["date"]]} for d in states],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument(
        "--rpc",
        default=os.getenv(
            "UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"
        ),
    )
    p.add_argument("--batch-size", type=int, default=6)
    a = p.parse_args()
    assert 1 <= a.batch_size <= 10
    result = observe(Archive(a.rpc, a.cache, a.batch_size))
    raw = json.dumps(result, separators=(",", ":")).encode() + b"\n"
    a.output.write_bytes(gzip.compress(raw, mtime=0))
