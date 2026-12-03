"""Select the first parent-reproducible pool leg in the predeclared observed window."""

import argparse
import hashlib
import json
import runpy
from pathlib import Path
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parents[2]
QUOTES = runpy.run_path(str(RESEARCH / "rangecall-reserve/finite/quote.py"))
V3, F = QUOTES["V3"], QUOTES["F"]
ORIGINAL = runpy.run_path(str(RESEARCH / "rangecall-distance/inputs.py"))
V4 = ORIGINAL["V4"]
BID, CLOSE = 26_417_262, 26_423_850
LOW, HIGH = (F.sqrt_even_tick(t) for t in (200_840, 201_330))
ADDR = {
    k: v["address"].lower()
    for k, v in json.loads((RESEARCH / "rangecall-fork/v3/quotes.json").read_text())["tiers"].items()
}
TOPICS = [V4["SWAP"], V4["MODIFY"], V4["DONATE"]]
V3_SWAP = F.demo.cast("keccak", "Swap(address,address,int256,int256,uint160,uint128,int24)")


def rpc(method, *params):
    assert method in (
        "eth_chainId",
        "eth_getBlockByNumber",
        "eth_getLogs",
        "eth_getTransactionReceipt",
        "eth_getTransactionByHash",
        "eth_getCode",
        "eth_call",
    )
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    with urlopen(
        Request(F.HISTORICAL_RPC, data=body, headers={"Content-Type": "application/json"}),
        timeout=40,
    ) as reply:
        return json.load(reply)["result"]


def read_words(pin, target, signature, *args):
    data = F.demo.calldata(signature, *args)
    return F.demo.words(rpc("eth_call", {"to": target, "data": data}, pin))


def block(number):
    obj = rpc("eth_getBlockByNumber", hex(number), False)
    assert int(obj["number"], 16) == number
    return {k: obj[k] for k in ("hash", "parentHash")} | {
        "height": number,
        "timestamp": int(obj["timestamp"], 16),
    }


def window_logs(cache):
    # Use the original capture's chunk boundaries so an existing read-only cache can reproduce this subset.
    rows = []
    anchor = json.loads((RESEARCH / "v4-holdout/manifest.json").read_text())["blocks"][0]["height"] + 1
    chain = ORIGINAL["CachedChain"](cache) if cache else None
    for start in range(anchor + (BID + 1 - anchor) // 1000 * 1000, CLOSE + 1, 1000):
        end = start + 999
        logs = (
            chain.events((start, end))
            if chain
            else rpc(
                "eth_getLogs",
                {
                    "address": F.MANAGER,
                    "topics": [TOPICS, F.HISTORICAL_POOL_ID],
                    "fromBlock": hex(start),
                    "toBlock": hex(end),
                },
            )
        )
        rows.extend(row for row in logs if BID < int(row["blockNumber"], 16) <= CLOSE)
    rows.sort(key=lambda l: (int(l["blockNumber"], 16), int(l["logIndex"], 16)))
    assert len({(l["blockHash"], l["logIndex"]) for l in rows}) == len(rows)
    return rows


def inspect(rows, initial):
    stats = {}
    candidates = []
    seen = set()
    sqrt = initial
    digest = hashlib.sha256()
    for log in rows:
        assert (
            not log["removed"]
            and log["address"].lower() == F.MANAGER
            and log["topics"][1] == F.HISTORICAL_POOL_ID
        )
        h = int(log["blockNumber"], 16)
        topic = log["topics"][0]
        digest.update(
            json.dumps(
                [
                    log[k]
                    for k in (
                        "blockHash",
                        "transactionHash",
                        "transactionIndex",
                        "logIndex",
                        "topics",
                        "data",
                    )
                ],
                separators=(",", ":"),
            ).encode()
            + b"\n"
        )
        if topic == V4["SWAP"]:
            a, b, end, _, _, _ = F.demo.words(log["data"])
            a, b = (x - 2**256 if x >= 2**255 else x for x in (a, b))
            touches = LOW <= sqrt <= HIGH or max(min(sqrt, end), LOW) < min(max(sqrt, end), HIGH)
            assert a * b < 0
            for scope in ["window", "touching"] if touches else ["window"]:
                side = "buyWETH" if a < 0 else "sellWETH"
                count = stats.setdefault(scope, {}).setdefault(
                    side,
                    {"swaps": 0, "usdc6": 0, "weth18": 0, "minWETH18": abs(b), "maxWETH18": abs(b)},
                )
                count["swaps"] += 1
                count["usdc6"] += abs(a)
                count["weth18"] += abs(b)
                count["minWETH18"] = min(count["minWETH18"], abs(b))
                count["maxWETH18"] = max(count["maxWETH18"], abs(b))
            if touches:
                candidates.append((log, sqrt, h in seen))
            sqrt = end
        assert topic in TOPICS
        seen.add(h)
    return {
        "logCount": len(rows),
        "endSqrt": sqrt,
        "eventSha256": digest.hexdigest(),
        "size": stats,
    }, candidates


def envelope(tx):
    assert tx["type"] == "0x2"

    def num(k):
        n = int(tx[k], 16)
        return "0x" + n.to_bytes((n.bit_length() + 7) // 8, "big").hex()

    fields = [num(k) for k in ("chainId", "nonce", "maxPriorityFeePerGas", "maxFeePerGas", "gas")]
    fields += [
        tx["to"],
        num("value"),
        tx["input"],
        [[r["address"], r["storageKeys"]] for r in tx["accessList"]],
        num("yParity"),
        num("r"),
        num("s"),
    ]
    raw = "0x02" + F.demo.cast("to-rlp", json.dumps(fields))[2:]
    match = json.loads(F.demo.cast("decode-transaction", "--json", raw))
    assert (
        match["signer"].lower() == tx["from"].lower()
        and F.demo.cast("keccak", raw) == tx["hash"] == match["hash"]
    )
    return raw


def quote(pin, zero_for_one, original_in, original_out, *, tiers=ADDR, include_v4=True):
    def words(target, sig, *args):
        return F.demo.words(rpc("eth_call", {"to": target, "data": F.demo.calldata(sig, *args)}, pin))

    assert words(F.QUOTER, "poolManager()") == [int(F.MANAGER, 16)] and words(V3["QUOTER"], "factory()") == [
        int(V3["FACTORY"], 16)
    ]
    token_in, token_out = (F.USDC, F.WETH) if zero_for_one else (F.WETH, F.USDC)
    result = {}
    for mode, amount in (("exactInput", original_in), ("exactOutput", original_out)):
        fn = "quoteExact" + ("Input" if mode == "exactInput" else "Output") + "Single"
        offers = {}
        if include_v4:
            v4 = words(
                F.QUOTER,
                fn + "((" + F.demo.KEY + ",bool,uint128,bytes))",
                f"({F.key(10, F.demo.ZERO)},{str(zero_for_one).lower()},{amount},0x)",
            )
            offers["v4-500"] = v4[0]
        for fee in tiers:
            address = ADDR[fee]
            assert words(V3["FACTORY"], "getPool(address,address,uint24)", F.USDC, F.WETH, fee) == [
                int(address, 16)
            ]
            v3 = words(
                V3["QUOTER"],
                fn + "((address,address,uint256,uint24,uint160))",
                f"({token_in},{token_out},{amount},{fee},0)",
            )
            offers["v3-" + fee] = v3[0]
        result[mode] = offers
    return result


def capture(cache):
    assert rpc("eth_chainId") == "0x1"
    day = next(
        r
        for r in json.loads((RESEARCH / "rangecall-distance/market.json").read_text())["days"]
        if r["date"] == "2026-11-15"
    )
    assert block(BID)["hash"] == day["bid"]["hash"] and block(CLOSE)["hash"] == day["late"]["hash"]
    stats, eligible = inspect(window_logs(cache), int(day["bid"]["sqrt"]))
    assert stats["endSqrt"] == int(day["late"]["sqrt"])
    skipped = []
    for log, start, prior_pool_event in eligible:
        h, idx = int(log["blockNumber"], 16), int(log["logIndex"], 16)
        identity = {"height": h, "hash": log["transactionHash"], "logIndex": idx}
        if prior_pool_event:
            skipped.append(identity | {"reason": "Earlier canonical pool event in this block"})
            continue
        receipt = rpc("eth_getTransactionReceipt", log["transactionHash"])
        assert (
            receipt["blockHash"] == log["blockHash"] and receipt["status"] == "0x1" and log in receipt["logs"]
        )
        # Conservatively reject any earlier log from an alternative pool, including nested multi-venue legs.
        prior = [
            r
            for r in receipt["logs"]
            if int(r["logIndex"], 16) < idx and r["address"].lower() in ADDR.values()
        ]
        if prior:
            skipped.append(
                identity
                | {
                    "reason": "Earlier comparison-pool event in same transaction",
                    "earlierPools": [r["address"] for r in prior],
                }
            )
            continue
        parent, selected = block(h - 1), block(h)
        assert selected["parentHash"] == parent["hash"] and selected["hash"] == log["blockHash"]
        pin = {"blockHash": parent["hash"], "requireCanonical": True}

        parent["slot0"] = read_words(pin, F.STATE, "getSlot0(bytes32)", F.HISTORICAL_POOL_ID)
        parent["liquidity"] = read_words(pin, F.STATE, "getLiquidity(bytes32)", F.HISTORICAL_POOL_ID)[0]
        assert parent["slot0"][0] == start
        amounts = F.demo.words(log["data"])
        a, b = [q - (2**256 if q >= 2**255 else 0) for q in amounts[:2]]
        offers = quote(pin, a < 0, -min(a, b), max(a, b))
        tx = rpc("eth_getTransactionByHash", receipt["transactionHash"])
        assert (
            tx["blockHash"] == receipt["blockHash"] and tx["transactionIndex"] == receipt["transactionIndex"]
        )
        code = rpc("eth_getCode", tx["from"], pin)
        others = rpc(
            "eth_getLogs",
            {"blockHash": selected["hash"], "address": list(ADDR.values())},
        )
        predecessors = [
            {
                "address": r["address"],
                "logIndex": int(r["logIndex"], 16),
                "hash": r["transactionHash"],
                "topic": r["topics"][0],
            }
            for r in others
            if int(r["transactionIndex"], 16) < int(receipt["transactionIndex"], 16)
        ]
        # If every pool event was before this leg, end-of-block quotes for that one pool use its
        # already-updated swap state. Otherwise disclose the unreconstructed candidate.
        earlier = {p["address"].lower() for p in predecessors}
        later = {r["address"].lower() for r in others if int(r["logIndex"], 16) >= idx}
        changed = [tier for tier, addr in ADDR.items() if addr in earlier]
        known = [tier for tier in changed if ADDR[tier] not in later]
        corrections = (
            quote(
                {"blockHash": selected["hash"], "requireCanonical": True},
                a < 0,
                -min(a, b),
                max(a, b),
                tiers=known,
                include_v4=False,
            )
            if known
            else {}
        )
        at_leg = {
            mode: {
                venue: price for venue, price in listing.items() if venue not in {"v3-" + i for i in changed}
            }
            | corrections.get(mode, {})
            for mode, listing in offers.items()
        }
        end_pin = {"blockHash": selected["hash"], "requireCanonical": True}
        end_states = {
            tier: {
                "slot0": read_words(end_pin, ADDR[tier], "slot0()"),
                "liquidity": read_words(end_pin, ADDR[tier], "liquidity()")[0],
            }
            for tier in known
        }
        return {
            "quotesAtLeg": at_leg,
            "changedV3TiersBeforeLeg": changed,
            "requotedAtEndTiers": known,
            "unknownAtLegTiers": sorted(set(changed) - set(known)),
            "bid": day["bid"],
            "close": day["late"],
            "window": stats,
            "skipped": skipped,
            "parent": parent,
            "block": selected,
            "selected": log,
            "mainnetTx": {
                "rawSigned": envelope(tx),
                "from": tx["from"],
                "to": tx["to"],
                "selector": tx["input"][:10],
                "signerDelegation": code,
                "status": receipt["status"],
                "gasUsed": int(receipt["gasUsed"], 16),
                "gasPriceWei": int(receipt["effectiveGasPrice"], 16),
                "swapLogs": [
                    {k: r[k] for k in ("address", "topics", "logIndex", "data")}
                    for r in receipt["logs"]
                    if r["topics"][0]
                    in (
                        V4["SWAP"],
                        V3_SWAP,
                    )
                ],
            },
            "earlierOutsidePoolLogsInBlock": predecessors,
            "allOutsidePoolEventsInBlock": others,
            "requotedV3EndState": end_states,
            "quotesAtParent": offers,
        }
    raise ValueError("No parent-reproducible swap")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", type=Path, help="write new archive capture")
    parser.add_argument(
        "--cache",
        type=Path,
        help="use original cached window logs; headers, receipts and quotes are always live when refreshing",
    )
    args = parser.parse_args()
    if args.refresh:
        result = capture(args.cache)
        with args.refresh.open("x") as stream:
            json.dump(result, stream, indent=2)
            stream.write("\n")
    else:
        result = json.loads((HERE / "market.json").read_text())
    tx = json.loads(F.demo.cast("decode-transaction", "--json", result["mainnetTx"]["rawSigned"]))
    log = result["selected"]
    bid = result["mainnetTx"]
    a, b, sqrt, _, tick, fee = F.demo.words(log["data"])
    assert (
        tx["hash"] == log["transactionHash"]
        and tx["signer"].lower() == bid["from"].lower()
        and int(tx["chainId"], 16) == 1
    )
    assert (
        result["block"]["parentHash"] == result["parent"]["hash"]
        and result["block"]["hash"] == log["blockHash"]
    )
    assert any(
        r["address"] == log["address"]
        and r["topics"] == log["topics"]
        and r["data"] == log["data"]
        and r["logIndex"] == log["logIndex"]
        for r in bid["swapLogs"]
    )
    # Both quoter modes must preserve input/output units. USDC is currency0, WETH currency1.
    assert a == 65131346 and b - 2**256 == -35993483884664933 and tick == 201312 and fee == 625
    assert (
        bid["status"] == "0x1"
        and bid["selector"] == tx["input"][:10]
        and tx["to"].lower() == bid["to"].lower()
    )
    assert result["quotesAtParent"]["exactInput"]["v4-500"] == a
    assert (
        LOW < result["parent"]["slot0"][0] < HIGH
        and result["parent"]["height"] + 1 == result["block"]["height"]
    )
    # The query recorded all event types from the four candidate v3 contracts, including every
    # position change and swap. The 100-ppm leg has the same price, tick and liquidity as its last swap.
    block_events = result["allOutsidePoolEventsInBlock"]
    assert all(
        r["address"].lower() in ADDR.values()
        and r["blockHash"] == result["block"]["hash"]
        and not r["removed"]
        for r in block_events
    )
    assert (
        result["changedV3TiersBeforeLeg"] == result["requotedAtEndTiers"] == ["100"]
        and result["unknownAtLegTiers"] == []
    )
    [prior] = [r for r in block_events if r["address"].lower() == ADDR["100"]]
    assert int(prior["logIndex"], 16) < int(log["logIndex"], 16) and prior["topics"][0] == V3_SWAP
    assert all(int(r["logIndex"], 16) > int(log["logIndex"], 16) for r in block_events if r is not prior)
    end = result["requotedV3EndState"]["100"]
    assert F.demo.words(prior["data"])[2:] == [end["slot0"][0], end["liquidity"], end["slot0"][1]]
    assert (
        result["quotesAtLeg"]["exactInput"]["v3-100"] > a > result["quotesAtParent"]["exactInput"]["v3-100"]
    )
    if args.cache and not args.refresh:
        recomputed, _ = inspect(window_logs(args.cache), int(result["bid"]["sqrt"]))
        assert recomputed == result["window"]
    print(
        json.dumps(
            {
                "selected": tx["hash"],
                "window": result["window"],
                "skipped": result["skipped"],
                "parentQuotes": result["quotesAtParent"],
                "quotesAtLeg": result["quotesAtLeg"],
            },
            indent=2,
        )
    )
