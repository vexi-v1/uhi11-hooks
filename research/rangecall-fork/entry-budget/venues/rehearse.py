"""Sign ordinary spot purchases on sibling snapshots of one pre-bid Safe and market state."""

import argparse
from decimal import Decimal as D
import gzip
import json
from pathlib import Path
import subprocess
import sys

from market import ANCHOR, ASK, BALANCE, FORK, HERE, PAID, SIZES, TARGET, capture, d, f, v3
from safe_batch import ROUTER, PERMIT2
from safe_order import setup as opposite_setup
from safe_order_proof import recover_signed_call, event, topic
from safe_plans import CLI, read_endpoint
from safe_prepare import router_call


def order(s, case, label):
    r = case["route"]
    spend, get = int(r["quoteSpendRaw"]), int(r["baseReceivedRaw"])
    full = label == "full"
    v = r.get("spotVenue") or {"protocol": "v4"}
    if v["protocol"] == "v4":
        return router_call(
            s["key"], s["zeroForOne"], s["base"], s["quote"], get, spend, s["deadline"], exact_input=not full
        )
    first, last = (s["base"], s["quote"]) if full else (s["quote"], s["base"])
    path = first.lower() + f"{v['fee']:06x}" + last[2:].lower()
    amount, bound = (get, spend) if full else (spend, get)
    params = d.cast("abi-encode", "x(address,uint256,uint256,bytes,bool)", s["safe"], amount, bound, path, "true")
    return d.calldata("execute(bytes,bytes[],uint256)", "0x01" if full else "0x00", f"[{params}]", s["deadline"])


def compare(safe, hook, base, quote, key, source):
    n = safe.n
    h = n.rpc("eth_getBlockByNumber", "latest", False)
    parent, ts = h["hash"], n.timestamp
    assert int(h["timestamp"], 16) == ts
    historical = base.lower() == f.WETH.lower()
    decimals = safe.read(quote, "decimals()")[0]
    unit = 10**decimals
    pid = f.pool_id(key)

    def account():
        return dict(
            tokens=[safe.read(t, "balanceOf(address)", safe.address)[0] for t in (base, quote)],
            right=safe.read(hook, "balanceOf(address,uint256)", safe.address, 1)[0],
            nonce=safe.nonce(),
            payerWei=int(n.rpc("eth_getBalance", safe.owner, "latest"), 16),
        )

    before = account()
    assert before["right"] == 0 and before["tokens"][0] == 0
    result = dict(
        safe=safe.address,
        owner=safe.owner,
        hook=hook,
        base=base,
        quote=quote,
        key=key,
        poolId=pid,
        zeroForOne=int(quote, 16) < int(base, 16),
        source=source,
        parent=parent,
        timestamp=ts,
        deadline=ts + 120,
        before=before,
        policies={},
    )
    target = TARGET if historical else 800 * 10**18
    with read_endpoint(n) as url:
        for mode in ("v4", "v3-and-v4"):
            routes = {}
            policy = dict(routes=routes)
            for budget in (0, 10 * unit, 500 * unit, before["tokens"][1] + 1):
                args = [
                    sys.executable,
                    str(CLI),
                    "--before-bid",
                    "--rpc",
                    url,
                    "--chain-id",
                    "31337",
                    "--block",
                    parent,
                    "--buyer",
                    safe.address,
                    "--hook",
                    hook,
                    "--series",
                    "1",
                    "--base-raw",
                    str(target),
                    "--quoter",
                    f.QUOTER,
                    "--spot-pool-id",
                    pid,
                    "--spot-spacing",
                    "10",
                    "--entry-budget-raw",
                    str(budget),
                ]
                if mode != "v4":
                    args += ["--spot-venues", mode]
                report = json.loads(subprocess.check_output(args, text=True))
                bid, partial = report["bid"], report["spotAtEntryBudget"]
                assert (
                    report["block"]["hash"] == parent
                    and report["phase"] == "Auction"
                    and bid["status"] == "simulated"
                )
                assert int(report["spendableAtEntryRaw"]) == min(budget, before["tokens"][1])
                assert bid["withinEntryBudget"] == (budget >= int(bid["premiumRaw"]))
                if budget == 0:
                    assert partial["status"] == "hold" and int(partial["baseReceivedRaw"]) == 0
                    policy["ask"] = int(bid["premiumRaw"])
                    routes.update(full={"route": report["spotFull"]}, ask={"route": report["spotAtPremium"]})
                elif budget > before["tokens"][1]:
                    assert partial == dict(report["spotFull"], swapKind="exactOutput")
                    policy["clampedBudget"] = int(report["spendableAtEntryRaw"])
                else:
                    assert partial["swapKind"] == "exactInput" and int(partial["quoteSpendRaw"]) == budget
                    routes["ten" if budget == 10 * unit else "fiveHundred"] = {"route": partial}
            for label, case in routes.items():
                snap = n.rpc("evm_snapshot")
                safe.execute("spot", ROUTER, order(result, case, label))
                after = account()
                r = case["route"]
                assert after["tokens"] == [
                    int(r["baseReceivedRaw"]),
                    before["tokens"][1] - int(r["quoteSpendRaw"]),
                ]
                assert after["right"] == 0 and before["nonce"] + 1 == after["nonce"]
                case.update(signed=n.receipts["spot"], auth=safe.envelopes["spot"], after=after)
                assert n.rpc("evm_revert", snap)
                n.timestamp = ts
                assert account() == before and n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent
            result["policies"][mode] = policy
    if historical:
        before_spot = capture(safe.read)
        assert before_spot == json.loads((HERE / "morning.json").read_text())
        assert result["policies"]["v4"]["ask"] == ASK
        s = n.rpc("evm_snapshot")
        safe.execute("bid", hook, d.calldata("bid(uint256,uint256,address)", 1, ASK, safe.address))
        after = account()
        assert before["tokens"][1] - after["tokens"][1] == PAID and after["right"] == 1
        result["bid"] = dict(signed=n.receipts["bid"], auth=safe.envelopes["bid"], after=after)
        assert n.rpc("evm_revert", s)
        n.timestamp = ts
    return result


def mine(which):
    if which == "opposite":
        with f.fork(26_423_850) as n:
            h = n.rpc("eth_getBlockByNumber", "latest", False)
            assert h["hash"] == f.CLOSE_HASH and n.rpc("eth_chainId") == "0x7a69"
            n.timestamp = int(h["timestamp"], 16)
            results = []

            def prebid(safe, hook, base, quote):
                cap = safe.read(quote, "balanceOf(address)", safe.address)[0]
                safe.batch(
                    "prebid.approve",
                    [
                        (quote, d.calldata("approve(address,uint256)", hook, cap)),
                        (quote, d.calldata("approve(address,uint256)", PERMIT2, cap)),
                        (
                            PERMIT2,
                            d.calldata(
                                "approve(address,address,uint160,uint48)",
                                quote,
                                ROUTER,
                                cap,
                                n.timestamp + 172800,
                            ),
                        ),
                    ],
                )
                key = f"({base},{quote},500,10,{d.ZERO})"
                results.append(compare(safe, hook, base, quote, key, dict(block=26_423_850, hash=f.CLOSE_HASH)))

            opposite_setup(n, bounded_bid=prebid)
            return results[0]

    days = json.loads((FORK.parent / "v4-holdout/results.json").read_text())["daily"]
    row = next(x["call"]["119"] for x in days if x["call"]["119"]["exactOutcome"] == "exercise")
    assert row["bidBlock"] == ANCHOR["block"] and row["date"] == "2026-11-15"

    class Morning(v3.VenueStudy):
        def compare(
            self, safe, hook, lens, plain, wallet, quote, close_twins, withdraw, writer, lp, anchors, epoch
        ):
            canonical = f.key(10, d.ZERO)
            assert anchors["bid"] == anchors["close"] == ANCHOR
            result = compare(safe, hook, f.WETH, f.USDC, canonical, ANCHOR)
            result.update(opening=anchors["open"], epoch=epoch, seed=self.funding)
            return result

    study = Morning(None, "original")
    with f.fork(ANCHOR["block"]) as n:
        return f.run(
            n,
            dict(row, closeBlock=row["bidBlock"]),
            safe_batch=True,
            study=study,
            fund_setup=study.seed,
            expected_fork_hash=ANCHOR["hash"],
        )


def verify(s):
    historical = s["base"].lower() == f.WETH.lower()
    market = json.loads((HERE / "morning.json").read_text())
    source_fee = json.loads((FORK / "fees/results.json").read_text())["blocks"]["bid"]
    target = TARGET if historical else 800 * 10**18
    assert s["zeroForOne"] == historical and f.pool_id(s["key"]) == s["poolId"]
    assert s["before"]["tokens"] == [0, BALANCE if historical else 10000 * 10**18] and s["before"]["right"] == 0
    assert s["deadline"] == s["timestamp"] + 120
    if historical:
        assert s["source"] == market["source"] == ANCHOR and s["source"]["hash"] == source_fee["hash"]
        assert s["opening"] == json.loads((FORK / "example.json").read_text())["anchors"]["open"]
        assert s["timestamp"] + 1 - s["epoch"] == ANCHOR["timestamp"] % 86400
        assert s["seed"]["WETHsold"] == 100 * 10**18 and s["seed"]["USDCreceived"] >= BALANCE
    else:
        assert s["source"] == dict(block=26_423_850, hash=f.CLOSE_HASH)
    assert set(s["policies"]) == {"v4", "v3-and-v4"}
    assert all(set(p["routes"]) == set(SIZES) for p in s["policies"].values())
    net = {}
    with d.fresh_node() as evm:

        def verify_tx(case, to, calldata):
            tx = case["signed"]
            rc = tx["receipt"]
            env = f.verify_envelope(tx)
            assert env["signer"].lower() == s["owner"].lower() and env["to"].lower() == s["safe"].lower()
            assert tx["timestamp"] == s["timestamp"] + 1 and tx["parentHash"] == s["parent"]
            assert rc["blockHash"] == tx["blockHash"] and rc["transactionHash"] == tx["hash"]
            assert int(rc["status"], 16) == tx["status"] == 1 and int(rc["gasUsed"], 16) == tx["gasUsed"]
            assert s["before"]["payerWei"] - case["after"]["payerWei"] == tx["gasUsed"] * int(
                rc["effectiveGasPrice"], 16
            )
            assert s["before"]["nonce"] == case["auth"]["nonce"] == case["after"]["nonce"] - 1
            digest = recover_signed_call(evm, s["safe"], s["owner"], case["auth"], to, calldata, 0, env["input"])
            event(rc["logs"], s["safe"], d.cast("keccak", "ExecutionSuccess(bytes32,uint256)"), digest)
            return rc["logs"]

        if historical:
            assert all(p["ask"] == ASK for p in s["policies"].values())
            b = s["bid"]
            logs = verify_tx(b, s["hook"], d.calldata("bid(uint256,uint256,address)", 1, ASK, s["safe"]))
            assert b["after"]["right"] == 1 and b["after"]["tokens"] == [0, BALANCE - PAID]
            payment = event(
                logs,
                s["quote"],
                d.cast("keccak", "Transfer(address,address,uint256)"),
                topic(s["safe"]),
                topic(f.MANAGER),
            )
            sale = event(
                logs,
                s["hook"],
                d.cast("keccak", "Sold(uint256,address,address,uint256,uint256,uint256)"),
                topic(1),
                topic(s["safe"]),
                topic(s["safe"]),
            )
            assert int(payment["data"], 16) == d.words(sale["data"])[0] == PAID
        for name in SIZES:
            record = {}
            for mode, p in s["policies"].items():
                case = p["routes"][name]
                r = case["route"]
                logs = verify_tx(case, ROUTER, order(s, case, name))
                assert p["clampedBudget"] == s["before"]["tokens"][1]
                spent, got = int(r["quoteSpendRaw"]), int(r["baseReceivedRaw"])
                assert int(r["targetRemainingRaw"]) == target - got and r["balanceCoversSpend"]
                if name == "full":
                    assert got == target
                else:
                    unit = 10**6 if historical else 10**18
                    assert spent == {"ask": p["ask"], "ten": 10 * unit, "fiveHundred": 500 * unit}[name]
                assert (
                    case["after"]["tokens"] == [got, s["before"]["tokens"][1] - spent]
                    and case["after"]["right"] == 0
                )
                selected = r.get("spotVenue") or {"protocol": "v4", "fee": 500}
                if historical and mode == "v4":
                    original = market["markets"][0]["quotes"][name]
                    assert original == (spent if name == "full" else got)
                if mode != "v4":
                    choices = r["spotCandidates"]
                    field = "inputRaw" if name == "full" else "outputRaw"
                    assert [(k["protocol"], k["fee"]) for k in choices] == [
                        ("v4", 500),
                        *[("v3", i) for i in v3.TIERS],
                    ]
                    assert selected == (min if name == "full" else max)(
                        (k for k in choices if k["status"] == "quoted"), key=lambda k: int(k[field])
                    )
                    if historical:
                        for k, src in zip(choices, market["markets"], strict=True):
                            assert k["protocol"] == src["protocol"] and k["fee"] == src["fee"]
                            assert k.get("pool") == src.get("pool") and k.get("poolId") == src.get("poolId")
                            assert k["status"] == "quoted" and int(k[field]) == src["quotes"][name]
                    else:
                        assert all(k["status"] == "no_pool" for k in choices[1:])
                if selected["protocol"] == "v4":
                    venue = f.MANAGER
                    sw = event(
                        logs,
                        venue,
                        d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)"),
                        s["poolId"],
                        topic(ROUTER),
                    )
                    amounts = d.words(sw["data"])[:2]
                    assert (amounts if s["zeroForOne"] else amounts[::-1]) == [2**256 - spent, got]
                else:
                    venue = selected["pool"]
                    sw = event(
                        logs,
                        venue,
                        d.cast("keccak", "Swap(address,address,int256,int256,uint160,uint128,int24)"),
                        topic(ROUTER),
                        topic(s["safe"]),
                    )
                    amounts = d.words(sw["data"])[:2]
                    assert (amounts if s["zeroForOne"] else amounts[::-1]) == [spent, 2**256 - got]
                for asset, src, dst, qty in [
                    (s["quote"], s["safe"], venue, spent),
                    (s["base"], venue, s["safe"], got),
                ]:
                    assert (
                        int(
                            event(
                                logs,
                                asset,
                                d.cast("keccak", "Transfer(address,address,uint256)"),
                                topic(src),
                                topic(dst),
                            )["data"],
                            16,
                        )
                        == qty
                    )
                record[mode] = dict(
                    spent=spent,
                    got=got,
                    gas=case["signed"]["gasUsed"],
                    fee=selected["fee"],
                    protocol=selected["protocol"],
                )
            a, b = record["v4"], record["v3-and-v4"]
            if historical:
                mark = D(10**12 * 2**192) / ANCHOR["slot0"][0] ** 2
                gas_price = source_fee["baseFeeWei"] + source_fee["effectivePriorityWei"][1]
                gain = D(a["spent"] - b["spent"]) / 10**6 + D(b["got"] - a["got"]) * mark / 10**18
                gas = D(b["gas"] - a["gas"]) * gas_price * mark / 10**18
                record.update(
                    grossUSDC=str(gain),
                    extraGasUSDC=str(gas),
                    netUSDC=str(gain - gas),
                    remainingBaseRaw=str(target - b["got"]),
                )
            else:
                assert a == b
                assert (
                    s["policies"]["v4"]["routes"][name]["signed"]["rawSigned"]
                    == s["policies"]["v3-and-v4"]["routes"][name]["signed"]["rawSigned"]
                )
            net[name] = record
    return net


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--mine", choices=("morning", "opposite"))
    g.add_argument("--verify", type=Path)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    if not __debug__ or bool(a.mine) != bool(a.out) or a.out and a.out.exists():
        p.error("Mining requires a new --out path and assertions enabled")
    if a.mine:
        s = mine(a.mine)
    else:
        s = json.loads(gzip.decompress(a.verify.read_bytes()))
    result = verify(s)
    if a.out:
        with a.out.open("xb") as o:
            o.write(gzip.compress(json.dumps(s, separators=(",", ":")).encode(), mtime=0))
    print(json.dumps(result, indent=2))
