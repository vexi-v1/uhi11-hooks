"""Verify both BASE=currency0 Safe route envelopes and receipts without an archive."""

import argparse
import json
import sys
from pathlib import Path

from safe_batch import MULTI, PERMIT2, ROUTER, SAFE, SAFE_FIELDS, SAFE_TX
from safe_prepared import CLI, fork

sys.path.insert(0, str(CLI.parent))
from safe_prepare import multisend, router_call

d = fork.demo
EXERCISE = "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)"
TARGET = 800 * 10**18


def topic(value):
    return f"0x{int(str(value), 0):064x}"


def event(logs, emitter, *topics):
    (match,) = [
        log for log in logs if log["address"].lower() == emitter.lower() and log["topics"] == list(topics)
    ]
    return match


def recover_signed_call(evm, safe, owner, auth, to, data, operation, outer_input):
    """Verify a local Safe 1.4.1 owner's signed request with no gas reimbursement."""
    domain_type = d.cast("keccak", "EIP712Domain(uint256 chainId,address verifyingContract)")
    domain = d.cast(
        "keccak", d.cast("abi-encode", "d(bytes32,uint256,address)", domain_type, 31337, safe)
    )
    safe_type = d.cast("keccak", "SafeTx(" + ",".join(f"{t} {k}" for k, t in SAFE_FIELDS) + ")")

    values = [to, 0, data, operation, 0, 0, 0, d.ZERO, d.ZERO, auth["nonce"]]
    sig = auth["signature"]
    assert len(sig) == 132 and int(sig[-2:], 16) in (27, 28)
    assert outer_input == d.calldata(SAFE_TX, *values[:-1], sig)
    values[2] = d.cast("keccak", data)
    struct = d.cast("abi-encode", "s(bytes32,address,uint256,bytes32,uint8,uint256,uint256,uint256,address,address,uint256)", safe_type, *values)
    digest = d.cast("keccak", "0x1901" + domain[2:] + d.cast("keccak", struct)[2:])
    assert digest == auth["innerHash"]
    preimage = digest + f"{int(sig[-2:], 16):064x}" + sig[2:130]
    recovered = evm.rpc("eth_call", {"to": "0x" + "00" * 19 + "01", "data": preimage}, "latest")
    assert int(recovered, 16) == int(owner, 16)
    return digest


def verify(sample):
    safe, owner, base, quote, hook = (
        sample[k].lower() for k in ("safe", "owner", "base", "quote", "hook")
    )
    assert sample["sourceBlock"] == 26_423_850 and sample["chainId"] == 31337
    assert int(base, 16) < int(quote, 16) and sample["manager"].lower() == fork.MANAGER
    key = f"({base},{quote},500,10,{d.ZERO})"
    pool_id = fork.pool_id(key)
    assert sample["ordinaryPoolId"] == pool_id
    erc20 = d.cast("keccak", "Transfer(address,address,uint256)")
    burn = d.cast("keccak", "Transfer(address,address,address,uint256,uint256)")
    exercised = d.cast("keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)")
    swap = d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
    success = d.cast("keccak", "ExecutionSuccess(bytes32,uint256)")
    def wallet_delta(logs, token):
        return sum(
            int(log["data"], 16) * ((log["topics"][2] == topic(safe)) - (log["topics"][1] == topic(safe)))
            for log in logs
            if log["address"].lower() == token and len(log["topics"]) == 3 and log["topics"][0] == erc20
        )

    siblings = []
    assert set(sample["routes"]) == {"partialPlusSpot", "cashPlusSpot"}
    with d.fresh_node() as evm:  # Only the local EVM's ecrecover precompile is used.
        for route, branch in sample["routes"].items():
            p, item, auth = branch["plan"], branch["transaction"], branch["authorization"]
            outer = fork.verify_envelope(item)
            r = item["receipt"]
            assert (
                outer["to"].lower() == r["to"].lower() == safe
                and outer["signer"].lower() == r["from"].lower() == owner
            )
            assert int(outer["value"], 16) == 0 and int(outer["gasPrice"], 16) == int(
                r["effectiveGasPrice"], 16
            )
            assert (
                r["status"] == "0x1" and item["status"] == 1 and int(r["gasUsed"], 16) == item["gasUsed"]
            )
            assert r["transactionHash"] == item["hash"] and r["blockHash"] == item["blockHash"]
            assert (
                int(r["transactionIndex"], 16) == 0
                and int(r["blockNumber"], 16) == item["block"] == p["block"]["number"] + 1
            )
            assert (
                p["block"]["hash"] == item["parentHash"]
                and p["block"]["timestamp"] < item["timestamp"] <= p["deadline"]
            )
            assert (
                p["status"] == "prepared"
                and p["simulation"]["status"] == "succeeded"
                and p["route"] == route
            )
            assert p["chainId"] == 31337 and p["safe"].lower() == safe and p["hook"].lower() == hook
            assert p["singleton"].lower() == SAFE.lower() and p["threshold"] == 1
            assert [p["baseToken"].lower(), p["quoteToken"].lower()] == [base, quote] and int(
                p["series"]
            ) == 1
            assert p["router"].lower() == ROUTER.lower() and p["permit2"].lower() == PERMIT2.lower()
            assert p["ordinaryPool"] == {
                "quoter": fork.QUOTER.lower(), "poolKey": key, "poolId": pool_id, "zeroForOne": False
            }

            first, spot = p["innerCalls"]
            assert first["to"].lower() == hook and spot["to"].lower() == ROUTER.lower()
            assert all(
                int(call["value"]) == int(call["operation"]) == 0
                and call["baseRecipient"].lower() == safe
                for call in (first, spot)
            )
            assert spot["quotePayer"].lower() == safe
            physical, cash, strike = map(
                int, (first["minimumBaseRaw"], first["minimumClaimRaw"], first["maximumGrossStrikeRaw"])
            )
            qty, maximum = int(spot["exactBaseRaw"]), int(spot["maximumQuoteRaw"])
            assert (
                (physical > 0) == (route == "partialPlusSpot")
                and qty > 0
                and physical + qty == int(p["exactRequestedBaseRaw"]) == TARGET
            )
            assert first["data"] == d.calldata(EXERCISE, 1, physical, physical, cash, strike, "0x")
            assert spot["data"] == router_call(key, False, base, quote, qty, maximum, p["deadline"])

            tx = p["safeTransaction"]
            nonce = auth["nonce"]
            assert (
                int(tx["nonce"]) == int(p["safeNonce"]) == nonce == 2
            )  # fixture's approval batch and right purchase
            assert (
                p["multiSendCallOnly"].lower() == tx["to"].lower() == MULTI.lower()
                and tx["operation"] == 1
            )
            assert all(int(tx[k]) == 0 for k in ("value", "safeTxGas", "baseGas", "gasPrice"))
            assert tx["gasToken"] == tx["refundReceiver"] == d.ZERO and tx["data"] == multisend(
                [first, spot]
            )
            digest = recover_signed_call(evm, safe, owner, auth, MULTI, tx["data"], 1, outer["input"])
            assert digest == p["safeTransactionHash"]

            logs = r["logs"]
            assert [int(log["logIndex"], 16) for log in logs] == list(range(len(logs)))
            assert all(
                log["transactionHash"] == item["hash"] and log["blockHash"] == item["blockHash"]
                for log in logs
            )
            burned = event(logs, hook, burn, topic(safe), topic(0), topic(1))
            exercised_log = event(logs, hook, exercised, topic(1), topic(safe))
            swapped = event(logs, fork.MANAGER, swap, pool_id, topic(ROUTER))
            succeeded = event(logs, safe, success, digest)
            assert d.words(burned["data"]) == [int(safe, 16), 1] and int(succeeded["data"], 16) == 0
            assert d.words(exercised_log["data"])[:3] == [physical, strike, cash]
            assert d.words(swapped["data"])[:2] == [qty, 2**256 - maximum]
            a, b, c, e = (int(log["logIndex"], 16) for log in (burned, exercised_log, swapped, succeeded))
            assert a < b < c < e
            assert [wallet_delta(logs[:c], t) for t in (base, quote)] == [physical, cash - strike]
            assert [wallet_delta(logs[c:], t) for t in (base, quote)] == [qty, -maximum]
            before, after = branch["before"], branch["after"]
            assert before == [0, int(p["holderQuoteBalanceRaw"])]
            assert (
                after == [before[0] + TARGET, before[1] - int(p["netQuoteRaw"])]
                and int(p["netQuoteRaw"]) == strike - cash + maximum
            )
            siblings.append((p["block"], before, outer["nonce"], item["timestamp"]))
    one, two = sample["routes"].values()
    assert siblings[0] == siblings[1]
    assert (
        one["transaction"]["blockHash"] != two["transaction"]["blockHash"]
        and one["transaction"]["hash"] != two["transaction"]["hash"]
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path)
    verify(json.loads(parser.parse_args().sample.read_text()))
    print(
        "Verified both signed sibling Safe batches, exact BASE0 outputs, per-leg transfers and right burns."
    )
