"""Recover the saved private signatures and reconcile both protocols' receipts without an archive."""

import argparse
import gzip
import json
from pathlib import Path

from study import HERE, TARGET, d, f, plan

# isort: split
# study loads the established fork and Safe helpers.
from safe_order_proof import recover_signed_call, topic


def events(items, emitter, signature):
    selector = d.cast("keccak", signature)
    return [
        (log["topics"][1:], d.words(log["data"]))
        for item in items
        for log in item["receipt"]["logs"]
        if log["address"].lower() == emitter.lower() and log["topics"][0] == selector
    ]


def verify(s):
    h = s["historical"]
    assert (
        h["tokenId"] == 1409991
        and h["height"] == 26478650
        and h["hash"] == "0xc967e3b096e676f7d0c19af00486644b319d462ac26f68b1db250b44b92623ec"
    )
    who, owner, hook, nft = s["safe"].lower(), s["signer"].lower(), s["hook"].lower(), s["disposableNft"]
    z, p, branches = s["initial"], s["unsigned"], s["branches"]
    assert who != h["owner"].lower() and nft != h["tokenId"] and p["safe"].lower() == who and p["nft"] == nft
    assert (
        p["chainId"] == 31337
        and p["series"] == 1
        and p["hook"].lower() == hook
        and p["simulation"]["status"] == "succeeded"
    )
    assert (
        h["ticks"] == z["ticks"] == p["ticks"] == [200820, 201360]
        and h["liquidity"] == z["liquidity"] == p["liquidity"]
    )
    lo, hi = h["ticks"]
    units = h["liquidity"]
    assert (
        z["v3Sqrt"] == h["v3Sqrt"]
        and p["destinationSqrt"] == h["v4Sqrt"]
        and z["hookTick"] == h["v4Tick"] == 201485
    )
    assert h["v3Tick"] == 201468 and z["v3Tick"] == h["v3Tick"] and min(h["v3Tick"], h["v4Tick"]) >= hi
    assert (
        h["v4Tick"] - hi >= 100
        and z["wallet"] == [0, 0]
        and z["hookAllowance"] == z["hookShares"] == z["hookLiquidity"] == 0
    )
    liquidity, principal, deposit, mid = plan.opening_lot(lo, hi, TARGET)
    assert (
        p["requestedAtMidpoint"] == TARGET
        and p["midpointTick"] == (lo + hi) // 2
        and mid == p["midpointWethWei"] >= TARGET
    )
    assert (liquidity - 1) * (plan.sqrt_tick(p["midpointTick"]) - plan.sqrt_tick(lo)) // plan.Q96 < TARGET
    assert (
        liquidity == p["migratedLiquidity"]
        and p["remainingLiquidity"] == units - liquidity
        and principal + 1 == deposit == p["callerBudgetWei"] == p["depositWethWei"]
    )
    assert (
        p["removedWethPrincipalWei"] == principal
        and p["fromOlderOwedOrFeesWei"] == 1
        and p["collectRaw"] == [0, deposit]
    )
    assert (
        z["storedOwed"] == p["storedOwed"]
        and z["newFees"] == p["newFees"]
        and min(z["storedOwed"] + z["newFees"]) > 0
    )
    residual = [a + b - dust for a, b, dust in zip(z["storedOwed"], z["newFees"], [0, 1])]
    assert p["expectedRemainingOwedRaw"] == residual and all(s["plannerDenials"].values())
    transfer = "Transfer(address,address,uint256)"
    mint = s["sourceMint"]
    assert events([mint], plan.PM, transfer) == [([topic(0), topic(who), topic(nft)], [])]
    decrease = "DecreaseLiquidity(uint256,uint128,uint256,uint256)"
    (staged,) = events([s["priorStagedDecrease"]], plan.PM, decrease)
    assert staged[0] == [topic(nft)] and staged[1][0] > 0 and 0 < staged[1][2] < z["storedOwed"][1]
    (increase,) = events([mint], plan.PM, "IncreaseLiquidity(uint256,uint128,uint256,uint256)")
    assert increase[0] == [topic(nft)] and increase[1][0] == units + staged[1][0]
    for item in [mint, s["priorStagedDecrease"], s["opening"]]:
        f.verify_envelope(item)
        assert item["receipt"]["transactionHash"] == item["hash"] and item["status"] == 1
    (opening,) = events(
        [s["opening"]], hook, "SeriesOpened(uint256,address,int24,int24,uint40,uint40,uint40,uint16,uint128)"
    )
    assert opening[0][0] == topic(1) and opening[1][:2] == [lo, hi] and opening[1][-1] == principal
    release = [
        (plan.PM, plan.decrease(nft, liquidity, principal, p["deadline"])),
        (plan.PM, plan.collect(nft, who, deposit)),
    ]
    approval = (plan.WETH, d.calldata("approve(address,uint256)", hook, deposit))

    def deposit_leg(cap):
        return (hook, d.calldata("deposit(uint256,uint128,uint256)", 1, liquidity, cap))

    legs = release + [approval, deposit_leg(deposit)]
    unsigned = [{"to": t, "data": c} for t, c in legs]
    assert p["innerCalls"] == unsigned and p["safeTransaction"]["data"] == plan.multisend(unsigned)
    assert p["safeTransaction"]["nonce"] == z["safeNonce"] and p["safeTransaction"]["to"] == plan.MULTISEND
    expired = [(plan.PM, plan.decrease(nft, liquidity, principal, s["parentTimestamp"])), *legs[1:]]
    settings = {
        "atomic": [(legs, 1)],
        "split": [(release, 1), (legs[2:], 1)],
        "tight": [(legs[:-1] + [deposit_leg(deposit - 1)], 0)],
        "expired": [(expired, 0)],
        "split.tight": [(release, 1), ([approval, deposit_leg(deposit - 1)], 0)],
    }
    assert set(settings) == set(branches)
    with d.fresh_node() as evm:
        clean = s["cleanRounding"]
        cp = clean["plan"]
        item = clean["tx"]
        clean_calls = [release[0], (plan.PM, plan.collect(nft, who, principal)), *legs[2:]]
        packed = plan.multisend([{"to": t, "data": data} for t, data in clean_calls])
        recovered = f.verify_envelope(item)
        assert (
            recovered["to"].lower() == who
            and recovered["signer"].lower() == owner
            and item["status"] == 1
            and item["parentHash"] == cp["blockHash"]
        )
        assert (
            recover_signed_call(evm, who, owner, clean["auth"], plan.MULTISEND, packed, 1, recovered["input"])
            == cp["safeDigest"]
        )
        assert cp["storedOwed"] == cp["newFees"] == clean["nftAfter"]["storedOwed"] == [0, 0]
        assert (
            cp["safeWethBeforeWei"] == 1 and clean["walletAfter"] == 0 and cp["fromOlderOwedOrFeesWei"] == 0
        )
        assert (
            cp["liquidity"] - liquidity == clean["nftAfter"]["liquidity"]
            and clean["hookShares"] == liquidity
            and "rounding shortfall" in clean["emptyDenial"]
        )
        assert events([item], plan.WETH, transfer) == [
            ([topic(plan.POOL), topic(who)], [principal]),
            ([topic(who), topic(f.MANAGER)], [deposit]),
        ]
        for name, calls in settings.items():
            branch = branches[name]
            records = branch["txs"]
            assert len(records) == len(calls)
            items = [r["tx"] for r in records]
            assert branch["gas"] == sum(t["gasUsed"] for t in items)
            parent = p["blockHash"]
            for i, (record, (batch, status)) in enumerate(zip(records, calls)):
                tx, auth = record["tx"], record["auth"]
                outer = f.verify_envelope(tx)
                r = tx["receipt"]
                assert (
                    r["to"].lower() == outer["to"].lower() == who
                    and r["from"].lower() == outer["signer"].lower() == owner
                )
                assert (
                    int(r["status"], 16) == tx["status"] == status
                    and tx["hash"] == r["transactionHash"]
                    and tx["blockHash"] == r["blockHash"]
                )
                assert (
                    int(r["gasUsed"], 16) == tx["gasUsed"]
                    and int(outer["gasPrice"], 16) == int(r["effectiveGasPrice"], 16) == f.GAS_PRICE
                )
                assert (
                    auth["nonce"] == z["safeNonce"] + i
                    and tx["parentHash"] == parent
                    and tx["timestamp"] == s["parentTimestamp"] + i + 1
                )
                parent = tx["blockHash"]
                data = plan.multisend([{"to": t, "data": c} for t, c in batch])
                digest = recover_signed_call(evm, who, owner, auth, plan.MULTISEND, data, 1, outer["input"])
                if name == "atomic":
                    assert digest == p["safeDigest"]
                if not status:
                    assert r["logs"] == []
                    address, error, method = (
                        (plan.PM, d.calldata("Error(string)", "Transaction too old"), expired[0][1])
                        if name == "expired"
                        else (hook, d.calldata("BaseInAboveMax()"), deposit_leg(deposit - 1)[1])
                    )
                    assert any(
                        x["to"].lower() == address and x["selector"] == method[:10] and x["output"] == error
                        for x in record["failed"]
                    )
            good = name in ("atomic", "split")
            released = good or name == "split.tight"
            assert events(items, plan.PM, decrease) == (
                [([topic(nft)], [liquidity, 0, principal])] if released else []
            )
            assert events(items, plan.PM, "Collect(uint256,address,uint256,uint256)") == (
                [([topic(nft)], [int(who, 16), 0, deposit])] if released else []
            )
            assert events(items, hook, "Deposited(uint256,address,uint128,uint256)") == (
                [([topic(1), topic(who)], [liquidity, deposit])] if good else []
            )
            moves = [([topic(plan.POOL), topic(who)], [deposit])] if released else []
            if good:
                moves.append(([topic(who), topic(f.MANAGER)], [deposit]))
            assert events(items, plan.WETH, transfer) == moves and not events(items, plan.USDC, transfer)
            end = branch["final"]
            assert end["owner"] == z["owner"] == who and end["hookAllowance"] == 0
            if not released:
                assert end == z
                continue
            assert (
                end["liquidity"] == units - liquidity
                and end["storedOwed"] == residual
                and end["newFees"] == [0, 0]
            )
            assert end["wallet"] == ([0, 0] if good else [0, deposit]) and end["hookShares"] == end[
                "hookLiquidity"
            ] == (liquidity if good else 0)
            assert end["safeNonce"] == z["safeNonce"] + sum(status for _, status in calls)
            if name.startswith("split"):
                intermediate = branch["intermediate"]
                assert (
                    intermediate["liquidity"] == units - liquidity
                    and intermediate["wallet"] == [0, deposit]
                    and intermediate["storedOwed"] == residual
                    and intermediate["hookShares"] == 0
                )
                if not good:
                    assert intermediate == end
    assert branches["split"]["intermediate"] == branches["split.tight"]["intermediate"]
    a = dict(branches["atomic"]["final"])
    b = dict(branches["split"]["final"])
    assert b.pop("safeNonce") == a.pop("safeNonce") + 1 and a == b


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path, nargs="?", default=HERE / "private-fork.json.gz")
    verify(json.loads(gzip.decompress(parser.parse_args().receipt.read_bytes())))
    print(
        "Verified Safe signatures, principal and fee balances, both successful routes and all signed failure controls."
    )
