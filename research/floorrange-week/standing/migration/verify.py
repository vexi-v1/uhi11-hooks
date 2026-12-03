"""Verify the saved FloorRange migration locally, including signed calldata, receipts and fork observations."""

import argparse
from decimal import Decimal, localcontext
import gzip
import json

from study import DEFAULT, DEPOSIT, OPEN, PERMIT2, PM, Q, TOKENS, abi, amounts, d, f, modify, selected, sqrt_tick, usdc

from safe_batch import MULTI
from safe_order_proof import recover_signed_call, topic
from safe_prepare import multisend


def fees(liquidity, current, previous):
    return [((x - y) % (2**256)) * liquidity // 2**128 for x, y in zip(current, previous, strict=True)]


def logs(item, emitter, signature, *indexed):
    topics = [d.cast("keccak", signature), *(topic(x) for x in indexed)]
    return [log for log in item["receipt"]["logs"] if log["address"].lower() == emitter.lower()
            and log["topics"] == topics]


def transfer(item, sender, recipient, expected):
    for token, amount in zip(TOKENS, expected, strict=True):
        (log,) = logs(item, token, "Transfer(address,address,uint256)", sender, recipient)
        assert int(log["data"], 16) == amount


def tx(item, status, rate):
    outer = f.verify_envelope(item)
    receipt = item["receipt"]
    assert receipt["transactionHash"] == item["hash"] and receipt["blockHash"] == item["blockHash"]
    assert int(receipt["blockNumber"], 16) == item["block"] and int(receipt["transactionIndex"], 16) == 0
    assert outer["to"].lower() == receipt["to"].lower() and outer["signer"].lower() == receipt["from"].lower()
    assert int(outer["value"], 16) == 0 and int(outer["gasPrice"], 16) == int(receipt["effectiveGasPrice"], 16) == rate
    assert int(receipt["status"], 16) == item["status"] == status and int(receipt["gasUsed"], 16) == item["gasUsed"]
    for i, log in enumerate(receipt["logs"]):
        assert log["transactionHash"] == item["hash"] and log["blockHash"] == item["blockHash"]
        assert int(log["logIndex"], 16) == i and not log["removed"]
    return outer


def check_history(h):
    w, _, pos = selected()
    lo, hi = pos["ticks"]
    lot, full = int(pos["requiredLiquidity"]), int(pos["openingLiquidity"])
    assert [lo, hi] == h["ticks"] and [lot, full] == [h["lot"], h["originalLiquidity"]]
    assert h["sourceId"] == int(pos["salt"], 16) and h["sourcePosition"] == pos["position"]
    op, close = h["open"], h["weekEnd"]
    for entry, anchor, mark in [(op, w["opening"], w["openSqrt"]), (close, w["close"], w["close"]["sqrt"])]:
        assert all(entry[k] == anchor[k] for k in ("block", "hash", "timestamp"))
        assert entry["root"] == int(mark) and entry["ordinaryLotPrincipal"] == amounts(lot, lo, hi, int(mark))
    assert op["core"][0] == full and close["core"][0] == int(pos["expiry"]["ending"])
    assert h["originalNFTAccruedAtOpen"] == fees(full, op["inside"], op["core"][1:])
    earned = fees(lot, close["inside"], op["inside"])
    assert h["ordinaryLotFee"] == earned
    with localcontext() as ctx:
        ctx.prec = 75  # Same precision as the published weekly source.
        assert usdc([a + e for a, e in zip(close["ordinaryLotPrincipal"], earned)], close["root"]) == Decimal(h["ordinaryWeekEndUSDC"])


def verify(s):
    h, p, b, setup = (s[k] for k in ("history", "plan", "before", "setup"))
    check_history(h)
    op = h["open"]
    rate = op["baseFee"] + h["openingTip"]
    lo, hi = h["ticks"]
    full, lot, nft = h["originalLiquidity"], h["lot"], s["tokenId"]
    who, owner, hook = (s[k].lower() for k in ("safe", "owner", "hook"))
    assert who != owner and op["owner"].lower() not in (who, owner) and nft != h["sourceId"]
    assert p["chainId"] == 31337 and p["nft"] == nft and p["term"] == 1 and p["liquidity"] == lot
    assert p["safe"] == who and p["hook"] == hook and p["tokens"] == [t.lower() for t in TOKENS]
    plain = f.key(10, d.ZERO)
    source, dest = f.pool_id(plain), f.pool_id(f.key(10, hook))
    assert source == s["ordinaryPool"] == p["sourcePoolId"] == f.HISTORICAL_POOL_ID
    assert dest == s["destPool"] == p["targetPoolId"] and p["hookRuntimeHash"] == s["artifactRuntime"]
    mark = s["root"]
    assert b["marks"] == [mark, mark] and p["sourceSqrtPriceX96"] == p["targetSqrtPriceX96"] == mark == op["root"]
    minimum, maximum = (amounts(lot, lo, hi, mark, up) for up in (False, True))
    assert minimum == s["minimumOut"] == p["minimumOut"] and maximum == s["maximumIn"] == p["maximumIn"]
    assert [a - b0 for a, b0 in zip(maximum, minimum)] == [1, 1]
    acquired = fees(full, b["growth"], b["core"][1:])
    assert b["accrued"] == acquired == p["sourceFees"] and min(acquired) > 0
    assert b["wallet"] == p["walletBalances"] == p["requiredFromWallet"] == b["allowances"] == p["allowancesBefore"] == [0, 0]
    assert b["liquidity"] == b["core"][0] == p["sourceLiquidity"] == full and p["sourceLiquidityAfter"] == full - lot
    assert b["owner"] == who and b["shares"] == 0 and b["hookedCore"] == [0, 0, 0]
    assert p["status"] == "prepared" and p["simulation"]["status"] == "succeeded" and p["ticks"] == [lo, hi]
    assert p["capacityRemaining"] == lot and p["safeNonce"] == b["nonce"] == 2
    no_cash, wrong = (s["negativePreviews"][k] for k in ("noFeeAndNoCash", "wrongNFT"))
    assert all(x["status"] == "unavailable" and "safeTransaction" not in x for x in (no_cash, wrong))
    assert no_cash["nft"] == nft and no_cash["requiredFromWallet"] == [1, 1] and no_cash["sourceFees"] == no_cash["walletBalances"] == [0, 0]
    assert wrong["nft"] == h["sourceId"] and wrong["reason"] == "The Safe must own the ordinary position NFT."
    quantity_change = "ModifyLiquidity(bytes32,address,int24,int24,int256,bytes32)"
    transfer_sig = "Transfer(address,address,uint256)"
    success = "ExecutionSuccess(bytes32,uint256)"

    def change(item, pool, sender, amount, salt):
        (log,) = logs(item, f.MANAGER, quantity_change, pool, sender)
        assert d.words(log["data"]) == [lo, hi, amount % (2**256), salt]

    def pack(calls):
        return multisend([{"to": to, "data": data} for to, data in calls])

    with d.fresh_node() as evm:  # Only the local ecrecover precompile is needed.
        def authorized(record, target, data, operation, nonce, status=1):
            item, auth = record["tx"], record["authorization"]
            outer = tx(item, status, rate)
            assert outer["signer"].lower() == owner and outer["to"].lower() == who and auth["nonce"] == nonce
            digest = recover_signed_call(evm, who, owner, auth, target, data, operation, outer["input"])
            if status:
                (log,) = logs(item, who, success, digest)
                assert int(log["data"], 16) == 0
            else:
                assert not item["receipt"]["logs"] and auth == item["safeSignature"]
            return item

        caps = amounts(full, lo, hi, mark, True)
        mint_grants = []
        for token, cap, (erc20, (allow, expiry, nonce)) in zip(TOKENS, caps, b["nftFundingGrants"], strict=True):
            assert erc20 == allow == nonce == 0
            mint_grants += [(token, d.calldata("approve(address,uint256)", PERMIT2, cap)),
                            (PERMIT2, d.calldata("approve(address,address,uint160,uint48)", token, PM, cap, expiry))]
        grants = authorized(setup["mintGrants"], MULTI, pack(mint_grants), 1, 0)
        deadline = setup["mint"]["tx"]["timestamp"] - 1 + 3600
        mint_data = modify("0x020d", [abi(f"{d.KEY},int24,int24,uint256,uint128,uint128,address,bytes", plain, lo, hi, full, *caps, who, "0x"),
                                     abi("address,address", *TOKENS)], deadline)
        minted = authorized(setup["mint"], PM, mint_data, 0, 1)
        assert minted["parentHash"] == grants["blockHash"]
        assert len(logs(minted, PM, transfer_sig, 0, who, nft)) == 1
        change(minted, source, PM, full, nft)
        transfer(minted, who, f.MANAGER, caps)

        opening = setup["opening"]
        opener = tx(opening, 1, rate)
        epoch = op["timestamp"] + 1
        edges = [epoch + 3600, epoch + 7200, epoch + 604800]
        params = [lo, hi, *edges, 100000, 400000, lot, lot]
        assert opener["to"].lower() == hook and opener["input"] == d.calldata(OPEN, "(" + ",".join(map(str, params)) + ")")
        assert opener["signer"].lower() not in (owner, who)
        opened = "TermOpened(uint256,int24,int24,uint256,uint40,uint40,uint40,uint24,uint24,uint128,uint128,uint40)"
        (event,) = logs(opening, hook, opened, 1)
        floor = Q**3 // sqrt_tick(hi)**2
        withdraw_end = edges[0] - (edges[0] - opening["timestamp"]) // 2
        assert d.words(event["data"]) == [lo, hi, floor, *params[2:], withdraw_end]
        assert b["term"] == [lo, hi, withdraw_end, *edges[:2], *params[-4:], floor, edges[2], *([0] * 21)]
        donation = setup["donationReceipt"]
        donor = tx(donation, 1, rate)
        assert donation["hash"] == setup["donation"] and donation["blockHash"] == s["parent"] == p["blockHash"]
        assert donation["block"] == p["blockNumber"] and minted["block"] < opening["block"] < donation["block"]
        donated = setup["donationAmounts"]
        assert donated == [10**6, 10**16]
        assert donor["input"] == d.calldata(f"donate({d.KEY},uint256,uint256,bytes)", plain, *donated, "0x")
        assert donor["signer"].lower() == opener["signer"].lower()
        (event,) = logs(donation, f.MANAGER, "Donate(bytes32,address,uint256,uint256)", source, donor["to"])
        assert d.words(event["data"]) == donated
        transfer(donation, donor["signer"], f.MANAGER, donated)

        remove = (PM, modify("0x0111", [abi("uint256,uint256,uint128,uint128,bytes", nft, lot, *minimum, "0x"),
                                        abi("address,address,address", *TOKENS, who)], p["deadline"]))
        assert p["deadline"] == min(edges[0] - 1, donation["timestamp"] + 120) and p["depositEnd"] == edges[0]
        approvals = [(t, d.calldata("approve(address,uint256)", hook, a)) for t, a in zip(TOKENS, maximum)]
        resets = [(t, d.calldata("approve(address,uint256)", hook, 0)) for t in TOKENS]
        withdrawn = [a + e for a, e in zip(minimum, acquired)]
        deposited = "Deposited(uint256,address,uint128,uint256,uint256)"
        branches = s["branches"]
        assert set(branches) == {"atomic", "separate", "atomicTight", "separateTight"}
        for name, branch in branches.items():
            atomic, bad = name.startswith("atomic"), name.endswith("Tight")
            mid, after, rows = branch["mid"], branch["after"], branch["receipts"]
            assert len(rows) == (1 if atomic else 2)
            assert rows[0]["tx"]["parentHash"] == s["parent"] and rows[0]["tx"]["block"] == donation["block"] + 1
            assert rows[0]["tx"]["timestamp"] == donation["timestamp"] + 1
            pull = dict(b, wallet=withdrawn, nonce=b["nonce"] + 1, liquidity=full - lot,
                        core=[full - lot, *b["growth"]], accrued=[0, 0])
            assert mid == (b if atomic else pull)
            if not atomic:
                first = authorized(rows[0], *remove, 0, b["nonce"])
                assert rows[1]["tx"]["parentHash"] == first["blockHash"] and rows[1]["tx"]["block"] == first["block"] + 1
                change(first, source, PM, -lot, nft)
                transfer(first, f.MANAGER, who, withdrawn)
            deposit = (hook, d.calldata(DEPOSIT, 1, lot, maximum[0] - int(bad), maximum[1]))
            calls = ([remove] if atomic else []) + approvals + [deposit] + resets
            packed = pack(calls)
            last = authorized(rows[-1], MULTI, packed, 1, mid["nonce"], int(not bad))
            assert last["timestamp"] <= p["deadline"]
            if bad:
                assert after == mid and any(e["to"].lower() == hook and e["output"] == d.cast("sig", "SlippageExceeded()") for e in rows[-1]["errors"])
                continue
            if atomic:
                assert [(c["to"].lower(), c["data"]) for c in p["innerCalls"]] == [(t.lower(), data) for t, data in calls]
                assert all(c["operation"] == 0 and int(c["value"]) == 0 for c in p["innerCalls"])
                assert p["safeTransactionHash"] == rows[0]["authorization"]["innerHash"]
                auth = p["safeTransaction"]
                assert auth == dict(to=MULTI.lower(), value="0", data=packed, operation=1, safeTxGas="0", baseGas="0",
                                    gasPrice="0", gasToken=d.ZERO, refundReceiver=d.ZERO, nonce=b["nonce"])
                change(last, source, PM, -lot, nft)
                transfer(last, f.MANAGER, who, withdrawn)
            change(last, dest, hook, lot, 1)
            transfer(last, who, f.MANAGER, maximum)
            (event,) = logs(last, hook, deposited, 1, who)
            assert d.words(event["data"]) == [lot, *maximum]
            for token, cap in zip(TOKENS, maximum):
                assert [int(x["data"], 16) for x in logs(last, token, "Approval(address,address,uint256)", who, hook)] == [cap, 0]
            term = list(b["term"])
            term[14] = lot
            assert after == dict(pull, wallet=[a - m for a, m in zip(withdrawn, maximum)], nonce=mid["nonce"] + 1,
                                 shares=lot, term=term, hookedCore=[lot, 0, 0])
    totals = {name: sum(row["tx"]["gasUsed"] for row in branch["receipts"]) for name, branch in branches.items()}
    for name, gas in totals.items():
        print(f"{name}: {gas:,} gas, {usdc([0, gas * rate], mark):.6f} USDC at the historical opening rate")
    print(f"Verified NFT {nft}, remaining liquidity {full - lot:,}, accrued fees {acquired} and all four signed paths.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", nargs="?", default=DEFAULT)
    with gzip.open(parser.parse_args().capture, "rt") as record:
        verify(json.load(record))
