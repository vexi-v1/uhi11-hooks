"""Enumerate the prespecified Opyn calls and ordinary Uniswap premium purchases."""

import argparse
import json
import os
import runpy
import subprocess
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
Chain = runpy.run_path(str(HERE.parent / "v4-term-replay/replay.py"))["Chain"]
FIRST, LAST, STEP = 9_000_000, 11_600_000, 20_000
V1 = "0xc0a47dfe034b400b47bdad5fecda2621de6c4d95"
V2 = "0x5c69bee701ef814a2b6a3edd4b1652cb9cc5aa6f"
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
ZERO = "0x" + "0" * 40


@cache
def topic(sig):
    return subprocess.check_output(["cast", "keccak", sig], text=True).strip()


EX = topic("Exercise(uint256,uint256,address,address)")
TRANSFER = topic("Transfer(address,address,uint256)")
BUY = topic("TokenPurchase(address,uint256,uint256)")
SWAP = topic("Swap(address,uint256,uint256,uint256,uint256,address)")


def words(data):
    raw = data[2:]
    assert len(raw) % 64 == 0
    return [int(raw[i : i + 64], 16) for i in range(0, len(raw), 64)]


def addr(word):
    return f"0x{word:040x}"


def order(e):
    return int(e["blockNumber"], 16), int(e["logIndex"], 16)


def metadata(chain, series):
    def call(to, sig, *args):
        data = topic(sig)[:10] + "".join(f"{int(a, 16):064x}" for a in args)
        return words(chain.rpc("eth_call", [{"to": to, "data": data}, hex(LAST)]))[0]

    def one(token):
        assert chain.rpc("eth_getCode", [token, hex(FIRST)]) == "0x"
        assert addr(call(token, "underlying()")) == USDC and addr(call(token, "collateral()")) == ZERO
        expiry = call(token, "expiry()")
        assert expiry < chain.block(LAST)[0]
        v1 = addr(call(V1, "getExchange(address)", token))
        v2 = addr(call(V2, "getPair(address,address)", token, WETH))
        if v1 != ZERO:
            assert addr(call(v1, "tokenAddress()")) == token
        if v2 != ZERO:
            assert [addr(call(v2, x)) for x in ["token0()", "token1()"]] == sorted((token, WETH))
        return {"token": token, "expiry": expiry, "v1": v1, "v2": v2}

    with ThreadPoolExecutor(5) as ex:
        return list(ex.map(one, series))


def logs(chain, addresses, topics):
    def scan(lo):
        hi = min(lo + STEP - 1, LAST)
        rows = chain.rpc(
            "eth_getLogs",
            [{"address": addresses, "topics": [topics], "fromBlock": hex(lo), "toBlock": hex(hi)}],
        )
        assert len(rows) < 1000
        assert all(
            not r["removed"]
            and r["address"] in addresses
            and r["topics"][0] in topics
            and lo <= order(r)[0] <= hi
            for r in rows
        )
        return rows

    with ThreadPoolExecutor(5) as ex:
        items = sorted([r for batch in ex.map(scan, range(FIRST, LAST + 1, STEP)) for r in batch], key=order)
    assert len({order(r) for r in items}) == len(items)
    return items


def run(chain):
    tokens = json.loads((HERE / "series.json").read_text())
    assert len(tokens) == len(set(tokens)) == 11 and int(chain.rpc("eth_chainId", []), 16) == 1
    markets = metadata(chain, tokens)
    events = logs(chain, tokens, [EX, TRANSFER])
    exchanges = {m[k]: m["token"] for m in markets for k in ("v1", "v2") if m[k] != ZERO}
    swaps = logs(chain, sorted(exchanges), [SWAP, BUY])
    return markets, events, swaps


def transfer(e):
    return addr(int(e["topics"][1], 16)), addr(int(e["topics"][2], 16)), words(e["data"])[0]


def buy_index(markets, transfers, swaps):
    pools = {m[k]: m["token"] for m in markets for k in ["v1", "v2"] if m[k] != ZERO}
    buyers = defaultdict(list)
    for e in swaps:
        pool = e["address"]
        token = pools[pool]
        tx = e["transactionHash"]
        if e["topics"][0] == BUY:
            _, _caller, premium, raw = e["topics"]
            premium, raw = int(premium, 16), int(raw, 16)
            asset = "ETH"
        else:
            a, b, aa, bb = words(e["data"])
            raw, premium, other = (aa, b, a + bb) if token < WETH else (bb, a, b + aa)
            if other:
                continue
            asset = "WETH"
        if not raw or not premium:
            continue
        hits = [
            to for entry in transfers[token, tx] for fr, to, n in [transfer(entry)] if (fr, n) == (pool, raw)
        ]
        assert len(hits) == 1
        if asset == "WETH":
            assert hits[0] == addr(int(e["topics"][2], 16))
        buys = buyers[token, hits[0]]
        buys.append(
            {"at": list(order(e)), "tx": tx, "asset": asset, "pool": pool, "raw": raw, "premiumWei": premium}
        )
    return buyers


def native_payment(chain, tx, height):
    path = chain.cache / f"blockscout-{tx}.json"
    if not path.exists():
        with urlopen(
            f"https://eth.blockscout.com/api/v2/transactions/{tx}/internal-transactions", timeout=45
        ) as res:
            doc = json.load(res)
        path.write_text(json.dumps(doc, separators=(",", ":")))
    doc = json.loads(path.read_text())
    assert doc["next_page_params"] is None
    frames = []
    for row in doc["items"]:
        assert row["transaction_hash"] == tx and row["block_number"] == height and row["success"]
        frames.append(
            [
                row["index"],
                row["type"],
                row["from"]["hash"].lower(),
                row["to"]["hash"].lower(),
                int(row["value"]),
            ]
        )
    return sorted(frames)


def proof(chain, events, token, evs, paid):
    wallet = addr(words(evs[0]["data"])[2])
    tx = evs[0]["transactionHash"]
    height = order(evs[0])[0]
    receipt = chain.rpc("eth_getTransactionReceipt", [tx])
    envelope = chain.rpc("eth_getTransactionByHash", [tx])
    assert (
        receipt["blockHash"] == chain.block(height)[1] == envelope["blockHash"]
        and int(receipt["status"], 16) == 1
    )
    assert (envelope["from"], envelope["to"], int(envelope["value"], 16)) == (wallet, token, 0)

    def sent(contract, sender, receiver):
        return sum(
            n
            for e in receipt["logs"]
            if e["address"] == contract and e["topics"][0] == TRANSFER
            for fr, to, n in [transfer(e)]
            if (fr, to) == (sender, receiver)
        )

    burn = sent(token, wallet, ZERO)
    usdc = sent(USDC, wallet, token)
    legs = [words(e["data"]) for e in evs]
    assert all(addr(leg[2]) == wallet for leg in legs) and usdc == sum(x[0] for x in legs) > 0 and burn > 0
    eth = sum(x[1] for x in legs)
    frames = native_payment(chain, tx, height)
    assert [(fr, to, n) for _, _, fr, to, n in frames if n] == [(token, wallet, eth)]
    assert all(fr != wallet for _, _, fr, _, _ in frames)

    ledger = []
    balance = 0
    last_zero = None
    paid_by_tx = {b["tx"]: b for b in paid}
    for e in events:
        if e["address"] != token or e["topics"][0] != TRANSFER:
            continue
        if e["transactionHash"] == tx or order(e) > order(evs[0]):
            break
        fr, to, n = transfer(e)
        if wallet not in (fr, to) or fr == to:
            continue
        balance += n if to == wallet else -n
        assert balance >= 0
        if balance == 0:
            last_zero = e["transactionHash"]
            ledger.clear()
        else:
            ledger.append(
                {
                    "at": list(order(e)),
                    "tx": e["transactionHash"],
                    "change": n if to == wallet else -n,
                    "balance": balance,
                }
            )
    buys = []
    for item in ledger:
        if item["change"] < 0:
            sale = chain.rpc("eth_getTransactionReceipt", [item["tx"]])
            (sold,) = [
                e
                for e in sale["logs"]
                if e["topics"][0] == topic("EthPurchase(address,uint256,uint256)")
                and addr(int(e["topics"][1], 16)) == wallet
                and int(e["topics"][2], 16) == -item["change"]
            ]
            assert int(sale["status"], 16) == 1 and sold["address"] in {p["pool"] for p in paid}
            item["exchangeSaleProceedsWei"] = int(sold["topics"][3], 16)
            assert item["exchangeSaleProceedsWei"] > 0
            continue
        b = paid_by_tx[item["tx"]]
        tr = chain.rpc("eth_getTransactionByHash", [b["tx"]])
        rec = chain.rpc("eth_getTransactionReceipt", [b["tx"]])
        assert (tr["from"], tr["to"], int(tr["value"], 16), b["raw"], b["asset"]) == (
            wallet,
            b["pool"],
            b["premiumWei"],
            item["change"],
            "ETH",
        )
        assert rec["blockHash"] == tr["blockHash"] == chain.block(b["at"][0])[1] and int(rec["status"], 16) == 1
        (p,) = [e for e in rec["logs"] if e["address"] == b["pool"] and e["topics"][0] == BUY]
        assert [int(i, 16) for i in p["topics"][1:]] == [int(wallet, 16), b["premiumWei"], b["raw"]]
        assert any(
            e["address"] == token
            and e["topics"][0] == TRANSFER
            and transfer(e) == (b["pool"], wallet, b["raw"])
            for e in rec["logs"]
        )
        max_remaining = min([b["raw"]] + [z["balance"] for z in ledger if tuple(z["at"]) > tuple(item["at"])])
        buys.append(
            {
                **b,
                "blockHash": tr["blockHash"],
                "sender": wallet,
                "recipient": wallet,
                "maxUnitsRemainingAtBurn": max_remaining,
            }
        )

    def state(b):
        ref = {"blockHash": chain.block(b)[1], "requireCanonical": True}

        def erc20(t):
            return int(chain.rpc("eth_call", [{"to": t, "data": "0x70a08231" + wallet[2:].zfill(64)}, ref]), 16)

        assert chain.rpc("eth_getCode", [wallet, ref]) == "0x"
        return {
            "block": b,
            "hash": ref["blockHash"],
            "nativeWei": int(chain.rpc("eth_getBalance", [wallet, ref]), 16),
            "optionRaw": erc20(token),
            "usdcAtoms": erc20(USDC),
            "wethWei": erc20(WETH),
        }

    before, after = state(height - 1), state(height)
    gas = int(receipt["gasUsed"], 16) * int(envelope["gasPrice"], 16)
    assert (
        before["optionRaw"] == balance == after["optionRaw"] + burn
        and before["usdcAtoms"] - after["usdcAtoms"] == usdc
    )
    assert after["nativeWei"] - before["nativeWei"] == eth - gas and after["wethWei"] == before["wethWei"]
    decimals = int(chain.rpc("eth_call", [{"to": token, "data": "0x313ce567"}, hex(height)]), 16)
    return {
        "wallet": wallet,
        "token": token,
        "decimals": decimals,
        "exerciseTx": tx,
        "timestamp": chain.block(height)[0],
        "exerciseLogIndices": [order(e)[1] for e in evs],
        "vaults": [addr(x[3]) for x in legs],
        "burnRaw": burn,
        "strikeUsdcAtoms": usdc,
        "deliveredNativeWei": eth,
        "gasUsed": int(receipt["gasUsed"], 16),
        "gasPriceWei": int(envelope["gasPrice"], 16),
        "gasWei": gas,
        "nativeInternalCalls": frames,
        "before": before,
        "after": after,
        "lastZeroTx": last_zero,
        "subsequentTransfersBeforeBurn": ledger,
        "positiveSourcesSinceLastZero": buys,
    }


def result(chain):
    markets, events, swaps = run(chain)
    transfers = defaultdict(list)
    exercises = defaultdict(list)
    for e in events:
        target = exercises if e["topics"][0] == EX else transfers
        target[e["address"], e["transactionHash"]].append(e)
    buyers = buy_index(markets, transfers, swaps)
    for m in markets:
        token = m["token"]
        rows = [g for (t, _), g in exercises.items() if token == t]
        legs = [words(e["data"]) for g in rows for e in g]
        purchases = [b for (t, _), bs in buyers.items() if t == token for b in bs]
        m.update(
            transferEvents=sum(len(v) for (t, _), v in transfers.items() if t == token),
            vaultExerciseEvents=len(legs),
            exerciseTransactions=len(rows),
            exerciserAddresses=len({x[2] for x in legs}),
            strikePaidUsdcAtoms=sum(x[0] for x in legs),
            physicalNativeWei=sum(x[1] for x in legs),
            directPurchaseRecipients=len({wallet for (t, wallet), g in buyers.items() if t == token and g}),
            purchasePremiumNativeWei=sum(b["premiumWei"] for b in purchases if b["asset"] == "ETH"),
            purchasePremiumWethWei=sum(b["premiumWei"] for b in purchases if b["asset"] == "WETH"),
            positivePurchases=len(purchases),
            purchaseTransactions=len({b["tx"] for b in purchases}),
        )
    example = None
    ranked = sorted(exercises.items(), key=lambda item: order(item[1][0]))
    for rank, ((token, tx), evs) in enumerate(ranked, 1):
        leg = words(evs[0]["data"])
        wallet = addr(leg[2])
        burn = sum(n for e in transfers[token, tx] for fr, to, n in [transfer(e)] if (fr, to) == (wallet, ZERO))
        prior = [b for b in buyers[token, wallet] if tuple(b["at"]) < order(evs[0]) and b["tx"] != tx]
        if leg[0] and leg[1] and 0 < burn <= sum(b["raw"] for b in prior):
            example = proof(chain, events, token, evs, prior)
            example.update(exerciseOrder=rank, totalEarlierPurchaseCount=len(prior))
            break

    def digest(rows):
        return sha256(
            json.dumps(
                [
                    [e["blockHash"], order(e)[1], e["transactionHash"], e["address"], e["topics"], e["data"]]
                    for e in rows
                ],
                separators=(",", ":"),
            ).encode()
        ).hexdigest()

    return {
        "chainId": 1,
        "firstBlock": [FIRST, *chain.block(FIRST)],
        "lastBlock": [LAST, *chain.block(LAST)],
        "optionEventDigest": digest(events),
        "purchaseAndSwapEventDigest": digest(swaps),
        "uniqueExerciseTransactions": len({tx for _, tx in exercises}),
        "exerciserAddresses": len({words(e["data"])[2] for group in exercises.values() for e in group}),
        "markets": markets,
        "selected": example,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument("--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"))
    args = p.parse_args()
    print(json.dumps(result(Chain(args.rpc, args.cache)), indent=2))
