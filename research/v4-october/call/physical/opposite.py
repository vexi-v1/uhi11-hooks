"""Verify the same direct purchase with BASE as currency0 and no spot permissions."""

import argparse
import gzip
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "rangecall-fork"))
from safe_order import CLI, fork, read_endpoint, setup
from safe_batch import PERMIT2, ROUTER
from safe_order_proof import recover_signed_call, topic

d = fork.demo
TARGET = 100 * 10**18
EX = "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)"


def measure(n):
    def bid(safe, hook, base, quote):
        safe.batch(
            "bid",
            [
                (quote, d.calldata("approve(address,uint256)", hook, 2000 * 10**18)),
                (hook, d.calldata("bid(uint256,uint256,address)", 1, 100 * 10**18, safe.address)),
            ],
        )

    safe, hook, lens, plain, base, quote = setup(n, bounded_bid=bid)

    def state():
        return {
            "wallet": [safe.read(t, "balanceOf(address)", safe.address)[0] for t in (base, quote)],
            "right": safe.read(hook, "balanceOf(address,uint256)", safe.address, 1)[0],
            "nonce": safe.nonce(),
            "permit2": safe.read(quote, "allowance(address,address)", safe.address, PERMIT2)[0],
            "router": safe.read(PERMIT2, "allowance(address,address,address)", safe.address, quote, ROUTER)[
                0
            ],
        }

    parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    with read_endpoint(n) as url:
        args = [
            sys.executable,
            str(CLI),
            "--rpc",
            url,
            "--chain-id",
            "31337",
            "--block",
            parent,
            "--holder",
            safe.address,
            "--hook",
            hook,
            "--lens",
            lens,
            "--series",
            "1",
            "--quoter",
            fork.QUOTER,
            "--spot-pool-id",
            fork.pool_id(plain),
            "--safe-route",
            "physical",
            "--base-raw",
        ]

        def get(qty):
            return json.loads(subprocess.check_output(args + [str(qty)], text=True))["safeBatch"]

        plan = get(TARGET)
        excess = get(800 * 10**18)
    before = state()
    assert (
        plan["status"] == "prepared"
        and plan["baseToken"].lower() == base.lower()
        and int(base, 16) < int(quote, 16)
    )
    assert (
        excess["status"] == "unavailable"
        and "safeTransaction" not in excess
        and before["router"] == before["permit2"] == 0
    )
    tx = plan["safeTransaction"]
    assert tx["operation"] == 0
    leg = plan["innerCalls"][0]
    tight = d.calldata(
        EX, 1, TARGET, TARGET, leg["minimumClaimRaw"], int(leg["maximumGrossStrikeRaw"]) - 1, "0x"
    )
    failed, frames = safe.execute("tight", hook, tight, reject=True)
    assert state() == before and any(
        c.get("to", "").lower() == hook.lower() and c.get("output") == d.calldata("StrikeAboveMax()")
        for c in frames
    )
    safe.execute("direct", hook, tx["data"])
    return {
        "sourceBlock": 26423850,
        "safe": safe.address,
        "owner": safe.owner,
        "hook": hook,
        "base": base,
        "quote": quote,
        "plan": plan,
        "largeRequest": excess,
        "before": before,
        "after": state(),
        "signed": n.receipts["direct"],
        "auth": safe.envelopes["direct"],
        "tight": failed,
        "tightData": tight,
    }


def verify(s):
    who = s["safe"]
    plan = s["plan"]
    leg = plan["innerCalls"][0]
    strike, claim = map(int, (leg["maximumGrossStrikeRaw"], leg["minimumClaimRaw"]))
    base, quote = s["base"], s["quote"]
    assert s["sourceBlock"] == 26423850 and int(base, 16) < int(quote, 16)
    assert s["largeRequest"]["status"] == "unavailable" and "safeTransaction" not in s["largeRequest"]
    assert plan["baseToken"].lower() == base.lower() and plan["quoteToken"].lower() == quote.lower()
    data = d.calldata(EX, 1, TARGET, TARGET, claim, strike, "0x")
    assert data == plan["safeTransaction"]["data"] and plan["safeTransaction"]["operation"] == 0
    assert s["tightData"] == d.calldata(EX, 1, TARGET, TARGET, claim, strike - 1, "0x")
    before, after = s["before"], s["after"]
    assert before["right"] == 1 and after["right"] == 0 and after["nonce"] == before["nonce"] + 1
    assert all(a["permit2"] == a["router"] == 0 for a in (before, after))
    assert [a - b for a, b in zip(after["wallet"], before["wallet"])] == [TARGET, claim - strike]
    with d.fresh_node() as evm:
        for item, auth, call, success in [
            (s["tight"], s["tight"]["safeSignature"], s["tightData"], False),
            (s["signed"], s["auth"], data, True),
        ]:
            outer = fork.verify_envelope(item)
            r = item["receipt"]
            assert outer["to"].lower() == who.lower() and outer["signer"].lower() == s["owner"].lower()
            assert (
                int(r["status"], 16) == item["status"] == int(success)
                and int(r["gasUsed"], 16) == item["gasUsed"]
                and r["transactionHash"] == item["hash"]
            )
            digest = recover_signed_call(evm, who, s["owner"], auth, s["hook"], call, 0, outer["input"])
            if not success:
                assert r["logs"] == [] and item["parentHash"] == plan["block"]["hash"]
                continue
            assert digest == plan["safeTransactionHash"] and item["parentHash"] == s["tight"]["blockHash"]
            assert any(
                log["address"].lower() == who.lower()
                and log["topics"] == [d.cast("keccak", "ExecutionSuccess(bytes32,uint256)"), digest]
                for log in r["logs"]
            )
            delivered = [
                d.words(log["data"])
                for log in r["logs"]
                if log["address"].lower() == s["hook"].lower()
                and log["topics"] == [
                    d.cast("keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)"),
                    topic(1),
                    topic(who),
                ]
            ]
            assert len(delivered) == 1 and delivered[0][:3] == [TARGET, strike, claim]
            for token, delta in [(base, TARGET), (quote, claim - strike)]:
                flows = sum(
                    int(l["data"], 16) * ((l["topics"][2] == topic(who)) - (l["topics"][1] == topic(who)))
                    for l in r["logs"]
                    if l["address"].lower() == token.lower()
                    and len(l["topics"]) == 3
                    and l["topics"][0] == d.cast("keccak", "Transfer(address,address,uint256)")
                )
                assert flows == delta
    return {
        "baseRaw": TARGET,
        "grossStrikeRaw": strike,
        "claimRaw": claim,
        "directGas": s["signed"]["gasUsed"],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mine", type=Path)
    p.add_argument("--verify", type=Path, default=HERE / "opposite.json.gz")
    args = p.parse_args()
    if args.mine:
        if args.mine.exists():
            p.error("Choose a fresh output path")
        with fork.fork(26423850) as node:
            sample = measure(node)
        result = verify(sample)
        with args.mine.open("xb") as out:
            out.write(gzip.compress(json.dumps(sample, separators=(",", ":")).encode(), mtime=0))
    else:
        result = verify(json.loads(gzip.decompress(args.verify.read_bytes())))
    print(json.dumps(result, indent=2))
