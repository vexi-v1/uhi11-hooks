"""Replay the same signed first writer deposit after every affordable November 15 reserve."""

import argparse
import gzip
import json
import os
import runpy
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOTH = HERE.parents[1]
env = runpy.run_path(str(BOTH / "evening.py"))
f, d, FORK = (env[k] for k in ("f", "d", "FORK"))
OPEN = "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)"
DEPOSIT = "deposit(uint256,uint128,uint256)"
CORE = "getPositionInfo(bytes32,address,int24,int24,bytes32)"
Q = json.loads((BOTH / "quotes.json").read_text())
CURVE = runpy.run_path(str(FORK / "joint/assess.py"))
SLOT_MASK = 65535 << 80


def affordable():
    curve, second = CURVE["curve"], CURVE["ELAPSED"]
    return [r for r in range(10, 201) if max(curve(r, second - 1), curve(r, second)) <= 25_000_000]


def compress(record):
    return gzip.compress(json.dumps(record, separators=(",", ":")).encode(), compresslevel=9, mtime=0)


def stored(receipts, label, receipt, n):
    row = dict(receipts[label], receipt=receipt)
    row["rawSigned"] = n.rpc("eth_getRawTransactionByHash", row["hash"])
    return row


def vary(n, invoke, capture, admin, hook, sig, args):
    assert sig == OPEN
    lo, hi, start, end, expiry, _, cap = args
    writer, plain_lp = n.actors[1], n.actors[3]
    epoch = n.timestamp
    anchor = n.rpc("eth_getBlockByNumber", "latest", False)
    common = Q["lot"]
    L, tick_pair = common["liquidity"], common["ticks"]
    assert tick_pair == [lo, hi] and [start, end, expiry] == [epoch + 3600, epoch + 7200, epoch + 86400]
    with gzip.open(BOTH / "evening.json.gz", "rt") as stream:
        samples = json.load(stream)
    ref = samples["20"]["setups"]

    def calldata(item):
        return f.verify_envelope(item)["input"]

    deposit = calldata(ref["writer.deposit"])
    assert deposit == d.calldata(DEPOSIT, 1, L, d.MAX) == calldata(samples["134"]["setups"]["writer.deposit"])
    plain_data = calldata(ref["plain.deposit"])
    assert plain_data == calldata(samples["134"]["setups"]["plain.deposit"])
    assert epoch == samples["20"]["epoch"] == samples["134"]["epoch"]

    def data(to, call):
        return d.words(n.rpc("eth_call", {"to": to, "data": call}, "latest"))

    spacing = data(hook, d.calldata("poolKey()"))[3]
    pid = f.pool_id(f.key(spacing, hook))
    core = d.calldata(CORE, pid, hook, lo, hi, "0x" + f"{1:064x}")
    shares = d.calldata("sharesOf(uint256,address)", 1, writer)
    term = d.calldata(d.SERIES_SLOTS, 1)

    def position():
        return [data(f.STATE, core), data(hook, shares), data(hook, term)[2] & d.UINT128_MASK]

    common_deposit = None
    branches = []
    reserves = affordable()
    for reserve in reserves:
        snap = n.rpc("evm_snapshot")
        assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == anchor["hash"]
        opening = stored(
            n.receipts,
            "open.measured",
            invoke("open.measured", admin, hook, OPEN, lo, hi, start, end, expiry, reserve, cap),
            n,
        )
        before = position()
        evm_trace = n.rpc(
            "debug_traceTransaction",
            opening["hash"],
            {"disableStorage": True, "enableMemory": False, "disableStack": False, "enableReturnData": False},
        )
        logs = evm_trace["structLogs"]
        # SSTORE consumes slot and value from the top two stack words. The hook opens without any external mutable call.
        assert logs and not any(
            x["op"] in ("CALL", "DELEGATECALL", "CALLCODE", "CREATE", "CREATE2", "SELFDESTRUCT", "TSTORE")
            for x in logs
        )
        otrace = {}
        for step in logs:
            if step["op"] == "SSTORE":
                assert step["depth"] == logs[0]["depth"]
                slot, value = (hex(int(word, 16)) for word in step["stack"][-2:][::-1])
                otrace[slot] = value
        assert otrace
        for slot, value in otrace.items():
            assert int(n.rpc("eth_getStorageAt", hook, slot, "latest"), 16) == int(value, 16)
        deposit_tx = stored(
            n.receipts, "deposit.measured", n.mine("deposit.measured", writer, hook, deposit), n
        )
        after = position()
        assert before == [[0, 0, 0], [0, 0], 0] and after == [[L, 0, 0], [L, 0], L]
        if common_deposit is None:
            common_deposit = deposit_tx["rawSigned"]
            first_trace = otrace
            # The ordinary position follows the writer in the original public comparison.
            plain_tx = stored(
                n.receipts,
                "ordinary.measured",
                n.mine("ordinary.measured", plain_lp, capture["modify"], plain_data),
                n,
            )
        assert deposit_tx.pop("rawSigned") == common_deposit
        branches.append(
            {
                "reserve": reserve,
                "opened": opening,
                "deposit": deposit_tx,
                "after": after,
                "openingState": trace_delta(first_trace, otrace, reserves[0], reserve),
            }
        )
        assert n.rpc("evm_revert", snap)
        n.timestamp = epoch
        if reserve in (10, 50, 100, 136):
            print("Verified opening and deposit", reserve, deposit_tx["gasUsed"], flush=True)
    return {
        "parent": anchor["hash"],
        "epoch": epoch,
        "chainId": 31337,
        "hook": hook,
        "poolId": pid,
        "writer": writer,
        "admin": admin,
        "modifier": capture["modify"],
        "plainLP": plain_lp,
        "plainPool": f.pool_id(f.key(spacing, d.ZERO)),
        "commonDeposit": common_deposit,
        "baselineOpeningState": first_trace,
        "ordinary": plain_tx,
        "branches": branches,
    }


def trace_delta(base, current, initial_bps, reserve):
    if current == base:
        assert initial_bps == reserve
        return None
    assert set(base) == set(current)
    ((slot, before, after),) = [(k, v, current[k]) for k, v in base.items() if v != current[k]]
    a, b = int(before, 16), int(after, 16)
    assert (
        (a & ~SLOT_MASK) == (b & ~SLOT_MASK)
        and (a & SLOT_MASK) >> 80 == initial_bps
        and (b & SLOT_MASK) >> 80 == reserve
    )
    return [slot, after]


@contextmanager
def fork_with_steps(height):
    # Opcode traces certify that only the packed reserve changed in the pre-deposit state.
    with tempfile.TemporaryDirectory() as work:
        ipc = Path(work) / "anvil.ipc"
        (Path(work) / "foundry.toml").write_text('[rpc_endpoints]\nuhi_archive = "${UHI_ARCHIVE_RPC}"\n')
        args = [
            "anvil",
            "--fork-url",
            "uhi_archive",
            "--fork-block-number",
            str(height),
            "--steps-tracing",
            "--chain-id",
            "31337",
            "--host",
            "127.0.0.1",
            "--port",
            "0",
            "--ipc",
            str(ipc),
            "--mnemonic-random",
            "12",
            "--quiet",
        ]
        with subprocess.Popen(
            args,
            cwd=work,
            env={**os.environ, "UHI_ARCHIVE_RPC": f.HISTORICAL_RPC},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as process:
            try:
                for _ in range(300):
                    if process.poll() is not None:
                        raise RuntimeError("Private traced Anvil did not start")
                    if ipc.exists():
                        break
                    time.sleep(0.1)
                else:
                    raise RuntimeError("Timed out waiting for private Anvil socket")
                yield f.LocalFork(ipc)
            finally:
                process.terminate()


def mine():
    class Finished(Exception):
        pass

    row = next(
        row["call"]["119"]
        for row in json.loads((FORK.parent / "v4-holdout/results.json").read_text())["daily"]
        if row["call"]["119"]["date"] == "2026-11-15"
    )
    case = env["Evening"](20, Q)
    captured = {}
    with fork_with_steps(row["closeBlock"]) as n:
        original = n.invoke

        def invoke(label, sender, to, signature, *args):
            if label == "seed.plain":
                captured["modify"] = to
            if label == "series.open":
                captured["result"] = vary(n, original, captured, sender, to, signature, args)
                raise Finished
            return original(label, sender, to, signature, *args)

        n.invoke = invoke
        try:
            f.run(n, row, safe_batch=True, study=case, fund_setup=case.seed, safe_funding=25_000_000)
        except Finished:
            return captured["result"]
    raise AssertionError("The first curator opening was not reached")


def verify(record):
    cases, epoch, writer, hook, admin = (record[k] for k in ("branches", "epoch", "writer", "hook", "admin"))
    assert [b["reserve"] for b in cases] == affordable() and record["chainId"] == 31337
    L, lohi = Q["lot"]["liquidity"], Q["lot"]["ticks"]
    templ = cases[0]["deposit"]
    decoded = f.verify_envelope(dict(templ, rawSigned=record["commonDeposit"]))
    assert decoded["input"] == d.calldata(DEPOSIT, 1, L, d.MAX) and decoded["to"].lower() == hook.lower()
    assert (
        decoded["type"] == "0x0"
        and decoded["signer"].lower() == writer.lower()
        and not decoded.get("accessList")
    )
    opened = d.cast("keccak", "SeriesOpened(uint256,address,int24,int24,uint40,uint40,uint40,uint16,uint128)")
    deposited = d.cast("keccak", "Deposited(uint256,address,uint128,uint256)")
    change = d.cast("keccak", "ModifyLiquidity(bytes32,address,int24,int24,int256,bytes32)")
    moved = d.cast("keccak", "Transfer(address,address,uint256)")

    def topic(x):
        return "0x" + f"{int(x, 0) if isinstance(x, str) else x:064x}"

    def matching(row, addr, topics):
        (log,) = [
            x
            for x in row["receipt"]["logs"]
            if x["address"].lower() == addr.lower() and x["topics"] == topics
        ]
        return d.words(log["data"])

    def receipt(row, who, to):
        r = row["receipt"]
        assert row["status"] == int(r["status"], 16) == 1 and int(r["gasUsed"], 16) == row["gasUsed"]
        assert row["hash"] == r["transactionHash"] and row["blockHash"] == r["blockHash"]
        assert (
            r["from"].lower() == who.lower()
            and r["to"].lower() == to.lower()
            and row["signer"].lower() == who.lower()
        )

    base = record["baselineOpeningState"]
    first_open = f.verify_envelope(cases[0]["opened"])
    constant_open_fields = ("type", "chainId", "nonce", "gasPrice", "gas", "to", "value", "signer")
    packed_slot = None
    for case in cases:
        reserve, op, dep = (case[k] for k in ("reserve", "opened", "deposit"))
        assert op["parentHash"] == record["parent"] and dep["parentHash"] == op["blockHash"]
        assert op["timestamp"] == epoch + 1 and dep["timestamp"] == epoch + 2
        assert dep["hash"] == templ["hash"] and op["chainId"] == dep["chainId"] == 31337
        receipt(op, admin, hook)
        receipt(dep, writer, hook)
        args = [*lohi, epoch + 3600, epoch + 7200, epoch + 86400, reserve, 2 * 10**18]
        open_tx = f.verify_envelope(op)
        assert open_tx["input"] == d.calldata(OPEN, *args) and open_tx["to"].lower() == hook.lower()
        assert all(open_tx[k] == first_open[k] for k in constant_open_fields)
        assert op["gasUsed"] == cases[0]["opened"]["gasUsed"]

        assert matching(op, hook, [opened, topic(1), topic(admin)]) == args
        assert matching(dep, hook, [deposited, topic(1), topic(writer)]) == [L, Q["lot"]["soldBASE"] + 1]
        assert matching(dep, f.MANAGER, [change, record["poolId"], topic(hook)]) == [*lohi, L, 1]
        assert matching(dep, f.WETH, [moved, topic(writer), topic(f.MANAGER)]) == [Q["lot"]["soldBASE"] + 1]
        assert case["after"] == [[L, 0, 0], [L, 0], L]
        if reserve != cases[0]["reserve"]:
            slot, value = case["openingState"]
            if packed_slot is None:
                packed_slot = slot
            assert slot == packed_slot
            old = base[slot]
            packed = (
                (epoch + 7200)
                | (epoch + 86400) << 40
                | (cases[0]["reserve"] << 80)
                | (1 << 96)
                | ((2 * 10**18) << 112)
            )
            assert int(old, 16) == packed
            assert int(value, 16) == int(old, 16) & ~SLOT_MASK | reserve << 80
    ordinary = record["ordinary"]
    receipt(ordinary, record["plainLP"], record["modifier"])
    assert ordinary["parentHash"] == templ["blockHash"] and ordinary["timestamp"] == epoch + 3
    assert f.verify_envelope(ordinary)["to"].lower() == record["modifier"].lower()
    assert matching(ordinary, f.MANAGER, [change, record["plainPool"], topic(record["modifier"])]) == [
        *lohi,
        L,
        0,
    ]
    assert matching(ordinary, f.WETH, [moved, topic(record["plainLP"]), topic(f.MANAGER)]) == [
        Q["lot"]["soldBASE"] + 1
    ]
    gas = [b["deposit"]["gasUsed"] for b in cases]
    with gzip.open(BOTH / "evening.json.gz", "rt") as source:
        comparison = json.load(source)
    for bps in (20, 134):
        real = next(c for c in cases if c["reserve"] == bps)["deposit"]
        ref = comparison[str(bps)]["setups"]
        assert f.verify_envelope(ref["writer.deposit"])["input"] == decoded["input"]
        assert (
            ref["writer.deposit"]["gasUsed"] == real["gasUsed"]
            and ref["plain.deposit"]["gasUsed"] == ordinary["gasUsed"]
        )
    print(
        f"{len(gas)} reserves: writer deposit {min(gas)}..{max(gas)}, ordinary {ordinary['gasUsed']}, difference {min(gas) - ordinary['gasUsed']}."
    )
    return min(gas)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--mine", action="store_true")
    args = parser.parse_args()
    if not __debug__ or (args.mine and args.file.exists()):
        parser.error("Enable assertions and supply a new path when mining.")
    if args.mine:
        record = mine()
        verify(record)
        args.file.write_bytes(compress(record))
    else:
        with gzip.open(args.file, "rt") as src:
            verify(json.load(src))
