"""Compare four direct, signed Safe purchases on siblings of the same private decision block."""

import argparse
import gzip
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import mine as base
import reprice
from safe_batch import MULTI, ROUTER
from safe_order_proof import recover_signed_call
from safe_plans import execute_plan, read_endpoint

d, f = base.d, base.f


def compare(safe, hook, lens, token, quote, key, budget, minimum, source, reference):
    n = safe.n
    parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    ts = n.timestamp

    def state():
        return dict(
            wallet=[safe.read(t, "balanceOf(address)", safe.address)[0] for t in (token, quote)],
            right=safe.read(hook, "balanceOf(address,uint256)", safe.address, 1)[0],
            nonce=safe.nonce(),
            receipt=safe.read(hook, "receipt(uint256)", 1),
            slot=safe.read(f.STATE, "getSlot0(bytes32)", f.pool_id(key)),
        )

    before = state()
    assert before["right"] == 1
    result = dict(
        safe=safe.address,
        owner=safe.owner,
        hook=hook,
        base=token,
        quote=quote,
        key=key,
        zeroForOne=int(quote, 16) < int(token, 16),
        timestamp=ts,
        parent=parent,
        source=source,
        reference=reference,
        before=before,
        budget=budget,
        minimum=minimum,
        routes={},
    )
    with read_endpoint(n) as url:
        for name in base.NAMES:
            result["routes"][name] = {}
            for policy in ("v4", "v3-and-v4"):
                args = [
                    sys.executable,
                    str(base.CLI),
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
                    "--quote-budget-raw",
                    str(budget),
                    "--min-base-raw",
                    str(minimum),
                    "--quoter",
                    f.QUOTER,
                    "--spot-pool-id",
                    f.pool_id(key),
                    "--spot-fee",
                    "500",
                    "--spot-spacing",
                    "10",
                    "--safe-route",
                    name,
                ]
                if policy != "v4":
                    args += ["--spot-venues", policy]
                choice = json.loads(subprocess.check_output(args, text=True))
                p, offer = choice["safeBatch"], choice[name]
                assert p["status"] == "prepared" and p["simulation"]["status"] == "succeeded"
                assert p["block"]["hash"] == parent and int(p["safeNonce"]) == before["nonce"]
                snap = n.rpc("evm_snapshot")
                execute_plan(safe, f"{name}.{policy}", p)
                item = n.receipts[f"{name}.{policy}"]
                after = state()
                assert before["wallet"][1] - after["wallet"][1] == budget
                assert after["wallet"][0] - before["wallet"][0] == int(offer["baseReceivedRaw"])
                assert after["nonce"] == before["nonce"] + 1 and after["right"] == 0
                result["routes"][name][policy] = dict(
                    plan=p, quote=offer, tx=item, auth=safe.envelopes[f"{name}.{policy}"], after=after
                )
                assert n.rpc("evm_revert", snap)
                n.timestamp = ts
                assert state() == before and n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent
    return result


def verify(s, fee, evm):
    output = {}
    historical = s["source"] == base.signed.BLOCK
    assert (s["source"], s["reference"], s["zeroForOne"]) in (
        (base.signed.BLOCK, base.signed.BLOCK_HASH, True),
        (26_423_850, f.CLOSE_HASH, False),
    )
    if historical:
        assert s["before"]["wallet"] == [0, base.BUDGET] and s["minimum"] == base.LIMIT
        assert base.signed.moves(s["paid"], f.USDC, s["safe"]) == -base.PAID
    # The default route should retain all original token economics through the same CLI.
    prior = base.json_gz(HERE.parent / ("observed.json.gz" if historical else "opposite.json.gz"))
    for name, policies in s["routes"].items():
        default = policies["v4"]
        opt = policies["v3-and-v4"]
        assert default["quote"] == prior["comparison"][name]
        for k, case in policies.items():
            p, r, tx = case["plan"], case["quote"], case["tx"]
            q, K, C, I, total = (
                int(r[a])
                for a in ("exerciseBaseRaw", "grossStrikeRaw", "cashClaimRaw", "spotInputRaw", "baseReceivedRaw")
            )
            assert (
                I == s["budget"] + C - K and q == int(default["quote"]["exerciseBaseRaw"]) and total >= s["minimum"]
            )
            assert (
                int(p["expectedBaseRaw"]) == total
                and int(p["netQuoteRaw"]) == s["budget"]
                and p["minimumSource"] == "user"
            )
            shim = dict(s, comparison={name: r})
            legs = base.encode(shim, name, s["minimum"])
            selected = r.get("spotVenue") or {"protocol": "v4"}
            if k == "v3-and-v4":
                candidates = r["spotCandidates"]
                assert [(c["protocol"], c["fee"]) for c in candidates] == [
                    ("v4", 500),
                    *[("v3", tier) for tier in (100, 500, 3000, 10000)],
                ]
                assert all(int(c["inputRaw"]) == I for c in candidates)
                assert selected == max(
                    (c for c in candidates if c["status"] == "quoted"), key=lambda c: int(c["outputRaw"])
                )
                assert p["spotVenue"] == selected and int(selected["outputRaw"]) == total - q
                if not historical:
                    assert all(c["status"] == "no_pool" for c in candidates[1:])
            if selected["protocol"] == "v3":
                # V3_SWAP_EXACT_IN has forward token path and the Safe is both recipient and payer.
                path = s["quote"].lower() + f"{selected['fee']:06x}" + s["base"][2:].lower()
                params = d.cast(
                    "abi-encode",
                    "x(address,uint256,uint256,bytes,bool)",
                    s["safe"],
                    I,
                    max(0, s["minimum"] - q),
                    path,
                    "true",
                )
                legs[1] = (
                    ROUTER,
                    d.calldata("execute(bytes,bytes[],uint256)", "0x00", f"[{params}]", s["timestamp"] + 120),
                )
            assert [(l["to"].lower(), l["data"]) for l in p["innerCalls"]] == [(a.lower(), data) for a, data in legs]
            outer = f.verify_envelope(tx)
            assert outer["to"].lower() == s["safe"].lower() and outer["signer"].lower() == s["owner"].lower()
            assert tx["parentHash"] == s["parent"] and tx["timestamp"] == s["timestamp"] + 1
            auth = case["auth"]
            assert auth["nonce"] == s["before"]["nonce"] == int(p["safeNonce"])
            digest = recover_signed_call(
                evm, s["safe"], s["owner"], auth, MULTI, base.signed.packed(legs), 1, outer["input"]
            )
            assert digest == p["safeTransactionHash"] and tx["status"] == 1
            receipt = tx["receipt"]
            assert receipt["transactionHash"] == tx["hash"] and receipt["blockHash"] == tx["blockHash"]
            assert int(receipt["status"], 16) == 1 and int(receipt["gasUsed"], 16) == tx["gasUsed"]
            logs = receipt["logs"]

            def event(addr, signature, topics):
                (evt,) = [
                    l
                    for l in logs
                    if l["address"].lower() == addr.lower() and l["topics"] == [d.cast("keccak", signature), *topics]
                ]
                assert evt["transactionHash"] == tx["hash"]
                return evt

            event(s["safe"], "ExecutionSuccess(bytes32,uint256)", [digest])
            e = event(
                s["hook"],
                "Exercised(uint256,address,uint256,uint256,uint256,uint160)",
                [base.signed.topic(1), base.signed.topic(s["safe"])],
            )
            assert d.words(e["data"])[:3] == [q, K, C]
            if selected["protocol"] == "v3":
                swap = event(
                    selected["pool"],
                    "Swap(address,address,int256,int256,uint160,uint128,int24)",
                    [base.signed.topic(ROUTER), base.signed.topic(s["safe"])],
                )
                dx, dy = d.words(swap["data"])[:2]
                if not s["zeroForOne"]:
                    dx, dy = dy, dx
                assert dx == I and 2**256 - dy == total - q
                assert case["after"]["slot"] == s["before"]["slot"]
            else:
                swap = event(
                    f.MANAGER,
                    "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)",
                    [f.pool_id(s["key"]), base.signed.topic(ROUTER)],
                )
                dx, dy = d.words(swap["data"])[:2]
                if not s["zeroForOne"]:
                    dx, dy = dy, dx
                assert dx - 2**256 == -I and dy == total - q
                assert case["after"]["slot"] != s["before"]["slot"]
            venue_address = selected["pool"] if selected["protocol"] == "v3" else f.MANAGER
            transfer = d.cast("keccak", "Transfer(address,address,uint256)")
            for asset, sender, recipient, amount in [
                (s["quote"], s["safe"], venue_address, I),
                (s["base"], venue_address, s["safe"], total - q),
            ]:
                (move,) = [
                    l
                    for l in logs
                    if int(l["logIndex"], 16) > int(e["logIndex"], 16)
                    and l["address"].lower() == asset.lower()
                    and l["topics"] == [transfer, base.signed.topic(sender), base.signed.topic(recipient)]
                ]
                assert int(move["data"], 16) == amount
            exercise_index = int(e["logIndex"], 16)
            assert exercise_index < int(swap["logIndex"], 16)
            # v3 transfers WETH and collects USDC before it emits Swap. v4 settles after Swap.
            for selected_logs, expected in [
                ([l for l in logs if int(l["logIndex"], 16) < exercise_index], [q, C - K]),
                ([l for l in logs if int(l["logIndex"], 16) > exercise_index], [total - q, -I]),
            ]:
                assert [
                    base.signed.moves({"receipt": {"logs": selected_logs}}, token, s["safe"])
                    for token in (s["base"], s["quote"])
                ] == expected
            assert [a - b for a, b in zip(case["after"]["wallet"], s["before"]["wallet"])] == [total, -s["budget"]]
        if not historical:
            assert opt["tx"]["rawSigned"] == default["tx"]["rawSigned"] and opt["after"] == default["after"]
        else:
            extra = int(opt["quote"]["baseReceivedRaw"]) - int(default["quote"]["baseReceivedRaw"])
            gas = opt["tx"]["gasUsed"] - default["tx"]["gasUsed"]
            output[name] = reprice.price(fee, extra, gas)
            if name == "inventoryPlusSpot":
                original = base.json_gz(HERE.parents[1] / "sell-budget.json.gz")
                best = original["markets"][str(s["source"])]["rows"]["fullDay"]
                assert int(opt["quote"]["baseReceivedRaw"]) == best["total"]
    return output


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--mine", choices=("observed", "opposite"))
    g.add_argument("--verify", type=Path)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if not __debug__:
        ap.error("Enable Python assertions")
    if args.mine and (not args.out or args.out.exists()):
        ap.error("--mine requires new --out")
    if args.verify and args.out:
        ap.error("Use --out only with --mine")
    if args.mine:
        with patch.object(base, "collect", compare):
            s = base.mine(args.mine)
    else:
        s = base.json_gz(args.verify)
    with d.fresh_node() as evm:
        result = verify(s, json.loads((HERE / "origin.json").read_text()), evm)
    if args.mine:
        with args.out.open("xb") as out:
            out.write(gzip.compress(json.dumps(s, separators=(",", ":")).encode(), mtime=0))
    print(
        json.dumps(result, indent=2) if result else "Both reverse-order choices reproduce the same signed v4 bytes."
    )


if __name__ == "__main__":
    main()
