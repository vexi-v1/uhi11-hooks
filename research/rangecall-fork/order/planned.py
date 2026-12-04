"""Execute a Safe holder's liquidation plans in both token orders on private Ethereum forks."""

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from order.replay import EXERCISE, OrderStudy, sell_calls
from safe_batch import PERMIT2, ROUTER
from safe_prepared import CLI, fork, read_endpoint
from safe_plans import execute_plan
import safe_order

d = fork.demo
ROUTES = ("cashOnly", "exerciseAndSell")


def measure(safe, hook, lens, plain, base, quote):
    n = safe.n
    read = safe.read
    start_time = n.timestamp
    head = lambda: n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    parent = head()
    ordinary = fork.pool_id(plain)
    asset = lambda token, who: read(token, "balanceOf(address)", who)[0]
    managed = read(hook, "poolKey()")
    managed_key = (
        f"({','.join([f'0x{x:040x}' for x in managed[:2]] + [str(managed[2]), str(managed[3]), hook])})"
    )

    def state():
        return dict(
            wallet=[asset(t, safe.address) for t in (base, quote)],
            router=[asset(t, ROUTER) for t in (base, quote)],
            right=read(hook, "balanceOf(address,uint256)", safe.address, 1)[0],
            baseToPermit2=read(base, "allowance(address,address)", safe.address, PERMIT2)[0],
            baseToRouter=read(PERMIT2, "allowance(address,address,address)", safe.address, base, ROUTER),
            hookQuoteAllowance=read(quote, "allowance(address,address)", safe.address, hook)[0],
            markets=[
                read(fork.STATE, "getSlot0(bytes32)", p) + read(fork.STATE, "getLiquidity(bytes32)", p)
                for p in (ordinary, fork.pool_id(managed_key))
            ],
            safeNonce=safe.nonce(),
            ownerNonce=int(n.rpc("eth_getTransactionCount", safe.owner, "latest"), 16),
            ownerWei=int(n.rpc("eth_getBalance", safe.owner, "latest"), 16),
        )

    initial = state()
    assert initial["right"] == 1 and initial["baseToPermit2"] == 0 and initial["baseToRouter"] == [0, 0, 0]

    @contextmanager
    def sibling():
        snap = n.rpc("evm_snapshot")
        try:
            yield
        finally:
            assert n.rpc("evm_revert", snap)
            n.timestamp = start_time
            assert head() == parent and state() == initial

    results = {}
    with read_endpoint(n) as url:
        for route in ROUTES:
            cmd = [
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
                "--liquidate",
                "--quoter",
                fork.QUOTER,
                "--spot-pool-id",
                ordinary,
                "--safe-route",
                route,
            ]
            plan = json.loads(subprocess.check_output(cmd, text=True))["safeBatch"]
            assert plan["status"] == "prepared" and plan["simulation"]["status"] == "succeeded", plan
            with sibling():
                execute_plan(safe, route, plan)
                results[route] = dict(
                    plan=plan, signed=n.receipts[route], signature=safe.envelopes[route], after=state()
                )
    first = results["cashOnly"]["plan"]["innerCalls"][0]
    with sibling():
        safe.execute("directCash", first["to"], first["data"])
        results["directCash"] = dict(
            signed=n.receipts["directCash"], signature=safe.envelopes["directCash"], after=state()
        )
    plan = results["exerciseAndSell"]["plan"]
    first, _, swap = plan["innerCalls"]
    amount = int(swap["exactBaseRaw"])
    minimum = int(swap["minimumQuoteRaw"])
    correct = sell_calls(plain, amount, minimum, plan["deadline"], base=base, quote=quote)
    assert [(c["to"].lower(), c["data"]) for c in plan["innerCalls"][1:]] == [
        (to.lower(), data) for to, data in correct
    ]
    with sibling():
        tight = [
            (hook, first["data"]),
            *sell_calls(plain, amount, minimum + 1, plan["deadline"], base=base, quote=quote),
        ]
        rejected, trace = safe.batch("tightSale", tight, reject=True)
        error = d.calldata("V4TooLittleReceived(uint256,uint256)", minimum + 1, minimum)
        assert any(f.get("to", "").lower() == ROUTER.lower() and f.get("output") == error for f in trace)
        assert any(
            f.get("to", "").lower() == hook.lower() and f.get("input") == first["data"] and not f.get("error")
            for f in trace
        )
        results["tightSale"] = dict(signed=rejected, after=state(), routerError=error)
    return dict(
        sourceBlock=26423850,
        chainId=31337,
        base=base,
        quote=quote,
        hook=hook,
        safe=safe.address,
        owner=safe.owner,
        ordinaryKey=plain,
        ordinaryPoolId=ordinary,
        initial=initial,
        results=results,
    )


def test_cash_without_market(safe, hook, lens, base, quote):
    """A cash claim from the same funded Safe after removing all QUOTE spending approvals."""
    n = safe.n
    safe.batch("clear.quote", [
        (quote, d.calldata("approve(address,uint256)", hook, 0)),
        (quote, d.calldata("approve(address,uint256)", PERMIT2, 0)),
        (PERMIT2, d.calldata("approve(address,address,uint160,uint48)", quote, ROUTER, 0, 0)),
    ])
    assert safe.read(quote, "allowance(address,address)", safe.address, hook) == [0]
    assert safe.read(quote, "allowance(address,address)", safe.address, PERMIT2) == [0]
    grant = safe.read(PERMIT2, "allowance(address,address,address)", safe.address, quote, ROUTER)
    assert grant[0] == 0 and grant[1] <= n.timestamp  # Permit2 maps expiration zero to the current block.
    parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    missing_pool = fork.pool_id(f"({base},{quote},500,11,{d.ZERO})")
    assert safe.read(fork.STATE, "getSlot0(bytes32)", missing_pool)[0] == 0
    with read_endpoint(n) as url:
        cmd = [sys.executable, str(CLI), "--rpc", url, "--chain-id", "31337", "--block", parent,
               "--holder", safe.address, "--hook", hook, "--lens", lens, "--series", "1", "--liquidate",
               "--quoter", fork.QUOTER, "--spot-spacing", "11", "--spot-pool-id", missing_pool,
               "--safe-route", "cashOnly"]
        comparison = json.loads(subprocess.check_output(cmd, text=True))
    assert comparison["exerciseAndSell"]["status"] == "unavailable"
    plan = comparison["safeBatch"]
    assert plan["simulation"]["status"] == "succeeded" and plan["status"] == "prepared"
    def wallet():
        return [safe.read(t, "balanceOf(address)", safe.address)[0] for t in (base, quote)]
    before = wallet()
    execute_plan(safe, "cashWithoutMarket", plan)
    after = wallet()
    assert after == [before[0], before[1] + int(plan["netQuoteReceivedRaw"])]
    assert safe.read(hook, "balanceOf(address,uint256)", safe.address, 1)[0] == 0
    return dict(plan=plan, before=before, after=after, missingPool=missing_pool, grant=grant,
                signed=n.receipts["cashWithoutMarket"], signature=safe.envelopes["cashWithoutMarket"])


class Finalist(OrderStudy):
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
        safe.execute("safe.bid", hook, d.calldata("bid(uint256,uint256,address)", 1, 10**7, safe.address))
        close_twins("close")
        return measure(safe, hook, lens, plain, fork.WETH, fork.USDC)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--base-order", choices=["0", "1"])
    args = parser.parse_args()
    if args.verify:
        sample = json.loads(args.sample.read_text())
    else:
        if not args.base_order or args.sample.exists():
            parser.error("Choose a base order and a new sample file.")
        with fork.fork(26423850) as n:
            if args.base_order == "0":
                safe, hook, lens, plain, base, quote = safe_order.setup(n)
                # These balances belong to the Safe and router before any liquidation step.
                for label, token, recipient, atoms in [
                    ("held.base", base, safe.address, 2 * d.UNIT + 7),
                    ("router.base", base, ROUTER, 3 * d.UNIT + 11),
                    ("router.quote", quote, ROUTER, 5 * d.UNIT + 13),
                ]:
                    n.invoke(label, n.actors[0], token, "mint(address,uint256)", recipient, atoms)
                sample = measure(safe, hook, lens, plain, base, quote)
                sample["cashWithoutMarket"] = test_cash_without_market(safe, hook, lens, base, quote)
            else:
                rows = json.loads((fork.ROOT / "research/v4-holdout/results.json").read_text())["daily"]
                row = next(r["call"]["119"] for r in rows if r["call"]["119"]["date"] == "2026-11-15")
                sample = fork.run(n, row, safe_batch=True, study=Finalist())
        with args.sample.open("x") as out:
            json.dump(sample, out, indent=2)
            out.write("\n")
    from planned_proof import verify

    verify(sample)


if __name__ == "__main__":
    main()
