"""Exercise a complete BASE order from the range without a spot pool or router funding."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from safe_order_proof import d, event, fork as f, multisend, recover_signed_call, topic
from safe_plans import CLI, read_endpoint
from replay import CAP, FreshSafe
from reverse import account
from bounded import bid_calls, range_calls
from safe_batch import MULTI, ROUTER


def measure_at_close(safe, hook, lens, base_token, quote_token, target):
    n = safe.n
    inventory = safe.read(hook, "quote(uint256)", 1)[2]
    target = inventory if target is None else target
    assert 0 < target <= inventory
    before = account(safe, hook, base_token, quote_token)
    assert before["right"] == 1 and before["allowances"] == [0, 0, 0]
    with read_endpoint(n) as url:
        args = [sys.executable, str(CLI.with_name("bounded.py")), "--rpc", url, "--holder", safe.address,
                "--hook", hook, "--series", "1", "--lens", lens, "--base-raw", str(target)]
        plan = json.loads(subprocess.check_output(args, text=True))
    terms = plan["terms"]
    claim, strike = int(terms["minimumClaimRaw"]), int(terms["maximumStrikeRaw"])
    due = strike - claim
    result = dict(base=base_token, quote=quote_token, safe=safe.address, owner=safe.owner, hook=hook,
                  inventory=inventory, target=target, plan=plan, rows={})
    for name in (("tightStrike", "underfunded", "fill") if due > 0 else ("tightStrike", "fill")):
        snap, timestamp = n.rpc("evm_snapshot"), n.timestamp
        if name == "underfunded":
            excess = before["wallet"][1] - (due - 1)
            safe.execute("funding.fixture", quote_token, d.calldata("transfer(address,uint256)", n.actors[0], excess))
        initial = account(safe, hook, base_token, quote_token)
        if name == "fill":
            calls = [(leg["to"], leg["data"]) for leg in plan["innerCalls"]]
            safe.batch(name, calls)
            item, auth = n.receipts[name], safe.envelopes[name]
        else:
            limit = strike - int(name == "tightStrike")
            calls = range_calls(d.calldata, quote_token, hook, 1, target, claim, limit)
            item, trace = safe.batch(name, calls, reject=True)
            auth = item.pop("safeSignature")
            if name == "tightStrike":
                assert any(frame.get("error") and frame.get("output") == d.calldata("StrikeAboveMax()") for frame in trace)
            else:
                debit = d.calldata("transferFrom(address,address,uint256)", safe.address, f.MANAGER, due)
                assert any(frame.get("error") and frame.get("input") == debit for frame in trace)
        result["rows"][name] = dict(before=initial, after=account(safe, hook, base_token, quote_token), signed=item, auth=auth)
        assert n.rpc("evm_revert", snap)
        n.timestamp = timestamp
        assert account(safe, hook, base_token, quote_token) == before
    return result


def verify(result):
    base, quote, hook, safe, owner = (result[k] for k in ("base","quote","hook","safe","owner"))
    target, plan, rows = result["target"], result["plan"], result["rows"]
    terms = plan["terms"]
    strike, claim = int(terms["maximumStrikeRaw"]), int(terms["minimumClaimRaw"])
    due = strike - claim
    expected = {"tightStrike", "fill", "underfunded"} if due > 0 else {"tightStrike", "fill"}
    assert 0 < target <= result["inventory"] and set(rows) == expected
    assert terms == dict(targetBaseRaw=str(target), rangeBaseRaw=str(target),
                         maximumStrikeRaw=str(strike), minimumClaimRaw=str(claim))
    assert plan["chainId"] == 31337 and plan["safe"].lower() == safe.lower() and plan["initialAllowances"] == [0]*3
    destinations = {hook.lower(), quote.lower()} if due > 0 else {hook.lower()}
    assert plan["simulation"] == "succeeded" and set(x["to"].lower() for x in plan["innerCalls"]) == destinations
    with d.fresh_node() as evm:
        for name, row in rows.items():
            item, auth = row["signed"], row["auth"]
            before, after = row["before"], row["after"]
            outer, receipt = f.verify_envelope(item), item["receipt"]
            assert receipt["transactionHash"] == item["hash"] and receipt["blockHash"] == item["blockHash"]
            assert int(receipt["status"],16) == item["status"] and int(receipt["gasUsed"],16) == item["gasUsed"]
            assert outer["to"].lower() == receipt["to"].lower() == safe.lower()
            assert outer["signer"].lower() == receipt["from"].lower() == owner.lower()
            assert auth["nonce"] == before["nonce"] and before["right"] == 1
            assert before["allowances"] == after["allowances"] == [0]*3 and before["router"] == after["router"]
            limit = strike - int(name == "tightStrike")
            calls = range_calls(d.calldata, quote, hook, 1, target, claim, limit)
            payload = multisend([dict(to=to, data=data) for to,data in calls])
            digest = recover_signed_call(evm, safe, owner, auth, MULTI, payload, 1, outer["input"])
            if name != "fill":
                assert item["status"] == 0 and not receipt["logs"] and before == after
                if name == "underfunded":
                    assert before["wallet"][1] == strike - claim - 1
                continue
            assert digest == plan["safeTransactionHash"] and item["parentHash"] == plan["blockHash"]
            assert plan["safeTransaction"]["data"] == payload and int(plan["safeTransaction"]["nonce"]) == auth["nonce"]
            assert [(leg["to"].lower(), leg["data"]) for leg in plan["innerCalls"]] == [(to.lower(), data) for to,data in calls]
            assert item["status"] == 1 and after["right"] == 0 and after["nonce"] == before["nonce"] + 1
            assert [a-b for a,b in zip(after["wallet"],before["wallet"])] == [target, claim-strike]
            logs = receipt["logs"]
            event(logs,safe,d.cast("keccak","ExecutionSuccess(bytes32,uint256)"),digest)
            exert = d.cast("keccak","Exercised(uint256,address,uint256,uint256,uint256,uint160)")
            assert d.words(event(logs,hook,exert,topic(1),topic(safe))["data"])[:3] == [target,strike,claim]
            txfer = d.cast("keccak","Transfer(address,address,uint256)")
            assert int(event(logs,base,txfer,topic(f.MANAGER),topic(safe))["data"],16) == target
            if due:
                source, dest = (safe, f.MANAGER) if due > 0 else (f.MANAGER, safe)
                assert int(event(logs,quote,txfer,topic(source),topic(dest))["data"],16) == abs(due)
            approval = d.cast("keccak", "Approval(address,address,uint256)")
            approvals = [int(log["data"],16) for log in logs if log["address"].lower() == quote.lower()
                         and log["topics"] == [approval, topic(safe), topic(hook)]]
            if due > 0:
                assert approvals[0] == due and approvals[-1] == 0
            else:
                assert not approvals
            assert not any(ev["address"].lower() == ROUTER.lower() for ev in logs)
    action = "paid" if due >= 0 else "received"
    print(f"Filled {target} raw BASE, {action} {abs(due)} raw QUOTE, {rows['fill']['signed']['gasUsed']:,} gas.")


class Study:
    reserve_bps = 20

    def measure_spot_approval(self, safe, expiry):
        pass

    def compare(self, safe, hook, lens, plain, wallet, quote, close_twins, withdraw_plain, writer, plain_lp, anchors, epoch):
        safe.batch("bounded.bid", bid_calls(d.calldata, f.USDC, hook, 1, CAP, safe.address))
        close_twins("close")
        return measure_at_close(safe, hook, lens, f.WETH, f.USDC, 5*10**17)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sample", type=Path)
    ap.add_argument("--verify", action="store_true")
    args = ap.parse_args()
    if args.verify:
        verify(json.loads(args.sample.read_text()))
    else:
        if args.sample.exists():
            ap.error("Choose a new evidence filename")
        subprocess.run(["forge","build","--quiet"],cwd=f.ROOT,check=True)
        data = json.loads((f.ROOT/"research/v4-holdout/results.json").read_text())
        row = next(r["call"]["119"] for r in data["daily"] if r["call"]["119"]["date"] == "2026-11-15")
        with f.fork(row["closeBlock"]) as n, patch("safe_batch.SafeHolder", FreshSafe):
            result = f.run(n,row,safe_batch=True,study=Study())
        verify(result)
        with args.sample.open("x") as stream:
            json.dump(result, stream, separators=(",",":"))
            stream.write("\n")
