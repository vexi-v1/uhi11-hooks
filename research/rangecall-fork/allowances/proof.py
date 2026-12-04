"""Recover Safe and outer signatures, compare matched wallets, and reconcile token flows."""
from decimal import Decimal
from types import SimpleNamespace
from safe_order_proof import event, recover_signed_call, topic
from replay import d, f, MULTI, PERMIT2, ROUTER, SafeHolder, BUDGET, CAP, PREMIUM, TARGET
from replay import bid_calls, close_calls, inner


def verify(s):
    standing, scoped = s["standing"], s["scoped"]
    assert s["chainId"] == 31337 and s["sourceBlock"] == 26_423_850
    shared = ("safe", "hook", "owner", "key", "base", "claim", "strike", "spot", "deadline")
    assert all(standing[k] == scoped[k] for k in shared)
    assert standing["key"].lower() == f.key(5, d.ZERO).lower()
    for label in ("bid", "close"):
        a, b = standing["rows"][label], scoped["rows"][label]
        assert a["signed"]["timestamp"] == b["signed"]["timestamp"]
        for k in ("pool", "right", "wallet", "router"):
            assert a["before"][k] == b["before"][k] and a["after"][k] == b["after"][k]

    transfer = d.cast("keccak", "Transfer(address,address,uint256)")
    approved = d.cast("keccak", "Approval(address,address,uint256)")
    success = d.cast("keccak", "ExecutionSuccess(bytes32,uint256)")
    exercised = d.cast("keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)")
    swap = d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
    right = d.cast("keccak", "Transfer(address,address,address,uint256,uint256)")
    gas = {}
    for mode in ("standing", "scoped"):
        m = s[mode]
        safe, hook, owner = [m[k].lower() for k in ("safe", "hook", "owner")]
        rows = m["rows"]
        cap, setup = CAP, m["setup"]
        base, claim, strike, spot, deadline = [m[k] for k in ("base", "claim", "strike", "spot", "deadline")]
        assert 0 < base < TARGET and 0 < claim < strike and spot > 1
        assert m["initial"] == rows["bid"]["before"] and m["initial"]["wallet"] == [0, BUDGET]
        assert m["initial"]["right"] == 0 and rows["bid"]["after"]["right"] == rows["close"]["before"]["right"] == 1
        assert rows["bid"]["after"]["wallet"] == rows["close"]["before"]["wallet"] == [0, BUDGET-PREMIUM]
        assert rows["close"]["after"]["wallet"] == [TARGET, BUDGET-PREMIUM-strike+claim-spot]
        assert rows["close"]["after"]["right"] == 0
        gas[mode] = sum(rows[k]["signed"]["gasUsed"] for k in ("bid", "close"))
        if mode == "standing":
            assert set(rows) == {"bid", "close"} and not m["plans"]
            assert m["initial"]["nonce"] == 1 and rows["close"]["after"]["nonce"] == 3
            assert m["initial"]["allowances"] == [BUDGET]*3
            assert rows["bid"]["after"]["allowances"] == [BUDGET-PREMIUM, BUDGET, BUDGET]
            assert rows["close"]["before"]["allowances"] == rows["bid"]["after"]["allowances"]
            assert rows["close"]["after"]["allowances"] == [BUDGET-PREMIUM-strike+claim, BUDGET-spot, BUDGET-spot]
            gas[mode] += setup["signed"]["gasUsed"]
            expiry = setup["signed"]["timestamp"] - 1 + 2*86400
            setup_calls = [(f.USDC, d.calldata("approve(address,uint256)", dest, BUDGET)) for dest in (hook, PERMIT2)]
            setup_calls.append((PERMIT2, d.calldata("approve(address,address,uint160,uint48)", f.USDC, ROUTER, BUDGET, expiry)))
            calls = {"setup": setup_calls, "bid": [(hook, d.calldata("bid(uint256,uint256,address)", 1, cap, safe))],
                     "close": [(hook, d.calldata("exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)",
                                                1, base, base, claim, strike, "0x")),
                               (ROUTER, SafeHolder.router(SimpleNamespace(f=f), m["key"], TARGET-base, spot, deadline))]}
        else:
            assert set(rows) == {"bid", "close", "bidTooLow", "refund", "spotTooLow", "reduceFunding", "underfunded"}
            assert set(m["plans"]) == {"bid", "close"}
            assert m["plans"]["bid"]["terms"] == {"maxPremiumRaw": str(CAP)}
            assert m["plans"]["close"]["terms"] == dict(ordinaryPoolId=f.pool_id(m["key"]), targetBaseRaw=str(TARGET),
                rangeBaseRaw=str(base), minimumClaimRaw=str(claim), maximumStrikeRaw=str(strike), spotPrefundRaw=str(spot), deadline=deadline)
            assert setup is None and m["initial"]["nonce"] == 0 and rows["close"]["after"]["nonce"] == 2
            for row in rows.values():
                assert row["before"]["allowances"] == row["after"]["allowances"] == [0]*3
            calls = {label: bid_calls(d.calldata, f.USDC, hook, 1, limit, safe)
                     for label, limit in (("bid", CAP), ("bidTooLow", PREMIUM-1))}
            for label, limit in (("close", spot), ("spotTooLow", spot-1), ("underfunded", spot), ("refund", spot+13)):
                calls[label] = close_calls(d.calldata, f.USDC, hook, 1, base, claim, strike, m["key"], True,
                                           f.WETH, TARGET-base, limit, deadline)
            leave = rows["close"]["before"]["wallet"][1] - (strike - claim + spot - 1)
            calls["reduceFunding"] = [(f.USDC, d.calldata("transfer(address,uint256)", m["sponsor"], leave))]
            assert rows["underfunded"]["before"] == rows["reduceFunding"]["after"]
            assert rows["underfunded"]["before"]["wallet"][1] == strike-claim+spot-1
        assert m["gas"] == gas[mode]
        with d.fresh_node() as evm:
            for label, legs in calls.items():
                row = setup if label == "setup" else rows[label]
                tx, auth = row["signed"], row["auth"]
                receipt = tx["receipt"]
                decoded = f.verify_envelope(tx)
                assert receipt["transactionHash"] == tx["hash"] and receipt["blockHash"] == tx["blockHash"]
                assert int(receipt["gasUsed"], 16) == tx["gasUsed"] and int(receipt["status"], 16) == tx["status"]
                assert decoded["signer"].lower() == receipt["from"].lower() == owner
                assert decoded["to"].lower() == receipt["to"].lower() == safe
                assert int(receipt["effectiveGasPrice"],16) == int(decoded["gasPrice"],16) == f.GAS_PRICE
                to, data, op = (*legs[0], 0) if len(legs) == 1 else (MULTI, inner(legs), 1)
                digest = recover_signed_call(evm, safe, owner, auth, to, data, op, decoded["input"])
                logs = receipt["logs"]
                if label in m["plans"]:
                    plan = m["plans"][label]
                    assert plan["safeTransactionHash"] == digest and plan["blockHash"] == tx["parentHash"]
                    assert plan["simulation"] == "succeeded" and plan["safe"].lower() == safe and plan["chainId"] == 31337
                    assert plan["initialAllowances"] == [0]*3
                    assert [(v["to"].lower(),v["data"]) for v in plan["innerCalls"]] == [(a.lower(),b) for a,b in legs]
                    assert plan["safeTransaction"] == dict(to=to.lower(), data=data, value="0", operation=op,
                        safeTxGas="0", baseGas="0", gasPrice="0", gasToken=d.ZERO, refundReceiver=d.ZERO, nonce=str(auth["nonce"]))
                if label == "setup":
                    assert auth["nonce"] == 0 and tx["status"] == 1
                    event(logs, safe, success, digest)
                    continue
                before, after = row["before"], row["after"]
                assert before["nonce"] == auth["nonce"] and before["ownerWei"] - after["ownerWei"] == tx["gasUsed"] * f.GAS_PRICE
                if label in ("underfunded","bidTooLow","spotTooLow"):
                    assert tx["status"] == 0 and not logs
                    assert all(before[k] == after[k] for k in before if k != "ownerWei")
                    continue
                assert tx["status"] == 1 and after["nonce"] == before["nonce"] + 1
                event(logs, safe, success, digest)
                for account, field in ((safe,"wallet"),(ROUTER,"router")):
                    for i, token in enumerate((f.WETH,f.USDC)):
                        flow = sum(int(l["data"],16) * ((l["topics"][2] == topic(account)) - (l["topics"][1] == topic(account)))
                                   for l in logs if l["address"].lower() == token.lower() and len(l["topics"]) == 3 and l["topics"][0] == transfer)
                        assert after[field][i] - before[field][i] == flow
                if label in ("bid","close","refund"):
                    src, dest = (0,safe) if label == "bid" else (safe,0)
                    event(logs, hook, right, topic(src), topic(dest), topic(1))
                    if mode == "scoped":
                        amounts = [int(l["data"],16) for l in logs if l["address"].lower() == f.USDC.lower()
                                   and l["topics"] == [approved, topic(safe), topic(hook)]]
                        assert amounts[0] == (CAP if label == "bid" else strike-claim) and amounts[-1] == 0
                if label in ("close", "refund"):
                    assert d.words(event(logs,hook,exercised,topic(1),topic(safe))["data"])[:3] == [base,strike,claim]
                    assert d.words(event(logs,f.MANAGER,swap,f.pool_id(m["key"]),topic(ROUTER))["data"])[:2] == [2**256-spot,TARGET-base]
                    assert after["router"] == before["router"] and after["wallet"] == rows["close"]["after"]["wallet"]
                if label == "refund":
                    assert int(event(logs,f.USDC,transfer,topic(f.MANAGER),topic(safe))["data"],16) == 13
    print(f"Standing: 3 Safe transactions, {gas['standing']:,} gas. Scoped: 2 transactions, {gas['scoped']:,} gas.")
    mark = Decimal(10)**12 * (Decimal(d.Q96)/scoped["rows"]["close"]["before"]["pool"][0])**2
    saved = gas["standing"]-gas["scoped"]
    print(f"First-use saving: {saved:,} gas ({Decimal(saved)*mark/10**9:.6f} USDC at 1 gwei).")
