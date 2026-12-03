"""Trace order-sized spot purchases to the same buyer's bid-time USDC balance."""

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parents[1]
sys.path.insert(0, str(RESEARCH / "rangecall-new-v3-ranges"))
from deposits import (
    FACTORY,
    POOL,
    RANGES,
    SWAP,
    TOKEN0,
    TOKEN1,
    V4,
    decode,
    logs,
    signed,
    view,
)

TARGET = 750_000_000_000_000_000
TOLERANCE = 50_000_000_000_000_000
PREMIUM = 3_760_085
LIMIT = 10_000_000
TRANSFER = RANGES["keccak"]("Transfer(address,address,uint256)")
WRAP = RANGES["keccak"]("Deposit(address,uint256)")
UNWRAP = RANGES["keccak"]("Withdrawal(address,uint256)")
SAFE_SUCCESS = RANGES["keccak"]("ExecutionSuccess(bytes32,uint256)")
SAFE_PROXY_CODE = "0xd7d408ebcd99b2b70be43e20253d6d92a8ea8fab29bd3be7f55b10032331fb4c"
SAFE_141 = "0x41675c099f32341bf84bfc5382af534df5c7461a"
SAFE_141_CODE = "0x1fe2df852ba3299d6534ef416eefa406e56ced995bca886ab7a553e6d0c5e1c4"
DATES = ("2026-11-06", "2026-11-15")


def wallet_balances(chain, address, height):
    data = "0x70a08231" + address[2:].zfill(64)
    return {
        label: view(chain, token, data, height)[0]
        for label, token in (("usdc", TOKEN0), ("weth", TOKEN1))
    }


def transfers(receipt):
    """Record both sides, including any same-receipt forwarding, funding, or swap through another pool."""
    ledger = {TOKEN0: Counter(), TOKEN1: Counter()}
    for log in receipt["logs"]:
        token = log["address"].lower()
        topics = log["topics"]
        if token == TOKEN1 and len(topics) == 2 and topics[0] in (WRAP, UNWRAP):
            account = "0x" + topics[1][-40:]
            amount = int(log["data"], 16)
            ledger[token][account] += amount if topics[0] == WRAP else -amount
        if token in ledger and len(topics) == 3 and topics[0] == TRANSFER:
            amount = int(log["data"], 16)
            ledger[token]["0x" + topics[1][-40:]] -= amount
            ledger[token]["0x" + topics[2][-40:]] += amount
    return ledger


def identify(chain, header, candidates):
    first = candidates[0]
    tx_hash = first["transactionHash"]
    receipt = chain.rpc("eth_getTransactionReceipt", [tx_hash])
    assert receipt["status"] == "0x1" and receipt["transactionHash"] == tx_hash
    purchase = int(receipt["blockNumber"], 16)
    assert chain.block(purchase)[1] == receipt["blockHash"] == first["blockHash"]
    actual = {int(log["logIndex"], 16): log for log in receipt["logs"]}
    legs = []
    for log in candidates:
        idx = int(log["logIndex"], 16)
        assert (
            actual[idx]["data"] == log["data"]
            and actual[idx]["topics"] == log["topics"]
        )
        payment, weth = map(signed, decode(log["data"])[:2])
        legs.append({"logIndex": idx, "usdcIn": payment, "wethOut": -weth})
    row = {
        "hash": tx_hash,
        "block": purchase,
        "blockHash": receipt["blockHash"],
        "legs": legs,
    }
    if len(legs) > 1:
        return dict(row, attribution="multiple candidate swaps")
    ledger = transfers(receipt)
    payment, output = legs[0]["usdcIn"], legs[0]["wethOut"]
    matches = sorted(
        w
        for w, v in ledger[TOKEN1].items()
        if v == output and ledger[TOKEN0][w] == -payment
    )
    if len(matches) != 1:
        return dict(
            row, attribution="unresolved token flows", exactWallets=len(matches)
        )
    wallet = matches[0]
    pin = {"blockHash": receipt["blockHash"], "requireCanonical": True}
    code = chain.rpc("eth_getCode", [wallet, pin])
    row["matchedEndpoint"] = {
        "address": wallet,
        "hasCode": code != "0x",
        "calledBySender": (receipt["to"] or "").lower() == wallet,
    }
    if wallet == receipt["from"].lower():
        attribution = "transaction sender"
    else:
        successes = [
            log
            for log in receipt["logs"]
            if log["address"].lower() == wallet and log["topics"][:1] == [SAFE_SUCCESS]
        ]
        if not successes:
            return dict(row, attribution="different sender, no Safe execution")
        if RANGES["keccak"](code) != SAFE_PROXY_CODE:
            return dict(row, attribution="unverified Safe version")
        singleton = view(chain, wallet, "0xa619486e", purchase)
        if (
            singleton != [int(SAFE_141, 16)]
            or RANGES["keccak"](chain.rpc("eth_getCode", [SAFE_141, pin]))
            != SAFE_141_CODE
        ):
            return dict(row, attribution="unverified Safe version")
        attribution = "Safe 1.4.1"
    initial = wallet_balances(chain, wallet, header["block"])
    if initial["usdc"] < PREMIUM:
        band = "below premium"
    elif initial["usdc"] <= LIMIT:
        band = "premium to 10 USDC"
    elif initial["usdc"] < payment:
        band = "above 10 below bill"
    else:
        band = "covers later bill"
    return dict(
        row,
        attribution=attribution,
        wallet=wallet,
        atBid=initial,
        prePurchase=wallet_balances(chain, wallet, purchase - 1),
        purchaseBlockClose=wallet_balances(chain, wallet, purchase),
        timestamp=chain.block(purchase)[0],
        band=band,
    )


def trace_funding(chain, start, case):
    """Reconcile the bid close to the purchase parent, then show earlier same-block transfers separately."""
    end = case["block"]
    wallet = case["wallet"]
    indexed = "0x" + wallet[2:].zfill(64)
    receipts = chain.rpc("eth_getTransactionReceipt", [case["hash"]])
    trade_index = int(receipts["transactionIndex"], 16)
    unique = {}
    for topics in ([TRANSFER, indexed], [TRANSFER, None, indexed]):
        for lo in range(start + 1, end + 1, 500):
            for event in logs(chain, TOKEN0, topics, lo, min(end, lo + 499)):
                unique[RANGES["log_key"](event)] = event
    delta = 0
    rows = []
    for (h, i), event in sorted(unique.items()):
        if h == end and int(event["transactionIndex"], 16) >= trade_index:
            continue
        sender, recipient = ("0x" + t[-40:] for t in event["topics"][1:])
        amount = int(event["data"], 16) * (
            int(recipient == wallet) - int(sender == wallet)
        )
        rows.append(
            {
                "height": h,
                "logIndex": i,
                "transaction": event["transactionHash"],
                "signedUSDC": amount,
            }
        )
        if h < end:
            delta += amount
    assert case["atBid"]["usdc"] + delta == case["prePurchase"]["usdc"]
    return rows


def capture(chain, day):
    bid, close = day["bid"], day["late"]
    for point in (bid, close):
        assert chain.block(point["block"]) == (point["timestamp"], point["hash"])
    assert close["timestamp"] - bid["timestamp"] == 22 * 3600
    data = "0x1698ee82" + "".join(
        f"{n:064x}" for n in (int(TOKEN0, 16), int(TOKEN1, 16), 500)
    )
    assert view(chain, FACTORY, data, bid["block"]) == [int(POOL, 16)]

    def page(h):
        return logs(chain, POOL, [SWAP], h, min(h + 179, close["block"]))

    with ThreadPoolExecutor(4) as workers:
        events = [
            event
            for batch in workers.map(
                page, range(bid["block"] + 1, close["block"] + 1, 180)
            )
            for event in batch
        ]
    keys = [RANGES["log_key"](event) for event in events]
    assert keys == sorted(set(keys))
    candidates = defaultdict(list)
    buys = 0
    digest = sha256()
    for event in events:
        digest.update(
            json.dumps(
                [
                    event[k]
                    for k in (
                        "blockHash",
                        "transactionHash",
                        "logIndex",
                        "topics",
                        "data",
                    )
                ],
                separators=(",", ":"),
            ).encode()
            + b"\n"
        )
        payment, amount = map(signed, decode(event["data"])[:2])
        if payment > 0 and amount < 0:
            buys += 1
            if abs(-amount - TARGET) <= TOLERANCE:
                candidates[event["transactionHash"]].append(event)
    with ThreadPoolExecutor(4) as workers:
        cases = list(
            workers.map(lambda rows: identify(chain, bid, rows), candidates.values())
        )
    attributed = [case for case in cases if "wallet" in case]
    within = next(
        (case for case in attributed if case["band"] == "premium to 10 USDC"), None
    )
    funding = trace_funding(chain, bid["block"], within) if within else None
    return {
        "date": day["date"],
        "bid": bid,
        "close": close,
        "swaps": len(events),
        "swapSha256": digest.hexdigest(),
        "usdcInWethOut": buys,
        "nearLegs": sum(map(len, candidates.values())),
        "exactLegs": sum(
            leg["wethOut"] == TARGET for case in cases for leg in case["legs"]
        ),
        "candidateTransactions": len(cases),
        "attributions": dict(Counter(r["attribution"] for r in cases)),
        "directWallets": len({r["wallet"] for r in attributed}),
        "fundingBands": dict(Counter(r["band"] for r in attributed)),
        "transactions": cases,
        "firstBudgetBandCase": within["hash"] if within else None,
        "firstBudgetBandFunding": funding,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument(
        "--rpc",
        default=os.getenv(
            "UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"
        ),
    )
    args = parser.parse_args()
    chain = V4["Chain"](args.rpc, args.cache)
    assert int(chain.rpc("eth_chainId", []), 16) == 1
    days = {
        day["date"]: day
        for day in json.loads(
            (RESEARCH / "rangecall-distance/market.json").read_text()
        )["days"]
    }
    print(
        json.dumps(
            {"venue": POOL, "dates": [capture(chain, days[date]) for date in DATES]},
            indent=2,
        )
    )
