"""Recover the Safe's authorizations and reconcile the zero-working-capital receipts offline."""

from decimal import Decimal as D

from safe_order_proof import event, recover_signed_call, topic
from replay import BID, EXERCISE, EXIT, MULTI, PREMIUM, ROUTER, d, f, multisend, sell_calls
from types import SimpleNamespace
from safe_batch import SafeHolder


def verify(s):
    rows = s["rows"]
    safe, owner, actor, hook = (s[k].lower() for k in ("safe", "owner", "actor", "hook"))
    plain = s["ordinaryKey"]
    assert s["chainId"] == 31337 and s["reference"]["close"]["hash"] == f.CLOSE_HASH
    assert plain == f.key(5, d.ZERO) and s["managedKey"].lower() == f.key(5, hook).lower()
    assert s["initial"]["safe"] == [0, PREMIUM] and s["decision"]["safe"] == [0, 0]
    assert s["initial"]["actor"] == s["initial"]["ownerTokens"] == s["decision"]["actor"] == [0, 0]
    assert s["decision"]["right"] == 1 and s["initial"]["right"] == s["decision"]["authorization"] == 0
    assert rows["actor.bid"]["signed"]["parentHash"] == rows["spot.buy"]["signed"]["parentHash"]
    parent = rows["actor.sell"]["signed"]["parentHash"]
    market = s["decision"]["pools"][0]
    assert market == s["decision"]["pools"][1] == rows["spot.sell"]["before"]["pools"][0]
    assert market[:2] == s["reference"]["close"]["slot0"][:2]
    assert rows["actor.sell"]["signed"]["timestamp"] - rows["actor.bid"]["signed"]["timestamp"] == 22 * 3600
    base, claim, strike, sale, net = (s[k] for k in ("base", "claim", "strike", "sale", "net"))
    assert sale + claim - strike == net > claim > 0 and base > 0
    swap_topic = d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
    transferred = d.cast("keccak", "Transfer(address,address,uint256)")
    right = d.cast("keccak", "Transfer(address,address,address,uint256,uint256)")
    exercised = d.cast("keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)")
    conversion = d.cast("keccak", "Sale(uint256,uint256,uint256)")
    success = d.cast("keccak", "ExecutionSuccess(bytes32,uint256)")

    def delta(logs, token, account):
        result = 0
        for log in logs:
            parts = log["topics"]
            if log["address"].lower() == token.lower() and len(parts) == 3 and parts[0] == transferred:
                result += (
                    (int(parts[2], 16) == int(account, 16)) - (int(parts[1], 16) == int(account, 16))
                ) * int(log["data"], 16)
        return result

    def receipt(item):
        tx = f.verify_envelope(item)
        r = item["receipt"]
        assert r["transactionHash"] == tx["hash"] and r["blockHash"] == item["blockHash"]
        assert int(r["status"], 16) == item["status"] and int(r["gasUsed"], 16) == item["gasUsed"]
        assert r["from"].lower() == tx["signer"].lower() and int(tx["gasPrice"], 16) == f.GAS_PRICE
        assert all(
            l["transactionHash"] == tx["hash"] and l["blockHash"] == item["blockHash"] for l in r["logs"]
        )
        return tx, r["logs"]

    deployed, _ = receipt(s["actorDeploy"])
    assert deployed["signer"].lower() == owner and not deployed["to"]
    assert s["actorDeploy"]["receipt"]["contractAddress"].lower() == actor
    assert deployed["input"].endswith(d.cast("abi-encode", "ctor(address,address)", safe, hook)[2:])
    small, small_sale = s["small"], s["smallSale"]
    small_legs = sell_calls(plain, small, small_sale, s["closeTime"] + 120)
    full = d.calldata(EXERCISE, 1, base, base, claim, strike, "0x")
    unfunded = [(hook, full)] + sell_calls(plain, base, sale, s["closeTime"] + 120)
    calls = {
        "safe.bid": (hook, d.calldata(BID, 1, PREMIUM, safe), 0),
        "safe.cash": (hook, d.calldata(EXERCISE, 1, 0, 0, claim, 0, "0x"), 0),
        "safe.unfunded": (MULTI, multisend([dict(to=a, data=b) for a, b in unfunded]), 1),
        "actor.bid": (hook, d.calldata(BID, 1, PREMIUM, actor), 0),
        "actor.cash": (actor, d.calldata(EXIT, 1, 0, claim, 0, claim), 0),
        "actor.sell": (actor, d.calldata(EXIT, 1, base, claim, strike, net), 0),
        "actor.tight": (actor, d.calldata(EXIT, 1, base, claim, strike, net + 1), 0),
        "spot.buy": (
            ROUTER,
            SafeHolder.router(SimpleNamespace(f=f), plain, small, PREMIUM, s["entryTime"] + 120),
            0,
        ),
        "spot.sell": (MULTI, multisend([dict(to=a, data=b) for a, b in small_legs]), 1),
    }
    assert set(calls) == set(rows)
    with d.fresh_node() as vm:
        for label, (dest, data, op) in calls.items():
            row = rows[label]
            item, auth = row["signed"], row["safeSignature"]
            tx, logs = receipt(item)
            assert tx["signer"].lower() == owner and tx["to"].lower() == safe
            digest = recover_signed_call(vm, safe, owner, auth, dest, data, op, tx["input"])
            before, after = row["before"], row["after"]
            assert before["safeNonce"] == auth["nonce"] and before["ownerNonce"] + 1 == after["ownerNonce"]
            assert before["ownerWei"] - after["ownerWei"] == item["gasUsed"] * f.GAS_PRICE
            if label in ("actor.sell", "actor.cash", "actor.tight"):
                assert before == s["decision"] and item["parentHash"] == parent
            assert (
                before["actor"] == after["actor"] == before["ownerTokens"] == after["ownerTokens"] == [0, 0]
            )
            if label in ("actor.tight", "safe.unfunded"):
                assert item["status"] == 0 and not logs
                if label == "actor.tight":
                    assert row["revert"] == d.calldata("MinimumNetQuote(uint256,uint256)", net + 1, net)
                else:
                    assert before["safe"] == [0, 0] and before["safeRight"] == 1
                    assert item["parentHash"] == rows["safe.cash"]["signed"]["parentHash"]
                    assert row["revert"] == d.calldata(
                        "Error(string)", "ERC20: transfer amount exceeds balance"
                    )
                assert all(
                    before[k] == after[k]
                    for k in ("pools", "safeNonce", "authorization", "safe", "right", "safeRight")
                )
                continue
            assert (
                item["status"] == 1
                and after["safeNonce"] == auth["nonce"] + 1
                and after["authorization"] == 0
            )
            event(logs, safe, success, digest)
            token_changes = [delta(logs, token, safe) for token in (f.WETH, f.USDC)]
            assert token_changes == [b - a for a, b in zip(before["safe"], after["safe"])]
            expected = {
                "safe.bid": [0, -PREMIUM],
                "safe.cash": [0, claim],
                "actor.bid": [0, -PREMIUM],
                "actor.cash": [0, claim],
                "actor.sell": [0, net],
                "spot.buy": [small, -PREMIUM],
                "spot.sell": [-small, small_sale],
            }
            assert token_changes == expected[label]
            if label in ("actor.bid", "safe.bid"):
                beneficiary = actor if label == "actor.bid" else safe
                event(logs, hook, right, topic(0), topic(beneficiary), topic(1))
            if label == "safe.cash":
                event(logs, hook, right, topic(safe), topic(0), topic(1))
                assert after["safeRight"] == 0
            if label in ("actor.cash", "actor.sell"):
                event(logs, hook, right, topic(actor), topic(0), topic(1))
                e = event(logs, hook, exercised, topic(1), topic(actor))
                assert d.words(e["data"]) == (
                    [base, strike, claim] if label == "actor.sell" else [0, 0, claim]
                ) + [market[0]]
                event(logs, f.USDC, transferred, topic(actor), topic(safe))
            if label == "actor.sell":
                e = event(logs, f.MANAGER, swap_topic, f.pool_id(plain), topic(actor))
                assert d.words(e["data"])[:2] == [sale, 2**256 - base]
                assert d.words(event(logs, actor, conversion)["data"]) == [base, sale, strike - claim]
                for token, src, dst, amount in (
                    (f.WETH, f.MANAGER, actor, base),
                    (f.WETH, actor, f.MANAGER, base),
                    (f.USDC, f.MANAGER, actor, sale),
                    (f.USDC, actor, f.MANAGER, strike - claim),
                    (f.USDC, actor, safe, net),
                ):
                    assert int(event(logs, token, transferred, topic(src), topic(dst))["data"], 16) == amount
                assert all(delta(logs, t, actor) == 0 for t in (f.USDC, f.WETH))
            if label.startswith("spot."):
                e = event(logs, f.MANAGER, swap_topic, f.pool_id(plain), topic(ROUTER))
                expected = [2**256 - PREMIUM, small] if label == "spot.buy" else [small_sale, 2**256 - small]
                assert d.words(e["data"])[:2] == expected

    for label in ("safe.create", "safe.funding", "safe.approvals"):
        tx, logs = receipt(s["setup"][label])
        if label == "safe.funding":
            assert (
                int(event(logs, f.USDC, transferred, topic(tx["signer"]), topic(safe))["data"], 16) == PREMIUM
            )
    for k in ("coveredWriter", "plainAtMark", "plainAfterSale"):
        tx, logs = receipt(s[k]["signed"])
        assert [delta(logs, t, tx["signer"]) for t in (f.WETH, f.USDC)] == s[k]["proceeds"]
    assert s["plainAtMark"]["signed"]["parentHash"] == parent
    assert s["coveredWriter"]["signed"]["parentHash"] == rows["actor.sell"]["signed"]["blockHash"]
    mark = D(10) ** 12 * (D(d.Q96) / market[0]) ** 2
    gas_usdc = mark / D(10) ** 9
    setup = s["actorDeploy"]["gasUsed"]
    for name, credit, labels in [
        ("Callback", net, ("actor.bid", "actor.sell")),
        ("Cash only", claim, ("actor.bid", "actor.cash")),
        ("Direct Safe cash", claim, ("safe.bid", "safe.cash")),
        ("Premium-sized spot", small_sale, ("spot.buy", "spot.sell")),
    ]:
        gas = sum(rows[label]["signed"]["gasUsed"] for label in labels)
        token_profit = D(credit - PREMIUM) / 10**6
        print(
            f"{name}: {token_profit:.6f} USDC over initial funding, {gas} gas, {token_profit - gas * gas_usdc:.6f} after gas"
        )
    print(f"Experimental holder deployment: {setup} gas ({setup * gas_usdc:.6f} USDC at 1 gwei).")
    print(
        f"Safe before/after: [0, 0] to [0, {net}] raw WETH, USDC; direct callback tx {rows['actor.sell']['signed']['hash']}"
    )
