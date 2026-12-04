"""Verify the fork transaction, Safe signatures and LP inventory from the saved experiment."""

import argparse
import gzip
import json
from pathlib import Path

from study import HERE, ID, PM, d, deposit_legs, f, fixture, remove

# The fork harness above installs its sibling modules on the import path.
# isort: split
from safe_batch import MULTI
from safe_order_proof import recover_signed_call, topic
from safe_prepare import multisend


def check_tx(item, status):
    outer = f.verify_envelope(item)
    r = item["receipt"]
    assert outer["to"].lower() == r["to"].lower() and outer["signer"].lower() == r["from"].lower()
    assert r["transactionHash"] == item["hash"] and r["blockHash"] == item["blockHash"]
    assert int(r["effectiveGasPrice"], 16) == int(outer["gasPrice"], 16) == f.GAS_PRICE
    assert int(r["status"], 16) == item["status"] == status and int(r["gasUsed"], 16) == item["gasUsed"]
    return outer


def verify(s):
    src, position, anchor = fixture()
    assert s["chainId"] == 31337 and s["opening"] == anchor and s["originalKey"] == ID
    L = s["liquidity"]
    need = s["requiredWETH"]
    principal = int(position["wethWei"])
    who = s["safe"].lower()
    hook = s["hook"]
    assert L == int(position["liquidity"]) == s["originalLiquidity"] and principal + 1 == need
    assert s["nft"] != s["sourceTokenId"] == int(src["salt"], 16)
    token_transfer = d.cast("keccak", "Transfer(address,address,uint256)")
    modify_liq = d.cast("keccak", "ModifyLiquidity(bytes32,address,int24,int24,int256,bytes32)")
    deposit = d.cast("keccak", "Deposited(uint256,address,uint128,uint256)")

    def logs(items, emitter, selector):
        return [
            log
            for item in items
            for log in item["receipt"]["logs"]
            if log["address"].lower() == emitter.lower() and log["topics"][0] == selector
        ]

    def moved(items, token, sender, to):
        return sum(
            int(row["data"], 16)
            for row in logs(items, token, token_transfer)
            if row["topics"][1:] == [topic(sender), topic(to)]
        )

    plain_id = f.pool_id(s["plainKey"])
    hooked_id = f.pool_id(s["hookKey"])
    assert plain_id == f.HISTORICAL_POOL_ID and hooked_id == f.pool_id(f.key(10, hook))

    def changes(items):
        return [
            (x["topics"][1], x["topics"][2], d.words(x["data"])) for x in logs(items, f.MANAGER, modify_liq)
        ]

    lo, hi = src["lower"], src["upper"]
    add = (plain_id, topic(PM), [lo, hi, L, s["nft"]])
    sub = (plain_id, topic(PM), [lo, hi, 2**256 - L, s["nft"]])
    new = (hooked_id, topic(hook), [lo, hi, L, 1])
    mint = s["mint"]["tx"]
    check_tx(mint, 1)
    check_tx(s["mintApproval"]["tx"], 1)
    check_tx(s["openingTx"], 1)
    assert changes([mint]) == [add] and moved([mint], f.WETH, who, f.MANAGER) == need
    (event,) = logs([mint], PM, token_transfer)
    assert event["topics"][1:] == [topic(0), topic(who), topic(s["nft"])]
    for path_tx in s["feeGeneration"]:
        check_tx(path_tx, 1)
    br = s["results"]
    assert (
        br["atomic"]["start"]
        == br["split"]["start"]
        == br["split.tight"]["start"]
        == br["atomic.tight"]["start"]
    )
    withdrawn = br["split"]["intermediate"]["balances"]
    assert (
        withdrawn[0] > principal
        and withdrawn[1] > 0
        and br["atomic"]["end"]["balances"] == [withdrawn[0] - need, withdrawn[1]]
    )
    extract = (PM, remove(s["nft"], L, principal, who, s["deadline"]))
    with d.fresh_node() as evm:

        def safe_auth(record, target, data, operation, status):
            item = record["tx"]
            outer = check_tx(item, status)
            assert outer["to"].lower() == who and outer["signer"].lower() == s["owner"].lower()
            recover_signed_call(
                evm, who, s["owner"], record["authorization"], target, data, operation, outer["input"]
            )

        standing = s.get("standingGrants", {})
        if standing:
            assert set(standing) == {"finite", "short", "unlimited", "finite.reset"}
            assert standing["finite"]["start"] == standing["finite.reset"]["start"]
            assert standing["finite"]["end"]["balances"] == standing["finite.reset"]["end"]["balances"]
        for label, case in [
            *br.items(),
            *standing.items(),
            ("empty", s["dustlessFailure"]),
            ("dust", s["oneWeiFunded"]),
        ]:
            atomic = not label.startswith("split")
            good = label in ("atomic", "split", "dust") or label in standing
            rows = case["transactions"]
            last = rows[-1]
            start, end = case["start"], case["end"]
            assert (
                start["nftLiquidity"] == start["ordinaryCore"][0] == L
                and start["hookCore"][0] == start["shares"] == 0
            )
            grant = {
                "finite": need + 123,
                "short": need - 1,
                "unlimited": 2**256 - 1,
                "finite.reset": need + 123,
            }.get(label, 0)
            if grant:
                safe_auth(
                    case["initialGrant"], f.WETH, d.calldata("approve(address,uint256)", hook, grant), 0, 1
                )
            residual = grant if grant == 2**256 - 1 else max(0, grant - need)
            if label == "finite.reset":
                residual = 0
            assert start["nftOwner"] == end["nftOwner"] == who and start["allowances"] == [grant, 0, 0]
            assert end["allowances"] == [residual, 0, 0]
            assert start["marks"] == end["marks"] == [int(anchor["sqrt"])] * 2
            assert start["balances"] == ([1, 0] if label == "dust" else [0, 0])
            assert len(rows) == (1 if atomic else 2)
            if not atomic:
                safe_auth(rows[0], *extract, 0, 1)
                middle = case["intermediate"]
                assert middle["balances"] == withdrawn and middle["nftLiquidity"] == middle["shares"] == 0
            cap = principal if label.endswith("tight") else need
            calls = ([extract] if atomic else []) + deposit_legs(hook, L, cap, need)
            if grant >= need and label != "finite.reset":
                calls = [extract, calls[-1]]
            data = multisend([{"to": target, "data": calldata} for target, calldata in calls])
            safe_auth(last, MULTI, data, 1, int(good))
            txs = [row["tx"] for row in rows]
            if label in ("empty", "dust", "atomic") or (label in standing and label != "finite.reset"):
                preview = case["preview"]
                assert (
                    preview["principalWETH"] == principal
                    and preview["maxDepositWETH"] == need
                    and preview["baseRoundingWei"] == 1
                )
                assert preview["blockHash"] == last["tx"]["parentHash"] and preview["safe"] == who
                if grant:
                    assert (
                        preview["hookAllowanceBefore"] == grant
                        and preview["expectedHookAllowanceAfter"] == residual
                    )
                    assert preview["newWethApproval"] == (need if grant < need else None)
                if good:
                    assert (
                        preview["simulation"]["status"] == "succeeded"
                        and preview["safeTransaction"]["data"] == data
                    )
                    assert preview["safeTransaction"]["nonce"] == last["authorization"]["nonce"]
                else:
                    assert preview["simulation"]["status"] == "reverted" and "safeTransaction" not in preview
            if good:
                assert (
                    changes(txs) == [sub, new]
                    and end["shares"] == end["hookCore"][0] == L
                    and end["nftLiquidity"] == end["ordinaryCore"][0] == 0
                )
                assert end["safeNonce"] - start["safeNonce"] == len(rows)
                (paid,) = logs(txs, hook, deposit)
                assert paid["topics"][1:] == [topic(1), topic(who)] and d.words(paid["data"]) == [L, need]
                source_w, source_u = [moved(txs, t, f.MANAGER, who) for t in (f.WETH, f.USDC)]
                assert moved(txs, f.WETH, who, f.MANAGER) == need
                assert [source_w, source_u] == ([principal, 0] if label == "dust" else withdrawn)
                assert end["balances"] == [start["balances"][0] + source_w - need, source_u]
            else:
                assert end == (start if atomic else middle) and last["tx"]["receipt"]["logs"] == []
                assert changes(txs) == ([] if atomic else [sub])
                if label.endswith("tight"):
                    assert any(
                        frame["to"].lower() == hook.lower()
                        and frame["output"] == d.cast("sig", "BaseInAboveMax()")
                        for frame in last["failedCalls"]
                    )
                else:
                    assert any(
                        frame["to"].lower() == f.WETH.lower()
                        and frame["input"] == d.cast("sig", "transferFrom(address,address,uint256)")
                        for frame in last["failedCalls"]
                    )
        premium = br["atomic"]["premium"]
        bid = premium["bid"]
        check_tx(bid, 1)
        paid = premium["paidToLP"]
        assert (
            bid["signer"].lower() != who and moved([bid], f.USDC, bid["signer"], f.MANAGER) == paid == 107857
        )
        claim = premium["claim"]
        safe_auth(claim, hook, d.calldata("claimPremium(uint256)", 1), 0, 1)
        assert moved([claim["tx"]], f.USDC, f.MANAGER, who) == paid
    print(
        f"Verified {L:,} liquidity, principal {principal:,}, deposit {need:,} WETH wei, fees {withdrawn[0] - principal:,} WETH wei + {withdrawn[1]:,} USDC atoms, premium {paid:,} USDC atoms."
    )
    print(
        "Gas:",
        {k: sum(t["tx"]["gasUsed"] for t in val["transactions"]) for k, val in br.items()},
        "claim",
        claim["tx"]["gasUsed"],
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("capture", type=Path, nargs="?", default=HERE / "local.json")
    p.add_argument(
        "--require-standing", action="store_true", help="Require the four signed standing-grant controls."
    )
    args = p.parse_args()
    capture = args.capture
    opener = gzip.open if capture.suffix == ".gz" else open
    with opener(capture, "rt", encoding="utf-8") as evidence:
        sample = json.load(evidence)
    if args.require_standing:
        assert set(sample["standingGrants"]) == {"finite", "short", "unlimited", "finite.reset"}
    verify(sample)
