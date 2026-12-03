"""Verify event ownership, expiry, exercises, settlements and holder cash flows from the saved archive."""

import argparse
import gzip
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True
from collect import HERE, MARKET, TOPICS, sig, words


def addr(n):
    return "0x" + f"{n:040x}"


def utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def chosen_settlement(snapshot, nft_id, exit_row, close_owner):
    original = json.loads((HERE.parent / "positions.json").read_text())
    opening = json.loads((HERE.parent / "results.json").read_text())
    ex = snapshot["details"][exit_row[3]]
    rec = ex["receipt"]
    logs = rec["logs"]
    assert (
        rec["status"] == "0x1" and rec["transactionHash"] == exit_row[3] and rec["blockHash"] == exit_row[2]
    )
    assert (
        rec["to"].lower() == MARKET
        and rec["from"].lower() != close_owner
        and int(ex["signerWasSettler"], 16) == 1
    )
    assert len(ex["ticksBefore"]) == len(ex["ticksAfter"]) == len(opening["positions"])
    assert len([l for l in logs if l["address"].lower() == MARKET]) == 1
    (event,) = [l for l in logs if l["topics"] == [TOPICS[1]]]
    assert int(event["logIndex"], 16) == exit_row[1] and words(event["data"]) == [
        int(close_owner, 16),
        nft_id,
    ]
    assert not any(l["topics"][0] in (TOPICS[0], TOPICS[2]) for l in logs)
    unuse = sig("LogUnusePosition(uint256,uint128)")
    mint = sig("Mint(address,address,int24,int24,uint128,uint256,uint256)")
    manager = original["positionManager"]
    weth, usdc = original["callAsset"], original["putAsset"]
    transfers = defaultdict(int)
    for log in logs:
        t = log["topics"]
        if t[0] == TOPICS[3] and log["address"].lower() in (weth, usdc):
            assert len(t) == 3
            transfers[log["address"].lower(), addr(int(t[1], 16)), addr(int(t[2], 16))] += words(log["data"])[
                0
            ]
    legs = []
    for i, (p, before, after) in enumerate(zip(opening["positions"], ex["ticksBefore"], ex["ticksAfter"])):
        pre, post = words(before), words(after)
        handler, pool = p["handler"], p["pool"]
        assert pre[:5] == post[:5] and addr(pre[0]) == handler and addr(pre[1]) == pool
        assert post[5] == 0 and pre[5] == int(p["liquidityUsed"])
        (unused,) = [
            l
            for l in logs
            if l["address"].lower() == handler
            and l["topics"] == [unuse]
            and words(l["data"])[0] == int(p["positionKey"])
        ]
        key, units = words(unused["data"])
        # The handler reports the amount actually removed from 'in use' after its internal rounding.
        assert units + 1 == pre[5]
        (remint,) = [
            l
            for l in logs
            if l["address"].lower() == pool
            and l["topics"][0] == mint
            and addr(int(l["topics"][1], 16)) == handler
            and words(l["data"])[1] == units
        ]
        _, _, deposited, quote = words(remint["data"])
        assert int(remint["topics"][2], 16) == pre[3] and int(remint["topics"][3], 16) == pre[4]
        assert quote == 0 and deposited > 0 and int(remint["logIndex"], 16) < int(unused["logIndex"], 16)
        legs.append(
            {
                "handler": handler,
                "pool": pool,
                "key": str(key),
                "optionLiquidityBefore": str(pre[5]),
                "optionLiquidityAfter": "0",
                "handlerLiquidityRestored": str(units),
                "wethAddedToPoolWei": str(deposited),
            }
        )
    moved = transfers[weth, MARKET, manager]
    assert moved == int(opening["totalPrincipalWETHwei"])
    for pool in {p["pool"] for p in legs}:
        assert transfers[weth, manager, pool] == sum(
            int(p["wethAddedToPoolWei"]) for p in legs if p["pool"] == pool
        )
    assert all(close_owner not in (src, dst) and token == weth for token, src, dst in transfers)
    minted = sum(int(p["wethAddedToPoolWei"]) for p in legs)
    assert moved - minted == 38
    header = snapshot["eventHeaders"][str(exit_row[0])]
    return {
        "id": nft_id,
        "owner": close_owner,
        "settler": rec["from"],
        "settlementTx": rec["transactionHash"],
        "block": exit_row[0],
        "settledUTC": utc(int(header["timestamp"], 16)),
        "secondsAfterExpiry": int(header["timestamp"], 16) - original["expiry"],
        "walletPremiumWethWei": opening["upfrontWETHwei"],
        "walletFeeWethWei": opening["protocolFeeWETHwei"],
        "holderSettlementWethWei": "0",
        "holderSettlementUsdcAtoms": "0",
        "marketToManagerWethWei": str(moved),
        "managerToPoolsWethWei": str(minted),
        "managerWethDeltaWei": str(moved - minted),
        "legs": legs,
    }


def verify(data):
    day = json.loads((HERE.parent / "observations.json").read_text())
    originals = {e["tokenId"]: e for e in day["events"] if e["call"]}
    assert data["chain"] == 42161 and data["market"] == MARKET and len(originals) == 150
    assert all(int(e["premium"]) > 0 for e in originals.values())
    assert all(day["headers"]["last"][k] == data["termBlock"][k] for k in day["headers"]["last"])
    first = data["first"]
    end = int(data["cutoff"]["number"], 16)
    assert (
        first == int(day["headers"]["first"]["number"], 16)
        and int(data["nextBlock"]["number"], 16) == end + 1
    )
    until = max(words(data["terms"][str(i)])[3] for i in originals) + 7 * 86400
    assert data["until"] == until and int(data["cutoff"]["timestamp"], 16) <= until < int(
        data["nextBlock"]["timestamp"], 16
    )
    terms = {int(i): words(raw) for i, raw in data["terms"].items()}
    assert all(len(t) == 5 and t[0] > 0 and t[4] == 1 for t in terms.values())
    assert all(len(words(v)) == 6 and words(v)[0] and words(v)[1] for v in data["terminalTicks"].values())
    expected_ticks = {f"{i}/{j}" for i, t in terms.items() for j in range(t[0])}
    assert set(data["terminalTicks"]) == expected_ticks
    remaining = Counter(words(v)[5] for v in data["terminalTicks"].values())
    ids = list(data["logs"])
    assert [(r[0], r[1]) for r in ids] == sorted({(r[0], r[1]) for r in ids})
    assert len(data["chunkCounts"]) == len(range(first, end + 1, 50000))
    chunk_counts = Counter((r[0] - first) // 50000 for r in ids)
    assert [chunk_counts[i] for i in range(len(data["chunkCounts"]))] == data["chunkCounts"]
    assert all(first <= r[0] <= end for r in ids)
    families = {i: i for i in originals}
    owners = {}
    transferred = Counter()
    settlements = defaultdict(list)
    exercises = defaultdict(list)
    splits = []
    totals = Counter()
    minted = {}
    for h, idx, bh, tx, topics, raw in ids:
        kind = TOPICS.index(topics[0])
        totals[kind] += 1
        if kind == 3:
            assert raw == "0x" and len(topics) == 4
            nft = int(topics[3], 16)
            # A split's _safeMint happens before LogSplitOption.
            sender, to = (int(x, 16) for x in topics[1:3])
            if sender == 0:
                assert nft not in owners
                minted[nft] = (h, idx, bh, tx, to)
            elif nft in owners:
                assert owners[nft] == sender
            owners[nft] = to
            if nft in families and sender:
                transferred["sameMintTx" if tx == originals[families[nft]]["tx"] else "later"] += 1
            continue
        assert len(topics) == 1
        w = words(raw)
        assert len(w) == (4, 2, 4)[kind]
        owner, nft = w[:2]
        if nft not in families:
            continue
        header = data["eventHeaders"][str(h)]
        assert header["hash"] == bh and int(header["number"], 16) == h and owners[nft] == owner
        timestamp = int(header["timestamp"], 16)
        row = (h, idx, bh, tx, topics, raw)
        if kind == 0:
            assert timestamp <= terms[nft][3]
            exercises[nft].append(row)
        elif kind == 1:
            assert timestamp > terms[nft][3]
            settlements[nft].append(row)
        else:
            child, to = w[2:]
            assert child not in families and minted[child][3:] == (tx, to)
            assert terms[nft][1:] == terms[child][1:]
            families[child] = families[nft]
            splits.append((nft, child))
    assert set(families) == set(terms) and set(map(int, data["owners"])) == set(terms)
    for i, r in originals.items():
        h, idx, bh, tx, recipient = minted[i]
        assert (h, bh, tx, addr(recipient)) == (r["block"], r["blockHash"], r["tx"], r["buyer"]) and idx < r[
            "index"
        ]
    for i in families:
        assert int(data["owners"][str(i)], 16) == owners[i]
    positive = sorted(row for events in exercises.values() for row in events if words(row[5])[2])
    chosen = day["chosen"]["tokenId"]
    # This preselected cohort produced no exercises or splits. Investigate if a fresh observation disagrees.
    assert not exercises and not positive and not splits
    assert set(settlements) == set(originals) and all(len(rows) == 1 for rows in settlements.values())
    assert remaining == {0: sum(t[0] for t in terms.values())}
    result = {
        "originalPaidCalls": len(originals),
        "startBlock": first,
        "endBlock": end,
        "earliestExpiryUTC": utc(min(t[3] for t in terms.values())),
        "latestExpiryUTC": utc(max(t[3] for t in terms.values())),
        "throughUTC": utc(until),
        "marketEvents": dict(
            zip(("exercise", "settle", "split", "nftTransfer"), [totals[i] for i in range(4)])
        ),
        "cohortExerciseEvents": sum(map(len, exercises.values())),
        "firstPositiveExercise": None,
        "splits": len(splits),
        "settledOriginals": len(settlements),
        "settlementTransactions": len({row[3] for x in settlements.values() for row in x}),
        "positiveTerminalLegs": sum(c for n, c in remaining.items() if n),
        "zeroTerminalLegs": remaining[0],
        "extraTransfersInOriginalMintTx": transferred["sameMintTx"],
        "subsequentNftTransfers": transferred["later"],
        "distinctTerminalOwnerAddresses": len({owners[i] for i in originals}),
        "premiumWethWei": str(sum(int(e["premium"]) for e in originals.values())),
        "protocolFeeWethWei": str(sum(int(e["protocolFee"]) for e in originals.values())),
        "collateralRemovedWethWei": str(sum(int(e["withdrawn"]) for e in originals.values())),
        "realizedProtocolExerciseProfitUsdcAtoms": "0",
        "selected": chosen_settlement(data, chosen, settlements[chosen][0], addr(owners[chosen])),
    }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path, nargs="?", default=HERE / "archive.json.gz")
    args = parser.parse_args()
    print(json.dumps(verify(json.loads(gzip.decompress(args.evidence.read_bytes()))), indent=2))
