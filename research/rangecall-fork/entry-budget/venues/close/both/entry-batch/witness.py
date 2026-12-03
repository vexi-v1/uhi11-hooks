"""Mine sibling Safe branches on a disposable November 15 fork and verify their signed bytes."""

import argparse
from decimal import Decimal
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
morning = runpy.run_path(str(HERE.parent / "morning.py"))
f, d, v3, prices, study, FORK = (morning[k] for k in ("f", "d", "v3", "prices", "study", "FORK"))
from safe_batch import MULTI, PERMIT2, ROUTER
from safe_plans import CLI, read_endpoint
from safe_order_proof import recover_signed_call, topic

sys.path.insert(0, str(CLI.parent))
from safe_prepare import multisend

BUDGET = 25 * 10**6
TARGET = 750 * 10**15
QUOTES = study["load"](HERE.parent, "quotes.json")
ANCHOR = QUOTES["anchors"]["bid"]
FEES = study["load"](FORK, "fees/results.json")["blocks"]
RATE = FEES["bid"]["baseFeeWei"] + FEES["bid"]["effectivePriorityWei"][1]


def order(who, route, deadline, tighter=False):
    # All selected venues in this fixed November 15 case use v3. Build the bytes
    # independently of Safe preparation to check the pinned minimum and payer.
    assert route["swapKind"] == "exactInput"
    return morning["buy"](
        who,
        dict(
            morningWinner=route["spotVenue"],
            spotSpend=int(route["quoteSpendRaw"]),
            morningWETH=int(route["baseReceivedRaw"]) + int(tighter),
        ),
        deadline,
    )


def intended(case, decision, tighter=False):
    change = decision["spotWithBidChange"]
    who = case["safe"]
    return [
        dict(to=case["hook"], data=d.calldata(morning["BID"], 1, int(change["maxBidPremiumRaw"]), who)),
        dict(to=ROUTER, data=order(who, change, case["deadline"], tighter)),
    ]


def entry_quote(safe, hook, parent, gas_quote=None):
    with read_endpoint(safe.n) as url:
        args = [
            sys.executable,
            str(CLI),
            "--rpc",
            url,
            "--chain-id",
            "31337",
            "--before-bid",
            "--buyer",
            safe.address,
            "--hook",
            hook,
            "--series",
            "1",
            "--base-raw",
            str(TARGET),
            "--quoter",
            f.QUOTER,
            "--spot-pool-id",
            f.HISTORICAL_POOL_ID,
            "--spot-spacing",
            "10",
            "--entry-budget-raw",
            str(BUDGET),
            "--spot-venues",
            "v3-and-v4",
            "--safe-route",
            "bidPlusSpot",
            "--deadline-seconds",
            "120",
        ]
        if gas_quote is not None:
            args.extend(["--bid-change-gas-quote-raw", str(gas_quote)])
        result = json.loads(subprocess.check_output(args, text=True))
        assert result["block"]["hash"] == parent
        return result


def capture():
    refs = study["load"](HERE.parent.parent, "market.json")
    row = next(
        x["call"]["119"]
        for x in study["load"](FORK.parent, "v4-holdout/results.json")["daily"]
        if x["call"]["119"]["date"] == "2026-11-15"
    )
    assert row["bidBlock"] == ANCHOR["block"]
    f.GAS_PRICE = RATE

    class AtomicMorning(v3.VenueStudy):
        def compare(
            self, safe, hook, lens, plain, wallet, quote, close_twins, withdraw, writer, lp, anchors, epoch
        ):
            n, who = safe.n, safe.address
            now = n.timestamp
            parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
            assert anchors["bid"] == anchors["close"] == ANCHOR
            assert now - epoch == row["bidTimeUTC"] - 1
            venues = prices["states"](safe.read, ANCHOR)
            assert venues == refs["venueStates"]["bid"]
            decision = entry_quote(safe, hook, parent)
            # Fee caps from the two previously signed complete atomic and bid-only transactions.
            # At this parent neither this decision nor the calldata depends on a later BASE price.
            gas_cap = {20: 123_263, 134: 123_239}[self.reserve_bps]
            with_cap = entry_quote(safe, hook, parent, gas_cap)
            costs = with_cap["spotWithBidChange"].pop("standaloneSpotCost")
            without = decision["spotWithBidChange"]["standaloneSpotCost"]
            assert costs["beforeGas"] == without["beforeGas"] and set(without) == {"beforeGas"}
            assert costs["incrementalGasQuoteRaw"] == str(gas_cap)
            assert (int(costs["withGas"]["quoteAtoms"]) - int(costs["beforeGas"]["quoteAtoms"])) == gas_cap
            with_cap["spotWithBidChange"]["standaloneSpotCost"] = without
            assert with_cap == decision  # Same pinned quote, guard, simulation, Safe hash and unsigned bytes.
            plan = decision["safeBatch"]
            assert plan["status"] == "prepared" and plan["simulation"]["status"] == "succeeded", plan
            case = dict(
                safe=who,
                owner=safe.owner,
                hook=hook,
                timestamp=now,
                deadline=now + 120,
                anchor=ANCHOR,
                epoch=epoch,
                parent=parent,
                decision=decision,
                seed=self.funding,
            )
            calls = [{k: leg[k] for k in ("to", "data")} for leg in plan["innerCalls"]]
            assert [(x["to"].lower(), x["data"].lower()) for x in calls] == [
                (x["to"].lower(), x["data"].lower()) for x in intended(case, decision)
            ]
            tight = intended(case, decision, True)
            api = plan["safeTransaction"]
            assert api["data"].lower() == multisend(calls).lower() and api["to"].lower() == MULTI.lower()
            direct = [dict(to=ROUTER, data=order(who, decision["spotAtEntryBudget"], case["deadline"]))]
            selected = {
                r["spotVenue"]["pool"].lower()
                for r in (decision["spotAtEntryBudget"], decision["spotWithBidChange"])
            }

            def state():
                return dict(
                    wallet=wallet(who),
                    right=safe.read(hook, "balanceOf(address,uint256)", who, 1)[0],
                    series=safe.read(hook, "receipt(uint256)", 1),
                    nonce=safe.nonce(),
                    hookGrant=safe.read(f.USDC, "allowance(address,address)", who, hook)[0],
                    tokenGrant=safe.read(f.USDC, "allowance(address,address)", who, PERMIT2)[0],
                    routerGrant=safe.read(PERMIT2, "allowance(address,address,address)", who, f.USDC, ROUTER),
                    spot={
                        addr: dict(
                            slot0=safe.read(addr, "slot0()"),
                            liquidity=safe.read(addr, "liquidity()")[0],
                            usdc=safe.read(f.USDC, "balanceOf(address)", addr)[0],
                            weth=safe.read(f.WETH, "balanceOf(address)", addr)[0],
                        )
                        for addr in sorted(selected)
                    },
                )

            case["before"] = state()

            def send(label, legs, reject=False):
                owner_pre = int(n.rpc("eth_getBalance", safe.owner, "latest"), 16)
                if len(legs) == 2:
                    positive_input = api["data"] if not reject else multisend(legs)
                    result = safe.execute(label, api["to"], positive_input, api["operation"], reject=reject)
                else:
                    result = safe.execute(label, legs[0]["to"], legs[0]["data"], reject=reject)
                if reject:
                    tx, frames = result
                    auth = tx.pop("safeSignature")
                    # Keep actual calls and return/revert data. Omit nested duplicate traces.
                    trace = [
                        {
                            k: v
                            for k, v in frame.items()
                            if k in ("type", "from", "to", "input", "output", "error")
                        }
                        for frame in frames
                        if any(frame.get("input", "").lower() == call["data"].lower() for call in legs)
                    ]
                else:
                    tx, auth = n.receipts[label], safe.envelopes[label]
                    trace = []
                owner_post = int(n.rpc("eth_getBalance", safe.owner, "latest"), 16)
                return dict(tx=tx, auth=auth, ownerWei=[owner_pre, owner_post], after=state(), tracedLegs=trace)

            branches = {}
            for name, steps in (
                ("atomic", [(calls, False)]),
                ("split", [(calls[:1], False), (calls[1:], False)]),
                ("atomicTight", [(tight, True)]),
                ("splitTight", [(tight[:1], False), (tight[1:], True)]),
                ("bid", [(calls[:1], False)]),
                ("ordinary", [(direct, False)]),
            ):
                snap = n.rpc("evm_snapshot")
                branches[name] = [
                    send(f"entry.{name}.{i}", legs, reject) for i, (legs, reject) in enumerate(steps)
                ]
                assert n.rpc("evm_revert", snap)
                n.timestamp = now
                assert (
                    n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent
                    and state() == case["before"]
                )
            case["branches"] = branches
            return case

    data = {}
    with f.fork(ANCHOR["block"]) as node:
        for bps, label in ((20, "original"), (134, "repriced")):
            snap = node.rpc("evm_snapshot")
            probe = AtomicMorning(None, label)
            data[str(bps)] = f.run(
                node,
                dict(row, closeBlock=ANCHOR["block"]),
                safe_batch=True,
                study=probe,
                fund_setup=probe.seed,
                safe_funding=BUDGET,
                expected_fork_hash=ANCHOR["hash"],
            )
            assert node.rpc("evm_revert", snap)
            print("Mined", bps, flush=True)
    return data


def verify_case(evm, reserve, case):
    decision, before, branches = (case[k] for k in ("decision", "before", "branches"))
    who, hook, owner = (case[k] for k in ("safe", "hook", "owner"))
    assert case["anchor"] == ANCHOR and decision["block"]["hash"] == case["parent"]
    assert decision["chainId"] == 31337 and decision["phase"] == "Auction" and decision["mode"] == "beforeBid"
    assert decision["holder"].lower() == who.lower() and decision["hook"].lower() == hook.lower()
    assert int(decision["entryBudgetRaw"]) == BUDGET and int(decision["requestedBaseRaw"]) == TARGET
    assert before["wallet"] == [0, BUDGET] and before["nonce"] == 1 and before["right"] == 0
    assert before["hookGrant"] == before["tokenGrant"] == before["routerGrant"][0] == 2_000_000_000
    assert case["deadline"] == 120 + case["timestamp"] == 120 + decision["block"]["timestamp"]
    change, ordinary = (decision[k] for k in ("spotWithBidChange", "spotAtEntryBudget"))
    term = QUOTES["budgets"]["25"]["terms"][reserve]
    ask, paid, spend, bought = (
        term["ask"],
        term["premium"],
        int(change["quoteSpendRaw"]),
        int(change["baseReceivedRaw"]),
    )
    assert int(decision["bid"]["premiumRaw"]) == int(change["maxBidPremiumRaw"]) == ask and 0 < paid < ask
    assert ask + spend == int(change["maxCombinedQuoteSpendRaw"]) == BUDGET
    assert int(ordinary["quoteSpendRaw"]) == BUDGET
    for route in (change, ordinary):
        choices = route["spotCandidates"]
        assert [(x["protocol"], x["fee"]) for x in choices] == [("v4", 500), *(("v3", fee) for fee in v3.TIERS)]
        assert choices[0]["poolId"] == f.HISTORICAL_POOL_ID
        assert all(x["status"] == "quoted" and x["inputRaw"] == route["quoteSpendRaw"] for x in choices)
        assert route["spotVenue"] == max(choices, key=lambda x: int(x["outputRaw"]))
        assert route["spotVenue"]["outputRaw"] == route["baseReceivedRaw"]
    calls = intended(case, decision)
    tight = intended(case, decision, True)
    direct = [dict(to=ROUTER, data=order(who, ordinary, case["deadline"]))]
    plan = decision["safeBatch"]
    assert plan["status"] == "prepared" and plan["simulation"]["status"] == "succeeded"
    assert plan["safeTransactionHash"] == branches["atomic"][0]["auth"]["innerHash"]
    assert plan["safeTransaction"]["data"].lower() == multisend(calls).lower()

    expected = {
        "atomic": [(calls, change, True, False)],
        "split": [(calls[:1], None, True, False), (calls[1:], change, False, False)],
        "atomicTight": [(tight, change, True, True)],
        "splitTight": [(tight[:1], None, True, False), (tight[1:], change, False, True)],
        "bid": [(calls[:1], None, True, False)],
        "ordinary": [(direct, ordinary, False, False)],
    }
    transfer = d.cast("keccak", "Transfer(address,address,uint256)")
    mint = d.cast("keccak", "Transfer(address,address,address,uint256,uint256)")
    swap = d.cast("keccak", "Swap(address,address,int256,int256,uint160,uint128,int24)")
    success = d.cast("keccak", "ExecutionSuccess(bytes32,uint256)")
    assert set(branches) == set(expected)
    for name, steps in expected.items():
        prev, parent = before, case["parent"]
        assert len(steps) == len(branches[name])
        for i, ((legs, route, bid, rejected), obs) in enumerate(zip(steps, branches[name])):
            tx, auth, after = obs["tx"], obs["auth"], obs["after"]
            receipt = tx["receipt"]
            logs = receipt["logs"]
            assert tx["status"] == int(receipt["status"], 16) == int(not rejected)
            assert tx["hash"] == receipt["transactionHash"] and tx["blockHash"] == receipt["blockHash"]
            assert tx["block"] == int(receipt["blockNumber"], 16) == decision["block"]["number"] + i + 1
            assert tx["parentHash"] == parent and tx["timestamp"] == case["timestamp"] + i + 1
            assert (
                tx["gasUsed"] == int(receipt["gasUsed"], 16) and int(receipt["effectiveGasPrice"], 16) == RATE
            )
            assert obs["ownerWei"][0] - obs["ownerWei"][1] == tx["gasUsed"] * RATE
            outer = f.verify_envelope(tx)
            assert outer["signer"].lower() == owner.lower() and outer["to"].lower() == who.lower()
            to, data, op = (
                (MULTI, multisend(legs), 1) if len(legs) == 2 else (legs[0]["to"], legs[0]["data"], 0)
            )
            assert auth["nonce"] == prev["nonce"]
            digest = recover_signed_call(evm, who, owner, auth, to, data, op, outer["input"])
            if rejected:
                assert not logs and after == prev
                trace = obs["tracedLegs"]
                assert len(trace) == len(legs)
                for node, leg in zip(trace, legs):
                    assert node["from"].lower() == who.lower() and node["to"].lower() == leg["to"].lower()
                    assert node["input"].lower() == leg["data"].lower()
                if bid:
                    assert "error" not in trace[0] and d.words(trace[0]["output"]) == [paid]
                assert trace[-1]["error"] and trace[-1]["output"] == d.calldata("V3TooLittleReceived()")
            else:
                assert not obs["tracedLegs"] and after["nonce"] == prev["nonce"] + 1
                assert any(
                    log["address"].lower() == who.lower() and log["topics"] == [success, digest] for log in logs
                )
                assert after["right"] - prev["right"] == int(bid)
                minted = [
                    l
                    for l in logs
                    if l["address"].lower() == hook.lower()
                    and l["topics"] == [mint, topic(0), topic(who), topic(1)]
                ]
                assert len(minted) == int(bid)
                if bid:
                    assert d.words(minted[0]["data"])[-1] == 1 and prev["series"] != after["series"]
                else:
                    assert prev["series"] == after["series"]
                purchase = int(route["quoteSpendRaw"]) if route else 0
                received = int(route["baseReceivedRaw"]) if route else 0
                premium = paid if bid else 0
                assert after["hookGrant"] == prev["hookGrant"] - premium
                assert after["tokenGrant"] == prev["tokenGrant"] - purchase
                assert after["routerGrant"] == [prev["routerGrant"][0] - purchase, *prev["routerGrant"][1:]]
                for token, idx, amount in ((f.WETH, 0, received), (f.USDC, 1, -premium - purchase)):
                    flow = sum(
                        int(l["data"], 16)
                        * (int(l["topics"][2] == topic(who)) - int(l["topics"][1] == topic(who)))
                        for l in logs
                        if l["address"].lower() == token.lower()
                        and len(l["topics"]) == 3
                        and l["topics"][0] == transfer
                    )
                    assert flow == amount == after["wallet"][idx] - prev["wallet"][idx]
                if route:
                    pool = route["spotVenue"]["pool"]
                    (fill,) = (
                        l
                        for l in logs
                        if l["address"].lower() == pool and l["topics"] == [swap, topic(ROUTER), topic(who)]
                    )
                    assert d.words(fill["data"])[:2] == [purchase, 2**256 - received]
                    a, b = prev["spot"][pool], after["spot"][pool]
                    assert b["usdc"] - a["usdc"] == purchase and a["weth"] - b["weth"] == received
                    assert [b["slot0"][0], b["liquidity"]] == d.words(fill["data"])[2:4]
                else:
                    assert prev["spot"] == after["spot"]
            parent, prev = tx["blockHash"], after
    last = {k: rows[-1]["after"] for k, rows in branches.items()}
    assert {k: v for k, v in last["atomic"].items() if k != "nonce"} == {
        k: v for k, v in last["split"].items() if k != "nonce"
    }
    assert last["atomic"]["wallet"] == [bought, ask - paid] and last["atomic"]["right"] == 1
    assert last["bid"] == last["splitTight"] and last["atomicTight"] == before
    assert last["ordinary"]["wallet"] == [int(ordinary["baseReceivedRaw"]), 0] and not last["ordinary"]["right"]
    assert (
        branches["bid"][0]["tx"]["rawSigned"]
        == branches["split"][0]["tx"]["rawSigned"]
        == branches["splitTight"][0]["tx"]["rawSigned"]
    )


def verify(sample):
    assert set(sample) == {"20", "134"}
    with d.fresh_node() as evm:
        for reserve, case in sample.items():
            verify_case(evm, reserve, case)


def summary(sample):
    entry = Decimal(FEES["bid"]["priceUSDCperWETH"])
    close = Decimal(FEES["close"]["priceUSDCperWETH"])
    unit = Decimal(RATE) * entry / 10**18
    for bps, case in sample.items():
        branches = case["branches"]
        units = {k: sum(r["tx"]["gasUsed"] for r in rows) for k, rows in branches.items()}
        route = case["decision"]["spotWithBidChange"]
        spend = Decimal(route["quoteSpendRaw"]) / 10**6
        bought = Decimal(route["baseReceivedRaw"]) / 10**18
        extra = (units["atomic"] - units["bid"]) * unit
        print(
            bps,
            "gas",
            json.dumps(units),
            "incremental USDC vs bid",
            f"{extra:.6f}",
            "saved USDC vs split",
            f"{(units['split'] - units['atomic']) * unit:.6f}",
            "net at bid",
            f"{bought * entry - spend - extra:.6f}",
            "net at close",
            f"{bought * close - spend - extra:.6f}",
            "break-even USDC/WETH",
            f"{(spend + extra) / bought:.6f}",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path, nargs="?", default=HERE / "receipts.json.gz")
    parser.add_argument("--mine", action="store_true", help="write a fresh signed private-fork witness")
    args = parser.parse_args()
    if args.mine:
        sample = capture()
        verify(sample)
        args.sample.write_bytes(gzip.compress(json.dumps(sample, separators=(",", ":")).encode(), mtime=0))
    else:
        sample = json.loads(gzip.decompress(args.sample.read_bytes()))
        verify(sample)
    print("Verified signed Safe executions for both reserves.")
    summary(sample)
