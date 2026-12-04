"""Verify the two liquidation plans, the direct cash control and a failed sale offline."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from safe_batch import MULTI, ROUTER
from safe_order_proof import d, event, fork, multisend, recover_signed_call, topic
from order.replay import EXERCISE, sell_calls


def verify(sample):
    initial, results = sample["initial"], sample["results"]
    base, quote, safe, hook, owner = (sample[k].lower() for k in ("base", "quote", "safe", "hook", "owner"))
    assert sample["sourceBlock"] == 26_423_850 and sample["chainId"] == 31337
    assert set(results) == {"cashOnly", "exerciseAndSell", "directCash", "tightSale"}
    a, b = sorted([base, quote])
    spacing = 10 if base == a else 5
    plain = f"({a},{b},500,{spacing},{d.ZERO})"
    pool = fork.pool_id(plain)
    assert sample["ordinaryKey"].lower() == plain and pool == sample["ordinaryPoolId"]
    assert initial["right"] == 1 and initial["safeNonce"] == 2
    if base == a:
        assert initial["wallet"][0] == 2 * d.UNIT + 7
        assert initial["router"] == [3 * d.UNIT + 11, 5 * d.UNIT + 13]
    assert initial["baseToPermit2"] == 0 and initial["baseToRouter"] == [0, 0, 0]
    assert initial["markets"][0] == initial["markets"][1]
    transfer = d.cast("keccak", "Transfer(address,address,uint256)")
    swap = d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
    burn = d.cast("keccak", "Transfer(address,address,address,uint256,uint256)")
    exercised = d.cast("keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)")
    success = d.cast("keccak", "ExecutionSuccess(bytes32,uint256)")

    def delta(logs, token, who):
        net = 0
        for log in logs:
            topics = log["topics"]
            if log["address"].lower() == token and len(topics) == 3 and topics[0] == transfer:
                net += ((topics[2] == topic(who)) - (topics[1] == topic(who))) * int(log["data"], 16)
        return net

    sale = results["exerciseAndSell"]["plan"]
    cash = results["cashOnly"]["plan"]
    parents = []
    with d.fresh_node() as verifier:  # Recover the Safe owner with the local EVM precompile.
        for label, row in results.items():
            selling = label in ("exerciseAndSell", "tightSale")
            failed = label == "tightSale"
            plan = sale if selling else cash
            assert plan["status"] == "prepared" and plan["simulation"]["status"] == "succeeded"
            assert plan["safe"].lower() == safe and [plan["baseToken"], plan["quoteToken"]] == [base, quote]
            assert plan["hook"].lower() == hook and int(plan["series"]) == 1 and plan["chainId"] == 31337
            assert plan["ordinaryPool"]["poolId"] == pool
            assert plan["route"] == ("exerciseAndSell" if selling else "cashOnly")
            first = plan["innerCalls"][0]
            physical, claim, strike = (
                int(first[k]) for k in ("minimumBaseRaw", "minimumClaimRaw", "maximumGrossStrikeRaw")
            )
            assert first["baseRecipient"] == safe and selling == (physical > 0) == (strike > 0)
            calls = [(hook, d.calldata(EXERCISE, 1, physical, physical, claim, strike, "0x"))]
            proceeds = 0
            if selling:
                payment, spot = plan["innerCalls"][1:]
                proceeds = int(spot["minimumQuoteRaw"])
                assert spot["quoteRecipient"] == safe and payment["recipient"].lower() == ROUTER.lower()
                assert int(payment["exactBaseRaw"]) == int(spot["exactBaseRaw"]) == physical
                calls.extend(
                    sell_calls(
                        plain, physical, proceeds + int(failed), plan["deadline"], base=base, quote=quote
                    )
                )
            assert int(plan["netQuoteReceivedRaw"]) == -int(plan["netQuoteRaw"]) == claim - strike + proceeds
            if not failed:
                assert [(c["to"].lower(), c["data"]) for c in plan["innerCalls"]] == [
                    (to.lower(), data) for to, data in calls
                ]
                assert all(int(c["value"]) == int(c["operation"]) == 0 for c in plan["innerCalls"])
            item = row["signed"]
            receipt = item["receipt"]
            outer = fork.verify_envelope(item)
            sig = item["safeSignature"] if failed else row["signature"]
            assert outer["signer"].lower() == receipt["from"].lower() == owner
            assert outer["to"].lower() == receipt["to"].lower() == safe and int(outer["value"], 16) == 0
            assert int(outer["gasPrice"], 16) == int(receipt["effectiveGasPrice"], 16) == fork.GAS_PRICE
            assert receipt["transactionHash"] == item["hash"] and receipt["blockHash"] == item["blockHash"]
            assert int(receipt["gasUsed"], 16) == item["gasUsed"] and item["status"] == int(
                receipt["status"], 16
            ) == int(not failed)
            assert int(receipt["blockNumber"], 16) == item["block"] == plan["block"]["number"] + 1
            assert (
                item["parentHash"] == plan["block"]["hash"]
                and item["timestamp"] == plan["block"]["timestamp"] + 1
            )
            assert sig["nonce"] == int(plan["safeNonce"]) == initial["safeNonce"]
            assert int(outer["nonce"], 16) == initial["ownerNonce"]
            parents.append((item["parentHash"], item["timestamp"], sig["nonce"]))
            direct = label == "directCash"
            destination, body = (
                calls[0] if direct else (MULTI, multisend([dict(to=to, data=data) for to, data in calls]))
            )
            digest = recover_signed_call(
                verifier, safe, owner, sig, destination, body, int(not direct), outer["input"]
            )
            if label in ("cashOnly", "exerciseAndSell"):
                unsigned = plan["safeTransaction"]
                assert (
                    unsigned["data"] == body
                    and unsigned["to"].lower() == MULTI.lower()
                    and unsigned["operation"] == 1
                )
                assert digest == plan["safeTransactionHash"] and int(unsigned["nonce"]) == sig["nonce"]
                assert all(int(unsigned[k]) == 0 for k in ("value", "safeTxGas", "baseGas", "gasPrice"))
                assert all(int(unsigned[k], 16) == 0 for k in ("gasToken", "refundReceiver"))
            after = row["after"]
            assert after["ownerNonce"] == initial["ownerNonce"] + 1
            assert initial["ownerWei"] - after["ownerWei"] == item["gasUsed"] * fork.GAS_PRICE
            assert all(initial[k] == after[k] for k in ("router", "baseToPermit2", "baseToRouter"))
            if failed:
                assert receipt["logs"] == [] and row["routerError"] == d.calldata(
                    "V4TooLittleReceived(uint256,uint256)", proceeds + 1, proceeds
                )
                assert all(
                    initial[k] == after[k]
                    for k in ("wallet", "markets", "right", "safeNonce", "hookQuoteAllowance")
                )
                continue
            logs = receipt["logs"]
            assert all(
                log["transactionHash"] == item["hash"] and log["blockHash"] == item["blockHash"]
                for log in logs
            )
            assert [delta(logs, t, safe) for t in (base, quote)] == [0, claim - strike + proceeds]
            assert [delta(logs, t, ROUTER) for t in (base, quote)] == [0, 0]
            assert after["wallet"] == [initial["wallet"][0], initial["wallet"][1] + claim - strike + proceeds]
            assert after["right"] == 0 and after["safeNonce"] == initial["safeNonce"] + 1
            assert initial["hookQuoteAllowance"] - after["hookQuoteAllowance"] == max(0, strike - claim)
            event(logs, safe, success, digest)
            event(logs, hook, burn, topic(safe), topic(0), topic(1))
            exe = event(logs, hook, exercised, topic(1), topic(safe))
            assert d.words(exe["data"])[:3] == [physical, strike, claim]
            if selling:
                traded = event(logs, fork.MANAGER, swap, pool, topic(ROUTER))
                deltas = [2**256 - physical, proceeds]
                assert d.words(traded["data"])[:2] == (deltas if base == a else deltas[::-1])
                prefund = event(logs, base, transfer, topic(safe), topic(ROUTER))
                assert int(prefund["data"], 16) == physical
                assert int(exe["logIndex"], 16) < int(prefund["logIndex"], 16) < int(traded["logIndex"], 16)
            else:
                assert not any(log["topics"][:2] == [swap, pool] for log in logs)
            print(
                label, item["hash"], item["gasUsed"], "gas,", claim - strike + proceeds, "raw QUOTE received"
            )
        if base == a:
            control = sample["cashWithoutMarket"]
            plan, signed, sig = control["plan"], control["signed"], control["signature"]
            assert plan["ordinaryPool"]["poolId"] == control["missingPool"] == fork.pool_id(f"({a},{b},500,11,{d.ZERO})")
            assert plan["authorizations"]["hookAllowanceRaw"] == "0" and control["grant"][0] == 0
            assert control["grant"][1] <= plan["block"]["timestamp"]
            assert plan["route"] == "cashOnly" and plan["simulation"]["status"] == "succeeded"
            assert plan["block"]["hash"] == signed["parentHash"] and len(plan["innerCalls"]) == 1
            outer = fork.verify_envelope(signed)
            assert outer["to"].lower() == safe and outer["signer"].lower() == owner
            receipt = signed["receipt"]
            assert receipt["transactionHash"] == signed["hash"] and receipt["blockHash"] == signed["blockHash"]
            assert int(receipt["status"], 16) == signed["status"] == 1
            claim = int(plan["netQuoteReceivedRaw"])
            data = d.calldata(EXERCISE, 1, 0, 0, claim, 0, "0x")
            body = multisend([dict(to=hook, data=data)])
            assert body == plan["safeTransaction"]["data"] and plan["innerCalls"][0]["data"] == data
            digest = recover_signed_call(verifier, safe, owner, sig, MULTI, body, 1, outer["input"])
            assert digest == plan["safeTransactionHash"]
            assert [delta(receipt["logs"], t, safe) for t in (base, quote)] == [0, claim]
            assert control["after"] == [control["before"][0], control["before"][1] + claim]
            event(receipt["logs"], safe, success, digest)
            event(receipt["logs"], hook, burn, topic(safe), topic(0), topic(1))
            print("Cash-only claim verified with zero quote authorization and no initialized ordinary pool.")
    assert len(set(parents)) == 1
    print("Verified two Safe plans, a direct cash control and the reverted one-atom higher sale minimum.")
