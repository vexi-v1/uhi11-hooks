"""Sign four spot orders against three independent private fork states."""

import argparse
import importlib.util
import json
import sys
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).resolve().parent
FORK = HERE.parent
sys.path.insert(0, str(FORK))
spec = importlib.util.spec_from_file_location("routing_fork", FORK / "run.py")
f = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = f
spec.loader.exec_module(f)
from joint.study import signed

d = f.demo
SIZES = (66_365_203_809_953_541, 750_000_000_000_000_000, 3 * 10**18, 10 * 10**18)
ROUTES = ("hooked", "primary", "background")
SWAP = d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
CAP = d.cast("keccak", "KnockedOut(uint256,uint256,uint160)")
MODIFY = d.cast("keccak", "ModifyLiquidity(bytes32,address,int24,int24,int256,bytes32)")
TRANSFER = d.cast("keccak", "Transfer(address,address,uint256)")
LIMIT = 4295128740


def args_for(pool, quantity):
    return pool, f"(true,{quantity},{LIMIT})", "(false,false)", "0x"


class RoutingStudy:
    reserve_bps = 20

    @staticmethod
    def measure_spot_approval(safe, deadline):
        pass  # This research trader authorizes its own core router.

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
        n = safe.n
        admin = n.actors[0]
        trader = n.rpc("eth_accounts")[4]
        assert trader not in n.actors and trader != safe.address and wallet(trader) == [0, 0]
        n.actors.append(trader)  # Already unlocked by this private Anvil.
        router = n.rpc("eth_getTransactionReceipt", n.receipts["deploy.PoolSwapTest"]["hash"])[
            "contractAddress"
        ]
        managed = plain.replace(d.ZERO, hook)
        assert managed != plain
        safe_before = wallet(safe.address)
        sale = signed(
            f,
            n,
            "safe.bid",
            safe.execute(
                "safe.bid", hook, d.calldata("bid(uint256,uint256,address)", 1, 10_000_000, safe.address)
            ),
        )
        premium = safe_before[1] - wallet(safe.address)[1]
        assert (
            premium == 3_760_085
            and safe.read(hook, "balanceOf(address,uint256)", safe.address, 1)[0] == 1
        )
        n.invoke("routing.fund", admin, f.USDC, "transfer(address,uint256)", trader, 50_000 * 10**6)
        n.invoke("routing.approve", trader, f.USDC, "approve(address,uint256)", router, d.MAX)
        close_twins("routing.close")
        phase = lambda: safe.read(hook, "phase(uint256)", 1)[0]

        def state(pool):
            id_ = f.pool_id(pool)
            return {
                "slot": safe.read(f.STATE, "getSlot0(bytes32)", id_),
                "depth": safe.read(f.STATE, "getLiquidity(bytes32)", id_)[0],
            }

        before = state(managed)
        assert (
            before == state(plain) and before["slot"][0] == anchors["close"]["slot0"][0] and phase() == 4
        )
        stamp = n.timestamp
        common = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
        starting_wallet = wallet(trader)
        starting_nonce = n.rpc("eth_getTransactionCount", trader, "latest")
        rows = []
        for quantity in SIZES:
            for route in ROUTES:
                snapshot = n.rpc("evm_snapshot")
                pool = managed if route == "hooked" else plain
                exit_receipt = None
                if route == "background":
                    exit_receipt = signed(f, n, "routing.withdraw", withdraw_plain("routing.withdraw"))
                before_trade = state(pool)
                assert before_trade["slot"] == before["slot"] and phase() == 4
                assert (before_trade["depth"] < before["depth"]) == (route == "background")
                assert (
                    wallet(trader) == starting_wallet
                    and n.rpc("eth_getTransactionCount", trader, "latest") == starting_nonce
                )
                n.timestamp = stamp + 1  # All spot receipts are mined at common time + 2.
                official, internal = quote(pool, quantity)
                gas_wallet = int(n.rpc("eth_getBalance", trader, "latest"), 16)
                label = f"routing.{quantity}.{route}"
                receipt = n.invoke(label, trader, router, d.SWAP, *args_for(pool, quantity))
                item = signed(f, n, label, receipt)
                after = wallet(trader)
                native = gas_wallet - int(n.rpc("eth_getBalance", trader, "latest"), 16)
                rows.append(
                    {
                        "route": route,
                        "quantity": quantity,
                        "pool": pool,
                        "before": before_trade,
                        "after": state(pool),
                        "quoterUSDC6": official,
                        "quoterInternalGas": internal,
                        "walletBefore": starting_wallet,
                        "walletAfter": after,
                        "paidNativeWei": native,
                        "phaseAfter": phase(),
                        "tx": item,
                        "withdrawal": exit_receipt,
                    }
                )
                assert n.rpc("evm_revert", snapshot)
                n.timestamp = stamp
                assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == common
        return {
            "chainId": 31337,
            "anchor": anchors["close"],
            "commonParent": common,
            "executionTime": stamp + 2,
            "trader": trader,
            "router": router,
            "hook": hook,
            "safe": safe.address,
            "sale": sale,
            "premiumUSDC6": premium,
            "phaseBefore": 4,
            "near": 201330,
            "far": 200840,
            "rows": rows,
        }


def verify(sample):
    assert sample["chainId"] == 31337 and sample["anchor"]["hash"] == f.CLOSE_HASH
    seen = set()
    trader = sample["trader"].lower()
    trader_topic = f"0x{int(trader, 16):064x}"
    sale = sample["sale"]
    assert f.verify_envelope(sale)["to"].lower() == sample["safe"].lower()
    assert (
        sample["phaseBefore"] == 4
        and trader != sale["signer"].lower()
        and trader != sample["safe"].lower()
    )
    safe_topic = f"0x{int(sample['safe'], 16):064x}"
    sold_topic = d.cast("keccak", "Sold(uint256,address,address,uint256,uint256,uint256)")
    expected_topics = [sold_topic, f"0x{1:064x}", safe_topic, safe_topic]
    (sold,) = [
        l
        for l in sale["receipt"]["logs"]
        if l["address"].lower() == sample["hook"].lower() and l["topics"] == expected_topics
    ]
    assert d.words(sold["data"])[0] == sample["premiumUSDC6"] and sale["receipt"]["status"] == "0x1"
    assert (
        sample["premiumUSDC6"]
        == sum(
            int(l["data"], 16)
            for l in sale["receipt"]["logs"]
            if l["address"].lower() == f.USDC.lower() and l["topics"][:2] == [TRANSFER, safe_topic]
        )
        == 3_760_085
    )
    for row in sample["rows"]:
        qty, route = row["quantity"], row["route"]
        assert (qty, route) not in seen
        seen.add((qty, route))
        tx = row["tx"]
        decoded = f.verify_envelope(tx)
        receipt = tx["receipt"]
        assert decoded["to"].lower() == receipt["to"].lower() == sample["router"].lower()
        assert receipt["from"].lower() == tx["signer"].lower() == trader
        assert (
            receipt["transactionHash"] == tx["hash"]
            and receipt["blockHash"] == tx["blockHash"]
            and receipt["status"] == "0x1"
        )
        assert decoded["input"] == d.calldata(d.SWAP, *args_for(row["pool"], qty))
        assert tx["timestamp"] == sample["executionTime"]
        assert (
            row["paidNativeWei"]
            == int(receipt["effectiveGasPrice"], 16) * int(receipt["gasUsed"], 16)
            == f.GAS_PRICE * tx["gasUsed"]
        )
        pre, post = row["walletBefore"], row["walletAfter"]
        ask = row["quoterUSDC6"]
        assert [post[0] - pre[0], pre[1] - post[1]] == [qty, ask]
        logs = receipt["logs"]
        for token, amt in ((f.USDC, -ask), (f.WETH, qty)):
            transfers = [
                l for l in logs if l["address"].lower() == token.lower() and l["topics"][0] == TRANSFER
            ]
            assert (
                sum(
                    int(l["data"], 16)
                    * ((l["topics"][2] == trader_topic) - (l["topics"][1] == trader_topic))
                    for l in transfers
                )
                == amt
            )
        poolid = f.pool_id(row["pool"])
        (swap,) = [
            l for l in logs if l["address"].lower() == f.MANAGER and l["topics"][:2] == [SWAP, poolid]
        ]
        words = d.words(swap["data"])
        assert words[:2] == [2**256 - ask, qty] and words[2] == row["after"]["slot"][0]
        caps = [
            l for l in logs if l["address"].lower() == sample["hook"].lower() and l["topics"][0] == CAP
        ]
        assert row["phaseAfter"] in (4, 7)
        assert len(caps) == int(route == "hooked" and row["after"]["slot"][1] < sample["far"])
        assert (row["phaseAfter"] == 7) == bool(caps)
        if caps:
            assert caps[0]["topics"][1] == f"0x{1:064x}" and d.words(caps[0]["data"]) == [
                44_798_287,
                words[2],
            ]
        if route == "background":
            withdrawal = row["withdrawal"]
            owner = f.verify_envelope(withdrawal)["signer"].lower()
            assert owner != trader
            (change,) = [
                l
                for l in withdrawal["receipt"]["logs"]
                if l["address"].lower() == f.MANAGER and l["topics"][:2] == [MODIFY, poolid]
            ]
            low, high, delta, _ = d.words(change["data"])
            assert low == sample["far"] and high == sample["near"]
            primary = next(x for x in sample["rows"] if x["quantity"] == qty and x["route"] == "primary")
            assert delta - 2**256 == row["before"]["depth"] - primary["before"]["depth"]
            assert (
                withdrawal["parentHash"] == sample["commonParent"]
                and withdrawal["blockHash"] == tx["parentHash"]
            )
        else:
            assert tx["parentHash"] == sample["commonParent"]
    assert seen == {(q, r) for q in SIZES for r in ROUTES}
    for q in SIZES:
        hooked, primary, bg = [
            next(x for x in sample["rows"] if x["route"] == r and x["quantity"] == q) for r in ROUTES
        ]
        assert (
            primary["tx"]["rawSigned"] == bg["tx"]["rawSigned"]
            and primary["tx"]["blockHash"] != bg["tx"]["blockHash"]
        )
        assert hooked["before"] == primary["before"] and hooked["quoterUSDC6"] == primary["quoterUSDC6"]
        assert (
            bg["before"]["slot"] == primary["before"]["slot"]
            and bg["before"]["depth"] < primary["before"]["depth"]
        )


def report(sample):
    price = D(10**12) * (D(2**96) / sample["anchor"]["slot0"][0]) ** 2
    fees = json.loads((FORK / "fees/results.json").read_text())["blocks"]["close"]
    assert fees["hash"] == sample["anchor"]["hash"]
    p50 = D(fees["baseFeeWei"] + fees["effectivePriorityWei"][1]) / 10**9
    for q in SIZES:
        routes = {x["route"]: x for x in sample["rows"] if x["quantity"] == q}
        h = routes["hooked"]
        for r in ROUTES[1:]:
            ref = routes[r]
            gain = D(ref["quoterUSDC6"] - h["quoterUSDC6"]) / 10**6
            gas = h["tx"]["gasUsed"] - ref["tx"]["gasUsed"]
            breakeven = gain * 10**9 / price / gas if gas > 0 else None
            fee = D(gas) * price / 10**9
            break_text = f"{breakeven:.6f}" if breakeven is not None else "no positive gas surcharge"
            print(
                f"{D(q) / 10**18}\t{r}\thooked {D(h['quoterUSDC6']) / 10**6:.6f}\tquote gain {gain:+.6f}\tgas +{gas}"
                f"\t1gwei {gain - fee:+.6f}\tp50 {gain - fee * p50:+.6f}\tbreak-even {break_text}\tphase {h['phaseAfter']}"
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--verify", type=Path)
    p.add_argument("--save", type=Path)
    args = p.parse_args()
    if args.verify:
        sample = json.loads(args.verify.read_text())
    else:
        data = json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())
        row = next(x["call"]["119"] for x in data["daily"] if x["call"]["119"]["date"] == "2026-11-15")
        assert row["closeBlock"] == 26423850
        with f.fork(row["closeBlock"]) as node:
            sample = f.run(node, row, safe_batch=True, study=RoutingStudy())
    verify(sample)
    if args.save:
        with args.save.open("x") as out:
            json.dump(sample, out, separators=(",", ":"))
            out.write("\n")
    report(sample)
