"""Index authenticated buyer Safe calls from the existing mainnet-fork receipt studies."""

import gzip
import hashlib
import json
import subprocess
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
R = HERE.parents[4]
WETH = "c02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
USDC = "a0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
MANAGER = "0x000000000004444c5dc75cb358380d2e3de08a90"
POOL = "0x4f88f7c99022eace4740c6898f59ce6a2e798a1e64ce54589720b7153eb224a7"
ROUTER = "0x66a9893cc07d91d95644aedd05d03f95e1dba8af"
MULTI = "0x9641d764fc13c8b624c04430c7356c1c7c8102e2"
TARGET = 750_000_000_000_000_000
OCT = "2026-10-13"
PILOT = "2026-11-15"


@cache
def cast(*args):
    return subprocess.check_output(["cast", *args], text=True).strip()


@cache
def selector(sig):
    return bytes.fromhex(cast("sig", sig)[2:])


def u(blob, n=0):
    return int.from_bytes(blob[n : n + 32], "big")


def dyn(blob, n):
    start = u(blob, n)
    return blob[start + 32 : start + 32 + u(blob, start)]


def unpack_multi(data):
    if data[:4] != selector("multiSend(bytes)"):
        return []
    packet = dyn(data[4:], 0)
    calls = []
    while packet:
        op = packet[0]
        addr = "0x" + packet[1:21].hex()
        value = int.from_bytes(packet[21:53], "big")
        size = u(packet, 53)
        if op or value or len(packet) < 85 + size:
            return []
        calls.append((addr, packet[85 : 85 + size]))
        packet = packet[85 + size :]
    return calls


def spot(data, logs):
    if data[:4] != selector("execute(bytes,bytes[],uint256)"):
        return None
    body = data[4:]
    commands = dyn(body, 0)
    if commands not in (b"\x00", b"\x01", b"\x10"):
        return None
    array = body[u(body, 32) :]
    if u(array) != 1:
        return None
    swap = dyn(array[32:], 0)
    if commands == b"\x10":
        actions = dyn(swap, 0)
        if actions not in (bytes.fromhex("060c0f"), bytes.fromhex("080c0f")):
            return None
        if not any(
            l["address"].lower() == MANAGER and len(l["topics"]) > 1 and l["topics"][1] == POOL for l in logs
        ):
            return None
        return ("in" if actions[0] == 6 else "out", "v4-500")
    path = dyn(swap, 96)
    ends = [path[:20].hex(), path[-20:].hex()]
    if len(path) != 43 or ends != ([USDC, WETH] if commands == b"\x00" else [WETH, USDC]):
        return None
    tier = int.from_bytes(path[20:23], "big")
    if tier not in (100, 500, 3000, 10000):
        return None
    return ("in" if commands == b"\x00" else "out", "v3-" + str(tier))


def records(obj, loc=()):
    if isinstance(obj, dict):
        if {"rawSigned", "receipt", "gasUsed", "hash"} <= obj.keys():
            yield loc, obj
        else:
            for k, row in obj.items():
                yield from records(row, loc + (k,))
    elif isinstance(obj, list):
        for i, row in enumerate(obj):
            yield from records(row, loc + (str(i),))


def files():
    for line in (HERE / "receipt-sources.sha256").read_text().splitlines():
        digest, rel = line.split("  ")
        path = R / rel
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
        yield path


def token_flow(token, logs, safe_topic, transfer):
    return sum(
        int(l["data"], 16) * ((l["topics"][2] == safe_topic) - (l["topics"][1] == safe_topic))
        for l in logs
        if l["address"].lower() == "0x" + token and len(l["topics"]) == 3 and l["topics"][0] == transfer
    )


def scan():
    # A single signature can be replayed against siblings with different storage and gas.
    grouped = defaultdict(list)
    source = {}
    ident = cast("keccak", "ExecutionSuccess(bytes32,uint256)")
    for p in files():
        data = gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_bytes()
        if b'"rawSigned"' not in data:
            continue
        obj = json.loads(data)
        name = str(p.relative_to(R))
        source[name] = OCT if name.startswith(("v4-october/", "rangecall-reserve/")) else PILOT
        for key in ("source", "historical", "reference", "anchors"):
            block_map = obj.get(key) if isinstance(obj, dict) else None
            if (
                isinstance(block_map, dict)
                and isinstance(block_map.get("bid"), dict)
                and "timestamp" in block_map["bid"]
            ):
                source[name] = (
                    datetime.fromtimestamp(block_map["bid"]["timestamp"], timezone.utc).date().isoformat()
                )
        for loc, t in records(obj):
            receipt = t["receipt"]
            safe = receipt["to"]
            if (
                not safe
                or receipt["status"] != "0x1"
                or not any(
                    l["address"].lower() == safe.lower() and l["topics"][:1] == [ident]
                    for l in receipt["logs"]
                )
            ):
                continue
            grouped[t["hash"]].append((t, name, ".".join(loc)))
    transfer = cast("keccak", "Transfer(address,address,uint256)")
    sold = cast("keccak", "Sold(uint256,address,address,uint256,uint256,uint256)")

    def recover(rows):
        first = rows[0][0]
        raw = first["rawSigned"]
        decoded = json.loads(cast("decode-transaction", "--json", raw))
        assert decoded["hash"] == first["hash"] and int(decoded["chainId"], 16) == 31337
        data = bytes.fromhex(decoded["input"][2:])
        if data[:4] != selector(
            "execTransaction(address,uint256,bytes,uint8,uint256,uint256,uint256,address,address,bytes)"
        ):
            return []
        body = data[4:]
        inner = dyn(body, 64)
        to = "0x" + body[12:32].hex()
        op = u(body, 96)
        if op == 0:
            calls = [(to, inner)]
        elif op == 1 and to == MULTI:
            calls = unpack_multi(inner)
        else:
            return []
        out = []
        for t, name, loc in rows:
            rec = t["receipt"]
            logs = rec["logs"]
            safe = rec["to"].lower()
            assert (
                t["rawSigned"] == raw
                and decoded["signer"].lower() == rec["from"].lower()
                and decoded["to"].lower() == safe
                and rec["transactionHash"] == t["hash"]
                and int(rec["gasUsed"], 16) == t["gasUsed"]
                and t["blockHash"] == rec["blockHash"]
            )
            safe_topic = "0x" + safe[2:].zfill(64)
            shape = []
            base = 0
            amount = None
            valid = True
            for target, code in calls:
                if target == ROUTER:
                    leg = spot(code, logs)
                    if leg:
                        shape.append("/".join(leg))
                    else:
                        valid = False
                elif code[:4] == selector(
                    "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)"
                ):
                    base = u(code[4:], 32)
                    shape.append("exercise" if base else "cashExercise")
                elif code[:4] == selector("claim(uint256)"):
                    shape.append("capClaim")
                elif code[:4] == selector("bid(uint256,uint256,address)"):
                    es = [
                        l
                        for l in logs
                        if l["address"].lower() == target
                        and l["topics"][:1] == [sold]
                        and l["topics"][2:] == [safe_topic, safe_topic]
                    ]
                    if len(es) != 1:
                        valid = False
                        continue
                    blob = bytes.fromhex(es[0]["data"][2:])
                    amount = u(blob)
                    if not (0 < amount <= 10_000_000 and 10**18 - 10**9 <= u(blob, 32) <= 10**18):
                        valid = False
                    shape.append("bid")
                else:
                    valid = False
            if not valid or not shape:
                continue

            got = token_flow(WETH, logs, safe_topic, transfer)
            paid = -token_flow(USDC, logs, safe_topic, transfer)
            if not (0 <= got <= TARGET):
                continue
            if len(shape) == 1 and shape[0].startswith("in/") and not 0 < paid <= 25_000_000:
                continue
            if (shape[0].startswith(("in/", "out/")) or shape[0] == "exercise") and got <= 0:
                continue
            if shape == ["bid"] and (got != 0 or amount != paid):
                continue
            if shape[0] in ("capClaim", "cashExercise") and len(shape) == 1 and paid >= 0:
                continue
            if (shape[0] == "exercise" and base > got) or (
                shape[0].startswith(("in/", "out/")) and (paid <= 0 or paid > 2_000_000_000)
            ):
                continue
            # Reserve is known from these replications; reserve labels on other archives can vary by branch.
            bps = None
            if shape == ["bid"]:
                if name == str((HERE.parent / "signed.json.gz").relative_to(R)):
                    bps = 10
                elif name in (
                    "v4-october/call/physical/receipts.json.gz",
                    "rangecall-reserve/wallet-holdout/signed.json.gz",
                    "rangecall-fork/entry-budget/venues/morning-receipts.json.gz",
                ):
                    bps = 20
                else:
                    continue
            out.append(
                {
                    "date": source[name],
                    "shape": "+".join(shape),
                    "sizeWETHWei": got,
                    "netUSDC6": paid,
                    "physicalWei": base,
                    "reserve": bps,
                    "gas": t["gasUsed"],
                    "hash": t["hash"],
                    "blockHash": t["blockHash"],
                    "source": name,
                    "record": loc,
                }
            )
        return out

    with ThreadPoolExecutor(max_workers=6) as pool:
        all_rows = [v for found in pool.map(recover, grouped.values()) for v in found]
    # Prefer the shortest locator for identical signed executions stored by several studies.
    # Shapes used by the frozen keep-cash, wait and 25-USDC policies on the 55 dates.
    relevant = {
        "bid",
        "capClaim",
        "exercise",
        "exercise+out/v3-100",
        "out/v3-100",
        "out/v3-500",
        "in/v3-100",
        "in/v3-500",
        "in/v4-500",
    }
    all_rows = [r for r in all_rows if r["shape"] in relevant]
    unique = {}
    for row in sorted(
        all_rows, key=lambda v: (len(v["source"]) + len(v["record"]), v["source"], v["record"])
    ):
        unique.setdefault((row["hash"], row["blockHash"], row["shape"], row["gas"]), row)
    return sorted(unique.values(), key=lambda v: (v["shape"], v["date"], v["hash"], v["blockHash"]))


if __name__ == "__main__":
    print(json.dumps(scan(), indent=2))
