"""Sign ordinary purchases with independent entry budgets on the same private twin as the original Safe."""

import argparse
import contextlib
import gzip
import importlib.util
import io
import json
import runpy
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from cost import allocation, earliest, exact_output

HERE = Path(__file__).resolve().parent
FORK = HERE.parent
sys.path.insert(0, str(FORK))
spec = importlib.util.spec_from_file_location("entry_fork", FORK / "run.py")
f = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = f
spec.loader.exec_module(f)
d = f.demo
import safe_entry as entry
from joint.study import signed
from safe_batch import ROUTER, SafeHolder
from safe_batch import verify as verify_entry
from safe_order_proof import recover_signed_call

TARGET, BALANCE = entry.TARGET, entry.BUDGET
SQRT_TICK = runpy.run_path(str(FORK.parent / "rangecall-existing-ranges/replay.py"))[
    "sqrt_tick"
]


def check_single_step(state, bitmap, spacing=5):
    tick = state["slot0"][1]
    compressed = tick // spacing
    word = compressed // 256
    bits = bitmap & ((1 << ((compressed % 256) + 1)) - 1)
    boundary = (word * 256 + max(0, bits.bit_length() - 1)) * spacing
    assert (
        state["slot0"][2:] == [0, 500]
        and SQRT_TICK(boundary) < exact_output(state, TARGET)[1] <= state["slot0"][0]
    )
    return boundary


def capture(ctx, baseline):
    safe, hook, _, plain, swaps, wallet, quote, close_time, close_sqrt = ctx
    n = safe.n
    pid = f.pool_id(plain)
    initial = wallet(safe.address)
    epoch = n.timestamp
    parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]

    def state():
        return {
            "slot0": safe.read(f.STATE, "getSlot0(bytes32)", pid),
            "liquidity": safe.read(f.STATE, "getLiquidity(bytes32)", pid)[0],
        }

    def bitmap(s):
        return safe.read(
            f.STATE, "getTickBitmap(bytes32,int16)", pid, s["slot0"][1] // 5 // 256
        )[0]

    bid_state = state()
    entry_bitmap = bitmap(bid_state)
    close_state = baseline["closePaths"]["budget"]["pools"]["plain"]
    source = json.loads((FORK / "safe-entry-example.json").read_text())
    token_limit = source["routes"]["bidThenSplit"]["totalUSDC"]
    cross = earliest(bid_state, close_state, TARGET, token_limit)[
        "firstStrictlyCheaperBudgetRaw"
    ]
    spot_cost = quote(plain, TARGET)[0]
    assert (
        check_single_step(bid_state, entry_bitmap)
        and exact_output(bid_state, TARGET)[0] == spot_cost
    )
    ready = baseline["preBid"]["bid"]["premiumRaw"]
    limits = sorted(
        {0, 10_000_000, 500_000_000, 368_000_000, 369_000_000, cross - 1, cross}
    )
    result = {
        "parent": parent,
        "entryState": bid_state,
        "closeState": close_state,
        "entryBitmap": entry_bitmap,
        "routes": {},
        "checkedLimits": {},
    }

    def quantity(b):
        if b >= spot_cost:
            return TARGET
        if b == 0:
            return 0
        return safe.read(
            f.QUOTER,
            f"quoteExactInputSingle(({d.KEY},bool,uint128,bytes))",
            f"({plain},true,{b},0x)",
        )[0]

    for raw in [
        0,
        int(ready),
        entry.PREMIUM,
        10_000_000,
        500_000_000,
        spot_cost,
        BALANCE + 1,
    ]:
        budget = min(raw, initial[1])
        base_amount = quantity(budget)
        cost = quote(plain, base_amount)[0] if base_amount else 0
        assert allocation(bid_state, close_state, TARGET, budget)[:2] == (
            cost,
            base_amount,
        )
        result["checkedLimits"][str(raw)] = {
            "cashCap": budget,
            "earlyCost": cost,
            "earlyWeth": base_amount,
            "remainingWeth": TARGET - base_amount,
            "unspentEntryCash": initial[1] - cost,
        }

    with entry.read_endpoint(n) as url:
        for raw, expected in result["checkedLimits"].items():
            args = [
                sys.executable,
                str(entry.CLI),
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
                "--series",
                "1",
                "--quoter",
                f.QUOTER,
                "--spot-pool-id",
                pid,
                "--before-bid",
                "--base-raw",
                str(TARGET),
                "--entry-budget-raw",
                raw,
            ]
            report = json.loads(subprocess.check_output(args, text=True))
            route = report["spotAtEntryBudget"]
            assert int(report["spendableAtEntryRaw"]) == expected["cashCap"]
            assert report["bid"]["withinEntryBudget"] == (int(ready) <= int(raw))
            assert int(route["quoteSpendRaw"]) == expected["earlyCost"]
            assert int(route["baseReceivedRaw"]) == expected["earlyWeth"]
            assert int(route["targetRemainingRaw"]) == expected["remainingWeth"]

    def buy(label, base_amount):
        before = wallet(safe.address)
        cost = quote(plain, base_amount)[0]
        deadline = n.timestamp + 120
        safe.execute(label, ROUTER, safe.router(plain, base_amount, cost, deadline))
        after = wallet(safe.address)
        assert after == [before[0] + base_amount, before[1] - cost] and safe.read(
            hook, "balanceOf(address,uint256)", safe.address, 1
        ) == [0]
        return {
            "quantity": base_amount,
            "cost": cost,
            "before": before,
            "after": after,
            "deadline": deadline,
            "signed": n.receipts[label],
            "auth": safe.envelopes[label],
        }

    for budget in limits:
        snap = n.rpc("evm_snapshot")
        existing = set(n.receipts)
        assert wallet(safe.address) == [0, BALANCE]
        units = quantity(budget)
        early = buy("early", units) if units else None
        n.timestamp = close_time - 2
        current = state()["slot0"][0]
        assert current > close_sqrt
        path = n.invoke(
            "path",
            n.actors[0],
            swaps,
            d.SWAP,
            plain,
            f"(true,{-100_000 * 10**6},{close_sqrt})",
            "(false,false)",
            "0x",
        )
        assert state() == close_state
        close_bitmap = bitmap(close_state)
        check_single_step(close_state, close_bitmap)
        result["closeBitmap"] = close_bitmap
        late = buy("topup", TARGET - units)
        early_cost = early["cost"] if early else 0
        assert allocation(bid_state, close_state, TARGET, budget) == (
            early_cost,
            units,
            late["cost"],
        )
        assert wallet(safe.address) == [TARGET, BALANCE - early_cost - late["cost"]]
        result["routes"][str(budget)] = {
            "early": early,
            "late": late,
            "externalReprice": signed(f, n, "path", path),
        }
        assert n.rpc("evm_revert", snap)
        n.timestamp = epoch
        for k in set(n.receipts) - existing:
            n.receipts.pop(k)
            safe.envelopes.pop(k, None)
        assert (
            state() == bid_state
            and wallet(safe.address) == initial
            and n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent
        )
    return result


def mine():
    days = json.loads((FORK.parent / "v4-holdout/results.json").read_text())["daily"]
    row = next(
        day["call"]["119"]
        for day in days
        if day["call"]["119"]["exactOutcome"] == "exercise"
    )
    results = []

    def before(*ctx):
        base = entry.measure(*ctx)
        result = capture(ctx, base[0])
        results.append((base, result))

    with f.fork(row["closeBlock"]) as node:
        local = f.run(node, row, safe_batch=True, before_safe_bid=before)
        base, result = results[0]
        return {"baseline": entry.comparison(f, local, base), "ordinary": result}


def verify(sample):
    base = sample["baseline"]
    ordinary = sample["ordinary"]
    with contextlib.redirect_stdout(io.StringIO()):
        verify_entry(f, base)
    control = base["control"]
    safe = base["safe"]
    owner = base["owner"]
    pid = control["poolIds"]["plain"]
    key = control["ordinaryKey"]
    bid_state, close_state = ordinary["entryState"], ordinary["closeState"]
    assert (
        ordinary["parent"] == control["parent"]
        and bid_state == control["pools"]["plain"]
        and close_state == control["closePaths"]["budget"]["pools"]["plain"]
    )
    assert check_single_step(bid_state, ordinary["entryBitmap"]) and check_single_step(
        close_state, ordinary["closeBitmap"]
    )
    published = json.loads((FORK / "safe-entry-example.json").read_text())
    for route in ("earlyFull", "earlyPremiumThenTopUp", "bidThenSplit"):
        assert (
            published["routes"][route]["totalUSDC"]
            == base["routes"][route]["totalUSDC"]
        )
    holder = base["routes"]["bidThenSplit"]
    limit = holder["totalUSDC"]
    holder_gas = holder["gasUsed"]
    mark = Decimal(base["closingUSDCperWETH"])

    def gas_usdc(g):
        return Decimal(g) * base["gasPriceWei"] * mark / 10**18

    def token_net(rc, token):
        tr = d.cast("keccak", "Transfer(address,address,uint256)")
        return sum(
            int(x["data"], 16)
            * (
                int(int(x["topics"][2], 16) == int(safe, 16))
                - int(int(x["topics"][1], 16) == int(safe, 16))
            )
            for x in rc["logs"]
            if x["address"].lower() == token.lower()
            and len(x["topics"]) == 3
            and x["topics"][0] == tr
        )

    swap_topic = d.cast(
        "keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)"
    )

    def swap_event(item):
        (row,) = [
            x
            for x in item["receipt"]["logs"]
            if x["address"].lower() == f.MANAGER.lower()
            and x["topics"][:2] == [swap_topic, pid]
        ]
        return d.words(row["data"])

    def check_tx(item):
        tx = f.verify_envelope(item)
        rc = item["receipt"]
        assert (
            rc["transactionHash"] == item["hash"]
            and rc["blockHash"] == item["blockHash"]
            and int(rc["status"], 16) == 1
        )
        assert (
            int(rc["gasUsed"], 16) == item["gasUsed"]
            and int(rc["effectiveGasPrice"], 16)
            == int(tx["gasPrice"], 16)
            == base["gasPriceWei"]
        )
        return tx

    routes = {}
    saved_nonce = control["initial"]["safeNonce"]
    with d.fresh_node() as node:
        for raw, row in ordinary["routes"].items():
            budget = int(raw)
            expected, units, rest = allocation(bid_state, close_state, TARGET, budget)
            gas = 0
            align = row["externalReprice"]
            check_tx(align)
            align_swap = swap_event(align)
            assert align_swap[2:4] == [
                close_state["slot0"][0],
                close_state["liquidity"],
            ]
            assert align["parentHash"] == (
                row["early"]["signed"]["blockHash"] if units else control["parent"]
            )
            assert align["timestamp"] == control["closeTime"] - 1
            balance = [0, BALANCE]
            assert bool(row["early"]) == bool(units)
            legs = [(row["early"], units, expected)] if units else []
            legs.append((row["late"], TARGET - units, rest))
            for i, (leg, base_amount, price) in enumerate(legs):
                tx = leg["signed"]
                signed_tx = check_tx(tx)
                assert (
                    signed_tx["signer"].lower() == owner.lower()
                    and signed_tx["to"].lower() == safe.lower()
                )
                assert (
                    leg["auth"]["nonce"] == saved_nonce + i
                    and leg["before"] == balance
                    and leg["cost"] == price
                    and leg["quantity"] == base_amount
                )
                assert [token_net(tx["receipt"], t) for t in (f.WETH, f.USDC)] == [
                    base_amount,
                    -price,
                ]
                sw = swap_event(tx)
                assert [sw[0] - 2**256, sw[1]] == [-price, base_amount]
                step = bid_state if leg is row["early"] else close_state
                assert sw[2:4] == [
                    exact_output(step, base_amount)[1],
                    step["liquidity"],
                ]
                plan = SafeHolder.router(
                    SimpleNamespace(f=f), key, base_amount, price, leg["deadline"]
                )
                recover_signed_call(
                    node, safe, owner, leg["auth"], ROUTER, plan, 0, signed_tx["input"]
                )
                assert tx["timestamp"] <= leg["deadline"]
                if leg is row["early"]:
                    assert (
                        tx["parentHash"] == control["parent"]
                        and tx["timestamp"] == control["bidTime"]
                    )
                else:
                    assert (
                        tx["parentHash"] == align["blockHash"]
                        and tx["timestamp"] == control["closeTime"]
                    )
                balance = [balance[0] + base_amount, balance[1] - price]
                assert leg["after"] == balance
                gas += tx["gasUsed"]
            assert balance == [TARGET, BALANCE - expected - rest]
            gross = Decimal(expected + rest) / 10**6
            routes[raw] = {
                "entryWETH": units,
                "remainingWETH": TARGET - units,
                "entryUSDC6": expected,
                "closeUSDC6": rest,
                "totalUSDC6": expected + rest,
                "gas": gas,
                "grossPlusGasUSDC": str(gross + gas_usdc(gas)),
                "ordinarySavingBeforeGasUSDC6": limit - expected - rest,
                "ordinarySavingAfterGasUSDC": str(
                    Decimal(limit - expected - rest) / 10**6
                    + gas_usdc(holder_gas - gas)
                ),
            }
    crossover = earliest(bid_state, close_state, TARGET, limit)
    threshold = crossover["firstStrictlyCheaperBudgetRaw"]
    assert (
        routes[str(threshold - 1)]["ordinarySavingBeforeGasUSDC6"] == 0
        and routes[str(threshold)]["ordinarySavingBeforeGasUSDC6"] == 1
    )
    gas_ref = routes["500000000"]["gas"]
    gas_limit = Decimal(limit) + 10**6 * gas_usdc(holder_gas - gas_ref)
    normalized = earliest(bid_state, close_state, TARGET, gas_limit)
    for raw, rec in ordinary["checkedLimits"].items():
        b = min(BALANCE, int(raw))
        sp, base_amount, _ = allocation(bid_state, close_state, TARGET, b)
        assert rec == {
            "cashCap": b,
            "earlyCost": sp,
            "earlyWeth": base_amount,
            "remainingWeth": TARGET - base_amount,
            "unspentEntryCash": BALANCE - sp,
        }
    return {
        "baseline": base["routes"],
        "independent": routes,
        "crossoverBeforeGas": crossover,
        "fixedGasAccounting": {
            "holderGas": holder_gas,
            "stagedReferenceGas": gas_ref,
            **normalized,
        },
        "observedLimits": ordinary["checkedLimits"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mine", type=Path)
    parser.add_argument("--verify", type=Path, default=HERE / "receipts.json.gz")
    a = parser.parse_args()
    if a.mine:
        x = mine()
        a.mine.write_bytes(
            gzip.compress(json.dumps(x, separators=(",", ":")).encode(), mtime=0)
        )
    else:
        x = json.loads(gzip.decompress(a.verify.read_bytes()))
    print(json.dumps(verify(x), indent=2))
