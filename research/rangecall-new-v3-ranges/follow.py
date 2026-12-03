"""Check the 24 hours following a one-sided v3 liquidity addition."""

import argparse
import json
import os
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

from deposits import (
    DECREASE,
    INCREASE,
    MINT,
    NFPM,
    POOL,
    RANGES,
    SWAP,
    V4,
    decode,
    logs,
    signed,
    view,
)

BURN = RANGES["keccak"]("Burn(address,int24,int24,uint128,uint256,uint256)")
TRANSFER = RANGES["keccak"]("Transfer(address,address,uint256)")


def word(value):
    return f"0x{value % 2**256:064x}"


def summary_event(log):
    return {
        "block": int(log["blockNumber"], 16),
        "index": int(log["logIndex"], 16),
        "tx": log["transactionHash"],
        "blockHash": log["blockHash"],
    }


def follow(chain, row, follow_price):
    start, selected_idx = row["block"], row["index"]
    timestamp, first_hash = chain.block(start)
    assert first_hash == row["blockHash"]
    cutoff = timestamp + 86400
    last = chain.before(cutoff + 1)
    assert chain.block(last)[0] <= cutoff < chain.block(last + 1)[0]
    owner = row["coreOwner"]
    lower, upper = row["lower"], row["upper"]
    receipt = chain.rpc("eth_getTransactionReceipt", [row["transaction"]])
    assert receipt["blockHash"] == first_hash and receipt["status"] == "0x1"
    (event,) = [e for e in receipt["logs"] if int(e["logIndex"], 16) == selected_idx]
    assert event["address"].lower() == POOL and event["topics"][0] == MINT
    additions = [
        e
        for e in receipt["logs"]
        if e["address"].lower() == NFPM
        and e["topics"][0] == INCREASE
        and decode(e["data"]) == [int(row["units"]), 0, int(row["paidWethWei"])]
    ]
    selected_key = (start, selected_idx)
    key = RANGES["keccak"](owner + f"{lower % 2**24:06x}{upper % 2**24:06x}")

    def core(height):
        return view(chain, POOL, "0x514ea4bf" + key[2:], height)[0]

    matching = logs(chain, POOL, [[MINT, BURN], word(int(owner, 16)), word(lower), word(upper)], start, last)
    balance = core(start - 1)
    changes = []
    for log in matching:
        is_mint = log["topics"][0] == MINT
        amount = decode(log["data"])[1 if is_mint else 0]
        before = balance
        balance += amount if is_mint else -amount
        assert balance >= 0
        if RANGES["log_key"](log) == selected_key:
            assert amount == int(row["units"]) and is_mint
            at_open = [str(before), str(balance)]
        if RANGES["log_key"](log) > selected_key and amount:
            changes.append(
                dict(
                    summary_event(log),
                    change="increase" if is_mint else "decrease",
                    units=str(amount),
                    remainingCoreUnits=str(balance),
                )
            )
    assert balance == core(last)
    out = {
        "mint": summary_event(event),
        "coreOwner": owner,
        "lower": lower,
        "upper": upper,
        "startTimestamp": timestamp,
        "cutoffTimestamp": cutoff,
        "endBlock": last,
        "endHash": chain.block(last)[1],
        "coreUnitsBeforeAfter": at_open,
        "coreChanges": changes,
        "coreUnitsAtEnd": str(balance),
        "receiptMatchingNFPMIncreases": len(additions),
        "nft": None,
    }
    if owner == NFPM and len(additions) == 1:
        nft = int(additions[0]["topics"][1], 16)
        position = view(chain, NFPM, "0x99fbab88" + word(nft)[2:], start)
        assert position[2:5] == [int(RANGES["TOKEN0"], 16), int(RANGES["TOKEN1"], 16), 500] and [
            signed(x) for x in position[5:7]
        ] == [lower, upper]
        edits = logs(chain, NFPM, [[INCREASE, DECREASE], word(nft)], start, last)
        base = position[7]
        nft_changes = []
        for e in edits:
            if RANGES["log_key"](e) <= RANGES["log_key"](additions[0]):
                continue
            increase = e["topics"][0] == INCREASE
            units = decode(e["data"])[0]
            if int(e["blockNumber"], 16) > start:
                base += units if increase else -units
            nft_changes.append(
                dict(summary_event(e), change="increase" if increase else "decrease", units=str(units))
            )
        burns = logs(chain, NFPM, [TRANSFER, None, word(0), word(nft)], start, last)
        if burns:
            assert base == 0 and len(burns) == 1
        else:
            assert base == view(chain, NFPM, "0x99fbab88" + word(nft)[2:], last)[7]
        out["nft"] = {
            "tokenId": nft,
            "endOfMintBlockUnits": str(position[7]),
            "changes": nft_changes,
            "endUnits": str(base),
            "burned": bool(burns),
            "mintedInTransaction": any(
                e["address"].lower() == NFPM
                and e["topics"][:2] == [TRANSFER, word(0)]
                and int(e["topics"][-1], 16) == nft
                for e in receipt["logs"]
            ),
        }
    if follow_price:

        def fetch(n):
            return logs(chain, POOL, [SWAP], n, min(n + 149, last))

        with ThreadPoolExecutor(4) as workers:
            swaps = [
                s
                for batch in workers.map(fetch, range(start, last + 1, 150))
                for s in batch
                if RANGES["log_key"](s) > selected_key
            ]
        assert [RANGES["log_key"](s) for s in swaps] == sorted({RANGES["log_key"](s) for s in swaps})
        assert (signed(decode(swaps[-1]["data"])[4]) if swaps else row["tickBeforeMint"]) == signed(
            view(chain, POOL, "0x3850c7bd", last)[1]
        )
        out["postMintSwaps"] = len(swaps)
        out["postMintSwapDigest"] = sha256(
            "".join(s["blockHash"] + s["logIndex"] + s["data"] for s in swaps).encode()
        ).hexdigest()
        for name, edge in (("firstNear", upper), ("firstCap", lower)):
            touch = next((s for s in swaps if signed(decode(s["data"])[4]) < edge), None)
            out[name] = (
                dict(
                    summary_event(touch),
                    tick=signed(decode(touch["data"])[4]),
                    secondsAfterMint=chain.block(int(touch["blockNumber"], 16))[0] - timestamp,
                )
                if touch
                else None
            )
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mints", type=Path)
    ap.add_argument("--cache", type=Path, required=True)
    ap.add_argument(
        "--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
    )
    args = ap.parse_args()
    cohort = json.loads(args.mints.read_text())
    chain = V4["Chain"](args.rpc, args.cache)
    rows = cohort["eligible"]
    chosen = next((r for r in rows if int(r["rangeCallWethWei"]) >= RANGES["TARGET"]), next(iter(rows), None))
    out = {"primary": follow(chain, chosen, True) if chosen else None}
    out["additionalManagerDeposits"] = [
        follow(chain, r, False) for r in rows if r["coreOwner"] == NFPM and r != chosen
    ]
    print(json.dumps(out, indent=2))
