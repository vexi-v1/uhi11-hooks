"""Accept --max-close-net-quote-raw through the normal holder CLI on the private budget-cap forks.

Each September case reuses the published two-clock replay (settle.mine) and stops at the closing
pre-signature block, where the replay itself asks the CLI for its Safe batch. There the unchanged
command runs with and without the limit, and HEAD's copy of the tool runs without it. The replay then
signs the unlimited plan as before. A separate BASE-as-currency0 fork covers a live, unfunded right.
"""

import argparse
from contextlib import contextmanager
from decimal import Decimal, localcontext
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
CAP = HERE.parent
REPO = CAP.parents[2]
TOOL = REPO / "tools/rangecall-holder"
sys.path.insert(0, str(CAP))
import settle  # noqa: E402  (also puts research/rangecall-fork on sys.path)

sized = runpy.run_path(str(CAP / "smaller/replay.py"), run_name="smaller_replay")
from safe_plans import read_endpoint  # noqa: E402

UINT256_MAX = 2**256 - 1
SMALL_BASE = 10**15  # 0.001 BASE: far below each cash claim, so the purchase is a net credit.
FORK_SOURCE = 26_423_850  # research/rangecall-fork/safe_order.py
CASES = {
    "2026-09-23": dict(capture=CAP / "receipts.json.gz", percent=None),
    "2026-09-27-24pct": dict(capture=CAP / "smaller/receipts.json.gz", percent=24),
    "2026-09-27-27pct": dict(capture=CAP / "smaller/with-fees.json.gz", percent=27),
}
PORTS = {"2026-09-23": 8711, "2026-09-27-24pct": 8712, "2026-09-27-27pct": 8713, "currency0": 8714}


def study_inputs(name):
    percent = CASES[name]["percent"]
    return settle.selection() if percent is None else sized["sized_case"](percent)


def ceil(x):
    return -(-x.numerator // x.denominator)


def usdc(x):
    with localcontext() as c:
        c.prec = 40
        return str((Decimal(x.numerator) / Decimal(x.denominator) / 10**6).quantize(Decimal("1e-12")))


def gas_reserve(sample, day):
    """Bid and close gas at each Ethereum observation block's base fee plus median tip and v4 mark."""
    legs, total = {}, Fraction(0)
    for phase, tx in (("bid", sample["bid"]["routes"]["bidOnly"]["bid"]["tx"]), ("late", sample["late"]["fill"]["tx"])):
        mark = sample["gasMarks"][phase]
        assert mark["hash"] == day[phase]["hash"]
        fee = Fraction(tx["gasUsed"] * (mark["base"] + mark["p50Tip"]) * 2**192, day[phase]["sqrt"] ** 2)
        total += fee
        legs[phase] = dict(transaction=tx["hash"], gasUsed=tx["gasUsed"], ethereumBlock=mark["block"],
                           baseFeeWei=mark["base"], medianTipWei=mark["p50Tip"], quoteAtoms=f"{fee.numerator}/{fee.denominator}",
                           usdc=usdc(fee), paidOnChain31337Wei=tx["gasUsed"] * settle.f.GAS_PRICE)
    return dict(rule="sum exact rationals, then round up once to USDC atoms", legs=legs,
                exactQuoteAtoms=f"{total.numerator}/{total.denominator}", exactUSDC=usdc(total), reserveRaw=ceil(total),
                paidOnChain31337Wei=sum(leg["paidOnChain31337Wei"] for leg in legs.values()))


def head_tool(work):
    """HEAD's committed holder CLI and demo helpers, laid out so compare.py resolves ROOT inside `work`."""
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    names = subprocess.check_output(["git", "ls-tree", "--name-only", "HEAD", "tools/rangecall-holder/"],
                                    cwd=REPO, text=True).split()
    for name in [n for n in names if n.endswith(".py")] + ["demo/rangecall/run.py"]:
        target = Path(work) / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(subprocess.check_output(["git", "show", f"HEAD:{name}"], cwd=REPO))
    return commit, Path(work) / "tools/rangecall-holder/compare.py"


def run(cli, args):
    done = subprocess.run([sys.executable, "-B", str(cli), *args], capture_output=True, text=True, timeout=600)
    return done.returncode, done.stdout, done.stderr


def without_limit(text):
    data = json.loads(text)
    data["safeBatch"].pop("closeQuoteLimit", None)
    return json.dumps(data, indent=2) + "\n"


def summary(text):
    plan = json.loads(text)["safeBatch"]
    row = dict(status=plan["status"], **plan.get("closeQuoteLimit", {}))
    if plan["status"] != "prepared":
        row["reason"] = plan["reason"]
    row["hasTransaction"] = bool({"safeTransaction", "safeTransactionHash", "innerCalls"} & plan.keys())
    return row


def limit_checks(cli, old_cli, args, budget_limit, expected_budget_status):
    """Run the limit matrix at one block. `args` is the exact command without the flag."""
    out = {}
    code, base_json, err = run(cli, args)
    assert code == 0, err
    plan = json.loads(base_json)["safeBatch"]
    assert plan["status"] == "prepared" and plan["simulation"]["status"] == "succeeded", plan
    for label, extra in (("json", []), ("human", ["--human"])):
        new, old = run(cli, args + extra), run(old_cli, args + extra)
        assert new == old, f"{label} output changed without the flag"
    out["unchangedWithoutFlagVersusHead"] = ["json", "human"]
    spot = next(c for c in plan["innerCalls"] if c["to"].lower() == settle.router.lower())
    maximum, claim = int(spot["maximumQuoteRaw"]), int(plan["innerCalls"][0]["minimumClaimRaw"])
    net = maximum - claim
    out.update(maximumSpotInputRaw=maximum, minimumClaimRaw=claim, maximumNetDebitRaw=net,
               safeNonce=plan["safeNonce"], safeTransactionHash=plan["safeTransactionHash"])

    def limited(limit, label, status, identical):
        code, text, err = run(cli, args + ["--max-close-net-quote-raw", str(limit)])
        assert code == 0, err
        row = summary(text)
        assert row["status"] == status and row["maximumNetDebitRaw"] == str(net) and row["limitRaw"] == str(limit)
        assert row["shortfallRaw"] == str(max(0, net - limit))
        if status == "prepared":
            assert row["hasTransaction"]
            # Same safeTransaction, Safe hash, inner calls, authorizations and every other byte of output.
            assert without_limit(text) == base_json if identical else True
            row["byteIdenticalToNoFlag"] = without_limit(text) == base_json
        else:
            assert not row["hasTransaction"]
            assert row["reason"] == (f"Maximum net closing debit is {net} raw QUOTE, exceeding the "
                                     f"{limit} limit by {net - limit} raw QUOTE.")
            human = run(cli, args + ["--max-close-net-quote-raw", str(limit), "--human"])
            assert human[0] == 0 and row["reason"] in human[1] and "safeTransaction" not in human[1]
            row["human"] = human[1].splitlines()
        out[label] = row
        return row

    limited(net, "equalToMaximum", "prepared", True)
    assert limited(net - 1, "oneAtomBelow", "unavailable", False)["shortfallRaw"] == "1"
    if budget_limit is not None:
        limited(budget_limit, "budgetMinusGasReserve", expected_budget_status, True)
    limited(UINT256_MAX, "uint256Max", "prepared", True)
    return out, base_json


def net_credit(cli, old_cli, args):
    """A tiny BASE target makes the guaranteed claim exceed the spot ceiling. A zero limit still prepares."""
    code, base_json, err = run(cli, args)
    assert code == 0, err
    assert run(old_cli, args) == (code, base_json, err)
    code, text, err = run(cli, args + ["--max-close-net-quote-raw", "0"])
    assert code == 0, err
    row = summary(text)
    assert row["status"] == "prepared" and int(row["maximumNetDebitRaw"]) < 0 and row["shortfallRaw"] == "0"
    assert int(row["minimumClaimRaw"]) >= int(row["maximumSpotInputRaw"])
    row["byteIdenticalToNoFlag"] = without_limit(text) == base_json
    assert row["byteIdenticalToNoFlag"]
    return dict(baseRaw=str(SMALL_BASE), **row)


def redact(args):
    return ["<read-only Anvil bridge>" if a.startswith("http://127.0.0.1:") else a for a in args]


@contextmanager
def anvil_fork(module, port, block):
    """research/rangecall-fork/run.py fork(), with a fixed port in 8700-8799 for this acceptance run."""
    assert 8700 <= port <= 8799
    with tempfile.TemporaryDirectory(prefix="uhi-net-limit-", dir="/tmp") as work:
        ipc = Path(work) / "node.ipc"
        (Path(work) / "foundry.toml").write_text('[rpc_endpoints]\nuhi_archive = "${UHI_ARCHIVE_RPC}"\n')
        args = ["anvil", "--fork-url", "uhi_archive", "--fork-block-number", str(block), "--chain-id", "31337",
                "--host", "127.0.0.1", "--port", str(port), "--ipc", str(ipc), "--mnemonic-random", "12", "--quiet"]
        with subprocess.Popen(args, cwd=work, env={**os.environ, "UHI_ARCHIVE_RPC": module.HISTORICAL_RPC},
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
            try:
                for _ in range(600):
                    if process.poll() is not None:
                        raise RuntimeError("Anvil could not start. Check the port, archive access and Foundry.")
                    if ipc.exists():
                        break
                    time.sleep(0.1)
                else:
                    raise RuntimeError("Timed out waiting for Anvil IPC")
                yield module.LocalFork(ipc)
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()


def september(name, port, work):
    case = study_inputs(name)
    _, _, day, routes = case
    published = settle.read(CASES[name]["capture"])
    reserve = gas_reserve(published, day)
    remaining = settle.MORNING + settle.RELEASE - day["premium"]
    budget_limit = remaining - reserve["reserveRaw"]
    published_plan = published["late"]["fill"]["plan"]
    published_max = int(published_plan["authorizations"]["routerMaximumQuoteRaw"])
    expected = "prepared" if published_max - day["claim"] <= budget_limit else "unavailable"
    commit, old_cli = head_tool(work)
    captured = {}
    original = settle.holder_plan

    def probe(node, holder, hook, lens, scoped):
        assert scoped and not captured, "The acceptance expects exactly one closing plan request"
        head = node.rpc("eth_getBlockByNumber", "latest", False)
        with read_endpoint(node) as url:
            args = ["--rpc", url, "--chain-id", "31337", "--block", head["hash"], "--hook", hook, "--lens", lens,
                    "--holder", holder, "--series", "1", "--base-raw", str(settle.T), "--quoter", settle.f.QUOTER,
                    "--spot-pool-id", settle.f.HISTORICAL_POOL_ID, "--spot-spacing", "10", "--spot-fee", "500",
                    "--spot-venues", "v3-and-v4", "--safe-route", "cashPlusSpot", "--scoped-spot-approval"]
            checks, base_json = limit_checks(settle.CLI, old_cli, args, budget_limit, expected)
            small = args[:args.index("--base-raw") + 1] + [str(SMALL_BASE)] + args[args.index("--base-raw") + 2:]
            checks["netCredit"] = net_credit(settle.CLI, old_cli, small)
        plan = original(node, holder, hook, lens, scoped)
        # The replay's own CLI request (settle.holder_plan) returned the same plan the checks compared against.
        assert plan == json.loads(base_json)["safeBatch"]
        captured.update(block=dict(number=int(head["number"], 16), hash=head["hash"]), command=redact(args),
                        checks=checks, remaining=int(plan["holderQuoteBalanceRaw"]))
        return plan

    settle.holder_plan = probe
    settle.f.fork = lambda block: anvil_fork(settle.f, port, block)
    try:
        if CASES[name]["percent"] is None:
            sample = settle.mine(case, approval_controls=False)
        else:
            sample = settle.mine(case, writer_liquidity=day["liquidity"], approval_controls=False)
    finally:
        settle.holder_plan = original
    checks = captured["checks"]
    assert captured["remaining"] == remaining, "The Safe's closing balance is not the remaining all-day budget"
    assert checks["maximumSpotInputRaw"] == published_max and checks["minimumClaimRaw"] == day["claim"]
    assert checks["budgetMinusGasReserve"]["status"] == expected
    assert sample["gasMarks"] == published["gasMarks"]
    fill = sample["late"]["fill"]
    spent = fill["before"]["tokens"][1] - fill["after"]["tokens"][1]
    assert spent == checks["maximumNetDebitRaw"] and fill["after"]["tokens"][0] - fill["before"]["tokens"][0] == settle.T
    this_run = gas_reserve(sample, day)
    return dict(
        case=name, date=day["date"], lotPercent=CASES[name]["percent"], headCommit=commit,
        publishedCapture=dict(path=str(CASES[name]["capture"].relative_to(REPO)),
                              sha256=hashlib.sha256(CASES[name]["capture"].read_bytes()).hexdigest(),
                              closeTransaction=published["late"]["fill"]["tx"]["hash"]),
        preSignatureBlock=captured["block"], command=captured["command"],
        remainingAllDayBudgetRaw=remaining, gasReserveEstimate=reserve, budgetLimitRaw=budget_limit,
        budgetSlackRaw=budget_limit - checks["maximumNetDebitRaw"], checks=checks,
        signedAfterChecks=dict(
            note="This run's replay then signed the unlimited plan, as the published replay did. Fresh keys change gas slightly.",
            closeTransaction=fill["tx"]["hash"], netQuoteDebitRaw=spent, ownerPaidWei=dict(
                bid=sample["bid"]["routes"]["bidOnly"]["bid"]["tx"]["gasUsed"] * settle.f.GAS_PRICE,
                close=fill["tx"]["gasUsed"] * settle.f.GAS_PRICE),
            sameRuleReserveRaw=this_run["reserveRaw"], sameRuleExactUSDC=this_run["exactUSDC"]),
    )


def currency0(port, work):
    import safe_order
    from safe_prepared import CLI, fork

    commit, old_cli = head_tool(work)
    with anvil_fork(fork, port, FORK_SOURCE) as n:
        safe, hook, lens, plain, base, quote = safe_order.setup(n)
        head = n.rpc("eth_getBlockByNumber", "latest", False)
        target = 800 * fork.demo.UNIT
        with read_endpoint(n) as url:
            args = ["--rpc", url, "--chain-id", "31337", "--block", head["hash"], "--holder", safe.address,
                    "--hook", hook, "--lens", lens, "--series", "1", "--base-raw", str(target), "--quoter",
                    fork.QUOTER, "--spot-spacing", "10", "--spot-fee", "500", "--safe-route", "cashPlusSpot"]
            decision = json.loads(run(CLI, args)[1])
            assert decision["phase"] == "Live" and decision["spot"]["zeroForOne"] is False
            assert decision["baseToken"].lower() == base.lower() < quote.lower()
            checks, base_json = limit_checks(CLI, old_cli, args, None, None)
            small = args[:args.index("--base-raw") + 1] + [str(SMALL_BASE)] + args[args.index("--base-raw") + 2:]
            checks["netCredit"] = net_credit(CLI, old_cli, small)
        plan = json.loads(base_json)["safeBatch"]
        expected_leg = fork.demo.calldata("exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)",
                                          1, 0, 0, checks["minimumClaimRaw"], 0, "0x")
        assert plan["innerCalls"][0]["data"] == expected_leg

        def wallet():
            return [safe.read(token, "balanceOf(address)", safe.address)[0] for token in (base, quote)]

        before = wallet()
        tx = plan["safeTransaction"]
        receipt = safe.execute("limited", tx["to"], tx["data"], tx["operation"])
        after = wallet()
        assert safe.envelopes["limited"]["innerHash"] == plan["safeTransactionHash"]
        spent = before[1] - after[1]
        assert after[0] - before[0] == target and spent <= checks["maximumNetDebitRaw"]
    return dict(case="currency0", headCommit=commit, sourceBlock=FORK_SOURCE, phase="Live",
                baseIsCurrency0=True, preSignatureBlock=dict(number=int(head["number"], 16), hash=head["hash"]),
                command=redact(args), checks=checks,
                signedAfterChecks=dict(netQuoteDebitRaw=spent, gasUsed=int(receipt["gasUsed"], 16)))


def invalid_modes():
    """Incompatible modes stop in argument parsing, before any RPC read."""
    common = ["--rpc", "http://127.0.0.1:8799", "--holder", "0x" + "11" * 20, "--hook", "0x" + "22" * 20,
              "--series", "1"]
    exact = ["--base-raw", "1", "--safe-route", "cashPlusSpot"]
    mode = "--max-close-net-quote-raw requires an exact BASE cashPlusSpot Safe purchase at close"
    value = "--max-close-net-quote-raw must be a nonnegative uint256 in QUOTE atoms"
    rows = [
        ("noSafeRoute", ["--base-raw", "1"], "0", mode),
        ("physical", ["--base-raw", "1", "--safe-route", "physical"], "0", mode),
        ("partialPlusSpot", ["--base-raw", "1", "--safe-route", "partialPlusSpot"], "0", mode),
        ("quoteBudget", ["--quote-budget-raw", "1", "--safe-route", "cashPlusSpot"], "0", mode),
        ("decimalQuoteBudget", ["--quote-budget", "1", "--safe-route", "cashPlusSpot"], "0", mode),
        ("beforeBid", ["--before-bid", "--base-raw", "1", "--safe-route", "bidPlusSpot", "--entry-budget-raw", "1"], "0", mode),
        ("liquidateCashOnly", ["--liquidate", "--safe-route", "cashOnly"], "0", mode),
        ("negative", exact, "-1", value),
        ("twoTo256", exact, str(2**256), value),
        ("notAnInteger", exact, "1.5", "invalid int value"),
    ]
    out = {}
    for label, extra, limit, message in rows:
        code, stdout, stderr = run(TOOL / "compare.py", common + extra + ["--max-close-net-quote-raw", limit])
        assert code == 2 and not stdout and message in stderr, (label, code, stderr)
        out[label] = dict(limitRaw=limit, exitCode=code, error=stderr.strip().splitlines()[-1])
    return out


def scrub_check(text):
    secret = os.environ.get("UHI_ARCHIVE_RPC", "")
    assert secret and secret not in text and "chainstack" not in text.lower()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=[*CASES, "currency0"], help="run one case (used by the parallel driver)")
    parser.add_argument("--out", type=Path, default=HERE / "results.json")
    args = parser.parse_args()
    if not os.environ.get("UHI_ARCHIVE_RPC"):
        parser.error("Set UHI_ARCHIVE_RPC to an Ethereum archive endpoint")
    if args.case:
        with tempfile.TemporaryDirectory(prefix="net-limit-head-") as work:
            result = september(args.case, PORTS[args.case], work) if args.case in CASES else currency0(PORTS["currency0"], work)
        text = json.dumps(result, indent=2) + "\n"
        scrub_check(text)
        args.out.write_text(text)
        return
    started = time.time()
    with tempfile.TemporaryDirectory(prefix="net-limit-") as parts:
        children = {name: subprocess.Popen([sys.executable, "-B", __file__, "--case", name, "--out", f"{parts}/{name}.json"])
                    for name in [*CASES, "currency0"]}
        failed = [name for name, child in children.items() if child.wait() != 0]
        if failed:
            sys.exit(f"Failed cases: {', '.join(failed)}")
        results = {name: json.loads(Path(f"{parts}/{name}.json").read_text()) for name in children}
    diff = subprocess.check_output(["git", "diff", "HEAD", "--", "tools/rangecall-holder/compare.py",
                                    "tools/rangecall-holder/safe_prepare.py"], cwd=REPO)
    report = dict(
        tool=dict(headCommit=results["currency0"]["headCommit"], workingTreeDiffSha256=hashlib.sha256(diff).hexdigest()),
        flag="--max-close-net-quote-raw",
        definition="maximum spot QUOTE input minus the guaranteed minimum cash claim, for an exact BASE cashPlusSpot Safe batch",
        cases=results, invalidModes=invalid_modes(), seconds=round(time.time() - started),
    )
    text = json.dumps(report, indent=2) + "\n"
    scrub_check(text)
    args.out.write_text(text)
    for name, row in results.items():
        checks = row["checks"]
        line = [f"{name}: max net debit {checks['maximumNetDebitRaw']}"]
        for label in ("equalToMaximum", "oneAtomBelow", "budgetMinusGasReserve", "uint256Max", "netCredit"):
            if label in checks:
                line.append(f"{label} {checks[label]['status']} (shortfall {checks[label]['shortfallRaw']})")
        if "gasReserveEstimate" in row:
            line.append(f"reserve {row['gasReserveEstimate']['reserveRaw']} = ceil({row['gasReserveEstimate']['exactUSDC']} USDC)")
        print("; ".join(line))
    print(f"Invalid modes rejected: {len(report['invalidModes'])}. Wrote {args.out}")


if __name__ == "__main__":
    main()
