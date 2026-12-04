"""Reconcile the selected CoW settlement order fills with wallet payments and receipts."""

import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import cache
from hashlib import sha256
from pathlib import Path
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parents[1]
sys.path.insert(0, str(RESEARCH / "rangecall-new-v3-ranges"))
from deposits import RANGES, TOKEN0, TOKEN1, V4, logs, view

COW = "0x9008d19f58aabd9ed0d60971565aa8510560ab41"
TRADE = RANGES["keccak"]("Trade(address,address,address,uint256,uint256,uint256,bytes)")
LOW, HIGH, EXACT = [v * 10**16 for v in (70, 80, 75)]


def unpack(log):
    words = V4["WORDS"](log["data"])
    offset = words[5]
    assert len(log["topics"]) == 2 and offset == 192 and words[offset // 32] == 56
    uid = "0x" + log["data"][2 + 2 * (offset + 32) : 2 + 2 * (offset + 32 + 56)]
    owner = "0x" + log["topics"][1][-40:]
    assert "0x" + uid[66:106] == owner and len(uid) == 114
    return {
        "block": int(log["blockNumber"], 16),
        "blockHash": log["blockHash"],
        "tx": log["transactionHash"],
        "logIndex": int(log["logIndex"], 16),
        "owner": owner,
        "uid": uid,
        "sellToken": f"0x{words[0]:040x}",
        "buyToken": f"0x{words[1]:040x}",
        "sold": words[2],
        "bought": words[3],
        "fee": words[4],
    }


def windows(chain, page_size):
    days = json.loads((RESEARCH / "rangecall-distance/market.json").read_text())["days"]
    out = {}
    for day in (x for x in days if x["date"] in ("2026-11-06", "2026-11-15")):
        bid, close = day["bid"], day["late"]
        assert chain.block(bid["block"]) == (bid["timestamp"], bid["hash"]) and chain.block(
            close["block"]
        ) == (close["timestamp"], close["hash"])

        runtimes = []
        for endpoint in (bid, close):
            pin = {"blockHash": endpoint["hash"], "requireCanonical": True}
            code = chain.rpc("eth_getCode", [COW, pin])
            assert code != "0x"
            runtimes.append(cast("keccak", code))
            assert view(chain, COW, cast("calldata", "vault()"), endpoint["block"]) == [int(VAULT, 16)]
        assert runtimes[0] == runtimes[1]

        def page(start, last=close["block"]):
            return logs(chain, COW, [TRADE], start, min(start + page_size - 1, last))

        with ThreadPoolExecutor(4) as workers:
            events = [
                e
                for batch in workers.map(page, range(bid["block"] + 1, close["block"] + 1, page_size))
                for e in batch
            ]
        keys = [RANGES["log_key"](e) for e in events]
        assert keys == sorted(set(keys))
        decoded = [unpack(e) for e in events]
        native = [r for r in decoded if r["sellToken"] == TOKEN0 and r["buyToken"] == TOKEN1]
        selected = [r for r in native if LOW <= r["bought"] <= HIGH]
        digest = sha256(
            "".join(
                e["blockHash"] + e["transactionHash"] + e["logIndex"] + e["topics"][1] + e["data"]
                for e in events
            ).encode()
        ).hexdigest()
        evidence = [prove(chain, bid, close, row) for row in selected]
        owners = {r["owner"]: r for r in evidence}
        bands = {"belowPremium": 0, "premiumThrough10": 0, "above10BelowBill": 0, "atLeastBill": 0}
        for r in owners.values():
            balance = r["balances"]["bid"]["usdc"]
            bucket = (
                "belowPremium"
                if balance < 3760085
                else "premiumThrough10"
                if balance <= 10_000_000
                else "above10BelowBill"
                if balance < r["sold"]
                else "atLeastBill"
            )
            bands[bucket] += 1
        out[day["date"]] = {
            "bid": bid,
            "close": close,
            "tradeEvents": len(events),
            "settlementRuntimeKeccak": runtimes[0],
            "uniqueOrdersAll": len({r["uid"] for r in decoded}),
            "nativePairOrders": len({r["uid"] for r in native}),
            "nativePairFills": len(native),
            "bandFills": len(selected),
            "bandOrders": len({r["uid"] for r in selected}),
            "bandOwners": len({r["owner"] for r in selected}),
            "exact075Fills": sum(r["bought"] == EXACT for r in selected),
            "digest": digest,
            "confirmedDirectOwners": len(owners),
            "bidWalletBuckets": bands,
            "rows": evidence,
        }
    return out


@cache
def cast(*args):
    return subprocess.check_output(["cast", *map(str, args)], text=True).strip()


VAULT = "0xba12222222228d8ba445958a75a0704d566bf2c8"
TRANSFER = RANGES["keccak"]("Transfer(address,address,uint256)")
SETTLE = "settle(address[],uint256[],(uint256,uint256,address,uint256,uint256,uint32,bytes32,uint256,uint256,uint256,bytes)[],(address,uint256,bytes)[][3])"


def movements(chain, row, bid, close):
    owner = row["owner"]
    w = "0x" + f"{int(owner, 16):064x}"
    history = []
    for topics in ([TRANSFER, w], [TRANSFER, None, w]):
        history.extend(logs(chain, TOKEN0, topics, bid["block"] + 1, close["block"]))

    def snapshot(h):
        tag = {"blockHash": chain.block(h)[1], "requireCanonical": True}
        token = [
            view(chain, t, cast("calldata", "balanceOf(address)", owner), h)[0] for t in (TOKEN0, TOKEN1)
        ]
        internal = view(
            chain,
            VAULT,
            cast("calldata", "getInternalBalance(address,address[])", owner, f"[{TOKEN0},{TOKEN1}]"),
            h,
        )
        assert internal[:2] == [32, 2]
        native = int(chain.rpc("eth_getBalance", [owner, tag]), 16)
        return {
            "block": h,
            "hash": tag["blockHash"],
            "usdc": token[0],
            "weth": str(token[1]),
            "nativeETH": str(native),
            "vaultInternalUSDC": internal[2],
            "vaultInternalWETH": str(internal[3]),
        }

    states = {
        k: snapshot(h)
        for k, h in (
            ("bid", bid["block"]),
            ("before", row["block"] - 1),
            ("after", row["block"]),
            ("close", close["block"]),
        )
    }
    # A self transfer appears in both log filters. Reconcile once by log identity.
    unique = {RANGES["log_key"](l): l for l in history}
    opening = states["bid"]["usdc"]
    receipts = []
    last_balance = opening
    for (h, i), l in sorted(unique.items()):
        previous = last_balance
        sender, recipient = ("0x" + t[-40:] for t in l["topics"][1:3])
        amt = int(l["data"], 16)
        last_balance += amt * ((recipient == owner) - (sender == owner))
        assert last_balance >= 0
        receipts.append(
            {
                "block": h,
                "index": i,
                "timestamp": chain.block(h)[0],
                "tx": l["transactionHash"],
                "from": sender,
                "to": recipient,
                "raw": amt,
                "before": previous,
                "after": last_balance,
            }
        )
    assert last_balance == states["close"]["usdc"]
    assert states["before"]["usdc"] - states["after"]["usdc"] == row["sold"]
    assert int(states["after"]["weth"]) - int(states["before"]["weth"]) == row["bought"]
    return states, receipts


def public_order(chain, uid):
    path = chain.cache / ("cow-order-" + uid[2:] + ".json")
    if not path.exists():
        req = Request(
            "https://api.cow.fi/mainnet/api/v1/orders/" + uid,
            headers={"User-Agent": "uhi-public-market-research"},
        )
        with urlopen(req, timeout=25) as resp:
            data = json.load(resp)
        path.write_text(json.dumps(data))
    return json.loads(path.read_text())


def prove(chain, bid, close, row):
    o = public_order(chain, row["uid"])
    owner = row["owner"]
    r = chain.rpc("eth_getTransactionReceipt", [row["tx"]])
    tx = chain.rpc("eth_getTransactionByHash", [row["tx"]])
    assert (
        r["blockHash"] == tx["blockHash"] == row["blockHash"] == chain.block(row["block"])[1]
        and r["status"] == "0x1"
    )
    trade_logs = [unpack(e) for e in r["logs"] if e["address"].lower() == COW and e["topics"][0] == TRADE]
    assert len(trade_logs) == 1 and trade_logs[0] == row
    assert o["owner"].lower() == o["receiver"].lower() == owner and o["settlementContract"].lower() == COW
    assert o["uid"] == row["uid"] and o["status"] == "fulfilled" and o["signingScheme"] == "eip712"
    assert (
        o["kind"] == "sell"
        and o["partiallyFillable"] is False
        and o["buyTokenBalance"] == o["sellTokenBalance"] == "erc20"
    )
    assert [int(o[k]) for k in ("executedSellAmount", "executedBuyAmount", "executedFeeAmount")] == [
        row["sold"],
        row["bought"],
        row["fee"],
    ]

    def word(b, off):
        return int.from_bytes(b[off : off + 32], "big")

    # The observed solver wrapper passes (settlement, encoded settle call, ...).
    # Bind the embedded slice by its ABI offset and length, not a selector substring.
    outer = bytes.fromhex(tx["input"][2:])
    wrapper = outer[4:]
    assert word(wrapper, 0) == int(COW, 16)
    offset = word(wrapper, 32)
    inner = wrapper[offset + 32 : offset + 32 + word(wrapper, offset)]
    assert inner[:4].hex() == cast("sig", SETTLE)[2:] and len(inner) == word(wrapper, offset)
    body = inner[4:]
    tokens = word(body, 0)
    arr = word(body, 64)
    assert word(body, arr) == len(trade_logs) == 1
    order_at = arr + 32 + word(body, arr + 32)
    args = [word(body, order_at + i * 32) for i in range(11)]
    sell, buy, receiver, amount, minimum, valid, app, fee, flags, filled, sig_off = args
    assert sell < word(body, tokens) and buy < word(body, tokens)
    assert [word(body, tokens + 32 + 32 * i) for i in (sell, buy)] == [int(TOKEN0, 16), int(TOKEN1, 16)]
    assert (
        receiver == int(owner, 16)
        and amount == filled == row["sold"]
        and minimum == int(o["buyAmount"])
        and minimum <= row["bought"]
    )
    assert (
        valid == int(o["validTo"]) == int(row["uid"][-8:], 16)
        and app == int(o["appData"], 16)
        and fee == 0
        and flags == 0
    )
    begin = order_at + sig_off
    sig = body[begin + 32 : begin + 32 + word(body, begin)]
    assert len(sig) == 65 and "0x" + sig.hex() == o["signature"]
    domain_sig = "EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"
    dom = cast(
        "keccak",
        cast(
            "abi-encode",
            "d(bytes32,bytes32,bytes32,uint256,address)",
            cast("keccak", domain_sig),
            cast("keccak", "Gnosis Protocol"),
            cast("keccak", "v2"),
            1,
            COW,
        ),
    )
    bid_auth = {
        sig: view(chain, COW, cast("calldata", sig, row["uid"]), bid["block"])[0]
        for sig in ("preSignature(bytes)", "filledAmount(bytes)")
    }
    assert tuple(bid_auth.values()) == (0, 0)
    assert view(chain, COW, cast("calldata", "domainSeparator()"), row["block"]) == [int(dom, 16)]
    assert view(chain, COW, cast("calldata", "vault()"), bid["block"]) == [int(VAULT, 16)]
    type_hash = cast(
        "keccak",
        "Order(address sellToken,address buyToken,address receiver,uint256 sellAmount,uint256 buyAmount,uint32 validTo,bytes32 appData,uint256 feeAmount,string kind,bool partiallyFillable,string sellTokenBalance,string buyTokenBalance)",
    )
    order_type = "o(bytes32,address,address,address,uint256,uint256,uint32,bytes32,uint256,bytes32,bool,bytes32,bytes32)"
    hashed = cast(
        "keccak",
        cast(
            "abi-encode",
            order_type,
            type_hash,
            TOKEN0,
            TOKEN1,
            owner,
            amount,
            minimum,
            valid,
            o["appData"],
            fee,
            cast("keccak", "sell"),
            "false",
            cast("keccak", "erc20"),
            cast("keccak", "erc20"),
        ),
    )
    digest = cast("keccak", "0x1901" + dom[2:] + hashed[2:])
    assert digest == row["uid"][:66]
    recover = digest + f"{sig[-1]:064x}" + sig[:64].hex()
    assert view(chain, "0x" + "00" * 19 + "01", recover, row["block"]) == [int(owner, 16)]
    user_transfers = []
    for l in r["logs"]:
        if l["topics"][0] != TRANSFER or len(l["topics"]) != 3:
            continue
        addr = l["address"].lower()
        a, b = ("0x" + w[-40:] for w in l["topics"][1:3])
        if owner in (a, b) and addr in (TOKEN0, TOKEN1):
            user_transfers.append([addr, a, b, int(l["data"], 16), int(l["logIndex"], 16)])
    assert [x[:4] for x in user_transfers] == [
        [TOKEN0, owner, COW, row["sold"]],
        [TOKEN1, COW, owner, row["bought"]],
    ]
    assert not any(l["address"].lower() == "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640" for l in r["logs"])
    states, cash = movements(chain, row, bid, close)
    timestamp = chain.block(row["block"])[0]
    creation = datetime.fromisoformat(o["creationDate"])
    assert bid["timestamp"] < creation.timestamp() <= timestamp < valid < close["timestamp"]
    return {
        **row,
        "timestamp": timestamp,
        "receiver": o["receiver"],
        "orderbook": {
            k: o[k]
            for k in (
                "creationDate",
                "signingScheme",
                "signature",
                "validTo",
                "class",
                "kind",
                "buyAmount",
                "sellAmount",
                "appData",
                "feeAmount",
                "partiallyFillable",
                "sellTokenBalance",
                "buyTokenBalance",
                "executedFeeAmount",
                "executedFee",
                "executedFeeToken",
                "executedSellAmountBeforeFees",
                "gasCost",
            )
        },
        "orderDigest": digest,
        "bidAuthorization": bid_auth,
        "outerPayer": tx["from"],
        "wrapper": tx["to"],
        "settleCalldataKeccak": cast("keccak", "0x" + inner.hex()),
        "flags": flags,
        "userTransfers": user_transfers,
        "balances": states,
        "usdcMovements": cash,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument(
        "--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
    )
    p.add_argument("--page-blocks", type=int, default=150)
    a = p.parse_args()
    assert 0 < a.page_blocks <= 1000
    chain = V4["Chain"](a.rpc, a.cache)
    assert int(chain.rpc("eth_chainId", []), 16) == 1
    print(json.dumps(windows(chain, a.page_blocks), indent=2))
