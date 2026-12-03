"""Recover an entered, unbid BASE=currency0 series with a signed two-LP Safe and an ordinary twin."""

import argparse
import gzip
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from safe_order import setup
from safe_order_proof import recover_signed_call, multisend
from safe_plans import execute_plan, read_endpoint
from safe_prepared import fork

d = fork.demo
RECOVER = fork.ROOT / "tools/rangecall-holder/recover_unsold.py"
SALT = d.ZERO_WORD
OTHER_SALT = f"0x{1:064x}"


def modify(key, units, salt):
    return d.calldata(d.MODIFY, key, f"(200,690,{units},{salt})", "0x")


def capture(n):
    assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == fork.CLOSE_HASH
    admin, other, _, trader = n.actors
    participants = {}

    def seed(s, hook, base, router, plain, total):
        major = total * 2 // 3
        minor = total - major
        n.invoke("fund.safe.base", other, base, "transfer(address,uint256)", s.address, 2500 * d.UNIT)
        s.batch(
            "authorize.writer",
            [
                (base, d.calldata("approve(address,uint256)", spender, 2500 * d.UNIT))
                for spender in (hook, router)
            ],
        )
        s.execute("deposit.safe", hook, d.calldata("deposit(uint256,uint128,uint256)", 1, major, d.MAX))
        s.execute("plain.safe.deposit", router, modify(plain, major, SALT))
        n.invoke("deposit.other", other, hook, "deposit(uint256,uint128,uint256)", 1, minor, d.MAX)
        n.mine("plain.other.deposit", other, router, modify(plain, minor, OTHER_SALT))
        participants.update(router=router, total=total, major=major, minor=minor)

    # Skip the optional bid. setup moves both equal-depth pools from tick 0 inside [200,690].
    s, h, _, plain, base, quote = setup(n, bounded_bid=lambda *_: None, seed_writers=seed)
    managed = f"({base},{quote},500,10,{h})"
    swap = n.rpc("eth_getTransactionReceipt", n.receipts["deploy.swaps"]["hash"])["contractAddress"]
    assert s.read(h, "phase(uint256)", 1) == [3]
    n.invoke("approve.trader.base", trader, base, "approve(address,uint256)", swap, d.MAX)
    for key, label in ((plain, "plain"), (managed, "hook")):
        n.invoke(
            "return." + label,
            trader,
            swap,
            d.SWAP,
            key,
            f"(true,{-1000000 * d.UNIT},{d.Q96 * 1015 // 1000})",
            "(false,false)",
            "0x",
        )
    tokens = (base, quote)
    read = s.read
    balances = lambda who: [read(t, "balanceOf(address)", who)[0] for t in tokens]

    def state():
        return dict(
            wallet=balances(s.address),
            otherWallet=balances(other),
            phase=read(h, "phase(uint256)", 1)[0],
            shares=read(h, "sharesOf(uint256,address)", 1, s.address)[0],
            otherShares=read(h, "sharesOf(uint256,address)", 1, other)[0],
            hookClaims=[read(fork.MANAGER, "balanceOf(address,uint256)", h, int(t, 16))[0] for t in tokens],
            receipt=read(h, "receipt(uint256)", 1),
            nonce=s.nonce(),
        )

    before = state()
    epoch = n.timestamp
    parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    with read_endpoint(n) as url:
        plan = json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    str(RECOVER),
                    "--rpc",
                    url,
                    "--safe",
                    s.address,
                    "--hook",
                    h,
                    "--series",
                    "1",
                    "--block",
                    parent,
                    "--json",
                ],
                text=True,
            )
        )
    assert (
        plan["status"] == "prepared"
        and plan["baseIsCurrency0"]
        and plan["simulation"]["status"] == "succeeded"
    )
    assert [x["action"] for x in plan["innerCalls"]] == ["close", "redeem"]
    slots = [read(fork.STATE, "getSlot0(bytes32)", fork.pool_id(k)) for k in (plain, managed)]
    assert slots[0] == slots[1] and 200 < slots[0][1] < 690
    covered_snapshot = n.rpc("evm_snapshot")
    execute_plan(s, "refund.safe", plan)
    recovered = state()
    n.invoke("refund.other", other, h, "redeem(uint256)", 1)
    both = state()
    signed = {}

    def record(label):
        item = dict(n.receipts[label])
        item["rawSigned"] = n.rpc("eth_getRawTransactionByHash", item["hash"])
        item["receipt"] = n.rpc("eth_getTransactionReceipt", item["hash"])
        signed[label] = item

    for label in ("move.plain", "move.hook", "return.plain", "return.hook", "refund.safe", "refund.other"):
        record(label)
    assert n.rpc("evm_revert", covered_snapshot)
    n.timestamp = epoch
    assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent and state() == before
    split_snapshot = n.rpc("evm_snapshot")
    for action in ("close", "redeem"):
        label = "separate." + action
        s.execute(label, h, d.calldata(action + "(uint256)", 1))
        record(label)
    split = state()
    assert n.rpc("evm_revert", split_snapshot)
    n.timestamp = epoch
    assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent and state() == before
    s.execute("ordinary.safe", participants["router"], modify(plain, -participants["major"], SALT))
    n.mine(
        "ordinary.other", other, participants["router"], modify(plain, -participants["minor"], OTHER_SALT)
    )
    for label in ("ordinary.safe", "ordinary.other"):
        record(label)
    return dict(
        sourceBlock=26423850,
        anchor=fork.CLOSE_HASH,
        chain=31337,
        parent=parent,
        safe=s.address,
        owner=s.owner,
        other=other,
        hook=h,
        base=base,
        quote=quote,
        pool=managed,
        plain=plain,
        slot=slots[0],
        positions=participants,
        before=before,
        afterSafe=recovered,
        afterBoth=both,
        ordinaryAfterBoth=state(),
        separateAfterSafe=split,
        plan=plan,
        signed=signed,
        authorizations={
            k: s.envelopes[k] for k in ("refund.safe", "ordinary.safe", "separate.close", "separate.redeem")
        },
    )


def verify(r):
    assert r["sourceBlock"] == 26423850 and r["anchor"] == fork.CLOSE_HASH and r["chain"] == 31337
    expected = [
        dict(to=r["hook"], data=d.calldata(action + "(uint256)", 1)) for action in ("close", "redeem")
    ]
    assert r["plan"]["safeTransaction"]["data"] == multisend(expected)
    assert [(c["to"].lower(), c["data"]) for c in r["plan"]["innerCalls"]] == [
        (c["to"].lower(), c["data"]) for c in expected
    ]
    h, s, other = r["hook"], r["safe"], r["other"]
    tokens = [r["base"], r["quote"]]
    assert int(tokens[0], 16) < int(tokens[1], 16) and 200 < r["slot"][1] < 690
    p = r["positions"]
    plan = r["plan"]
    b, one, two, plain = [r[k] for k in ("before", "afterSafe", "afterBoth", "ordinaryAfterBoth")]
    assert [b["phase"], one["phase"], two["phase"], plain["phase"]] == [3, 9, 9, 3]
    assert all(
        r["separateAfterSafe"][k] == one[k]
        for k in ("wallet", "otherWallet", "shares", "otherShares", "hookClaims", "phase")
    )
    assert b["shares"] == p["major"] and b["otherShares"] == one["otherShares"] == p["minor"]
    assert b["receipt"][13:17] == [0] * 4 and p["major"] + p["minor"] == p["total"]
    assert one["shares"] == two["shares"] == two["otherShares"] == 0
    assert one["receipt"] == two["receipt"] and one["receipt"][0] == 6 and one["receipt"][8] == 0
    pot = one["receipt"][13:15]
    fees = one["receipt"][15:17]
    assert all(0 < f < a for f, a in zip(fees, pot))
    move = lambda holder, after: [a - bb for a, bb in zip(after[holder], b[holder])]
    paid = move("wallet", one)
    small = move("otherWallet", two)
    assert (
        paid
        == [x * p["major"] // p["total"] for x in pot]
        == [int(plan["expectedPayout"][k]) for k in ("baseRaw", "quoteRaw")]
    )
    assert small == [x * p["minor"] // p["total"] for x in pot]
    assert paid == move("wallet", two) and all(v > 0 for v in paid)
    assert one["hookClaims"] == [x - y for x, y in zip(pot, paid)]
    assert (
        two["hookClaims"] == [x - y - z for x, y, z in zip(pot, paid, small)]
        and max(two["hookClaims"]) <= 1
    )
    for wallet, qty in (("wallet", paid), ("otherWallet", small)):
        assert all(abs(a - v) <= 2 for a, v in zip(move(wallet, plain), qty))
    assert (
        plan["block"]["hash"] == r["parent"]
        and plan["baseToken"] == tokens[0].lower()
        and plan["quoteToken"] == tokens[1].lower()
    )
    assert (
        int(plan["sharesRaw"]) == p["major"]
        and plan["phase"] == "Void"
        and plan["expectedPayout"]["source"] == "simulated close receipt"
    )
    assert (
        r["signed"]["refund.safe"]["parentHash"]
        == r["signed"]["ordinary.safe"]["parentHash"]
        == r["parent"]
    )
    assert (
        r["signed"]["separate.close"]["parentHash"] == r["parent"]
        and r["signed"]["separate.redeem"]["parentHash"] == r["signed"]["separate.close"]["blockHash"]
    )
    transfer = d.cast("keccak", "Transfer(address,address,uint256)")
    swap = d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")

    def topic(a):
        return f"0x{int(a, 16):064x}"

    def net(logs, who):
        return [
            sum(
                int(l["data"], 16) * ((l["topics"][2] == topic(who)) - (l["topics"][1] == topic(who)))
                for l in logs
                if l["address"].lower() == t.lower() and l["topics"][0] == transfer
            )
            for t in tokens
        ]

    for side, nm in (("forward", "move."), ("reverse", "return.")):
        prices = []
        for pool, k in ((r["plain"], "plain"), (r["pool"], "hook")):
            e = r["signed"][nm + k]
            (log,) = [
                l
                for l in e["receipt"]["logs"]
                if l["address"].lower() == fork.MANAGER and l["topics"][:2] == [swap, fork.pool_id(pool)]
            ]
            prices.append(d.words(log["data"]))
        assert prices[0] == prices[1] and 200 < prices[0][4] < 690
    for label, item in r["signed"].items():
        tx = fork.verify_envelope(item)
        rc = item["receipt"]
        assert (
            rc["transactionHash"] == item["hash"]
            and rc["blockHash"] == item["blockHash"]
            and rc["status"] == "0x1"
            and int(rc["gasUsed"], 16) == item["gasUsed"]
        )
        if label in r["authorizations"]:
            target, data, op = (
                (plan["safeTransaction"]["to"], plan["safeTransaction"]["data"], 1)
                if label == "refund.safe"
                else (p["router"], modify(r["plain"], -p["major"], SALT), 0)
            )
            if label.startswith("separate."):
                target, data, op = h, d.calldata(label.split(".")[1] + "(uint256)", 1), 0
            with d.fresh_node() as evm:
                recover_signed_call(
                    evm, s, r["owner"], r["authorizations"][label], target, data, op, tx["input"]
                )
            assert tx["to"].lower() == s.lower() and tx["signer"].lower() == r["owner"].lower()
            if label == "refund.safe":
                assert r["authorizations"][label]["innerHash"] == plan["safeTransactionHash"]
        if label.startswith(("refund.", "ordinary.")):
            who = s if label.endswith("safe") else other
            a = paid if who == s else small
            if label.startswith("ordinary."):
                a = move("wallet" if who == s else "otherWallet", plain)
            assert net(rc["logs"], who) == a
        if label.startswith("refund."):
            rec_topic = d.cast("keccak", "Redeemed(uint256,address,uint256,uint256)")
            (e,) = [
                l
                for l in rc["logs"]
                if l["address"].lower() == h.lower() and l["topics"] == [rec_topic, topic("1"), topic(who)]
            ]
            assert d.words(e["data"]) == a
    closed = d.cast("keccak", "Closed(uint256,uint8,uint256,uint256,uint160)")
    (e,) = [
        l
        for l in r["signed"]["refund.safe"]["receipt"]["logs"]
        if l["address"].lower() == h.lower() and l["topics"] == [closed, topic("1")]
    ]
    assert d.words(e["data"]) == [6, *pot, r["slot"][0]]
    print(
        "Safe BASE and QUOTE",
        paid,
        "ordinary",
        move("wallet", plain),
        "total fees",
        fees,
        "residual",
        two["hookClaims"],
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("evidence", type=Path)
    ap.add_argument("--verify", action="store_true")
    a = ap.parse_args()
    if a.verify:
        result = json.loads(gzip.decompress(a.evidence.read_bytes()))
    else:
        if a.evidence.exists():
            ap.error("Choose a new .json.gz evidence filename")
        with fork.fork(26423850) as node:
            result = capture(node)
    verify(result)
    if not a.verify:
        with a.evidence.open("xb") as f:
            f.write(gzip.compress((json.dumps(result, indent=2) + "\n").encode(), mtime=0))
