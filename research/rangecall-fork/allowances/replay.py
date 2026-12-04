"""Measure the same Safe's first purchase with standing or transaction-scoped authorizations."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from safe_entry import BUDGET, PREMIUM, TARGET
from safe_order_proof import d, fork as f, multisend
from safe_batch import MULTI, PERMIT2, ROUTER, SafeHolder
from bounded import bid_calls, close_calls
from safe_plans import CLI, read_endpoint

CAP = 10_000_000


class FreshSafe(SafeHolder):
    def approve(self, hook, expiry, *args):
        # Preserve the original setup height and auction clock without sending an approval.
        self.n.timestamp += 1
        self.n.rpc("evm_setNextBlockTimestamp", self.n.timestamp)
        self.n.rpc("evm_mine")


def inner(calls):
    return multisend([dict(to=to, data=data) for to, data in calls])


class Study:
    reserve_bps = 20

    def __init__(self, scoped):
        self.scoped = scoped

    def measure_spot_approval(self, safe, expiry):
        pass

    def compare(self, safe, hook, lens, plain, wallet, quote, close_twins, withdraw_plain, writer, plain_lp, anchors, epoch):
        n, rows, plans = safe.n, {}, {}
        def prepared(label, options):
            with read_endpoint(n) as url:
                args = [sys.executable, str(CLI.with_name("bounded.py")), "--rpc", url,
                        "--holder", safe.address, "--hook", hook, "--series", "1", *options]
                plan = json.loads(subprocess.check_output(args, text=True))
            plans[label] = plan
            return [(leg["to"], leg["data"]) for leg in plan["innerCalls"]]

        def state():
            return dict(wallet=wallet(safe.address), router=wallet(ROUTER), right=safe.read(hook, "balanceOf(address,uint256)", safe.address, 1)[0],
                        nonce=safe.nonce(), ownerWei=int(n.rpc("eth_getBalance", safe.owner, "latest"), 16),
                        allowances=[safe.read(f.USDC, "allowance(address,address)", safe.address, spender)[0] for spender in (hook, PERMIT2)]
                        + [safe.read(PERMIT2, "allowance(address,address,address)", safe.address, f.USDC, ROUTER)[0]],
                        pool=safe.read(f.STATE, "getSlot0(bytes32)", f.pool_id(plain)))

        @contextmanager
        def branch():
            snap, timestamp, before = n.rpc("evm_snapshot"), n.timestamp, state()
            try:
                yield
            finally:
                assert n.rpc("evm_revert", snap)
                n.timestamp = timestamp
                assert state() == before

        def execute(label, calls, failure=False):
            before = state()
            to, data, op = (*calls[0], 0) if len(calls) == 1 else (MULTI, inner(calls), 1)
            if failure:
                item, frames = safe.execute(label, to, data, op, reject=True)
                auth = item.pop("safeSignature")
            else:
                safe.execute(label, to, data, op)
                item, auth, frames = n.receipts[label], safe.envelopes[label], []
            after = state()
            assert before["ownerWei"] - after["ownerWei"] == item["gasUsed"] * f.GAS_PRICE
            if failure:
                assert all(before[k] == after[k] for k in before if k != "ownerWei")
            rows[label] = dict(before=before, after=after, signed=item, auth=auth)
            return frames

        initial = state()
        assert initial["wallet"] == [0, BUDGET] and initial["right"] == 0
        assert initial["allowances"] == ([0]*3 if self.scoped else [BUDGET]*3)
        def bidding(cap):
            return bid_calls(d.calldata, f.USDC, hook, 1, cap, safe.address)

        if self.scoped:
            with branch():
                frames = execute("bidTooLow", bidding(PREMIUM - 1), True)
                assert any(x.get("output") == d.calldata("PriceAboveMax()") and x.get("error") for x in frames)
            execute("bid", prepared("bid", ["--bid-cap-raw", str(CAP)]))
        else:
            execute("bid", [(hook, d.calldata("bid(uint256,uint256,address)", 1, CAP, safe.address))])
        assert state()["wallet"] == [0, BUDGET-PREMIUM] and state()["right"] == 1
        close_twins("close")
        inventory = safe.read(hook, "quote(uint256)", 1)[2]
        base, claim, strike = safe.read(lens, "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)",
                                      hook, 1, inventory, inventory, 0, "0x")[:3]
        shortfall = TARGET - base
        assert 0 < shortfall < TARGET and base == inventory
        spot = quote(plain, shortfall)[0]
        deadline = n.timestamp + 120
        def closing(maximum):
            return close_calls(d.calldata, f.USDC, hook, 1, base, claim, strike,
                               plain, True, f.WETH, shortfall, maximum, deadline)

        if self.scoped:
            with branch():
                frames = execute("spotTooLow", closing(spot - 1), True)
                assert any(x.get("output") == d.calldata("V4TooMuchRequested(uint256,uint256)", spot-1, spot) and x.get("error") for x in frames)
            with branch():
                due = strike - claim + spot
                leave = state()["wallet"][1] - (due - 1)
                execute("reduceFunding", [(f.USDC, d.calldata("transfer(address,uint256)", n.actors[0], leave))])
                frames = execute("underfunded", closing(spot), True)
                assert any(x.get("to", "").lower() == f.USDC.lower() and x.get("input") ==
                           d.calldata("transfer(address,uint256)", ROUTER, spot) and x.get("error") for x in frames)
            with branch():
                execute("refund", closing(spot + 13))
            execute("close", prepared("close", ["--base-raw", str(TARGET), "--lens", lens, "--spot-pool-id", f.pool_id(plain)]))
        else:
            exercise = d.calldata("exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)", 1, base, base, claim, strike, "0x")
            execute("close", [(hook, exercise), (ROUTER, safe.router(plain, shortfall, spot, deadline))])
        final = state()
        assert final["wallet"] == [TARGET, BUDGET - PREMIUM - strike + claim - spot] and not final["right"]
        assert final["router"] == initial["router"]
        if self.scoped:
            assert all(not any(r["after"]["allowances"]) for r in rows.values())
            assert rows["refund"]["after"]["wallet"] == final["wallet"] and rows["refund"]["after"]["router"] == final["router"]
        setup = None if self.scoped else dict(signed=n.receipts["safe.approvals"], auth=safe.envelopes["safe.approvals"])
        if self.scoped:
            assert all(plans[k]["safeTransactionHash"] == rows[k]["auth"]["innerHash"] for k in ("bid", "close"))
        return dict(safe=safe.address, owner=safe.owner, sponsor=n.actors[0], hook=hook, key=plain, base=base, claim=claim, strike=strike, spot=spot,
                    deadline=deadline, setup=setup, initial=initial, plans=plans, rows=rows, gas=sum(rows[k]["signed"]["gasUsed"] for k in ("bid","close"))
                    + (0 if self.scoped else setup["signed"]["gasUsed"]))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sample", type=Path)
    ap.add_argument("--verify", action="store_true")
    args = ap.parse_args()
    if args.verify:
        sample = json.loads(args.sample.read_text())
    else:
        if args.sample.exists():
            ap.error("Choose a new output path")
        subprocess.run(["forge", "build", "--quiet"], cwd=f.ROOT, check=True)
        data = json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())
        row = next(r["call"]["119"] for r in data["daily"] if r["call"]["119"]["date"] == "2026-11-15")
        sample = dict(sourceBlock=row["closeBlock"], chainId=31337)
        with f.fork(row["closeBlock"]) as n:
            for mode, holder in (("standing", SafeHolder), ("scoped", FreshSafe)):
                snap = n.rpc("evm_snapshot")
                n.receipts.clear()
                with patch("safe_batch.SafeHolder", holder):
                    sample[mode] = f.run(n, row, safe_batch=True, study=Study(mode == "scoped"))
                assert n.rpc("evm_revert", snap)
        with args.sample.open("x") as stream:
            json.dump(sample, stream, separators=(",", ":"))
            stream.write("\n")
    from proof import verify
    verify(sample)


if __name__ == "__main__":
    main()
