"""Refresh the two frozen CoW owners at native FloorRange funding and escrow return."""

import argparse
import gzip
import json
import os
import runpy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
CENSUS = runpy.run_path(str(HERE.parents[1] / "call-demand/cow-buyers/bid-window/census.py"))
AAVE = runpy.run_path(str(HERE.parent / "aave/capture.py"))
P = CENSUS["pilot"]
USDC, WETH = P.TOKEN0, P.TOKEN1


def movements(chain, owner, start, end):
    who = "0x" + f"{int(owner, 16):064x}"
    wrap = P.cast("keccak", "Deposit(address,uint256)")
    unwrap = P.cast("keccak", "Withdrawal(address,uint256)")
    events = {}
    for token in (USDC, WETH):
        filters = [[P.TRANSFER, who], [P.TRANSFER, None, who]]
        if token == WETH:
            filters.append([[wrap, unwrap], who])
        for topics in filters:
            for e in P.logs(chain, token, topics, start + 1, end):
                h, i = P.RANGES["log_key"](e)
                stamp, block_hash = chain.block(h)
                assert e["blockHash"] == block_hash
                t = e["topics"]
                if t[0] == P.TRANSFER:
                    frm, to = ["0x" + v[-40:] for v in t[1:]]
                    kind = "transfer"
                else:
                    assert t[1] == who and t[0] in (wrap, unwrap)
                    frm, to = (None, owner) if t[0] == wrap else (owner, None)
                    kind = "deposit" if t[0] == wrap else "withdrawal"
                events[h, i] = dict(
                    block=h,
                    index=i,
                    transactionIndex=int(e["transactionIndex"], 16),
                    hash=block_hash,
                    timestamp=stamp,
                    tx=e["transactionHash"],
                    kind=kind,
                    asset="usdc" if token == USDC else "weth",
                    sender=frm,
                    receiver=to,
                    raw=int(e["data"], 16),
                )
    return [events[k] for k in sorted(events)]


def capture(chain):
    assert int(chain.rpc("eth_chainId", []), 16) == 1
    with gzip.open(HERE.parents[1] / "call-demand/cow-buyers/bid-window/results.json.gz") as f:
        census = json.load(f)
    native = {r["date"]: r for r in AAVE["OBS"]}

    def case(reg):
        (r,) = [r for r in census["candidates"] if r["uid"] == reg["uid"]]
        uid, owner, day = r["uid"], r["owner"], native[r["date"]]
        order = P.public_order(chain, uid)
        start, end = day["funding"][0], day["closeGas"][0]

        def anchor(h):
            timestamp, block_hash = chain.block(h)
            return dict(block=h, hash=block_hash, timestamp=timestamp)

        anchors = {
            k: anchor(h)
            for k, h in [
                ("funding", start),
                ("selected", r["block"]),
                ("lpExit", day["closingMark"][0]),
                ("claim", end),
            ]
        }
        assert [anchors[k]["hash"] for k in ("funding", "selected", "lpExit", "claim")] == [
            day["funding"][1],
            r["blockHash"],
            day["closingMark"][1],
            day["closeGas"][1],
        ]
        call = lambda to, sig, *args: P.view(chain, to, P.cast("calldata", sig, *args), start)[0]
        domain = f"0x{call(P.COW, 'domainSeparator()'):064x}"
        assert domain == census["domainSeparator"] and CENSUS["uid_digest"](order, domain) == uid[:66]
        sig = bytes.fromhex(order["signature"][2:])
        recovered = P.view(chain, "0x" + "00" * 19 + "01", uid[:66] + f"{sig[-1]:064x}" + sig[:64].hex(), start)
        assert len(sig) == 65 and sig[-1] in (27, 28) and recovered == [int(owner, 16)]
        assert (
            order["signature"] == reg["signature"]
            and order["owner"].lower() == order["receiver"].lower() == owner
        )
        assert uid[66:106] == owner[2:] and int(uid[106:], 16) == order["validTo"]
        assert order["sellToken"].lower() == USDC and order["buyToken"].lower() == WETH
        assert order["kind"] == "sell" and order["partiallyFillable"] and order["signingScheme"] == "eip712"
        assert order["sellTokenBalance"] == order["buyTokenBalance"] == "erc20" and order["feeAmount"] == "0"
        assert (
            datetime.fromisoformat(order["creationDate"]).timestamp()
            <= anchors["funding"]["timestamp"]
            < order["validTo"]
        )
        relayer = f"0x{call(P.COW, 'vaultRelayer()'):040x}"
        assert relayer == reg["vaultRelayer"]
        filled = call(P.COW, "filledAmount(bytes)", uid)
        assert filled == 0
        allowance = call(USDC, "allowance(address,address)", owner, relayer)
        wallets = {k: CENSUS["wallet"](chain, owner, anchors[k]) for k in ("funding", "selected", "claim")}
        events = movements(chain, owner, start, end)
        balances = {key: wallets["funding"][key] for key in ("usdc", "weth")}
        for e in events:
            key = e["asset"]
            e["before"] = balances[key]
            balances[key] += e["raw"] * ((e["receiver"] == owner) - (e["sender"] == owner))
            e["after"] = balances[key]
            assert e["after"] >= 0
        for k in balances:
            assert balances[k] == wallets["claim"][k]
            before = [e["after"] for e in events if e["asset"] == k and e["block"] <= r["block"]]
            assert (before[-1] if before else wallets["funding"][k]) == wallets["selected"][k]
        fills = []
        for known in reg["fillsForUID"]:
            receipt = chain.rpc("eth_getTransactionReceipt", [known["tx"]])
            assert receipt["status"] == "0x1"
            (event,) = [
                P.unpack(e)
                for e in receipt["logs"]
                if e["address"].lower() == P.COW and e["topics"][0] == P.TRADE and P.unpack(e)["uid"] == uid
            ]
            assert all(event[k] == v for k, v in known.items() if k != "timestamp")
            assert chain.block(event["block"]) == (known["timestamp"], event["blockHash"])
            if start < event["block"] <= end:
                pair = [
                    (e["asset"], e["sender"], e["receiver"], e["raw"]) for e in events if e["tx"] == known["tx"]
                ]
                assert sorted(pair) == sorted(
                    [("usdc", owner, P.COW, event["sold"]), ("weth", P.COW, owner, event["bought"])]
                )
            fills.append(
                dict(
                    **known,
                    transactionIndex=int(receipt["transactionIndex"], 16),
                    tradeFeeUSDC=event["fee"],
                    outerPayer=receipt["from"],
                )
            )
        assert [sum(f[k] for f in fills) for k in ("sold", "bought")] == [
            int(order[k]) for k in ("executedSellAmount", "executedBuyAmount")
        ]
        pin = {"blockHash": anchors["claim"]["hash"], "requireCanonical": True}
        return dict(
            date=r["date"],
            owner=owner,
            uid=uid,
            selectedTx=r["tx"],
            anchors=anchors,
            vaultRelayer=relayer,
            allowance=allowance,
            filledUSDC=filled,
            wallets=wallets,
            events=events,
            allFills=fills,
            signedOrder={
                k: order[k]
                for k in (
                    "creationDate",
                    "validTo",
                    "receiver",
                    "kind",
                    "partiallyFillable",
                    "signingScheme",
                    "sellTokenBalance",
                    "buyTokenBalance",
                    "feeAmount",
                    "sellAmount",
                    "buyAmount",
                    "executedFee",
                    "executedFeeToken",
                )
            },
            claimAave=AAVE["grouped_read"](chain, pin, end),
        )

    with ThreadPoolExecutor(2) as pool:
        result = list(pool.map(case, census["registered"]))
    assert [r["date"] for r in result] == ["2026-11-12", "2026-11-20"]
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
    )
    parser.add_argument("--cache", type=Path, default=Path("/tmp/uhi-floor-standing"))
    args = parser.parse_args()
    print(json.dumps(capture(P.V4["Chain"](args.rpc, args.cache)), indent=2))
