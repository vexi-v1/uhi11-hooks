"""Preserve the signed CoW sell budget while pricing five historical ordinary venues."""

import argparse
import gzip
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import market
import signed
from safe_batch import MULTI, PERMIT2, ROUTER
from safe_order_proof import recover_signed_call

f, d, v3 = signed.f, signed.d, signed.v3
HERE = Path(__file__).resolve().parent
BUDGET, MINIMUM, PAID = signed.BUDGET, 757276858299182323, 3_760_085
VENUES = ("v4-500", *(f"v3-{tier}" for tier in v3.TIERS))


def quoter(read, venue, amount):
    if venue == "v4-500":
        return read(
            f.QUOTER,
            f"quoteExactInputSingle(({d.KEY},bool,uint128,bytes))",
            f"({f.key(10, d.ZERO)},true,{amount},0x)",
        )[0]
    tier = int(venue.split("-")[1])
    return read(
        v3.QUOTER,
        "quoteExactInputSingle((address,address,uint256,uint24,uint160))",
        f"({f.USDC},{f.WETH},{amount},{tier},0)",
    )[0]


def quotes(cache, source):
    chain = market.V4["Chain"](f.HISTORICAL_RPC, cache)
    assert chain.rpc("eth_chainId", []) == "0x1"
    result = {}
    for height in (signed.BLOCK, signed.BLOCK + 1):
        s = source["states"][str(height)]
        assert chain.block(height) == (s["timestamp"], s["hash"]) and not s["capHit"]

        def read(to, signature, *args):
            return market.view(chain, to, d.calldata(signature, *args), height)

        assert read(f.STATE, "getSlot0(bytes32)", f.HISTORICAL_POOL_ID)[0] == int(s["sqrtPriceX96"])
        assert read(v3.QUOTER, "factory()") == [int(v3.FACTORY, 16)]
        assert read(f.QUOTER, "poolManager()") == [int(f.MANAGER, 16)]
        net = s["grossStrike"] - s["claim"]
        rows = {}
        for name, amount, physical in (
            ("ordinary", BUDGET, 0),
            ("holder", BUDGET - net, int(s["deliverableForOrder"])),
            ("fullDay", BUDGET - net - PAID, int(s["deliverableForOrder"])),
        ):
            with ThreadPoolExecutor(4) as workers:
                outputs = dict(zip(VENUES, workers.map(lambda v: quoter(read, v, amount), VENUES)))
            winner = max(outputs, key=outputs.get)
            rows[name] = dict(
                input=amount,
                inventory=physical,
                outputs=outputs,
                winner=winner,
                total=physical + outputs[winner],
            )
        result[str(height)] = dict(hash=s["hash"], claim=s["claim"], strike=s["grossStrike"], rows=rows)
    return result


def router(venue, holder, amount, minimum, deadline):
    # Only the winning venue at the prespecified parent is executed.
    assert venue == "v3-100"
    path = f.USDC.lower() + f"{100:06x}" + f.WETH[2:].lower()
    payload = d.cast(
        "abi-encode", "x(address,uint256,uint256,bytes,bool)", holder, amount, minimum, path, "true"
    )
    return d.calldata("execute(bytes,bytes[],uint256)", "0x00", f"[{payload}]", deadline)


def calls(parent, label, who, hook, deadline):
    name = "fullDay" if label in ("extraInput", "higherMin") else label
    offer = parent["rows"][name]
    quantity = offer["inventory"]
    minimum = offer["total"] + 1 if label == "higherMin" else MINIMUM
    terms = (
        [(hook, d.calldata(signed.EXERCISE, 1, quantity, quantity, parent["claim"], parent["strike"], "0x"))]
        if quantity
        else []
    )
    price = offer["input"] + (label == "extraInput")
    terms.append((ROUTER, router(offer["winner"], who, price, max(minimum - quantity, 0), deadline)))
    return terms


class SellStudy(v3.VenueStudy):
    def __init__(self, parent):
        super().__init__(None, "original")
        self.parent = parent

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
        n, who, parent = safe.n, safe.address, self.parent
        rows = parent["rows"]
        pool = f"0x{safe.read(v3.FACTORY, 'getPool(address,address,uint24)', f.USDC, f.WETH, 100)[0]:040x}"
        assert set(offer["winner"] for offer in rows.values()) == {"v3-100"}

        def state():
            return dict(
                wallet=wallet(who),
                right=safe.read(hook, "balanceOf(address,uint256)", who, 1)[0],
                nonce=safe.nonce(),
                receipt=safe.read(hook, "receipt(uint256)", 1),
                hookWallet=wallet(hook),
                poolWallet=wallet(pool),
                poolSlot=safe.read(pool, "slot0()"),
                hookAllowance=safe.read(f.USDC, "allowance(address,address)", who, hook)[0],
                permit2Allowance=safe.read(
                    PERMIT2, "allowance(address,address,address)", who, f.USDC, ROUTER
                ),
            )

        def snapshot():
            return n.rpc("evm_snapshot"), n.timestamp

        def reset(mark):
            assert n.rpc("evm_revert", mark[0])
            n.timestamp = mark[1]

        def run(label):
            before = state()
            deadline = n.timestamp + 120
            legs = calls(parent, label, who, hook, deadline)
            completed = None
            trace = None
            if label in ("higherMin", "extraInput"):
                item, frames = safe.batch(label, legs, reject=True)
                auth = item["safeSignature"]
                (physical,) = (
                    t
                    for t in frames
                    if t.get("to", "").lower() == hook.lower() and t.get("input") == legs[0][1]
                )
                assert not physical.get("error")
                completed = {k: physical.get(k) for k in ("from", "to", "input", "output")}
                trace = [{"to": t.get("to"), "output": t.get("output")} for t in frames if t.get("error")]
            else:
                if len(legs) == 1:
                    safe.execute(label, *legs[0])
                else:
                    safe.batch(label, legs)
                item, auth = n.receipts[label], safe.envelopes[label]
            return dict(
                before=before,
                after=state(),
                tx=item,
                auth=auth,
                deadline=deadline,
                errors=trace,
                completedExercise=completed,
            )

        root = snapshot()
        close_twins("spot.close")
        assert quoter(safe.read, rows["ordinary"]["winner"], BUDGET) == rows["ordinary"]["total"]
        cases = dict(ordinary=run("ordinary"))
        reset(root)
        before = state()
        safe.execute("premium", hook, d.calldata(signed.BID, 1, 10_000_000, who))
        bid = dict(before=before, after=state(), tx=n.receipts["premium"], auth=safe.envelopes["premium"])
        before_close = snapshot()
        close_twins("day.close")
        quantity = rows["fullDay"]["inventory"]
        size, claim, strike, *_ = safe.read(
            lens,
            "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)",
            hook,
            1,
            quantity,
            quantity,
            0,
            "0x",
        )
        assert [size, claim, strike] == [quantity, parent["claim"], parent["strike"]]
        for label in ("higherMin", "extraInput", "fullDay"):
            effective = rows["fullDay"]
            assert quoter(safe.read, effective["winner"], effective["input"]) == effective["total"] - size
            snap = snapshot()
            cases[label] = run(label)
            reset(snap)
        reset(before_close)
        n.invoke("replacePremium", n.actors[0], f.USDC, "transfer(address,uint256)", who, PAID)
        funding = n.receipts["replacePremium"]
        funding["rawSigned"] = n.rpc("eth_getRawTransactionByHash", funding["hash"])
        funding["receipt"] = n.rpc("eth_getTransactionReceipt", funding["hash"])
        close_twins("holder.close")
        assert (
            quoter(safe.read, rows["holder"]["winner"], rows["holder"]["input"])
            == rows["holder"]["total"] - size
        )
        cases["holder"] = run("holder")
        return dict(
            chainId=31337,
            safe=who,
            owner=safe.owner,
            hook=hook,
            pool=pool,
            anchors=anchors,
            epoch=epoch,
            bid=bid,
            cashTopup=funding,
            cases=cases,
        )


def mine(prices):
    terms = json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())
    row = next(r["call"]["119"] for r in terms["daily"] if r["call"]["119"]["date"] == "2026-11-15")
    row = {**row, "closeBlock": signed.BLOCK}
    study = SellStudy(prices[str(signed.BLOCK)])
    with f.fork(signed.BLOCK) as n:
        return f.run(
            n,
            row,
            True,
            study=study,
            fund_setup=study.seed,
            safe_funding=BUDGET,
            expected_fork_hash=signed.BLOCK_HASH,
        )


def verify(sample, source):
    (order,) = json.loads((market.RESEARCH / "call-demand/cow-buyers/results.json").read_text())[
        "2026-11-15"
    ]["rows"]
    s, markets = sample["signed"], sample["markets"]
    ob = order["orderbook"]
    assert ob["kind"] == "sell" and not ob["partiallyFillable"] and int(ob["buyAmount"]) == MINIMUM
    assert int(ob["sellAmount"]) == order["sold"] == source["cowUsdcAtoms"] == BUDGET
    assert order["tx"] == source["cowTransaction"] and order["uid"] == source["orderUid"]
    assert order["bought"] == signed.TARGET == int(source["cowWethWei"]) and source["paidPremium"] == PAID
    assert order["owner"].lower() != s["owner"].lower() and order["receiver"].lower() != s["safe"].lower()
    assert set(markets) == {str(signed.BLOCK), str(signed.BLOCK + 1)}
    for height, m in markets.items():
        ref = source["states"][height]
        assert m["hash"] == ref["hash"] and not ref["capHit"]
        assert (m["strike"], m["claim"]) == (ref["grossStrike"], ref["claim"])
        rows = m["rows"]
        assert set(rows) == {"ordinary", "holder", "fullDay"}
        for name, offer in rows.items():
            has_right = name != "ordinary"
            assert offer["inventory"] == (int(ref["deliverableForOrder"]) if has_right else 0)
            target = (
                BUDGET - (m["strike"] - m["claim"] if has_right else 0) - (PAID if name == "fullDay" else 0)
            )
            assert offer["input"] == target and set(offer["outputs"]) == set(VENUES)
            assert all(isinstance(q, int) and q > 0 for q in offer["outputs"].values())
            assert offer["winner"] == max(VENUES, key=offer["outputs"].get)
            assert offer["total"] == offer["inventory"] + max(offer["outputs"].values()) >= MINIMUM
    who, hook, owner = s["safe"], s["hook"], s["owner"]
    p = markets[str(signed.BLOCK)]
    assert s["chainId"] == 31337 and s["anchors"]["close"]["hash"] == p["hash"] == signed.BLOCK_HASH
    assert (
        s["anchors"]["bid"]["hash"] == source["bidHash"]
        and order["blockHash"] == markets[str(signed.BLOCK + 1)]["hash"]
    )
    assert s["pool"].lower() == source["states"][str(signed.BLOCK)]["pools"]["v3-100"].lower()
    tests = s["cases"]
    assert set(tests) == {"ordinary", "fullDay", "holder", "higherMin", "extraInput"}

    def outer(tx):
        out, receipt = f.verify_envelope(tx), tx["receipt"]
        assert tx["hash"] == receipt["transactionHash"] and tx["blockHash"] == receipt["blockHash"]
        assert int(receipt["blockNumber"], 16) == tx["block"] and int(receipt["gasUsed"], 16) == tx["gasUsed"]
        assert (
            int(receipt["status"], 16) == tx["status"]
            and int(receipt["effectiveGasPrice"], 16) == f.GAS_PRICE
        )
        assert out["signer"].lower() == receipt["from"].lower() and out["to"].lower() == receipt["to"].lower()
        return out

    def authorize(evm, item, to, data, operation):
        tx, auth = item["tx"], item["auth"]
        out = outer(tx)
        assert out["to"].lower() == who.lower() and out["signer"].lower() == owner.lower()
        assert auth["nonce"] == item["before"]["nonce"]
        recover_signed_call(evm, who, owner, auth, to, data, operation, out["input"])
        if tx["status"]:
            topic = d.cast("keccak", "ExecutionSuccess(bytes32,uint256)")
            assert any(
                log["address"].lower() == who.lower() and log["topics"] == [topic, auth["innerHash"]]
                for log in tx["receipt"]["logs"]
            )

    funding = s["cashTopup"]
    top = outer(funding)
    assert funding["status"] == 1 and top["to"].lower() == f.USDC.lower()
    assert (
        top["input"] == d.calldata("transfer(address,uint256)", who, PAID)
        and signed.moves(funding, f.USDC, who) == PAID
    )
    assert funding["parentHash"] == s["bid"]["tx"]["blockHash"]
    bid = s["bid"]
    with d.fresh_node() as evm:
        authorize(evm, bid, hook, d.calldata(signed.BID, 1, 10_000_000, who), 0)
        assert bid["tx"]["status"] == 1 and signed.moves(bid["tx"], f.USDC, who) == -PAID
        assert bid["tx"]["timestamp"] == s["epoch"] + 7151
        assert bid["before"]["right"] == 0 and bid["after"]["right"] == 1
        assert bid["before"]["wallet"] == [0, BUDGET] and bid["after"]["wallet"] == [0, BUDGET - PAID]
        for label, item in tests.items():
            legs = calls(p, label, who, hook, item["deadline"])
            direct = len(legs) == 1
            to, data = legs[0] if direct else (MULTI, signed.packed(legs))
            authorize(evm, item, to, data, 0 if direct else 1)
            tx, before, after = item["tx"], item["before"], item["after"]
            assert (
                tx["timestamp"] == s["epoch"] + s["anchors"]["close"]["timestamp"] % 86400 < item["deadline"]
            )
            assert before["nonce"] == bid["before"]["nonce"] + (not direct)
            assert before["right"] == (not direct)
            if label in ("extraInput", "higherMin"):
                assert tx["status"] == 0 and tx["receipt"]["logs"] == [] and before == after
                assert (
                    before == tests["fullDay"]["before"]
                    and tx["parentHash"] == tests["fullDay"]["tx"]["parentHash"]
                )
                physical = item["completedExercise"]
                assert physical["from"].lower() == who.lower() and physical["to"].lower() == hook.lower()
                assert physical["input"] == legs[0][1]
                contract, error = (
                    (f.USDC, d.calldata("Error(string)", "ERC20: transfer amount exceeds balance"))
                    if label == "extraInput"
                    else (ROUTER, d.calldata("V3TooLittleReceived()"))
                )
                assert any(
                    t["to"].lower() == contract.lower() and t["output"] == error for t in item["errors"]
                )
                continue
            offer = p["rows"][label]
            cash = BUDGET - (PAID if label == "fullDay" else 0)
            out = offer["total"]
            assert before["wallet"] == [0, cash] and after["wallet"] == [out, 0]
            assert [signed.moves(tx, t, who) for t in (f.WETH, f.USDC)] == [out, -cash]
            assert after["right"] == 0 and after["nonce"] == before["nonce"] + 1 and tx["status"] == 1
            (swap,) = [
                l
                for l in tx["receipt"]["logs"]
                if l["address"].lower() == s["pool"].lower()
                and l["topics"][0]
                == d.cast("keccak", "Swap(address,address,int256,int256,uint160,uint128,int24)")
            ]
            amount0, amount1, *_ = d.words(swap["data"])
            assert amount0 == offer["input"] and amount1 - 2**256 == offer["inventory"] - out
            if not direct:
                (exercise,) = [
                    l
                    for l in tx["receipt"]["logs"]
                    if l["address"].lower() == hook.lower()
                    and l["topics"]
                    == [
                        d.cast("keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)"),
                        signed.topic(1),
                        signed.topic(who),
                    ]
                ]
                assert d.words(exercise["data"]) == [
                    offer["inventory"],
                    p["strike"],
                    p["claim"],
                    s["anchors"]["close"]["slot0"][0],
                ]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--mine", type=Path, help="Capture archive quotes and write private-fork receipts")
    group.add_argument(
        "--verify", type=Path, help="Verify the captured balances, events and signatures offline"
    )
    parser.add_argument(
        "--cache", type=Path, help="Directory for historical RPC quotes (required for --mine)"
    )
    parser.add_argument("--expected-minimum", type=int, help="require the same minimum BASE as the independently verified public order")
    args = parser.parse_args()
    if args.expected_minimum is not None and args.expected_minimum != MINIMUM:
        parser.error("The minimum WETH bound into these private routes differs from the public order")
    source = json.loads((HERE / "market.json").read_text())
    if args.mine:
        if not args.cache:
            parser.error("--mine requires --cache")
        markets = quotes(args.cache, source)
        sample = dict(markets=markets, signed=mine(markets))
    else:
        sample = json.loads(gzip.decompress(args.verify.read_bytes()))
    verify(sample, source)
    if args.mine:
        args.mine.write_bytes(gzip.compress(json.dumps(sample, separators=(",", ":")).encode(), mtime=0))
    for h, m in sample["markets"].items():
        print(h, {k: (v["winner"], str(v["total"])) for k, v in m["rows"].items()})
