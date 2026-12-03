"""Collect the preselected call cohort's event history and terminal state from Arbitrum One."""

import argparse
import gzip
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from probe import MARKET, block, boundary, rpc, sig

MULTICALL = "0xca11bde05977b3631167028862be2a173976ca11"
SIGNATURES = (
    "LogExerciseOption(address,uint256,uint256,uint256)",
    "LogSettleOption(address,uint256)",
    "LogSplitOption(address,uint256,uint256,address)",
    "Transfer(address,address,uint256)",
)
TOPICS = list(map(sig, SIGNATURES))


def words(raw):
    assert len(raw) % 64 == 2
    return [int(raw[i : i + 64], 16) for i in range(2, len(raw), 64)]


def header(height):
    h = block(height)
    assert int(h["number"], 16) == height
    return {k: h[k] for k in ("hash", "number", "timestamp", "l1BlockNumber")}


def aggregate(head, calls):
    """Multicall3.aggregate at a canonical block; every inner call is required to succeed."""
    pin = {"blockHash": head["hash"], "requireCanonical": True}

    def batch(group):
        tuples = "[" + ",".join(f"({MARKET},{data})" for data in group) + "]"
        payload = subprocess.check_output(
            ["cast", "calldata", "aggregate((address,bytes)[])", tuples], text=True
        ).strip()
        raw = bytes.fromhex(rpc("eth_call", {"to": MULTICALL, "data": payload}, pin)[2:])

        def word(i):
            return int.from_bytes(raw[i : i + 32], "big")

        assert word(0) == int(head["l1BlockNumber"], 16) and word(32) == 64 and word(64) == len(group)
        vals = []
        for n in range(len(group)):
            ptr = 96 + word(96 + n * 32)
            size = word(ptr)
            assert 0 < size <= 256 and ptr + 32 + size <= len(raw)
            vals.append("0x" + raw[ptr + 32 : ptr + 32 + size].hex())
        return vals

    chunks = [calls[i : i + 60] for i in range(0, len(calls), 60)]
    with ThreadPoolExecutor(4) as executor:
        return [x for group in executor.map(batch, chunks) for x in group]


def collect(args):
    original = json.loads((HERE.parent / "observations.json").read_text())
    ids = sorted(x["tokenId"] for x in original["events"] if x["call"])
    assert int(rpc("eth_chainId"), 16) == 42161 and len(set(ids)) == len(ids) == 150
    published = original["headers"]["last"]
    initial = header(int(published["number"], 16))
    assert all(initial[k] == v for k, v in published.items())
    if args.terms:
        terms = json.loads(args.terms.read_text())
        assert set(map(int, terms)) == set(ids)
    else:
        terms = dict(zip(map(str, ids), aggregate(initial, ["0x5673a221" + f"{i:064x}" for i in ids])))
    until = max(words(o)[3] for o in terms.values()) + 7 * 86400
    end = boundary(until + 1) - 1
    first = int(original["headers"]["first"]["number"], 16)
    cutoff, next_block = header(end), header(end + 1)
    assert int(cutoff["timestamp"], 16) <= until < int(next_block["timestamp"], 16)

    def chunk(start):
        if args.log_cache:
            path = args.log_cache / f"{start}.json"
            if path.exists():
                return json.loads(path.read_text())
        answer = rpc(
            "eth_getLogs",
            {
                "address": MARKET,
                "fromBlock": hex(start),
                "toBlock": hex(min(end, start + 49999)),
                "topics": [TOPICS],
            },
        )
        if args.log_cache:
            args.log_cache.mkdir(exist_ok=True, parents=True)
            path.write_text(json.dumps(answer, separators=(",", ":")))
        return answer

    logs, counts = [], []
    with ThreadPoolExecutor(4) as executor:
        for a, rows in zip(range(first, end + 1, 50000), executor.map(chunk, range(first, end + 1, 50000))):
            assert len(rows) < 1000
            counts.append(len(rows))
            for log in rows:
                h = int(log["blockNumber"], 16)
                assert (
                    a <= h <= min(a + 49999, end) and not log["removed"] and log["address"].lower() == MARKET
                )
                logs.append(
                    [
                        h,
                        int(log["logIndex"], 16),
                        log["blockHash"],
                        log["transactionHash"],
                        log["topics"],
                        log["data"],
                    ]
                )
    logs.sort()
    tracked = set(ids)
    for _, _, _, _, topics, data in logs:
        if topics[0] == TOPICS[2]:
            _, parent, child, _ = words(data)
            if parent in tracked:
                tracked.add(child)
    descendants = sorted(tracked - set(ids))
    terms.update(
        zip(map(str, descendants), aggregate(cutoff, ["0x5673a221" + f"{i:064x}" for i in descendants]))
    )
    ordered = sorted(tracked)
    ticks = [(i, j) for i in ordered for j in range(words(terms[str(i)])[0])]
    tick_ends = aggregate(cutoff, ["0xa2b15e4c" + f"{i:064x}{j:064x}" for i, j in ticks])
    owners = aggregate(cutoff, ["0x6352211e" + f"{i:064x}" for i in ordered])
    events = []
    for log in logs:
        h, _, _, _, t, data = log
        if t[0] == TOPICS[3]:
            option = int(t[3], 16)
        else:
            option = words(data)[1]
        if option in tracked:
            events.append(log)
    heights = sorted({l[0] for l in events if l[4][0] != TOPICS[3]})
    with ThreadPoolExecutor(4) as executor:
        headers = {str(n): obj for n, obj in zip(heights, executor.map(header, heights))}
    selected = original["chosen"]["tokenId"]
    exits = [e for e in events if e[4][0] == TOPICS[1] and words(e[5])[1] == selected]
    profits = [e for e in events if e[4][0] == TOPICS[0] and words(e[5])[2] > 0]
    sample = [*exits[:1], *profits[:1]]
    details = {}
    for e in sample:
        h, _, _, tx, _, data = e
        rec = rpc("eth_getTransactionReceipt", tx)
        hx = header(h - 1)
        participant = rec["from"].lower()
        option_id = words(data)[1]
        legs = range(words(terms[str(option_id)])[0])
        state_calls = ["0xa2b15e4c" + f"{option_id:064x}{j:064x}" for j in legs]
        details[tx] = {
            "receipt": rec,
            "parent": hx,
            "ticksBefore": aggregate(hx, state_calls),
            "ticksAfter": aggregate(headers[str(h)], state_calls),
            "signerWasSettler": aggregate(hx, ["0xc70a900f" + f"{int(participant, 16):064x}"])[0],
        }
    return {
        "chain": 42161,
        "market": MARKET,
        "first": first,
        "termBlock": initial,
        "cutoff": cutoff,
        "nextBlock": next_block,
        "until": until,
        "chunkCounts": counts,
        "logs": logs,
        "terms": terms,
        "owners": dict(zip(map(str, ordered), owners)),
        "terminalTicks": {f"{i}/{j}": d for (i, j), d in zip(ticks, tick_ends)},
        "eventHeaders": headers,
        "details": details,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument(
        "--terms", type=Path, help="optional cached opData at the original published end-of-day hash"
    )
    p.add_argument("--log-cache", type=Path, help="optional cache for this fixed market, cohort and cutoff")
    a = p.parse_args()
    data = collect(a)
    a.output.write_bytes(gzip.compress(json.dumps(data, separators=(",", ":")).encode(), mtime=0))
