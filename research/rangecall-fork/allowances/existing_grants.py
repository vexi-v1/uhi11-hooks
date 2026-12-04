"""Compare preserving, revoking and restoring a Safe's pre-existing ordinary Uniswap grants."""

import argparse
from contextlib import contextmanager
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from safe_order import setup as reverse_setup
from safe_order_proof import d, event, fork as f, topic, recover_signed_call
from safe_plans import CLI, read_endpoint
from safe_batch import MULTI, PERMIT2, ROUTER
from bounded import range_calls
from replay import CAP, TARGET, FreshSafe, inner

BUILDER = CLI.with_name("bounded.py")
ETH_ERC20_GRANT = 1500 * 10**6
ETH_ROUTER_GRANT = 11 * 10**6


def ordinary_changes(token, erc20_amount, permit_amount, expiry):
    return [
        (token, d.calldata("approve(address,uint256)", PERMIT2, erc20_amount)),
        (
            PERMIT2,
            d.calldata("approve(address,address,uint160,uint48)", token, ROUTER, permit_amount, expiry),
        ),
    ]


def seed(safe, token, expiry, erc20_amount, permit_amount):
    # A pre-existing ordinary position, established outside the measured RangeCall transactions.
    calls = ordinary_changes(token, erc20_amount, permit_amount, expiry)
    calls.append((PERMIT2, d.calldata("invalidateNonces(address,address,uint48)", token, ROUTER, 7)))
    safe.batch("previous.uniswap", calls)


def observe(safe, hook, base, quote):
    read, who = safe.read, safe.address
    return dict(
        wallet=[read(t, "balanceOf(address)", who)[0] for t in (base, quote)],
        right=read(hook, "balanceOf(address,uint256)", who, 1)[0],
        safeNonce=safe.nonce(),
        hookAllowance=read(quote, "allowance(address,address)", who, hook)[0],
        erc20ToPermit2=read(quote, "allowance(address,address)", who, PERMIT2)[0],
        permit2ToRouter=read(PERMIT2, "allowance(address,address,address)", who, quote, ROUTER),
    )


@contextmanager
def sibling(n):
    snapshot, time = n.rpc("evm_snapshot"), n.timestamp
    try:
        yield
    finally:
        assert n.rpc("evm_revert", snapshot)
        n.timestamp = time


def flat(frame):
    yield frame
    for child in frame.get("calls", []):
        yield from flat(child)


class Trial:
    reserve_bps = 20

    def __init__(self, mode, legacy=None):
        self.mode, self.legacy, self.rows = mode, legacy, {}

    def measure_spot_approval(self, safe, expiry):
        pass

    def plan(self, safe, hook, flags, *, tool=BUILDER, expected_error=None):
        with read_endpoint(safe.n) as url:
            env = {**os.environ, "PYTHONPATH": str(BUILDER.parent)}
            args = [
                sys.executable,
                str(tool),
                "--rpc",
                url,
                "--holder",
                safe.address,
                "--hook",
                hook,
                "--series",
                "1",
                *flags,
            ]
            result = subprocess.run(args, capture_output=True, text=True, env=env)
        if expected_error:
            assert result.returncode and expected_error in result.stderr, result.stderr
            return result.stderr.strip()
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    def record(self, safe, hook, base, quote, label, plan, tight=False):
        before = observe(safe, hook, base, quote)
        grant = plan["ordinaryGrant"]
        assert int(grant["erc20ToPermit2Raw"]) == before["erc20ToPermit2"]
        assert [int(grant["permit2ToRouterRaw"]), grant["expiry"], int(grant["nonce"])] == before[
            "permit2ToRouter"
        ]
        calls = [(leg["to"], leg["data"]) for leg in plan["innerCalls"]]
        if tight:
            terms = plan["terms"]
            limit = int(terms["maximumStrikeRaw"]) - 1
            calls = range_calls(
                d.calldata, quote, hook, 1, int(terms["rangeBaseRaw"]), int(terms["minimumClaimRaw"]), limit
            )
            item, frames = safe.batch(label, calls, reject=True)
            assert any(
                frame.get("error") and frame.get("output") == d.calldata("StrikeAboveMax()")
                for frame in frames
            )
            auth = item["safeSignature"]
        else:
            safe.batch(label, calls)
            item, auth = safe.n.receipts[label], safe.envelopes[label]
            assert (
                auth["innerHash"] == plan["safeTransactionHash"] and item["parentHash"] == plan["blockHash"]
            )
            frames = list(flat(safe.n.rpc("debug_traceTransaction", item["hash"], {"tracer": "callTracer"})))
        after = observe(safe, hook, base, quote)
        selector = d.cast("sig", "transferFrom(address,address,uint256)")
        if label in ("rangeOnly", "rangeAndSpot"):
            terms = plan["terms"]
            assert after["wallet"][0] - before["wallet"][0] == int(terms["targetBaseRaw"])
            assert before["wallet"][1] - after["wallet"][1] == (
                int(terms["maximumStrikeRaw"])
                - int(terms["minimumClaimRaw"])
                + int(terms.get("spotPrefundRaw", 0))
            )
        trace = []
        for frame in frames:
            body = frame.get("input", "")
            token_source = body[10:74] if body.startswith(selector) else ""
            trace.append(
                [frame.get("from", "").lower(), frame.get("to", "").lower(), body[:10], token_source]
            )
        self.rows[label] = dict(
            transaction=item,
            authorization=auth,
            calls=calls,
            trace=trace,
            block=item["block"],
            timestamp=item["timestamp"],
            hash=item["hash"],
            safeDigest=auth["innerHash"],
            status=item["status"],
            gas=item["gasUsed"],
            before=before,
            after=after,
        )

    def bid(self, safe, hook, base, quote, cap):
        flags = ["--bid-cap-raw", str(cap)]
        if self.mode == "keep" and self.legacy:
            self.legacy_error = self.plan(
                safe, hook, flags, tool=self.legacy, expected_error="all three token allowances at zero"
            )
        with sibling(safe.n):
            safe.execute("other.hook.allowance", quote, d.calldata("approve(address,uint256)", hook, 1))
            self.plan(safe, hook, flags, expected_error="zero allowance to the hook")
        self.record(safe, hook, base, quote, "bid", self.plan(safe, hook, flags))

    def settle(self, safe, hook, lens, key, base, quote, target):
        inventory = safe.read(hook, "quote(uint256)", 1)[2]
        assert 0 < inventory < target
        flags = ["--base-raw", str(inventory), "--lens", lens]
        range_plan = self.plan(safe, hook, flags)
        with sibling(safe.n):
            self.record(safe, hook, base, quote, "rangeOnly", range_plan)
        with sibling(safe.n):
            self.record(safe, hook, base, quote, "tight", range_plan, tight=True)
        flags = ["--base-raw", str(target), "--lens", lens, "--spot-pool-id", f.pool_id(key)]
        self.record(safe, hook, base, quote, "rangeAndSpot", self.plan(safe, hook, flags))
        result = dict(
            safe=safe.address,
            owner=safe.owner,
            hook=hook,
            base=base,
            quote=quote,
            rows=self.rows,
            legacyError=getattr(self, "legacy_error", None),
        )
        gas = sum(self.rows[k]["gas"] for k in ("bid", "rangeAndSpot"))
        result["decisionGas"] = gas
        if self.mode == "revoke":
            result["revokeGas"] = safe.n.receipts["fixture.revoke"]["gasUsed"]
            result["revokeHash"] = safe.n.receipts["fixture.revoke"]["hash"]
            expiry = self.rows["bid"]["before"]["permit2ToRouter"][1]
            safe.batch("fixture.restore", ordinary_changes(quote, ETH_ERC20_GRANT, ETH_ROUTER_GRANT, expiry))
            result["restoreGas"] = safe.n.receipts["fixture.restore"]["gasUsed"]
            result["restoreHash"] = safe.n.receipts["fixture.restore"]["hash"]
            assert observe(safe, hook, base, quote)["permit2ToRouter"] == [ETH_ROUTER_GRANT, expiry, 7]
            assert observe(safe, hook, base, quote)["erc20ToPermit2"] == ETH_ERC20_GRANT
            result["grantTransactions"] = {
                name: safe.n.receipts["fixture." + name] for name in ("revoke", "restore")
            }
        return result

    def compare(
        self,
        safe,
        hook,
        lens,
        plain,
        wallet,
        quote,
        close_twins,
        withdraw_plain,
        writer,
        plain_lp,
        anchors,
        epoch,
    ):
        self.bid(safe, hook, f.WETH, f.USDC, CAP)
        close_twins("close")
        return self.settle(safe, hook, lens, plain, f.WETH, f.USDC, TARGET)


def ethereum(control, legacy):
    class ReturningSafe(FreshSafe):
        def approve(self, hook, expiry, *unused):
            n = self.n
            original_expiry = n.timestamp - 100
            seed(self, f.USDC, original_expiry, ETH_ERC20_GRANT, ETH_ROUTER_GRANT)
            if control:
                self.batch("fixture.revoke", ordinary_changes(f.USDC, 0, 0, original_expiry))
            else:
                super().approve(hook, expiry)

    return ReturningSafe, Trial("revoke" if control else "keep", legacy)


def verify_capture(sample):
    assert sample["chainId"] == 31337 and sample["ethereumReferenceHash"] == f.CLOSE_HASH
    selector = d.cast("sig", "transferFrom(address,address,uint256)")
    transfer = d.cast("keccak", "Transfer(address,address,uint256)")
    with d.fresh_node() as evm:
        for name in ("keep", "revoke", "base0"):
            m = sample[name]
            safe, owner, hook, quote = [m[k].lower() for k in ("safe", "owner", "hook", "quote")]
            assert set(m["rows"]) == {"bid", "rangeOnly", "rangeAndSpot", "tight"}
            original = m["rows"]["bid"]["before"]["permit2ToRouter"]
            for label, row in m["rows"].items():
                b, a, tx = row["before"], row["after"], row["transaction"]
                outer = f.verify_envelope(tx)
                receipt = tx["receipt"]
                assert outer["signer"].lower() == owner and outer["to"].lower() == safe
                assert (
                    receipt["transactionHash"] == row["hash"] == tx["hash"]
                    and tx["blockHash"] == receipt["blockHash"]
                )
                assert (
                    int(receipt["gasUsed"], 16) == row["gas"] and int(receipt["status"], 16) == row["status"]
                )
                digest = recover_signed_call(
                    evm, safe, owner, row["authorization"], MULTI, inner(row["calls"]), 1, outer["input"]
                )
                assert digest == row["safeDigest"] and b["safeNonce"] == row["authorization"]["nonce"]
                assert (
                    b["hookAllowance"] == a["hookAllowance"] == 0
                    and b["permit2ToRouter"] == a["permit2ToRouter"] == original
                )
                assert b["erc20ToPermit2"] == a["erc20ToPermit2"] and b["permit2ToRouter"][2] == 7
                assert (
                    b["erc20ToPermit2"]
                    == {"keep": ETH_ERC20_GRANT, "revoke": 0, "base0": 1500 * d.UNIT}[name]
                )
                assert (
                    b["permit2ToRouter"][0]
                    == {"keep": ETH_ROUTER_GRANT, "revoke": 0, "base0": 900 * d.UNIT}[name]
                )
                assert (b["permit2ToRouter"][1] < row["timestamp"]) == (name != "base0")
                trace = row["trace"]
                assert (
                    trace
                    and trace[0][:2] == [owner, safe]
                    and not any(dest == PERMIT2.lower() for _, dest, _, _ in trace)
                )
                pulls = [
                    actor
                    for actor, dest, sig, source in trace
                    if dest == quote and sig == selector and int(source, 16) == int(safe, 16)
                ]
                assert all(actor == hook for actor in pulls)
                if label == "bid":
                    assert pulls == [hook] and b["right"] == 0 and a["right"] == 1
                elif label != "tight":
                    assert b["right"] == 1 and a["right"] == 0
                    if label == "rangeOnly":
                        assert not any(dest == ROUTER.lower() for _, dest, _, _ in trace)

                if label == "tight":
                    assert not row["status"] and not receipt["logs"] and a == b
                    continue
                assert row["status"] == 1 and a["safeNonce"] == b["safeNonce"] + 1
                event(receipt["logs"], safe, d.cast("keccak", "ExecutionSuccess(bytes32,uint256)"), digest)
                for i, token in enumerate((m["base"].lower(), quote)):
                    net = sum(
                        int(l["data"], 16)
                        * ((l["topics"][2] == topic(safe)) - (l["topics"][1] == topic(safe)))
                        for l in receipt["logs"]
                        if l["address"].lower() == token
                        and len(l["topics"]) == 3
                        and l["topics"][0] == transfer
                    )
                    assert net == a["wallet"][i] - b["wallet"][i]
                if label == "rangeAndSpot":
                    assert (
                        int(event(receipt["logs"], quote, transfer, topic(safe), topic(ROUTER))["data"], 16)
                        > 0
                    )
            assert m["decisionGas"] == sum(m["rows"][key]["gas"] for key in ("bid", "rangeAndSpot"))
            if name == "revoke":
                for key, tx in m["grantTransactions"].items():
                    assert (
                        f.verify_envelope(tx)["hash"] == m[key + "Hash"]
                        and int(tx["receipt"]["gasUsed"], 16) == m[key + "Gas"]
                    )
                    logs = tx["receipt"]["logs"]
                    approval = event(
                        logs,
                        quote,
                        d.cast("keccak", "Approval(address,address,uint256)"),
                        topic(safe),
                        topic(PERMIT2),
                    )
                    assert int(approval["data"], 16) == (0 if key == "revoke" else ETH_ERC20_GRANT)
                    router_approval = event(
                        logs,
                        PERMIT2,
                        d.cast("keccak", "Approval(address,address,address,uint160,uint48)"),
                        topic(safe),
                        topic(quote),
                        topic(ROUTER),
                    )
                    assert d.words(router_approval["data"]) == [
                        0 if key == "revoke" else ETH_ROUTER_GRANT,
                        original[1],
                    ]
    keep, reset = sample["keep"], sample["revoke"]
    assert keep["safe"] == reset["safe"] and keep["hook"] == reset["hook"]
    for key in keep["rows"]:
        a, b = keep["rows"][key], reset["rows"][key]
        assert a["timestamp"] == b["timestamp"] and a["after"]["wallet"] == b["after"]["wallet"]
    print(
        "Verified the signed Safe calls, receipt token flows, recorded grants and call traces for both currency orders."
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("output", type=Path, help="gzip-compressed signed JSON capture")
    ap.add_argument("--verify", action="store_true", help="recover the saved signatures offline")
    ap.add_argument(
        "--previous-tool", type=Path, help="also exercise the prior bounded.py on the same existing grants"
    )
    args = ap.parse_args()
    if args.verify:
        verify_capture(json.loads(gzip.decompress(args.output.read_bytes())))
        return
    if args.output.exists():
        ap.error("Choose a new output path")
    subprocess.run(["forge", "build", "--quiet"], cwd=f.ROOT, check=True)
    data = json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())
    row = next(r["call"]["119"] for r in data["daily"] if r["call"]["119"]["date"] == "2026-11-15")
    out = dict(chainId=31337, ethereumReferenceBlock=row["closeBlock"], ethereumReferenceHash=f.CLOSE_HASH)
    with f.fork(row["closeBlock"]) as n:
        for control in (False, True):
            holder, study = ethereum(control, args.previous_tool)
            with sibling(n), patch("safe_batch.SafeHolder", holder):
                n.receipts.clear()
                out[study.mode] = f.run(n, row, safe_batch=True, study=study)
    keep, reset = out["keep"], out["revoke"]
    for key in ("safe", "base", "quote", "hook"):
        assert keep[key].lower() == reset[key].lower()
    for label in keep["rows"]:
        assert keep["rows"][label]["timestamp"] == reset["rows"][label]["timestamp"]
        for state in ("before", "after"):
            assert keep["rows"][label][state]["wallet"] == reset["rows"][label][state]["wallet"]
    with f.fork(row["closeBlock"]) as n:
        reverse = Trial("keep", args.previous_tool)

        def bid(safe, hook, base, quote):
            seed(safe, quote, safe.n.timestamp + 7 * 86400, 1500 * d.UNIT, 900 * d.UNIT)
            reverse.bid(safe, hook, base, quote, 10 * d.UNIT)

        safe, hook, lens, plain, base, quote = reverse_setup(n, bounded_bid=bid)
        out["base0"] = reverse.settle(safe, hook, lens, plain, base, quote, 800 * d.UNIT)
    for label, m in (("keep", keep), ("base0", out["base0"])):
        row = m["rows"]["rangeAndSpot"]
        a = row["after"]
        assert 0 < a["permit2ToRouter"][0] < a["erc20ToPermit2"] and a["permit2ToRouter"][2] == 7
        assert (a["permit2ToRouter"][1] < row["timestamp"]) == (label == "keep")
    verify_capture(out)
    with args.output.open("xb") as stream:
        stream.write(gzip.compress(json.dumps(out, separators=(",", ":")).encode(), mtime=0))
    for label in ("keep", "revoke", "base0"):
        m = out[label]
        print(label, m["decisionGas"], "gas", m["rows"]["rangeAndSpot"]["after"]["wallet"])


if __name__ == "__main__":
    main()
