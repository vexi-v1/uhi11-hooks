"""Execute the public holder command from identical private-fork snapshots; verify the saved receipts offline."""

import argparse
import gzip
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from decimal import Decimal

HERE = Path(__file__).resolve().parent
V3 = HERE.parent
FORK = V3.parent
sys.path.insert(0, str(V3))
spec = importlib.util.spec_from_file_location("historical_v3", V3 / "replay.py")
v3 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v3)
f = v3.f
d = f.demo
from safe_plans import CLI, execute_plan, read_endpoint
from safe_order import setup
from safe_order_proof import event, recover_signed_call, topic
from safe_batch import MULTI, ROUTER

ROUTES = ("partialPlusSpot", "cashPlusSpot")
MODES = ("default", "compare")
OUT = HERE / "receipts.json.gz"


def state(safe, hook, base, quote):
    return dict(
        wallet=[safe.read(token, "balanceOf(address)", safe.address)[0] for token in (base, quote)],
        right=safe.read(hook, "balanceOf(address,uint256)", safe.address, 1)[0],
        nonce=safe.nonce(),
    )


def measure(safe, hook, lens, plain, base, quote, target, reverse):
    n = safe.n
    block = n.rpc("eth_getBlockByNumber", "latest", False)
    parent, timestamp, pool_id = block["hash"], n.timestamp, f.pool_id(plain)
    initial = state(safe, hook, base, quote)
    assert initial["right"] == 1
    pools = {
        str(fee): v3.read(n, v3.FACTORY, "getPool(address,address,uint24)", quote, base, fee)[0]
        for fee in v3.TIERS
    }
    assert all(bool(pool) != reverse for pool in pools.values())

    def restore(snap):
        assert n.rpc("evm_revert", snap)
        n.timestamp = timestamp
        assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent
        assert state(safe, hook, base, quote) == initial

    routes, guard = {}, None
    with read_endpoint(n) as url:
        for mode in MODES:
            routes[mode] = {}
            for route in ROUTES:
                command = [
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
                    "--base-raw",
                    str(target),
                    "--quoter",
                    f.QUOTER,
                    "--spot-pool-id",
                    pool_id,
                    "--safe-route",
                    route,
                    "--deadline-seconds",
                    "120",
                ]
                if mode == "compare":
                    command += ["--spot-venues", "v3-and-v4"]
                decision = json.loads(subprocess.check_output(command, text=True))
                plan = decision["safeBatch"]
                assert plan["status"] == "prepared" and plan["simulation"]["status"] == "succeeded", plan
                if mode == "compare":
                    assert plan["spotVenue"] == decision[route]["spotVenue"]
                snapshot = n.rpc("evm_snapshot")
                label = mode + "." + route
                execute_plan(safe, label, plan)
                after = state(safe, hook, base, quote)
                assert after == {
                    "wallet": [
                        initial["wallet"][0] + target,
                        initial["wallet"][1] - int(plan["netQuoteRaw"]),
                    ],
                    "nonce": initial["nonce"] + 1,
                    "right": 0,
                }
                routes[mode][route] = dict(
                    plan=plan, after=after, signed=n.receipts[label], authorization=safe.envelopes[label]
                )
                restore(snapshot)
                if mode == "compare" and plan["spotVenue"]["protocol"] == "v3":
                    snapshot = n.rpc("evm_snapshot")
                    tx = plan["safeTransaction"]
                    maximum = int(plan["innerCalls"][1]["maximumQuoteRaw"])
                    word = f"{maximum:064x}"
                    assert tx["data"].count(word) == 1
                    tight = tx["data"].replace(word, f"{maximum - 1:064x}")
                    rejected, frames = safe.execute("guard", MULTI, tight, 1, reject=True)
                    exercise = plan["innerCalls"][0]["data"]
                    (first_call,) = [
                        call
                        for call in frames
                        if call.get("to", "").lower() == hook.lower() and call.get("input") == exercise
                    ]
                    assert "error" not in first_call
                    failure = d.calldata("V3TooMuchRequested()")
                    (router_call,) = [
                        call
                        for call in frames
                        if call.get("from", "").lower() == safe.address.lower()
                        and call.get("to", "").lower() == ROUTER.lower()
                        and call.get("output") == failure
                        and call.get("error")
                    ]
                    trace = [
                        {k: row.get(k) for k in ("from", "to", "input", "output", "error")}
                        for row in (first_call, router_call)
                    ]
                    after_guard = state(safe, hook, base, quote)
                    assert after_guard == initial
                    guard = dict(signed=rejected, maximum=maximum - 1, after=after_guard, trace=trace)
                    restore(snapshot)
    return dict(
        parent=parent,
        safe=safe.address,
        owner=safe.owner,
        hook=hook,
        base=base,
        quote=quote,
        ordinaryKey=plain,
        factoryPools=pools,
        target=target,
        before=initial,
        routes=routes,
        guard=guard,
    )


class Original(v3.VenueStudy):
    def compare(self, safe, hook, lens, plain, wallet, quote, close_twins, *args):
        before = wallet(safe.address)
        safe.execute("buy", hook, d.calldata("bid(uint256,uint256,address)", 1, self.limit, safe.address))
        premium = before[1] - wallet(safe.address)[1]
        assert premium == 3_760_085
        close_twins("holderClose")
        assert v3.stable(v3.census(safe.n)) == v3.stable(self.pristine)
        study = measure(safe, hook, lens, plain, f.WETH, f.USDC, v3.FULL, False)
        study.update(premium=premium, bid=safe.n.receipts["buy"], v2Funding=self.funding)
        return study


def capture():
    market = json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())
    row = next(d["call"]["119"] for d in market["daily"] if d["call"]["119"]["exactOutcome"] == "exercise")
    assert row["closeBlock"] == 26_423_850
    with f.fork(26_423_850) as node:
        assert node.rpc("eth_getBlockByNumber", "latest", False)["hash"] == f.CLOSE_HASH
        study = Original(v3.census(node), "original")
        original = f.run(node, row, safe_batch=True, study=study, fund_setup=study.seed)
    with f.fork(26_423_850) as node:
        safe, hook, lens, plain, base, quote = setup(node)
        reverse = measure(safe, hook, lens, plain, base, quote, 800 * 10**18, True)
    return dict(height=26_423_850, hash=f.CLOSE_HASH, original=original, reverse=reverse)


def save(result, path):
    raw = json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
    path.write_bytes(gzip.compress(raw, mtime=0))


def signed_amount(word):
    return word if word < 2**255 else word - 2**256


def abi(schema, *args):
    return d.cast("abi-encode", f"x({schema})", *args)


def verify_branch(evm, sample, mode, route, baseline, historical):
    branch = sample["routes"][mode][route]
    plan, item, auth = (branch[k] for k in ("plan", "signed", "authorization"))
    outer, receipt = f.verify_envelope(item), item["receipt"]
    safe, owner, hook, base, quote = (sample[k].lower() for k in ("safe", "owner", "hook", "base", "quote"))
    before = sample["before"]
    tx, (first, spot) = plan["safeTransaction"], plan["innerCalls"]
    reverse = int(base, 16) < int(quote, 16)
    pool_id = f.pool_id(sample["ordinaryKey"])
    assert (
        item["status"] == 1
        and receipt["status"] == "0x1"
        and int(receipt["gasUsed"], 16) == item["gasUsed"]
    )
    assert int(outer["gasPrice"], 16) == int(receipt["effectiveGasPrice"], 16)
    assert all(int(tx[k]) == 0 for k in ("value", "baseGas", "safeTxGas", "gasPrice"))
    assert tx["gasToken"] == tx["refundReceiver"] == d.ZERO
    assert receipt["transactionHash"] == item["hash"] and receipt["blockHash"] == item["blockHash"]
    assert (
        receipt["from"].lower() == outer["signer"].lower() == owner
        and receipt["to"].lower() == outer["to"].lower() == safe
    )
    assert int(outer["value"], 16) == 0 and int(receipt["transactionIndex"], 16) == 0
    assert plan["block"]["number"] + 1 == item["block"] == int(receipt["blockNumber"], 16)
    assert sample["parent"] == plan["block"]["hash"] == item["parentHash"]
    assert plan["block"]["timestamp"] < item["timestamp"] <= plan["deadline"]
    assert (
        plan["status"] == "prepared"
        and plan["simulation"]["status"] == "succeeded"
        and plan["route"] == route
    )
    assert int(plan["safeNonce"]) == int(tx["nonce"]) == auth["nonce"] == before["nonce"]
    assert plan["chainId"] == 31337 and plan["safe"].lower() == safe and tx["to"].lower() == MULTI.lower()
    qty, maximum = int(spot["exactBaseRaw"]), int(spot["maximumQuoteRaw"])
    physical, cash, strike = (
        int(first[k]) for k in ("minimumBaseRaw", "minimumClaimRaw", "maximumGrossStrikeRaw")
    )
    assert qty + physical == int(plan["exactRequestedBaseRaw"]) == sample["target"]
    assert all(int(call["value"]) == int(call["operation"]) == 0 for call in (first, spot))
    assert first["baseRecipient"].lower() == safe and plan["ordinaryPool"].get("poolId", pool_id) == pool_id
    assert (physical > 0) == (route == "partialPlusSpot")
    assert first["to"].lower() == hook and first["data"] == d.calldata(
        "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)",
        1,
        physical,
        physical,
        cash,
        strike,
        "0x",
    )
    assert (
        spot["to"].lower() == ROUTER.lower()
        and spot["quotePayer"].lower() == spot["baseRecipient"].lower() == safe
    )
    venue = plan.get("spotVenue", {"protocol": "v4"})
    if mode == "compare":
        ref = plan["v4ReferencePool"]
        assert ref["poolId"] == pool_id and ref["quoter"].lower() == f.QUOTER.lower()
        if venue["protocol"] == "v3":
            assert plan["ordinaryPool"] == dict(
                protocol="v3",
                pool=venue["pool"],
                fee=venue["fee"],
                quoter=v3.QUOTER.lower(),
                tokenIn=quote,
                tokenOut=base,
            )
        else:
            assert plan["ordinaryPool"] == ref
        candidates = plan["spotCandidates"]
        assert [(c["protocol"], c["fee"]) for c in candidates] == [
            ("v4", 500),
            *(("v3", t) for t in v3.TIERS),
        ]
        assert candidates[0]["poolId"] == pool_id and int(candidates[0]["inputRaw"]) == baseline
        for c in candidates[1:]:
            pool = sample["factoryPools"][str(c["fee"])]
            if reverse:
                assert not pool and c["pool"] is None and c["status"] == "no_pool" and c["inputRaw"] is None
            else:
                record = historical["tiers"][str(c["fee"])]
                leg = "tail" if physical else "full"
                assert int(c["pool"], 16) == pool == int(record["address"], 16)
                assert c["status"] == "quoted" and int(c["inputRaw"]) == record["quotes"][leg]["usdc"]
        best = min((c for c in candidates if c["status"] == "quoted"), key=lambda c: int(c["inputRaw"]))
        assert venue == best and int(venue["inputRaw"]) == maximum
    else:
        assert "spotVenue" not in plan and "spotCandidates" not in plan
    if venue["protocol"] == "v3":
        assert not reverse
        payload = abi(
            "address,uint256,uint256,bytes,bool",
            safe,
            qty,
            maximum,
            base + f"{venue['fee']:06x}" + quote[2:],
            "true",
        )
        command = "0x01"
    else:
        path = abi(
            f"({d.KEY},bool,uint128,uint128,bytes)",
            f"({sample['ordinaryKey']},{str(not reverse).lower()},{qty},{maximum},0x)",
        )
        settle, take = abi("address,uint256", quote, maximum), abi("address,uint256", base, qty)
        payload = abi("bytes,bytes[]", "0x080c0f", f"[{path},{settle},{take}]")
        command = "0x10"
    assert spot["data"] == d.calldata(
        "execute(bytes,bytes[],uint256)", command, f"[{payload}]", plan["deadline"]
    )
    packed = "".join(
        "00" + c["to"][2:].lower() + "00" * 32 + f"{(len(c['data']) - 2) // 2:064x}" + c["data"][2:]
        for c in (first, spot)
    )
    assert tx["data"] == d.calldata("multiSend(bytes)", "0x" + packed) and tx["operation"] == 1
    digest = recover_signed_call(evm, safe, owner, auth, MULTI, tx["data"], 1, outer["input"])
    assert digest == plan["safeTransactionHash"]
    logs = receipt["logs"]
    assert [int(l["logIndex"], 16) for l in logs] == list(range(len(logs)))
    assert all(l["transactionHash"] == item["hash"] and l["blockHash"] == item["blockHash"] for l in logs)
    success = event(logs, safe, d.cast("keccak", "ExecutionSuccess(bytes32,uint256)"), digest)
    burned = event(
        logs,
        hook,
        d.cast("keccak", "Transfer(address,address,address,uint256,uint256)"),
        topic(safe),
        topic(0),
        topic(1),
    )
    exercised = event(
        logs,
        hook,
        d.cast("keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)"),
        topic(1),
        topic(safe),
    )
    assert d.words(burned["data"]) == [int(safe, 16), 1] and int(success["data"], 16) == 0
    assert d.words(exercised["data"])[:3] == [physical, strike, cash]
    if venue["protocol"] == "v4":
        swap = event(
            logs,
            f.MANAGER,
            d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)"),
            pool_id,
            topic(ROUTER),
        )
        expected = [qty, -maximum] if reverse else [-maximum, qty]
    else:
        swap = event(
            logs,
            venue["pool"],
            d.cast("keccak", "Swap(address,address,int256,int256,uint160,uint128,int24)"),
            topic(ROUTER),
            topic(safe),
        )
        expected = [maximum, -qty]
    assert list(map(signed_amount, d.words(swap["data"])[:2])) == expected
    burn_i, exercise_i, swap_i, success_i = (
        int(l["logIndex"], 16) for l in (burned, exercised, swap, success)
    )
    assert burn_i < exercise_i < swap_i < success_i
    transfer = d.cast("keccak", "Transfer(address,address,uint256)")

    def wallet_delta(records, token):
        return sum(
            int(l["data"], 16) * ((l["topics"][2] == topic(safe)) - (l["topics"][1] == topic(safe)))
            for l in records
            if l["address"].lower() == token and len(l["topics"]) == 3 and l["topics"][0] == transfer
        )

    for records, expected in (
        (logs[: exercise_i + 1], [physical, cash - strike]),
        (logs[exercise_i + 1 :], [qty, -maximum]),
    ):
        assert [wallet_delta(records, t) for t in (base, quote)] == expected
    cost = strike - cash + maximum
    assert int(plan["netQuoteRaw"]) == cost and int(plan["holderQuoteBalanceRaw"]) == before["wallet"][1]
    assert branch["after"] == dict(
        wallet=[before["wallet"][0] + sample["target"], before["wallet"][1] - cost],
        right=0,
        nonce=before["nonce"] + 1,
    )
    return (outer["nonce"], item["timestamp"], auth["nonce"], plan["block"]["hash"])


def verify(data):
    assert data["height"] == 26_423_850 and data["hash"] == f.CLOSE_HASH
    historical = json.loads((V3 / "quotes.json").read_text())
    with d.fresh_node() as evm:
        for name in ("original", "reverse"):
            sample = data[name]
            assert sample["before"]["right"] == 1 and sample["before"]["nonce"] == 2
            if name == "original":
                assert (
                    sample["target"] == v3.FULL
                    and sample["base"].lower() == f.WETH.lower()
                    and sample["quote"].lower() == f.USDC.lower()
                )
                assert sample["premium"] == 3_760_085 and sample["before"]["wallet"] == [
                    0,
                    2000 * 10**6 - sample["premium"],
                ]
                bid = sample["bid"]
                outer = f.verify_envelope(bid)
                assert bid["signer"].lower() == outer["signer"].lower() == sample["owner"].lower()
                assert (
                    bid["receipt"]["transactionHash"] == bid["hash"] and bid["receipt"]["status"] == "0x1"
                )
                assert outer["to"].lower() == bid["receipt"]["to"].lower() == sample["safe"].lower()
                minted = event(
                    bid["receipt"]["logs"],
                    sample["hook"],
                    d.cast("keccak", "Transfer(address,address,address,uint256,uint256)"),
                    topic(0),
                    topic(sample["safe"]),
                    topic(1),
                )
                assert d.words(minted["data"])[1] == 1
                transfer = d.cast("keccak", "Transfer(address,address,uint256)")
                assert (
                    int(
                        event(
                            bid["receipt"]["logs"],
                            f.USDC,
                            transfer,
                            topic(sample["safe"]),
                            topic(f.MANAGER),
                        )["data"],
                        16,
                    )
                    == sample["premium"]
                )
            else:
                assert sample["target"] == 800 * 10**18 and int(sample["base"], 16) < int(
                    sample["quote"], 16
                )
            siblings = []
            for route in ROUTES:
                default, opt = [sample["routes"][mode][route]["plan"] for mode in MODES]
                for mode in MODES:
                    siblings.append(
                        verify_branch(
                            evm,
                            sample,
                            mode,
                            route,
                            int(default["innerCalls"][1]["maximumQuoteRaw"]),
                            historical,
                        )
                    )
                unchanged = name == "reverse" or route == "partialPlusSpot"
                assert (default["safeTransactionHash"] == opt["safeTransactionHash"]) == unchanged
                assert (default["safeTransaction"] == opt["safeTransaction"]) == unchanged
                assert (opt["spotVenue"]["protocol"] == "v4") == unchanged
            assert len(set(siblings)) == 1
            if name == "original":
                guard = sample["guard"]
                plan = sample["routes"]["compare"]["cashPlusSpot"]["plan"]
                ceiling = int(plan["innerCalls"][1]["maximumQuoteRaw"])
                encoded = plan["safeTransaction"]["data"]
                assert encoded.count(f"{ceiling:064x}") == 1 and guard["maximum"] == ceiling - 1
                tightened = encoded.replace(f"{ceiling:064x}", f"{ceiling - 1:064x}")
                item = guard["signed"]
                outer, receipt = f.verify_envelope(item), item["receipt"]
                recover_signed_call(
                    evm,
                    sample["safe"],
                    sample["owner"],
                    item["safeSignature"],
                    MULTI,
                    tightened,
                    1,
                    outer["input"],
                )
                assert (
                    outer["signer"].lower() == sample["owner"].lower()
                    and outer["to"].lower() == sample["safe"].lower()
                )
                assert receipt["status"] == "0x0" and item["status"] == 0 and not receipt["logs"]
                assert (
                    receipt["transactionHash"] == item["hash"]
                    and int(receipt["gasUsed"], 16) == item["gasUsed"]
                )
                assert item["parentHash"] == sample["parent"] and guard["after"] == sample["before"]
                assert item["safeSignature"]["nonce"] == sample["before"]["nonce"]
                first, router = guard["trace"]
                safe = sample["safe"].lower()
                assert first["from"].lower() == router["from"].lower() == safe
                assert (
                    first["to"].lower() == sample["hook"].lower()
                    and first["input"] == plan["innerCalls"][0]["data"]
                )
                assert not first["error"] and d.words(first["output"]) == [
                    0,
                    0,
                    int(plan["innerCalls"][0]["minimumClaimRaw"]),
                ]
                assert (
                    router["to"].lower() == ROUTER.lower()
                    and router["error"]
                    and router["output"] == d.calldata("V3TooMuchRequested()")
                )
                assert router["input"] == plan["innerCalls"][1]["data"].replace(
                    f"{ceiling:064x}", f"{ceiling - 1:064x}"
                )
            else:
                assert sample["guard"] is None
    child = json.loads((FORK / "fees/observations.json").read_text())["child"]
    assert child["height"] == data["height"] + 1 and child["parentHash"] == data["hash"]
    sys.path.insert(0, str(FORK / "fees"))
    from fees import weight_tips

    rate = child["baseFeeWei"] + weight_tips(child)[1]
    mark = Decimal(10) ** 12 * (Decimal(2**96) / int(child["stateViewSqrtPriceX96"])) ** 2
    print(f"Ethereum {child['height']}: {rate} wei/gas; {mark:.9f} USDC/WETH")
    for mode in MODES:
        for route in ROUTES:
            branch = data["original"]["routes"][mode][route]
            gas = branch["signed"]["gasUsed"]
            price = Decimal(int(branch["plan"]["netQuoteRaw"])) / 10**6
            print(
                mode,
                route,
                branch["signed"]["hash"],
                gas,
                f"{price:.6f} USDC + {gas * rate * mark / 10**18:.9f} USDC gas",
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", type=Path, help="verify saved receipts without an Ethereum endpoint")
    parser.add_argument("--output", type=Path, default=OUT)
    options = parser.parse_args()
    if options.verify:
        verify(json.loads(gzip.decompress(options.verify.read_bytes())))
    else:
        captured = capture()
        verify(captured)
        save(captured, options.output)
