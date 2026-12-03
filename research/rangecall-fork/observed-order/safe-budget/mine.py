"""Mine the holder CLI's two exact-wallet-budget choices and verify their signed receipts offline."""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import signed
from safe_batch import MULTI, PERMIT2, ROUTER
from safe_order import setup as opposite_setup
from safe_order_proof import recover_signed_call
from safe_plans import CLI, execute_plan, read_endpoint

f, d, v3 = signed.f, signed.d, signed.v3
PAID, LIMIT = 3_760_085, 757_276_858_299_182_323
BUDGET = signed.BUDGET - PAID
NAMES = ("inventoryPlusSpot", "cashPlusSpot")
BASELINE = "dd35711"


def json_gz(p):
    return json.loads(gzip.decompress(p.read_bytes()))


def legacy():
    # Only needed to refresh the before/after parser demonstration. Receipt verification requires no Git history.
    revision = subprocess.check_output(["git", "rev-parse", BASELINE], cwd=f.ROOT, text=True).strip()
    old = subprocess.check_output(["git", "show", revision + ":tools/rangecall-holder/compare.py"], cwd=f.ROOT)
    reports = {}
    with tempfile.TemporaryDirectory() as t:
        path = Path(t) / "legacy.py"
        path.write_bytes(old)
        for name in NAMES:
            cmd = [
                sys.executable,
                str(path),
                "--rpc",
                "http://127.0.0.1:1",
                "--holder",
                d.ZERO,
                "--hook",
                d.ZERO,
                "--lens",
                d.ZERO,
                "--series",
                "1",
                "--quote-budget-raw",
                str(BUDGET),
                "--min-base-raw",
                str(LIMIT),
                "--safe-route",
                name,
            ]
            r = subprocess.run(
                cmd, env={**os.environ, "PYTHONPATH": str(f.ROOT / "demo/rangecall")}, text=True, capture_output=True
            )
            assert r.returncode == 2 and not r.stdout
            last = r.stderr.splitlines()[-1]
            assert "invalid choice" in last if name == "inventoryPlusSpot" else "holder comparisons only" in last
            reports[name] = last
    return dict(revision=revision, sha256=hashlib.sha256(old).hexdigest(), rejections=reports)


def encode(s, route, minimum):
    before = s["comparison"][route]
    q, K, C, I = (int(before[k]) for k in ("exerciseBaseRaw", "grossStrikeRaw", "cashClaimRaw", "spotInputRaw"))
    assert I == s["budget"] + C - K and I > 0
    floor = max(0, minimum - q)
    leg = d.calldata(signed.EXERCISE, 1, q, q, C, K, "0x")

    def abi(types, *args):
        return d.cast("abi-encode", "x(" + types + ")", *args)

    z = s["zeroForOne"]
    swap = abi(f"({d.KEY},bool,uint128,uint128,bytes)", f"({s['key']},{str(z).lower()},{I},{floor},0x)")
    settle = abi("address,uint256", s["quote"], I)
    take = abi("address,uint256", s["base"], floor)
    payload = abi("bytes,bytes[]", "0x060c0f", f"[{swap},{settle},{take}]")
    spot = d.calldata("execute(bytes,bytes[],uint256)", "0x10", f"[{payload}]", s["timestamp"] + 120)
    return [(s["hook"], leg), (ROUTER, spot)]


def collect(safe, hook, lens, base, quote, key, budget, minimum, source, reference):
    n = safe.n
    who = safe.address
    parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    ts = n.timestamp
    pid = f.pool_id(key)

    def state():
        return dict(
            wallet=[safe.read(token, "balanceOf(address)", who)[0] for token in (base, quote)],
            hookWallet=[safe.read(token, "balanceOf(address)", hook)[0] for token in (base, quote)],
            managerWallet=[safe.read(token, "balanceOf(address)", f.MANAGER)[0] for token in (base, quote)],
            right=safe.read(hook, "balanceOf(address,uint256)", who, 1)[0],
            nonce=safe.nonce(),
            receipt=safe.read(hook, "receipt(uint256)", 1),
            spotSlot=safe.read(f.STATE, "getSlot0(bytes32)", pid),
            allowance=safe.read(quote, "allowance(address,address)", who, hook)[0],
            permit2=safe.read(PERMIT2, "allowance(address,address,address)", who, quote, ROUTER),
        )

    initial = state()
    s = dict(
        base=base,
        quote=quote,
        hook=hook,
        safe=who,
        owner=safe.owner,
        manager=f.MANAGER,
        zeroForOne=int(quote, 16) < int(base, 16),
        source=source,
        reference=reference,
        parent=parent,
        timestamp=ts,
        key=key,
        poolId=pid,
        budget=budget,
        minimum=minimum,
        initial=initial,
        decimals=[safe.read(t, "decimals()")[0] for t in (base, quote)],
    )
    assert initial["right"] == 1 and int(n.rpc("eth_chainId"), 16) == 31337

    def cli(endpoint, budget, minimum, route=None, program=CLI):
        head = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
        args = [
            sys.executable,
            str(program),
            "--rpc",
            endpoint,
            "--chain-id",
            "31337",
            "--block",
            head,
            "--holder",
            who,
            "--hook",
            hook,
            "--lens",
            lens,
            "--series",
            "1",
            "--quote-budget-raw",
            str(budget),
            "--min-base-raw",
            str(minimum),
            "--quoter",
            f.QUOTER,
            "--spot-pool-id",
            pid,
            "--spot-fee",
            "500",
            "--spot-spacing",
            "10",
        ]
        if route:
            args += ["--safe-route", route]
        return json.loads(
            subprocess.check_output(
                args,
                text=True,
                env={**os.environ, "PYTHONPATH": os.pathsep.join(map(str, (f.ROOT / "demo/rangecall", CLI.parent)))},
            )
        )

    def reset(snap):
        assert n.rpc("evm_revert", snap)
        n.timestamp = ts
        assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent and state() == initial

    with read_endpoint(n) as url:
        original = cli(url, budget, minimum)
        assert "safeBatch" not in original and original["mode"] == "quoteBudget"
        assert int(original["closingBudgetRaw"]) == budget and original["spot"]["zeroForOne"] == s["zeroForOne"]
        s["comparison"] = {k: original[k] for k in (*NAMES, "spotOnly")}
        if source == signed.BLOCK:
            with tempfile.TemporaryDirectory() as tmp:
                old = Path(tmp) / "legacy.py"
                old.write_bytes(
                    subprocess.check_output(
                        ["git", "show", BASELINE + ":tools/rangecall-holder/compare.py"], cwd=f.ROOT
                    )
                )
                historical = cli(url, budget, minimum, program=old)
            assert "safeBatch" not in historical and historical["block"]["hash"] == parent
            s["previousReadOnly"] = {k: historical[k] for k in (*NAMES, "spotOnly")}
            assert s["previousReadOnly"] == s["comparison"]
        s["seriesPremium"] = int(original["seriesAuctionPremiumRaw"])
        s["routes"] = {}
        for name in NAMES:
            result = cli(url, budget, minimum, name)
            p = result["safeBatch"]
            assert result[name] == original[name] and p["status"] == "prepared", p
            legs = encode(s, name, minimum)
            assert [(x["to"].lower(), x["data"]) for x in p["innerCalls"]] == [
                (to.lower(), data) for to, data in legs
            ]
            snap = n.rpc("evm_snapshot")
            execute_plan(safe, name, p)
            after = state()
            raw = n.receipts[name]
            auth = safe.envelopes[name]
            reset(snap)
            snap = n.rpc("evm_snapshot")
            safe.batch("independent." + name, legs)
            assert n.receipts["independent." + name]["rawSigned"] == raw["rawSigned"] and state() == after
            reset(snap)
            expected = int(original[name]["baseReceivedRaw"])
            no = cli(url, budget, expected + 1, name)["safeBatch"]
            assert no["status"] == "unavailable" and "safeTransaction" not in no
            funds = cli(url, initial["wallet"][1] + 1, minimum, name)["safeBatch"]
            assert funds["status"] == "unavailable" and "safeTransaction" not in funds
            snap = n.rpc("evm_snapshot")
            before_wei = int(n.rpc("eth_getBalance", safe.owner, "latest"), 16)
            before_nonce = int(n.rpc("eth_getTransactionCount", safe.owner, "latest"), 16)
            tight = encode(s, name, expected + 1)
            failed, frames = safe.batch("tight." + name, tight, reject=True)
            failed_state = state()
            assert failed_state == initial
            eth_cost = before_wei - int(n.rpc("eth_getBalance", safe.owner, "latest"), 16)
            assert (
                eth_cost == failed["gasUsed"] * f.GAS_PRICE
                and int(n.rpc("eth_getTransactionCount", safe.owner, "latest"), 16) == before_nonce + 1
            )
            exercise = [
                r for r in frames if r.get("to", "").lower() == hook.lower() and r.get("input") == tight[0][1]
            ]
            assert len(exercise) == 1 and "error" not in exercise[0]
            err = d.calldata(
                "V4TooLittleReceived(uint256,uint256)",
                int(original[name]["spotBaseRaw"]) + 1,
                int(original[name]["spotBaseRaw"]),
            )
            assert any(r.get("error") and r.get("output") == err for r in frames)
            reset(snap)
            s["routes"][name] = dict(
                plan=p,
                after=after,
                transaction=raw,
                authorization=auth,
                independentHash=raw["hash"],
                unavailableMinimum=no["reason"],
                unavailableFunds=funds["reason"],
                failure=failed,
                exerciseReturned=exercise[0]["output"],
                error=err,
                failedSignerPaidWei=eth_cost,
                rollback=failed_state,
            )
        # Execute in reverse evaluation order as another pair of siblings at the exact same parent.
        for name in reversed(NAMES):
            snap = n.rpc("evm_snapshot")
            execute_plan(safe, "reverse." + name, s["routes"][name]["plan"])
            assert n.receipts["reverse." + name]["rawSigned"] == s["routes"][name]["transaction"]["rawSigned"]
            assert state() == s["routes"][name]["after"]
            s["routes"][name]["reverseHash"] = n.receipts["reverse." + name]["hash"]
            reset(snap)

        if source == signed.BLOCK:
            snap = n.rpc("evm_snapshot")
            route = NAMES[0]
            order = s["comparison"][route]
            due = int(order["grossStrikeRaw"]) - int(order["cashClaimRaw"])
            spend = int(order["spotInputRaw"])
            assert due + spend == budget
            # Set the hook allowance to the net strike and both router ceilings to the exact residual.
            safe.batch(
                "exactAuthorizations",
                [
                    (quote, d.calldata("approve(address,uint256)", hook, due)),
                    (quote, d.calldata("approve(address,uint256)", PERMIT2, spend)),
                    (
                        PERMIT2,
                        d.calldata("approve(address,address,uint160,uint48)", quote, ROUTER, spend, ts + 86400),
                    ),
                ],
            )
            limited = cli(url, budget, minimum, route)["safeBatch"]
            assert limited["status"] == "prepared" and int(limited["expectedBaseRaw"]) == int(
                order["baseReceivedRaw"]
            )
            execute_plan(safe, "exactDue", limited)
            assert state()["wallet"] == s["routes"][route]["after"]["wallet"]
            s["exactDue"] = dict(
                plan=limited, authorization=safe.envelopes["exactDue"], signed=n.receipts["exactDue"]
            )
            reset(snap)
        snap = n.rpc("evm_snapshot")
        safe.execute("revoke", quote, d.calldata("approve(address,uint256)", PERMIT2, 0))
        s["revoked"] = {}
        for name in NAMES:
            no = cli(url, budget, minimum, name)["safeBatch"]
            assert no["status"] == "unavailable" and "safeTransaction" not in no
            s["revoked"][name] = no["reason"]
        reset(snap)
    return s


class BudgetStudy(v3.VenueStudy):
    def __init__(self):
        super().__init__(None, "original")

    def compare(
        self, safe, hook, lens, plain, wallet, quoter, close_twins, withdraw_plain, writer, plain_lp, anchors, epoch
    ):
        before = wallet(safe.address)
        safe.execute("paid", hook, d.calldata(signed.BID, 1, 10_000_000, safe.address))
        assert before == [0, signed.BUDGET] and wallet(safe.address) == [0, BUDGET]
        close_twins("observed")
        s = collect(
            safe, hook, lens, f.WETH, f.USDC, f.key(10, d.ZERO), BUDGET, LIMIT, signed.BLOCK, signed.BLOCK_HASH
        )
        assert anchors["close"]["hash"] == s["reference"]
        s["paid"] = safe.n.receipts["paid"]
        return s


def mine(market):
    base = json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())
    row = next(r["call"]["119"] for r in base["daily"] if r["call"]["119"]["date"] == "2026-11-15")
    if market == "observed":
        study = BudgetStudy()
        with f.fork(signed.BLOCK) as n:
            return f.run(
                n,
                {**row, "closeBlock": signed.BLOCK},
                True,
                study=study,
                fund_setup=study.seed,
                safe_funding=signed.BUDGET,
                expected_fork_hash=signed.BLOCK_HASH,
            )
    with f.fork(row["closeBlock"]) as n:
        n.timestamp = int(n.rpc("eth_getBlockByNumber", "latest", False)["timestamp"], 16)
        safe, hook, lens, key, base, quote = opposite_setup(n)
        return collect(
            safe, hook, lens, base, quote, key, 800 * d.UNIT, 700 * d.UNIT, row["closeBlock"], f.CLOSE_HASH
        )


def verify(s, evm):
    before = s["initial"]
    assert set(s["routes"]) == set(s["revoked"]) == set(NAMES)
    assert int(s["quote"], 16) < int(s["base"], 16) if s["zeroForOne"] else int(s["quote"], 16) > int(s["base"], 16)
    for name, record in s["routes"].items():
        r, p = s["comparison"][name], record["plan"]
        expected = int(r["baseReceivedRaw"])
        q, strike, claim, spend = (
            int(r[k]) for k in ("exerciseBaseRaw", "grossStrikeRaw", "cashClaimRaw", "spotInputRaw")
        )
        minimum = s["minimum"]
        assert p["route"] == name and p["block"]["hash"] == s["parent"] and p["simulation"]["status"] == "succeeded"
        assert p["status"] == "prepared" and p["mode"] == "quoteBudget" and p["minimumSource"] == "user"
        assert [int(p[k]) for k in ("minimumBaseRaw", "closingBudgetRaw", "netQuoteRaw", "expectedBaseRaw")] == [
            minimum,
            s["budget"],
            s["budget"],
            expected,
        ]
        assert [p["baseDecimals"], p["quoteDecimals"]] == s["decimals"]
        assert f.pool_id(s["key"]) == p["ordinaryPool"]["poolId"] == s["poolId"]
        assert p["ordinaryPool"]["zeroForOne"] == s["zeroForOne"]
        assert expected >= minimum and spend == s["budget"] + claim - strike
        guard, spot = p["innerCalls"]
        assert [int(guard[k]) for k in ("minimumBaseRaw", "minimumClaimRaw", "maximumGrossStrikeRaw")] == [
            q,
            claim,
            strike,
        ]
        assert int(spot["exactQuoteRaw"]) == spend and int(spot["minimumBaseRaw"]) == max(0, minimum - q)
        assert [int(p["authorizations"][k]) for k in ("hookDueRaw", "routerMaximumQuoteRaw")] == [
            max(0, strike - claim),
            spend,
        ]
        assert spot["baseRecipient"].lower() == spot["quotePayer"].lower() == s["safe"].lower()
        for fail in (False, True):
            tx = record["failure"] if fail else record["transaction"]
            auth = tx["safeSignature"] if fail else record["authorization"]
            legs = encode(s, name, expected + 1 if fail else minimum)
            if not fail:
                assert record["independentHash"] == record["reverseHash"] == tx["hash"]
                assert [c["data"] for c in p["innerCalls"]] == [data for _, data in legs]
            outer = f.verify_envelope(tx)
            assert tx["chainId"] == 31337 and tx["signer"].lower() == s["owner"].lower()
            assert outer["to"].lower() == s["safe"].lower() and tx["parentHash"] == s["parent"]
            assert tx["timestamp"] == s["timestamp"] + 1 and auth["nonce"] == int(p["safeNonce"]) == before["nonce"]
            digest = recover_signed_call(
                evm, s["safe"], s["owner"], auth, MULTI, signed.packed(legs), 1, outer["input"]
            )
            receipt = tx["receipt"]
            assert receipt["transactionHash"] == tx["hash"] and receipt["blockHash"] == tx["blockHash"]
            assert int(receipt["gasUsed"], 16) == tx["gasUsed"] and int(receipt["status"], 16) == tx["status"] == int(
                not fail
            )
            if fail:
                spot_out = int(r["spotBaseRaw"])
                assert record["error"] == d.calldata("V4TooLittleReceived(uint256,uint256)", spot_out + 1, spot_out)
                assert receipt["logs"] == [] and record["rollback"] == before and record["exerciseReturned"] != "0x"
                assert record["failedSignerPaidWei"] == tx["gasUsed"] * int(receipt["effectiveGasPrice"], 16)
                continue
            assert digest == p["safeTransactionHash"]
            logs = receipt["logs"]
            assert all(l["transactionHash"] == tx["hash"] and l["blockHash"] == tx["blockHash"] for l in logs)
            assert [int(l["logIndex"], 16) for l in logs] == sorted({int(l["logIndex"], 16) for l in logs})

            def matching(addr, topics):
                (event,) = [l for l in logs if l["address"].lower() == addr.lower() and l["topics"] == topics]
                return event

            matching(s["safe"], [d.cast("keccak", "ExecutionSuccess(bytes32,uint256)"), digest])
            exercised = matching(
                s["hook"],
                [
                    d.cast("keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)"),
                    signed.topic(1),
                    signed.topic(s["safe"]),
                ],
            )
            assert d.words(exercised["data"])[:3] == [q, strike, claim]
            swap = matching(
                f.MANAGER,
                [
                    d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)"),
                    s["poolId"],
                    signed.topic(ROUTER),
                ],
            )
            assert int(exercised["logIndex"], 16) < int(swap["logIndex"], 16)
            delta = d.words(swap["data"])
            pair = [delta[0] - 2**256, delta[1]] if s["zeroForOne"] else [delta[1] - 2**256, delta[0]]
            assert pair == [-spend, expected - q]
            after = record["after"]
            assert after["spotSlot"][0] == delta[2] and before["spotSlot"] != after["spotSlot"]
            assert before["right"] == 1 and after["right"] == 0 and after["nonce"] == before["nonce"] + 1
            assert [a - b for a, b in zip(after["wallet"], before["wallet"])] == [expected, -s["budget"]]
            assert [signed.moves(tx, t, s["safe"]) for t in (s["base"], s["quote"])] == [expected, -s["budget"]]
            # Check each leg's transfers, not just the total wallet change.
            idx = lambda l: int(l["logIndex"], 16)
            for group, values in [
                (lambda l: idx(l) < idx(exercised), [q, claim - strike]),
                (lambda l: idx(l) > idx(swap), [expected - q, -spend]),
            ]:
                partial = {"receipt": {"logs": list(filter(group, logs))}}
                assert [signed.moves(partial, t, s["safe"]) for t in (s["base"], s["quote"])] == values
    if s["source"] == signed.BLOCK:
        assert s["previousReadOnly"] == s["comparison"]
        assert s["reference"] == signed.BLOCK_HASH and s["poolId"] == f.HISTORICAL_POOL_ID and s["zeroForOne"]
        assert (
            s["decimals"] == [18, 6]
            and before["wallet"] == [0, BUDGET]
            and s["budget"] == BUDGET
            and s["minimum"] == LIMIT
        )
        assert [s["base"].lower(), s["quote"].lower()] == [f.WETH.lower(), f.USDC.lower()]
        (order,) = json.loads((f.ROOT / "research/call-demand/cow-buyers/results.json").read_text())["2026-11-15"][
            "rows"
        ]
        market = json.loads((HERE.parent / "market.json").read_text())
        assert order["uid"] == market["orderUid"] and market["states"][str(signed.BLOCK)]["hash"] == s["reference"]
        assert (
            order["tx"] == market["cowTransaction"]
            and order["bought"] == signed.TARGET
            and int(order["orderbook"]["buyAmount"]) == s["minimum"]
        )
        assert (
            int(order["orderbook"]["sellAmount"]) == order["sold"] == s["budget"] + PAID
            and order["orderbook"]["kind"] == "sell"
        )
        assert order["owner"].lower() != s["owner"].lower() and signed.moves(s["paid"], f.USDC, s["safe"]) == -PAID
        limited = s["exactDue"]
        p = limited["plan"]
        auth = p["authorizations"]
        assert int(auth["hookAllowanceRaw"]) == int(auth["hookDueRaw"]) == 1_352_026_330
        assert (
            int(auth["erc20ToPermit2Raw"])
            == int(auth["permit2ToRouterRaw"])
            == int(auth["routerMaximumQuoteRaw"])
            == 44_213_585
        )
        assert int(auth["hookDueRaw"]) + int(auth["routerMaximumQuoteRaw"]) == BUDGET
        outer = f.verify_envelope(limited["signed"])
        assert limited["signed"]["status"] == 1 and outer["to"].lower() == s["safe"].lower()
        assert (
            recover_signed_call(
                evm,
                s["safe"],
                s["owner"],
                limited["authorization"],
                MULTI,
                p["safeTransaction"]["data"],
                1,
                outer["input"],
            )
            == p["safeTransactionHash"]
        )
        assert [signed.moves(limited["signed"], t, s["safe"]) for t in (f.WETH, f.USDC)] == [
            int(p["expectedBaseRaw"]),
            -BUDGET,
        ]
        historical = json_gz(HERE.parent / "sell-budget.json.gz")
        prices = historical["markets"][str(signed.BLOCK)]["rows"]["fullDay"]
        inventory = s["comparison"][NAMES[0]]
        assert int(inventory["baseReceivedRaw"]) == prices["inventory"] + prices["outputs"]["v4-500"]
        assert (
            historical["signed"]["cases"]["fullDay"]["after"]["wallet"] == [prices["total"], 0]
            and prices["winner"] == "v3-100"
        )
        assert int(s["comparison"]["cashPlusSpot"]["spotInputRaw"]) > before["wallet"][1]
    else:
        assert (
            s["source"] == 26_423_850
            and s["reference"] == f.CLOSE_HASH
            and not s["zeroForOne"]
            and s["decimals"] == [18, 18]
        )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--mine", choices=("observed", "opposite"))
    g.add_argument("--verify", type=Path)
    ap.add_argument("--out", type=Path, help="New gzip receipt file for --mine")
    args = ap.parse_args()
    if not __debug__:
        ap.error("Run with Python assertions enabled")
    if args.mine and (not args.out or args.out.exists()):
        ap.error("--mine needs a new --out")
    if args.verify and args.out:
        ap.error("--out is only for --mine")
    if args.mine:
        old = legacy()
        s = mine(args.mine)
        s["legacy"] = old
    else:
        s = json_gz(args.verify)
    assert (
        s["legacy"]["revision"] == "dd35711b78f4224bd79410f3617eb0e190df1951"
        and s["legacy"]["sha256"] == "dbe94cf4e0cc9bb5e60c1c5d2873997f75430b60f1f1f5b9f2342c7eb2afd775"
    )
    with d.fresh_node() as evm:
        verify(s, evm)
    if args.mine:
        with args.out.open("xb") as out:
            out.write(gzip.compress(json.dumps(s, separators=(",", ":")).encode(), mtime=0))
    for name, r in s["routes"].items():
        print(
            name,
            "BASE received",
            int(s["comparison"][name]["baseReceivedRaw"]),
            "gas",
            r["transaction"]["gasUsed"],
            "failed gas",
            r["failure"]["gasUsed"],
            "transaction",
            r["transaction"]["hash"],
        )


if __name__ == "__main__":
    main()
