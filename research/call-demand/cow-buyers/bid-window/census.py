"""Read canonical GPv2 fills and compare each selected orderbook registration with its day's bid."""

import argparse
import gzip
import json
import math
import os
import statistics
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import capture as pilot


def scan(chain, page=150):
    dates = json.loads((pilot.RESEARCH / "rangecall-distance/market.json").read_text())["days"]
    existing = json.loads((HERE.parent / "results.json").read_text())
    assert [d["date"] for d in dates] == [
        (datetime(2026, 11, 5) + timedelta(days=i)).date().isoformat() for i in range(28)
    ]
    uids = set()
    native_uids = set()
    days = []
    candidates = []
    for day in dates:
        date = day["date"]
        bid, close = [{k: day[field][k] for k in ("timestamp", "hash", "block")} for field in ("bid", "late")]
        midnight = int(datetime.fromisoformat(date).replace(tzinfo=UTC).timestamp())
        assert [bid["timestamp"] - midnight, close["timestamp"] - midnight] == [7151, 86351]
        for anchor in (bid, close):
            assert chain.block(anchor["block"]) == (anchor["timestamp"], anchor["hash"])

        def batch(start, end=close["block"]):
            return pilot.logs(chain, pilot.COW, [pilot.TRADE], start, min(end, start + page - 1))

        with ThreadPoolExecutor(6) as pool:
            events = [
                e
                for group in pool.map(batch, range(bid["block"] + 1, close["block"] + 1, page))
                for e in group
            ]
        keys = [pilot.RANGES["log_key"](e) for e in events]
        assert keys == sorted(set(keys)) and all(
            e["address"].lower() == pilot.COW and e["topics"][0] == pilot.TRADE for e in events
        )
        digest = sha256(
            "".join(
                e["blockHash"] + e["transactionHash"] + e["logIndex"] + e["topics"][1] + e["data"]
                for e in events
            ).encode()
        ).hexdigest()
        decoded = [pilot.unpack(e) for e in events]
        pair = [r for r in decoded if r["sellToken"] == pilot.TOKEN0 and r["buyToken"] == pilot.TOKEN1]
        selected = [r for r in pair if pilot.LOW <= r["bought"] <= pilot.HIGH]
        for r in selected:
            r.update(date=date, timestamp=chain.block(r["block"])[0])
            assert chain.block(r["block"])[1] == r["blockHash"]
        all_day = {r["uid"] for r in decoded}
        native_day = {r["uid"] for r in pair}
        uids.update(all_day)
        native_uids.update(native_day)
        candidates.extend(selected)
        item = {
            "date": date,
            "bid": bid,
            "close": close,
            "tradeEvents": len(events),
            "uniqueOrdersAll": len(all_day),
            "nativePairFills": len(pair),
            "nativePairOrders": len(native_day),
            "bandFills": len(selected),
            "bandOrders": len({r["uid"] for r in selected}),
            "bandOwners": len({r["owner"] for r in selected}),
            "exact075Fills": sum(r["bought"] == pilot.EXACT for r in selected),
            "digest": digest,
        }
        if date in existing:
            assert all(
                item[k] == existing[date][k]
                for k in (
                    "tradeEvents",
                    "uniqueOrdersAll",
                    "nativePairFills",
                    "nativePairOrders",
                    "bandFills",
                    "bandOrders",
                    "bandOwners",
                    "exact075Fills",
                    "digest",
                )
            )
        days.append(item)
        print(date, len(events), len(selected), file=sys.stderr, flush=True)
    return {
        "days": days,
        "allUniqueUIDs": len(uids),
        "pairUniqueUIDs": len(native_uids),
        "candidates": candidates,
    }


def address(v):
    return (v or "0x" + "00" * 20).lower()


def uid_digest(order, domain):
    cast = pilot.cast
    types = "Order(address sellToken,address buyToken,address receiver,uint256 sellAmount,uint256 buyAmount,uint32 validTo,bytes32 appData,uint256 feeAmount,string kind,bool partiallyFillable,string sellTokenBalance,string buyTokenBalance)"
    abi = "o(bytes32,address,address,address,uint256,uint256,uint32,bytes32,uint256,bytes32,bool,bytes32,bytes32)"
    fields = [
        cast("keccak", types),
        order["sellToken"],
        order["buyToken"],
        address(order.get("receiver")),
        order["sellAmount"],
        order["buyAmount"],
        order["validTo"],
        order["appData"],
        order["feeAmount"],
        cast("keccak", order["kind"]),
        str(order["partiallyFillable"]).lower(),
        cast("keccak", order["sellTokenBalance"]),
        cast("keccak", order["buyTokenBalance"]),
    ]
    hash_order = cast("keccak", cast("abi-encode", abi, *fields))
    return cast("keccak", "0x1901" + domain[2:] + hash_order[2:])


def wallet(chain, owner, at):
    height = at["block"]
    pin = {"blockHash": at["hash"], "requireCanonical": True}
    internal = pilot.view(
        chain,
        pilot.VAULT,
        pilot.cast(
            "calldata", "getInternalBalance(address,address[])", owner, f"[{pilot.TOKEN0},{pilot.TOKEN1}]"
        ),
        height,
    )
    assert internal[:2] == [32, 2]

    def bal(token):
        return pilot.view(chain, token, pilot.cast("calldata", "balanceOf(address)", owner), height)[0]

    return {
        "usdc": bal(pilot.TOKEN0),
        "weth": bal(pilot.TOKEN1),
        "eth": int(chain.rpc("eth_getBalance", [owner, pin]), 16),
        "internalUSDC": internal[2],
        "internalWETH": internal[3],
    }


def attribute(chain, row, receiver, domain=None):
    r = chain.rpc("eth_getTransactionReceipt", [row["tx"]])
    assert r["transactionHash"] == row["tx"] and r["blockHash"] == row["blockHash"] and r["status"] == "0x1"
    trades = [
        pilot.unpack(l)
        for l in r["logs"]
        if l["address"].lower() == pilot.COW and l["topics"][0] == pilot.TRADE
    ]
    (event,) = [x for x in trades if x["logIndex"] == row["logIndex"]]
    assert all(event[k] == row[k] for k in event)
    changes = []
    for l in r["logs"]:
        tok = address(l["address"])
        t = l["topics"]
        if tok not in (pilot.TOKEN0, pilot.TOKEN1) or len(t) != 3 or t[0] != pilot.TRANSFER:
            continue
        sender, to = ["0x" + v[-40:] for v in t[1:]]
        if {row["owner"], receiver}.isdisjoint((sender, to)):
            continue
        changes.append([tok, sender, to, int(l["data"], 16)])
    direct = [
        [pilot.TOKEN0, row["owner"], pilot.COW, row["sold"]],
        [pilot.TOKEN1, pilot.COW, receiver, row["bought"]],
    ]
    exact = sorted(changes) == sorted(direct)
    same_wallet_order_count = sum(t["owner"] == row["owner"] for t in trades)
    siblings = []
    if exact and receiver == row["owner"] and len(trades) > 1 and domain:
        for other in trades:
            if other["uid"] == row["uid"]:
                continue
            o = pilot.public_order(chain, other["uid"])
            assert (
                o["uid"] == other["uid"]
                and address(o["owner"]) == other["owner"]
                and uid_digest(o, domain) == other["uid"][:66]
            )
            rec = address(o.get("receiver"))
            rec = rec if int(rec, 16) else other["owner"]
            siblings.append({"uid": other["uid"], "owner": other["owner"], "receiver": rec})
    isolated = len(trades) == 1 or (
        len(siblings) == len(trades) - 1
        and all(row["owner"] not in (t["owner"], t["receiver"]) for t in siblings)
    )

    return {
        "tradeEventsInTx": len(trades),
        "sameOwnerEventsInTx": same_wallet_order_count,
        "paymentAndReceiptMatch": exact,
        "directSingleTradeOwner": bool(exact and len(trades) == 1 and row["owner"] == receiver),
        "confirmedDirectOwner": bool(exact and receiver == row["owner"] and isolated),
        "siblingOrdersChecked": siblings,
        "outerPayer": r["from"],
        "userTransfers": changes,
    }


def details(chain, scan_result):
    days = {d["date"]: d for d in scan_result["days"]}
    rows = scan_result["candidates"]
    # Query each historical UID once. A missing CoW record stays in the denominator.
    from urllib.error import HTTPError

    def load(uid):
        try:
            return pilot.public_order(chain, uid)
        except HTTPError as exc:
            if exc.code not in (403, 404, 410):
                raise
            return {"missingHTTP": exc.code}

    uids = sorted({r["uid"] for r in rows})
    with ThreadPoolExecutor(4) as pool:
        orders = dict(zip(uids, pool.map(load, uids)))
    # Domain is constant across the two pinned endpoints, verified alongside settlement bytecode.
    anchor = scan_result["days"][0]["bid"]
    last = scan_result["days"][-1]["close"]
    domains = []
    codes = []
    for at in (anchor, last):
        chain_id = int(chain.rpc("eth_chainId", []), 16)
        assert chain_id == 1
        value = pilot.view(chain, pilot.COW, pilot.cast("calldata", "domainSeparator()"), at["block"])
        domains.append("0x" + f"{value[0]:064x}")
        codes.append(
            pilot.cast(
                "keccak",
                chain.rpc("eth_getCode", [pilot.COW, {"blockHash": at["hash"], "requireCanonical": True}]),
            )
        )
        assert pilot.view(chain, pilot.COW, pilot.cast("calldata", "vault()"), at["block"]) == [
            int(pilot.VAULT, 16)
        ]
    assert domains[0] == domains[1] and codes[0] == codes[1] != pilot.cast("keccak", "0x")
    keys = sorted({(r["owner"], r["date"]) for r in rows})
    with ThreadPoolExecutor(4) as pool:
        wallets = dict(zip(keys, pool.map(lambda k: wallet(chain, k[0], days[k[1]]["bid"]), keys)))

    def summarize(r):
        bid = days[r["date"]]["bid"]
        o = orders[r["uid"]]
        who = r["owner"]
        if "missingHTTP" in o:
            return {**r, "orderbook": o, "transfer": attribute(chain, r, who)}
        assert (
            o["uid"] == r["uid"]
            and address(o["owner"]) == who
            and address(o["settlementContract"]) == pilot.COW
        )
        assert [address(o[k]) for k in ("sellToken", "buyToken")] == [pilot.TOKEN0, pilot.TOKEN1]
        assert (
            int(r["uid"][-8:], 16) == o["validTo"] >= r["timestamp"]
            and uid_digest(o, domains[0]) == r["uid"][:66]
        )
        rec = address(o.get("receiver"))
        if int(rec, 16) == 0:
            rec = who
        creation = datetime.fromisoformat(o["creationDate"])
        micros = (creation - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1)
        order = {
            k: o[k]
            for k in (
                "creationDate",
                "validTo",
                "kind",
                "sellAmount",
                "buyAmount",
                "feeAmount",
                "partiallyFillable",
                "sellTokenBalance",
                "buyTokenBalance",
                "signingScheme",
                "status",
                "executedSellAmount",
                "executedBuyAmount",
                "executedFeeAmount",
                "executedFee",
                "executedFeeToken",
                "appData",
            )
        }
        order["receiver"] = o["receiver"]
        order["class"] = o.get("class")
        order["isLiquidityOrder"] = o.get("isLiquidityOrder")
        known = micros <= bid["timestamp"] * 10**6
        state = wallets[who, r["date"]]
        auth = {
            key: pilot.view(chain, pilot.COW, pilot.cast("calldata", sig, r["uid"]), bid["block"])[0]
            for key, sig in [("filledAmount", "filledAmount(bytes)"), ("preSignature", "preSignature(bytes)")]
        }

        return {
            **r,
            "orderbook": order,
            "receiver": rec,
            "uidFieldsVerified": True,
            "registrationBeforeOrAtBid": known,
            "registrationToFillMicroseconds": r["timestamp"] * 10**6 - micros,
            "bidBalances": state,
            "bidOnchain": auth,
            "transfer": attribute(chain, r, rec, domains[0]),
        }

    with ThreadPoolExecutor(4) as pool:
        result = list(pool.map(summarize, rows))
    return {k: v for k, v in scan_result.items() if k != "candidates"} | {
        "settlement": pilot.COW,
        "runtimeKeccak": codes[0],
        "domainSeparator": domains[0],
        "candidates": result,
    }


def inspect_registered(chain, r, day):
    """Check the original signed limit and resources; keep full-order funding and partial filling distinct."""
    from urllib.request import Request, urlopen

    bid, close = day["bid"], day["close"]
    owner = r["owner"]
    uid = r["uid"]
    o = pilot.public_order(chain, uid)
    assert (
        o["kind"] == "sell"
        and o["sellTokenBalance"] == o["buyTokenBalance"] == "erc20"
        and o["signingScheme"] == "eip712"
    )
    assert o["partiallyFillable"] and r["registrationBeforeOrAtBid"]
    view = lambda to, sig, *args: pilot.view(chain, to, pilot.cast("calldata", sig, *args), bid["block"])
    vault_relayer = f"0x{view(pilot.COW, 'vaultRelayer()')[0]:040x}"
    allowance = view(pilot.TOKEN0, "allowance(address,address)", owner, vault_relayer)[0]
    sig = bytes.fromhex(o["signature"][2:])
    assert len(sig) == 65 and sig[-1] in (27, 28)
    recover = uid[:66] + f"{sig[-1]:064x}" + sig[:64].hex()
    assert pilot.view(chain, "0x" + "00" * 19 + "01", recover, bid["block"]) == [int(owner, 16)]
    total, limit = int(o["sellAmount"]), int(o["buyAmount"])
    filled = r["bidOnchain"]["filledAmount"]
    remaining = total - filled
    assert 0 < remaining <= total and o["feeAmount"] == "0"
    available = min(remaining, r["bidBalances"]["usdc"], allowance)
    states, flows, weth_transfers = account_flow(chain, owner, bid, close)
    for tag, height in [("beforeSelected", r["block"] - 1), ("endOfSelectedBlock", r["block"])]:
        states[tag] = wallet(chain, owner, {"block": height, "hash": chain.block(height)[1]})

    assert states["bid"] == r["bidBalances"]
    assert r["transfer"]["confirmedDirectOwner"]
    # Retrieve all fills of the signed UID, including small fills outside the amount band, from the orderbook.
    # Verify every one against the canonical contract's actual transaction receipt.
    name = chain.cache / ("cow-fills-" + uid[2:] + ".json")
    if not name.exists():
        req = Request(
            "https://api.cow.fi/mainnet/api/v1/trades?orderUid=" + uid,
            headers={"User-Agent": "uhi-public-market-research"},
        )
        with urlopen(req, timeout=30) as resp:
            data = json.load(resp)
        name.write_text(json.dumps(data))
    entries = json.loads(name.read_text())
    all_fills = []
    for trade in entries:
        assert trade["orderUid"] == uid and address(trade["owner"]) == owner
        tx = chain.rpc("eth_getTransactionReceipt", [trade["txHash"]])
        (ev,) = [
            pilot.unpack(l)
            for l in tx["logs"]
            if address(l["address"]) == pilot.COW
            and l["topics"][0] == pilot.TRADE
            and int(l["logIndex"], 16) == trade["logIndex"]
        ]
        assert (
            ev["uid"] == uid
            and ev["block"] == trade["blockNumber"]
            and ev["blockHash"] == chain.block(ev["block"])[1]
        )
        assert ev["sold"] == int(trade["sellAmount"]) and ev["bought"] == int(trade["buyAmount"])
        all_fills.append(
            {k: ev[k] for k in ("block", "blockHash", "logIndex", "tx", "sold", "bought")}
            | {"timestamp": chain.block(ev["block"])[0]}
        )
    all_fills.sort(key=lambda a: (a["block"], a["logIndex"]))
    assert sum(x["sold"] for x in all_fills) == int(o["executedSellAmount"]) and sum(
        x["bought"] for x in all_fills
    ) == int(o["executedBuyAmount"])
    assert sum(x["sold"] for x in all_fills if x["block"] <= bid["block"]) == filled
    assert any(x["tx"] == r["tx"] and x["logIndex"] == r["logIndex"] for x in all_fills)

    def ceil(a, b):
        return -(-a // b)

    minimum = ceil(remaining * limit, total)
    prices = {}
    key = f"({pilot.TOKEN0},{pilot.TOKEN1},500,10,0x{'0' * 40})"
    # These quotes test resting limit marketability at the morning block, independent of RangeCall.
    for label, amount, max_sell in [
        ("target075", pilot.EXACT, pilot.EXACT * total // limit),
        ("entireRemaining", minimum, remaining),
        ("actualSlice", ceil(r["sold"] * limit, total), r["sold"]),
    ]:
        rates = {}
        for fee in (100, 500, 3000, 10000):
            rates[f"v3.{fee}"] = view(
                "0x61ffe014ba17989e743c5f6cb21bf9697530b21e",
                "quoteExactOutputSingle((address,address,uint256,uint24,uint160))",
                f"({pilot.TOKEN0},{pilot.TOKEN1},{amount},{fee},0)",
            )[0]
        rates["v4.500"] = view(
            "0x99bd42b2b22e531f283b7f8a86dfF631EB16A9D1",
            "quoteExactOutputSingle(((address,address,uint24,int24,address),bool,uint128,bytes))",
            f"({key},true,{amount},0x)",
        )[0]
        prices[label] = {
            "weth": amount,
            "limitUSDC": max_sell,
            "quoteUSDC": rates,
            "bestFitsSignedLimit": min(rates.values()) <= max_sell,
            "bestFitsWalletAndAllowance": min(rates.values()) <= min(allowance, r["bidBalances"]["usdc"]),
        }
    enoughAt = [x for x in flows if x["before"] < remaining <= x["after"]]
    return {
        "uid": uid,
        "recoveredSigner": owner,
        "signature": o["signature"],
        "vaultRelayer": vault_relayer,
        "allowanceAtBid": allowance,
        "remainingUSDCAtBid": remaining,
        "proRataMinRemainingWETH": minimum,
        "availableUSDCAtBid": available,
        "minWETHForSelectedFill": ceil(r["sold"] * limit, total),
        "fullFundingGapAtBid": max(0, remaining - r["bidBalances"]["usdc"]),
        "firstWalletAboveOriginalRemaining": enoughAt[0] if enoughAt else None,
        "confirmedDirect": True,
        "fillsForUID": all_fills,
        "walletStates": states,
        "usdcTransfers": flows,
        "wethTransfers": weth_transfers,
        "bidQuotes": prices,
    }


def account_flow(chain, owner, bid, close):
    states = {label: wallet(chain, owner, at) for label, at in (("bid", bid), ("close", close))}
    word = "0x" + f"{int(owner, 16):064x}"

    def movements(token, asset):
        logs_by_key = {}
        for topics in ([pilot.TRANSFER, word], [pilot.TRANSFER, None, word]):
            for item in pilot.logs(chain, token, topics, bid["block"] + 1, close["block"]):
                logs_by_key[pilot.RANGES["log_key"](item)] = item
        bal = states["bid"][asset]
        flow = []
        for (h, i), item in sorted(logs_by_key.items()):
            a, b = ("0x" + t[-40:] for t in item["topics"][1:])
            amt = int(item["data"], 16)
            prev = bal
            bal += amt * ((b == owner) - (a == owner))
            assert bal >= 0
            flow.append(
                {
                    "block": h,
                    "index": i,
                    "timestamp": chain.block(h)[0],
                    "tx": item["transactionHash"],
                    "from": a,
                    "to": b,
                    "raw": amt,
                    "before": prev,
                    "after": bal,
                }
            )
        if asset == "usdc":
            assert bal == states["close"][asset]
        # WETH9 deposit/withdrawal emits its own events, outside the ERC-20 transfer filter.
        return {"transfers": flow, "endFromTransferEvents": bal, "actualEnd": states["close"][asset]}

    return states, movements(pilot.TOKEN0, "usdc")["transfers"], movements(pilot.TOKEN1, "weth")


def summary(data):
    rows = data["candidates"]
    counts = data["days"]
    known = [r for r in rows if "registrationBeforeOrAtBid" in r]
    earliest = {}
    for r in sorted(known, key=lambda r: (r["block"], r["logIndex"])):
        earliest.setdefault(r["uid"], r)

    def wait(items):
        micro = sorted(r["registrationToFillMicroseconds"] for r in items)
        assert micro and min(micro) >= 0
        return {
            "uids": len(micro),
            "minimum": micro[0],
            "median": statistics.median(micro),
            "p90NearestRank": micro[math.ceil(0.9 * len(micro)) - 1],
            "maximum": micro[-1],
            "sameTimestamp": micro.count(0),
            "within60s": sum(v <= 60_000_000 for v in micro),
            "within5m": sum(v <= 300_000_000 for v in micro),
            "within60m": sum(v <= 3_600_000_000 for v in micro),
        }

    early = [r for r in known if r["registrationBeforeOrAtBid"]]
    normal = [r for r in earliest.values() if not r["orderbook"]["isLiquidityOrder"]]
    return {
        "dates": len(counts),
        "datesWithSelectedTrades": sum(d["bandFills"] > 0 for d in counts),
        "allTrades": sum(d["tradeEvents"] for d in counts),
        "allUIDs": data["allUniqueUIDs"],
        "nativePairTrades": sum(d["nativePairFills"] for d in counts),
        "nativePairUIDs": data["pairUniqueUIDs"],
        "selectedFills": len(rows),
        "selectedUIDs": len({r["uid"] for r in rows}),
        "selectedOwners": len({r["owner"] for r in rows}),
        "exact075Fills": sum(d["exact075Fills"] for d in counts),
        "knownOrderbookUIDs": len(earliest),
        "selectedFillsWithZeroFilledAndPresignAtBid": sum(not any(r["bidOnchain"].values()) for r in known),
        "preregisteredUIDs": len({r["uid"] for r in early}),
        "preregisteredOwners": len({r["owner"] for r in early}),
        "fullyFundedPreregistered": sum(x["fullFundingGapAtBid"] == 0 for x in data["registered"]),
        "confirmedDirectFills": sum(r["transfer"]["confirmedDirectOwner"] for r in known),
        "confirmedDirectOwners": len({r["owner"] for r in known if r["transfer"]["confirmedDirectOwner"]}),
        "nonLiquidityUIDs": len(normal),
        "nonLiquidityOwners": len({r["owner"] for r in normal}),
        "orderKinds": dict(Counter(r["orderbook"]["kind"] for r in earliest.values())),
        "cumulativeWaitingMicroseconds": {"all": wait(list(earliest.values())), "nonLiquidity": wait(normal)},
    }


def verify(data):
    rows = data["candidates"]
    identities = set()
    days = {d["date"]: d for d in data["days"]}
    assert len(days) == 28 and data["settlement"] == pilot.COW
    for d in days.values():
        on_day = [r for r in rows if r["date"] == d["date"]]
        assert (
            d["bandFills"] == len(on_day)
            and d["bandOrders"] == len({r["uid"] for r in on_day})
            and d["bandOwners"] == len({r["owner"] for r in on_day})
        )
        assert d["exact075Fills"] == sum(r["bought"] == pilot.EXACT for r in on_day)
        assert (
            d["bid"]["timestamp"] % 86400 == 7151
            and d["close"]["timestamp"] % 86400 == 86351
            and len(d["digest"]) == 64
        )
    for r in rows:
        day = days[r["date"]]
        key = (r["block"], r["logIndex"])
        assert key not in identities
        identities.add(key)
        assert (
            day["bid"]["block"] < r["block"] <= day["close"]["block"]
            and day["bid"]["timestamp"] < r["timestamp"] <= day["close"]["timestamp"]
        )
        assert (
            "0x" + r["uid"][66:106] == r["owner"]
            and [r["sellToken"], r["buyToken"]] == [pilot.TOKEN0, pilot.TOKEN1]
            and pilot.LOW <= r["bought"] <= pilot.HIGH
        )
        o = r["orderbook"]
        if "missingHTTP" in o:
            continue
        assert (
            uid_digest({**o, "sellToken": r["sellToken"], "buyToken": r["buyToken"]}, data["domainSeparator"])
            == r["uid"][:66]
        )
        assert int(r["uid"][-8:], 16) == o["validTo"] >= r["timestamp"]
        creation = datetime.fromisoformat(o["creationDate"])
        micros = (creation - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1)
        assert r["registrationBeforeOrAtBid"] == (micros <= day["bid"]["timestamp"] * 10**6)
        assert r["registrationToFillMicroseconds"] == r["timestamp"] * 10**6 - micros
        if r["transfer"]["confirmedDirectOwner"]:
            assert (
                r["owner"] == r["receiver"]
                and r["transfer"]["paymentAndReceiptMatch"]
                and r["transfer"]["sameOwnerEventsInTx"] == 1
            )
            assert len(r["transfer"]["siblingOrdersChecked"]) + 1 == r["transfer"]["tradeEventsInTx"]
            assert all(
                r["owner"] not in (x["owner"], x["receiver"]) for x in r["transfer"]["siblingOrdersChecked"]
            )
            expected = [
                [pilot.TOKEN0, r["owner"], pilot.COW, r["sold"]],
                [pilot.TOKEN1, pilot.COW, r["owner"], r["bought"]],
            ]
            assert sorted(r["transfer"]["userTransfers"]) == sorted(expected)
    early = {r["uid"]: r for r in rows if r.get("registrationBeforeOrAtBid")}
    assert set(early) == {x["uid"] for x in data["registered"]}
    for x in data["registered"]:
        r = early[x["uid"]]
        o = r["orderbook"]
        bid = r["bidBalances"]
        assert (
            r["transfer"]["confirmedDirectOwner"]
            and r["owner"] == x["recoveredSigner"]
            and o["partiallyFillable"]
            and o["kind"] == "sell"
        )
        total, limit = int(o["sellAmount"]), int(o["buyAmount"])
        assert x["remainingUSDCAtBid"] == total - r["bidOnchain"]["filledAmount"] and x[
            "availableUSDCAtBid"
        ] == min(x["remainingUSDCAtBid"], bid["usdc"], x["allowanceAtBid"])
        assert x["fullFundingGapAtBid"] == max(0, x["remainingUSDCAtBid"] - bid["usdc"])
        assert x["minWETHForSelectedFill"] == -(-r["sold"] * limit // total) <= r["bought"]
        fills = x["fillsForUID"]
        assert sum(f["sold"] for f in fills) == int(o["executedSellAmount"]) and sum(
            f["bought"] for f in fills
        ) == int(o["executedBuyAmount"])
        assert (
            sum(f["sold"] for f in fills if f["block"] <= days[r["date"]]["bid"]["block"])
            == r["bidOnchain"]["filledAmount"]
        )
        assert x["walletStates"]["bid"] == bid
        for asset, changes in [("usdc", x["usdcTransfers"]), ("weth", x["wethTransfers"]["transfers"])]:
            balance = bid[asset]
            for t in changes:
                assert (
                    t["before"] == balance
                    and balance + t["raw"] * ((t["to"] == r["owner"]) - (t["from"] == r["owner"]))
                    == t["after"]
                )
                balance = t["after"]
            assert balance == x["walletStates"]["close"][asset]
        for v in x["bidQuotes"].values():
            assert set(v["quoteUSDC"]) == {"v3.100", "v3.500", "v3.3000", "v3.10000", "v4.500"}
            minimum = min(v["quoteUSDC"].values())
            assert v["bestFitsSignedLimit"] == (minimum <= v["limitUSDC"]) and v[
                "bestFitsWalletAndAllowance"
            ] == (minimum <= min(bid["usdc"], x["allowanceAtBid"]))
        assert x["bidQuotes"]["target075"]["limitUSDC"] == pilot.EXACT * total // limit
    if data["registered"]:
        import runpy

        fresh_node = runpy.run_path(str(pilot.RESEARCH.parent / "demo/rangecall/run.py"))["fresh_node"]
        with fresh_node() as evm:
            for x in data["registered"]:
                sig = bytes.fromhex(x["signature"][2:])
                assert len(sig) == 65 and sig[-1] in (27, 28)
                raw = x["uid"][:66] + f"{sig[-1]:064x}" + sig[:64].hex()
                recovered = evm.rpc("eth_call", {"to": "0x" + "00" * 19 + "01", "data": raw}, "latest")
                assert int(recovered, 16) == int(x["recoveredSigner"], 16)
    assert data["summary"] == summary(data)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    action = p.add_mutually_exclusive_group(required=True)
    action.add_argument("--out", type=Path, help="Read the archive and write gzipped evidence")
    action.add_argument(
        "--verify", type=Path, help="Verify the saved ledger and recompute statistics offline"
    )
    p.add_argument("--cache", type=Path, help="Writable cache for public RPC and API responses")
    p.add_argument(
        "--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
    )
    a = p.parse_args()
    if a.out:
        if not a.cache:
            p.error("--out requires --cache")
        chain = pilot.V4["Chain"](a.rpc, a.cache)
        out = details(chain, scan(chain))
        by_day = {d["date"]: d for d in out["days"]}
        out["registered"] = [
            inspect_registered(chain, r, by_day[r["date"]])
            for r in out["candidates"]
            if r.get("registrationBeforeOrAtBid")
        ]
        out["summary"] = summary(out)
    else:
        out = json.loads(gzip.decompress(a.verify.read_bytes()))
    verify(out)
    if a.out:
        a.out.write_bytes(gzip.compress(json.dumps(out, separators=(",", ":")).encode(), mtime=0))
    print(json.dumps(out["summary"], indent=2))
