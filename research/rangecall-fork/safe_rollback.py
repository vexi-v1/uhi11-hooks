"""Private-fork negative control for a signed exact-output spending limit."""

import time


def rejected_envelope(holder, data, digest, signature, nonce):
    n, f, owner, safe = holder.n, holder.f, holder.owner, holder.address
    d = f.demo
    assert n.rpc("eth_chainId") == "0x7a69" and owner in n.actors
    n.timestamp += 1
    n.rpc("evm_setNextBlockTimestamp", n.timestamp)
    tx = dict(to=safe, data=data, gas=hex(15_000_000), gasPrice=hex(f.GAS_PRICE))
    tx["from"] = owner
    tx_hash = n.rpc("eth_sendTransaction", tx)
    for _ in range(300):
        receipt = n.rpc("eth_getTransactionReceipt", tx_hash)
        if receipt:
            break
        time.sleep(0.1)
    assert receipt and receipt["status"] == "0x0" and receipt["logs"] == []
    block = n.rpc("eth_getBlockByHash", receipt["blockHash"], False)
    assert block["transactions"] == [tx_hash] and int(block["timestamp"], 16) == n.timestamp
    item = dict(
        hash=tx_hash,
        gasUsed=int(receipt["gasUsed"], 16),
        block=int(receipt["blockNumber"], 16),
        blockHash=receipt["blockHash"],
        parentHash=block["parentHash"],
        timestamp=n.timestamp,
        chainId=31337,
        signer=owner,
        status=0,
        receipt=receipt,
        rawSigned=n.rpc("eth_getRawTransactionByHash", tx_hash),
    )
    recovered = f.verify_envelope(item)
    assert recovered["input"] == data and recovered["to"].lower() == safe.lower()
    trace = n.rpc("debug_traceTransaction", tx_hash, {"tracer": "callTracer"})

    def frames(node):
        yield node
        for child in node.get("calls", []):
            yield from frames(child)

    expected = d.calldata("Error(string)", "GS013")
    assert trace["output"] == expected and trace.get("error")
    item["safeSignature"] = dict(nonce=nonce, innerHash=digest, signature=signature)
    return item, list(frames(trace))


def measure(holder, hook, key, quantity, primary, initial, observe):
    from safe_batch import ROUTER

    d, n = holder.f.demo, holder.n
    base, tail, claim, strike, quote = [
        primary[k] for k in ("baseFromRange", "baseFromSpot", "claim", "strike", "officialQuoteUSDC")
    ]
    assert base + tail == quantity and quote > 1
    parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    before_time = n.timestamp
    snapshot = n.rpc("evm_snapshot")
    exercise = d.calldata(
        "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)",
        1,
        base,
        base,
        claim,
        strike,
        "0x",
    )
    router = holder.router(key, tail, quote - 1, before_time + 120)
    item, trace = holder.batch("safe.twin.tightLimit", [(hook, exercise), (ROUTER, router)], reject=True)
    after = observe()
    for field in ("wallet", "ownerWallet", "right", "safeNonce", "pools"):
        assert after[field] == initial[field]
    assert int(after["ownerNonce"], 16) == int(initial["ownerNonce"], 16) + 1
    assert initial["ownerWei"] - after["ownerWei"] == item["gasUsed"] * holder.f.GAS_PRICE
    assert item["parentHash"] == parent and item["timestamp"] == before_time + 1
    (physical,) = [t for t in trace if t.get("to", "").lower() == hook.lower() and t.get("input") == exercise]
    assert "error" not in physical
    err = d.calldata("V4TooMuchRequested(uint256,uint256)", quote - 1, quote)
    assert any(t.get("output") == err and t.get("error") for t in trace)
    assert n.rpc("evm_revert", snapshot)
    n.timestamp = before_time
    assert observe() == initial and n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent
    return dict(
        signed=item,
        quotedUSDC=quote,
        maximumUSDC=quote - 1,
        after=after,
        physicalCallFinished=True,
        revertData=d.calldata("Error(string)", "GS013"),
        routerFailure=err,
    )


def verify_rejection(f, sample, rejected_data, successful_data):
    d, r = f.demo, sample["rejection"]
    tx = r["signed"]
    maximum, quote = r["maximumUSDC"], r["quotedUSDC"]
    before, after = sample["initial"], r["after"]
    assert maximum + 1 == quote == sample["outcomes"]["safe.twin.split"]["officialQuoteUSDC"]
    exact = f"{quote:064x}"
    assert successful_data.count(exact) == 2  # V4 exact-output amountInMaximum and SETTLE_ALL ceiling.
    assert rejected_data == successful_data.replace(exact, f"{maximum:064x}")
    assert tx["parentHash"] == sample["parent"] and tx["timestamp"] == sample["decisionUtc"]
    assert tx["safeSignature"]["nonce"] == before["safeNonce"]
    assert tx["status"] == 0 and tx["receipt"]["logs"] == []
    assert r["revertData"] == d.calldata("Error(string)", "GS013") and r["physicalCallFinished"]
    assert r["routerFailure"] == d.calldata("V4TooMuchRequested(uint256,uint256)", maximum, quote)
    for field in ("wallet", "ownerWallet", "right", "safeNonce", "pools"):
        assert after[field] == before[field]
    assert int(after["ownerNonce"], 16) == int(before["ownerNonce"], 16) + 1
    assert before["ownerWei"] - after["ownerWei"] == tx["gasUsed"] * sample["gasPriceWei"]
    print(
        "safe.twin.tightLimit", tx["hash"], tx["gasUsed"], "gas; status 0, same tokens, right and Safe nonce"
    )
