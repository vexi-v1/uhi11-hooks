"""Resolve the two standing UIDs in regular CoW auctions around the historical bid parents."""

import argparse
from hashlib import sha256
import gzip
import json
import os
from pathlib import Path
import re
import runpy
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parents[3]
V = runpy.run_path(str(RESEARCH / "v4-term-replay/replay.py"))
SETTLE = "0x9008d19f58aabd9ed0d60971565aa8510560ab41"
TOPIC = "0x40338ce1a7c49204f0099533b1e9a7ee0a3d261f84974ab7af36105b8c4e9db4"
BASE = "https://api.cow.fi/mainnet/api/v2/solver_competition/"
UID = re.compile(r"0x[0-9a-fA-F]{112}")


def lookup(cache, name):
    f = cache / (name.replace("/", "-") + ".json.gz")
    if f.exists():
        return json.loads(gzip.decompress(f.read_bytes()))
    try:
        with urlopen(
            Request(BASE + name, headers={"User-Agent": "UHI11-read-only-research"}), timeout=35
        ) as r:
            value = json.load(r)
    except HTTPError as e:
        if e.code != 404:
            raise
        value = None
    f.write_bytes(gzip.compress(json.dumps(value, separators=(",", ":")).encode(), mtime=0))
    return value


def capture(chain, cache):
    ledger = json.loads(gzip.decompress((HERE.parent / "results.json.gz").read_bytes()))
    by_uid = {r["uid"]: r for r in ledger["candidates"]}
    offers = {r["date"]: r["bid"] for r in ledger["days"]}

    def observe(candidate):
        uid = candidate["uid"]
        w = by_uid[uid]
        bid = offers[w["date"]]
        h = bid["block"]
        assert chain.block(h) == (bid["timestamp"], bid["hash"])

        def point(height):
            ts, b = chain.block(height)
            return dict(block=height, timestamp=ts, hash=b)

        def pages(size):
            logs = chain.rpc(
                "eth_getLogs",
                [dict(address=SETTLE, topics=[TOPIC], fromBlock=hex(h - size), toBlock=hex(h + size))],
            )
            assert all(
                x["topics"][0] == TOPIC and x["address"].lower() == SETTLE and not x["removed"]
                for x in logs
            )
            return sorted(logs, key=lambda x: (int(x["blockNumber"], 16), int(x["logIndex"], 16)))

        queries = {}

        def fetch(key):
            if key not in queries:
                queries[key] = lookup(cache, key)
            return queries[key]

        def boundary(events, previous):
            for x in events:
                tx = x["transactionHash"]
                rec = fetch("by_tx_hash/" + tx)
                if rec is None:
                    continue
                assert (
                    tx in rec["transactionHashes"]
                    and chain.block(int(x["blockNumber"], 16))[1] == x["blockHash"]
                )
                if rec["fastPath"] is False and (
                    rec["auctionStartBlock"] < h if previous else rec["auctionStartBlock"] >= h
                ):
                    return rec
            return None

        for size in (16, 32):
            logs = pages(size)
            pre = boundary(reversed([x for x in logs if int(x["blockNumber"], 16) < h]), True)
            post = boundary((x for x in logs if int(x["blockNumber"], 16) >= h), False)
            if pre and post:
                break
        audit = dict(
            date=w["date"],
            uid=uid,
            initialSignedTerms={
                k: w["orderbook"][k]
                for k in (
                    "sellAmount",
                    "buyAmount",
                    "kind",
                    "partiallyFillable",
                    "validTo",
                    "creationDate",
                    "feeAmount",
                )
            },
            bid=bid,
            parent=point(h - 1),
            eventWindow=[h - size, h + size],
            eventCount=len(logs),
            logDigest=sha256(
                "".join(x["blockHash"] + x["transactionHash"] + x["logIndex"] for x in logs).encode()
            ).hexdigest(),
            previouslyFilled=w["bidOnchain"]["filledAmount"],
        )
        if not (pre and post):
            return dict(audit, coverage="unbracketed", discovery=list(queries))
        begin, end = pre["auctionId"], post["auctionId"]
        assert begin <= end
        records = {}
        ids = []
        for number in range(begin, end + 1):
            rec = fetch(str(number))
            if rec is None:
                ids.append(dict(id=number, status="noPublicCompetition"))
                continue
            assert rec["auctionId"] == number
            ids.append(dict(id=number, start=rec["auctionStartBlock"], fast=rec["fastPath"]))
            if rec["fastPath"] is False:
                records[number] = rec
        ranked = sorted(
            (r["auctionStartBlock"], i) for i, r in records.items() if r["auctionStartBlock"] < h
        )
        assert ranked and records[end]["auctionStartBlock"] >= h
        for base_record in (pre, post):
            by_id = records[base_record["auctionId"]]
            assert sorted(by_id["auction"]["orders"]) == sorted(base_record["auction"]["orders"])
            assert by_id["auctionStartBlock"] == base_record["auctionStartBlock"]

        def describe(number):
            record = records[number]
            orders = record["auction"]["orders"]
            assert isinstance(orders, list) and all(
                isinstance(o, str) and UID.fullmatch(o) for o in orders
            )
            all_uids = [o.lower() for o in orders]
            unique = sorted(set(all_uids))
            proposals = record["solutions"]
            references = [
                s for s in proposals if any(o["id"].lower() == uid.lower() for o in s["orders"])
            ]
            receipts = []
            for tx in sorted(record["transactionHashes"]):
                r = chain.rpc("eth_getTransactionReceipt", [tx])
                assert r["transactionHash"] == tx and int(r["status"], 16) == 1
                height = int(r["blockNumber"], 16)
                anchor = point(height)
                assert r["blockHash"] == anchor["hash"] and any(
                    e["address"].lower() == SETTLE and e["topics"][0] == TOPIC for e in r["logs"]
                )
                receipts.append(dict(tx=tx, **anchor))
            return dict(
                id=number,
                start=point(record["auctionStartBlock"]),
                deadline=point(record["auctionDeadlineBlock"]),
                orderCount=len(all_uids),
                distinctUIDs=len(unique),
                duplicates=len(all_uids) - len(unique),
                orderSetSHA256=sha256(b"".join(bytes.fromhex(x[2:]) for x in unique)).hexdigest(),
                exactUIDOccurrences=all_uids.count(uid.lower()),
                solutionCount=len(proposals),
                proposalsWithUID=len(references),
                winningProposalsWithUID=sum(bool(s["isWinner"]) for s in references),
                solverAddressesWithUID=sorted({s["solverAddress"].lower() for s in references}),
                settlements=receipts,
            )

        selected = describe(ranked[-1][1])
        before = selected
        if not any(x["block"] < h for x in before["settlements"]):
            for _, i in reversed(ranked[:-1]):
                before = describe(i)
                if any(x["block"] < h for x in before["settlements"]):
                    break
            else:
                before = None
        starts = [r["start"] for r in ids if r.get("fast") is False]
        return dict(
            audit,
            discovery=[k for k in queries if k.startswith("by_tx")],
            bracket=ids,
            monotoneRegularStart=starts == sorted(starts),
            missing=[r["id"] for r in ids if r.get("status")],
            latestStart=selected,
            latestSettled=before,
        )

    return [observe(c) for c in ledger["registered"]]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument(
        "--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
    )
    a = p.parse_args()
    print(json.dumps(capture(V["Chain"](a.rpc, a.cache), a.cache), indent=2))
