#!/usr/bin/env python3
"""Exercise a bounded Safe bid and exact-output purchase with BASE as currency0 on private Anvil."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import safe_order
from safe_batch import MULTI, PERMIT2, ROUTER
from safe_order_proof import d, event, fork, multisend, recover_signed_call, topic
from bounded import bid_calls, close_calls


def account(safe, hook, base, quote):
    read, who = safe.read, safe.address
    return dict(
        wallet=[read(token, "balanceOf(address)", who)[0] for token in (base, quote)],
        allowances=[read(quote, "allowance(address,address)", who, spender)[0] for spender in (hook, PERMIT2)]
                    + [read(PERMIT2, "allowance(address,address,address)", who, quote, ROUTER)[0]],
        right=read(hook, "balanceOf(address,uint256)", who, 1)[0], nonce=safe.nonce(),
        router=[read(token, "balanceOf(address)", ROUTER)[0] for token in (base, quote)],
    )


def measure(n):
    result = dict(chainId=31337, anchorBlock=26_423_850)

    def bid(safe, hook, base, quote):
        before = account(safe, hook, base, quote)
        cap = 10 * d.UNIT
        safe.batch("bounded.bid", bid_calls(d.calldata, quote, hook, 1, cap, safe.address))
        after = account(safe, hook, base, quote)
        assert before["allowances"] == after["allowances"] == [0, 0, 0]
        assert before["right"] == before["nonce"] == 0 and after["right"] == after["nonce"] == 1
        assert 0 < before["wallet"][1] - after["wallet"][1] < cap
        result.update(bid=dict(cap=cap, before=before, after=after, receipt=n.receipts["bounded.bid"],
                               authorization=safe.envelopes["bounded.bid"]))

    safe, hook, lens, plain, base, quote = safe_order.setup(n, bounded_bid=bid)
    assert int(base, 16) < int(quote, 16)
    result.update(safe=safe.address, owner=safe.owner, hook=hook, base=base, quote=quote, ordinaryKey=plain)
    for token, atoms in ((base, 11), (quote, 13)):
        n.invoke("dust." + token, n.actors[0], token, "mint(address,uint256)", ROUTER, atoms)
    target = 800 * d.UNIT
    inventory = safe.read(hook, "quote(uint256)", 1)[2]
    amount, claim, strike = safe.read(lens, "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)",
                                      hook, 1, inventory, inventory, 0, "0x")[:3]
    assert amount == inventory and 0 < inventory < target and strike > claim
    tail = target - inventory
    limit = safe.read(fork.QUOTER, f"quoteExactOutputSingle(({d.KEY},bool,uint128,bytes))",
                      f"({plain},false,{tail},0x)")[0]
    deadline = n.timestamp + 120
    def calls(maximum):
        return close_calls(d.calldata, quote, hook, 1, inventory, claim, strike, plain,
                           False, base, tail, maximum, deadline)

    result.update(target=target, inventory=inventory, claim=claim, strike=strike, spot=limit, deadline=deadline)
    initial = account(safe, hook, base, quote)
    failed = {}
    for reason in ("spotCap", "funding"):
        parent_time = n.timestamp
        snapshot = n.rpc("evm_snapshot")
        if reason == "funding":
            # Leave exactly one atom less than the net quote required by the two legs.
            excess = initial["wallet"][1] - (strike - claim + limit - 1)
            safe.execute("funding.fixture", quote, d.calldata("transfer(address,uint256)", n.actors[0], excess))
        before = account(safe, hook, base, quote)
        maximum = limit - 1 if reason == "spotCap" else limit
        receipt, frames = safe.batch(reason, calls(maximum), reject=True)
        after = account(safe, hook, base, quote)
        assert before == after and before["right"] == 1 and before["allowances"] == [0, 0, 0]
        if reason == "spotCap":
            error = d.calldata("V4TooMuchRequested(uint256,uint256)", maximum, limit)
            assert any(frame.get("output") == error and frame.get("error") for frame in frames)
        else:
            transfer = d.calldata("transfer(address,uint256)", ROUTER, limit)
            assert any(f.get("to", "").lower() == quote.lower() and f.get("input") == transfer
                       and f.get("error") for f in frames)
        failed[reason] = dict(before=before, after=after, maximum=maximum, receipt=receipt)
        if reason == "funding":
            failed[reason]["fixture"] = dict(amount=excess, recipient=n.actors[0],
                                             receipt=n.receipts["funding.fixture"], authorization=safe.envelopes["funding.fixture"])
        assert n.rpc("evm_revert", snapshot)
        n.timestamp = parent_time
        assert account(safe, hook, base, quote) == initial
    # Prefund 17 extra QUOTE atoms to require an actual refund. Both router dust balances must survive.
    maximum = limit + 17
    safe.batch("bounded.close", calls(maximum))
    final = account(safe, hook, base, quote)
    result.update(failures=failed, close=dict(before=initial, after=final, maximum=maximum,
                  receipt=n.receipts["bounded.close"], authorization=safe.envelopes["bounded.close"]))
    return result


def verify(result):
    safe, owner, hook, base, quote, plain = (result[k] for k in ("safe", "owner", "hook", "base", "quote", "ordinaryKey"))
    assert result["chainId"] == 31337 and result["anchorBlock"] == 26_423_850
    assert int(base, 16) < int(quote, 16) and plain.lower() == f"({base},{quote},500,10,{d.ZERO})".lower()
    target, inventory, claim, strike, limit = (result[k] for k in ("target", "inventory", "claim", "strike", "spot"))
    bid, close = result["bid"], result["close"]
    assert target == 800 * d.UNIT and 0 < inventory < target and strike > claim
    tail = target - inventory
    def close_orders(maximum):
        return close_calls(d.calldata, quote, hook, 1, inventory, claim, strike, plain, False,
                           base, tail, maximum, result["deadline"])

    cases = [(bid, bid_calls(d.calldata, quote, hook, 1, bid["cap"], safe), True),
             (close, close_orders(close["maximum"]), True)]
    assert set(result["failures"]) == {"funding", "spotCap"}
    for name, failed in result["failures"].items():
        assert failed["before"] == failed["after"] and failed["before"]["right"] == 1
        assert failed["before"]["allowances"] == [0, 0, 0]
        assert failed["maximum"] == limit - (name == "spotCap")
        if name == "funding":
            assert failed["before"]["wallet"][1] == strike - claim + limit - 1
            fixture = failed["fixture"]
            assert failed["receipt"]["parentHash"] == fixture["receipt"]["blockHash"]
            assert failed["before"]["nonce"] == close["before"]["nonce"] + 1
            assert fixture["amount"] == close["before"]["wallet"][1] - failed["before"]["wallet"][1]
            encoded = d.calldata("transfer(address,uint256)", fixture["recipient"], fixture["amount"])
            outer = fork.verify_envelope(fixture["receipt"])
            assert outer["to"].lower() == safe.lower() and outer["signer"].lower() == owner.lower()
            with d.fresh_node() as evm:
                recover_signed_call(evm, safe, owner, fixture["authorization"], quote, encoded, 0, outer["input"])
        else:
            assert failed["before"] == close["before"]
        cases.append((failed, close_orders(failed["maximum"]), False))
    with d.fresh_node() as evm:
        for branch, orders, success in cases:
            item = branch["receipt"]
            auth = branch["authorization"] if success else item["safeSignature"]
            assert auth["nonce"] == branch["before"]["nonce"]
            tx = fork.verify_envelope(item)
            assert tx["signer"].lower() == owner.lower() and tx["to"].lower() == safe.lower()
            data = multisend([dict(to=to, data=call) for to, call in orders])
            digest = recover_signed_call(evm, safe, owner, auth, MULTI, data, 1, tx["input"])
            r = item["receipt"]
            assert r["transactionHash"] == item["hash"] and r["blockHash"] == item["blockHash"]
            assert int(r["gasUsed"], 16) == item["gasUsed"] and int(r["status"], 16) == item["status"] == int(success)
            if success:
                event(r["logs"], safe, d.cast("keccak", "ExecutionSuccess(bytes32,uint256)"), digest)
            else:
                assert r["logs"] == []
    assert bid["before"]["nonce"] == bid["before"]["right"] == 0
    assert bid["after"]["nonce"] == bid["after"]["right"] == close["before"]["right"] == close["before"]["nonce"] == 1
    assert close["after"]["nonce"] == 2 and close["after"]["right"] == 0
    assert all(s["allowances"] == [0, 0, 0] for b in (bid, close) for s in (b["before"], b["after"]))
    prev = close["before"]["wallet"]
    assert bid["after"]["wallet"] == prev and close["after"]["wallet"] == [prev[0] + target, prev[1] + claim - strike - limit]
    assert close["before"]["router"] == close["after"]["router"] == [11, 13]
    assert close["maximum"] == limit + 17
    transfer = d.cast("keccak", "Transfer(address,address,uint256)")
    bid_logs = bid["receipt"]["receipt"]["logs"]
    premium = bid["before"]["wallet"][1] - bid["after"]["wallet"][1]
    assert 0 < premium < bid["cap"]
    assert int(event(bid_logs, quote, transfer, topic(safe), topic(fork.MANAGER))["data"], 16) == premium
    logs = close["receipt"]["receipt"]["logs"]
    approval = d.cast("keccak", "Approval(address,address,uint256)")
    right = d.cast("keccak", "Transfer(address,address,address,uint256,uint256)")
    for entries, limit_amount, sender, recipient in ((bid_logs, bid["cap"], d.ZERO, safe),
                                                    (logs, strike - claim, safe, d.ZERO)):
        approvals = [e for e in entries if e["address"].lower() == quote.lower() and e["topics"][0] == approval]
        assert all(e["topics"][1:] == [topic(safe), topic(hook)] for e in approvals)
        assert [int(e["data"], 16) for e in approvals] == [limit_amount, 0]
        change = event(entries, hook, right, topic(sender), topic(recipient), topic(1))
        assert d.words(change["data"]) == [int(safe, 16), 1]
    assert int(event(logs, quote, transfer, topic(safe), topic(ROUTER))["data"], 16) == close["maximum"]
    assert int(event(logs, quote, transfer, topic(fork.MANAGER), topic(safe))["data"], 16) == 17
    swap = d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
    (hit,) = [log for log in logs if log["address"].lower() == fork.MANAGER.lower() and log["topics"][:2] == [swap, fork.pool_id(plain)]]
    assert d.words(hit["data"])[:2] == [tail, 2**256 - limit]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.verify:
        result = json.loads(args.file.read_text())
    else:
        if args.file.exists():
            parser.error("Choose a new evidence filename")
        with fork.fork(26_423_850) as node:
            result = measure(node)
    verify(result)
    if not args.verify:
        with args.file.open("x") as output:
            json.dump(result, output, indent=2)
            output.write("\n")
    print("Verified the currency0 bid, close, 17-atom refund and two atomic rejections.")
