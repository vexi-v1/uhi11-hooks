"""Sign funded cap claims plus ordinary spot orders after option expiry on private Ethereum forks."""

import argparse
import json
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

sys.dont_write_bytecode = True
from fixture import DAY, D, fork, historical, synthetic
from safe_order_proof import MULTI, PERMIT2, ROUTER, multisend, router_call
from safe_prepared import CLI, read_endpoint


def measure(n, setup):
    safe, hook, lens, plain, base, quote, quantity, source = setup(n)
    read, holder = safe.read, safe.address
    quote_id = int(quote, 16)
    expiry = read(hook, "receipt(uint256)", 1)[4]
    assert n.timestamp < expiry and n.rpc("eth_chainId") == "0x7a69"
    n.timestamp = expiry + 10
    n.rpc("evm_setNextBlockTimestamp", n.timestamp)
    n.rpc("evm_mine")
    claim = read(hook, "receipt(uint256)", 1)[9]
    direction = int(base, 16) > int(quote, 16)
    maximum = read(
        fork.QUOTER,
        f"quoteExactOutputSingle(({D.KEY},bool,uint128,bytes))",
        f"({plain},{str(direction).lower()},{quantity},0x)",
    )[0]
    target_cash = maximum - claim
    assert 0 < claim < maximum

    def bal(token, who):
        return read(token, "balanceOf(address)", who)[0]

    excess = bal(quote, holder) - target_cash
    assert excess >= 0
    if excess:
        safe.execute("limit.wallet", quote, D.calldata("transfer(address,uint256)", n.actors[0], excess))

    def head():
        return n.rpc("eth_getBlockByNumber", "latest", False)["hash"]

    def state():
        return {
            "wallet": [bal(base, holder), bal(quote, holder)],
            "writer": [bal(base, n.actors[1]), bal(quote, n.actors[1])],
            "manager": [bal(base, fork.MANAGER), bal(quote, fork.MANAGER)],
            "hook": [bal(base, hook), bal(quote, hook)],
            "managerCredit": read(fork.MANAGER, "balanceOf(address,uint256)", hook, quote_id)[0],
            "right": read(hook, "balanceOf(address,uint256)", holder, 1)[0],
            "receipt": read(hook, "receipt(uint256)", 1),
            "nonce": safe.nonce(),
            "ordinarySlot": read(fork.STATE, "getSlot0(bytes32)", fork.pool_id(plain)),
            "tokenAllowance": read(quote, "allowance(address,address)", holder, PERMIT2)[0],
            "permit": read(PERMIT2, "allowance(address,address,address)", holder, quote, ROUTER),
            "ownerWei": int(n.rpc("eth_getBalance", safe.owner, "latest"), 16),
        }

    @contextmanager
    def sibling():
        snap, timestamp, parent = n.rpc("evm_snapshot"), n.timestamp, head()
        try:
            yield
        finally:
            assert n.rpc("evm_revert", snap)
            n.timestamp = timestamp
            assert head() == parent

    def compare():
        with read_endpoint(n) as url:
            args = [
                sys.executable,
                str(CLI),
                "--rpc",
                url,
                "--chain-id",
                "31337",
                "--block",
                head(),
                "--holder",
                holder,
                "--hook",
                hook,
                "--lens",
                lens,
                "--series",
                "1",
                "--base-raw",
                str(quantity),
                "--quoter",
                fork.QUOTER,
                "--spot-pool-id",
                fork.pool_id(plain),
                "--safe-route",
                "cashPlusSpot",
            ]
            return json.loads(subprocess.check_output(args, text=True))

    parent = head()
    before = state()
    assert before["wallet"] == [0, target_cash] and before["right"] == 1
    decision = compare()
    plan = decision["safeBatch"]
    assert plan["status"] == "prepared" and plan["simulation"]["status"] == "succeeded", plan
    assert plan["block"]["hash"] == parent and int(plan["safeNonce"]) == before["nonce"]
    assert (
        plan["lastValidTimestamp"] == min(plan["deadline"], before["permit"][1])
        and plan["lastValidTimestamp"] > expiry
    )
    assert decision["phase"] == "KnockedOut" and decision["cashPlusSpot"]["cashAction"] == "claim(uint256)"
    claim_call, spot = plan["innerCalls"]
    assert claim_call["data"] == D.calldata("claim(uint256)", 1)
    assert int(spot["maximumQuoteRaw"]) == maximum and plan["authorizations"]["hookAllowanceRaw"] is None
    assert head() == parent and state() == before
    with sibling():
        safe.execute("one.atom.short", quote, D.calldata("transfer(address,uint256)", n.actors[0], 1))
        short = compare()
        assert (
            short["cashPlusSpot"]["status"] == "unavailable" and short["safeBatch"]["status"] == "unavailable"
        )
        assert "safeTransaction" not in short["safeBatch"]
    with sibling():
        safe.execute(
            "approval.short",
            PERMIT2,
            D.calldata(
                "approve(address,address,uint160,uint48)", quote, ROUTER, maximum - 1, n.timestamp + 120
            ),
        )
        low_permit = compare()["safeBatch"]
        assert low_permit["status"] == "unavailable" and "allowance" in low_permit["reason"]
    with sibling():
        safe.execute(
            "approval.elapsed",
            PERMIT2,
            D.calldata("approve(address,address,uint160,uint48)", quote, ROUTER, maximum, n.timestamp),
        )
        stale_permit = compare()["safeBatch"]
        assert stale_permit["status"] == "unavailable" and "timestamp" in stale_permit["reason"]
    with sibling():
        tx = plan["safeTransaction"]
        safe.execute("atomic", tx["to"], tx["data"], tx["operation"])
        atomic_state = state()
        assert safe.envelopes["atomic"]["innerHash"] == plan["safeTransactionHash"]
    with sibling():
        safe.execute("claim", hook, claim_call["data"])
        between = state()
        assert between["wallet"] == [0, maximum] and between["right"] == 0
        safe.execute("spot", ROUTER, spot["data"])
        separate_state = state()
    with sibling():
        too_tight = router_call(plain, direction, base, quote, quantity, maximum - 1, plan["deadline"])
        changed = [claim_call, dict(spot, data=too_tight)]
        reject, trace = safe.execute("rejected", MULTI, multisend(changed), 1, reject=True)
        (claim_frame,) = [
            c for c in trace if c["to"].lower() == hook.lower() and c.get("input") == claim_call["data"]
        ]
        (spot_frame,) = [
            c for c in trace if c["to"].lower() == ROUTER.lower() and c.get("input") == too_tight
        ]
        assert (
            not claim_frame.get("error")
            and int(claim_frame["output"], 16) == claim
            and spot_frame.get("error")
        )
        limit_error = D.calldata("V4TooMuchRequested(uint256,uint256)", maximum - 1, maximum)
        assert spot_frame.get("output") == limit_error
        reject["limitError"] = limit_error
        reject["claimTrace"] = {
            "to": claim_frame["to"],
            "input": claim_frame["input"],
            "output": claim_frame["output"],
        }
        reject["routerTrace"] = {
            "to": spot_frame["to"],
            "input": spot_frame["input"],
            "output": spot_frame["output"],
        }
        rejected_state = state()
    assert state() == before and atomic_state["wallet"] == separate_state["wallet"] == [quantity, 0]
    return {
        "source": source,
        "chainId": 31337,
        "safe": holder,
        "owner": safe.owner,
        "writer": n.actors[1],
        "manager": fork.MANAGER,
        "base": base,
        "quote": quote,
        "hook": hook,
        "plain": plain,
        "quantity": quantity,
        "maximum": maximum,
        "claim": claim,
        "before": before,
        "between": between,
        "afterAtomic": atomic_state,
        "afterSeparate": separate_state,
        "afterRejected": rejected_state,
        "plan": plan,
        "rejected": reject,
        "unavailable": {
            "oneAtomShort": short["safeBatch"]["reason"],
            "lowAllowance": low_permit["reason"],
            "expiredAllowance": stale_permit["reason"],
        },
        "receipts": {k: n.receipts[k] for k in ("atomic", "claim", "spot")},
        "signatures": {k: safe.envelopes[k] for k in ("atomic", "claim", "spot")},
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--order", required=True, choices=("historical", "opposite"))
    a = p.parse_args()
    if a.output.exists():
        p.error("Choose a new evidence filename")
    source_block = DAY["expiryBlock"] if a.order == "historical" else 26_423_850
    with fork.fork(source_block) as node:
        result = measure(node, historical if a.order == "historical" else synthetic)
    from verify import verify

    verify(result)
    a.output.write_text(json.dumps(result, indent=2) + "\n")
