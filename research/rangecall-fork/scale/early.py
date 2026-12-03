"""Verify signed ordinary WETH purchases at the two fixed finalist Ethereum states."""

import argparse
import json
from pathlib import Path

import budget
import spot
from safe_batch import PERMIT2, ROUTER, SafeHolder
from safe_order_proof import event, recover_signed_call, topic

F, D, V3 = spot.F, spot.F.demo, spot.C["V3"]
CASH = 20_000 * 10**6


def swap_call(safe, quantity, cost, fee, deadline, *, exact_input):
    if exact_input:
        path = F.USDC.lower() + f"{fee:06x}" + F.WETH[2:].lower()
        encoded = D.cast(
            "abi-encode", "x(address,uint256,uint256,bytes,bool)", safe, cost, quantity, path, "true"
        )
        return D.calldata("execute(bytes,bytes[],uint256)", "0x00", f"[{encoded}]", deadline)
    path = F.WETH.lower() + f"{fee:06x}" + F.USDC[2:].lower()
    encoded = D.cast(
        "abi-encode", "x(address,uint256,uint256,bytes,bool)", safe, quantity, cost, path, "true"
    )
    return D.calldata("execute(bytes,bytes[],uint256)", "0x01", f"[{encoded}]", deadline)


def replay(anchor, quantity, cost, venue, *, exact_input):
    assert venue in ("v3-100", "v3-500") and 0 < cost < CASH and quantity > 0
    fee = int(venue.split("-")[1])
    pool = pool_address(fee)
    with F.fork(anchor["block"]) as n:
        head = n.rpc("eth_getBlockByNumber", "latest", False)
        assert head["hash"] == anchor["hash"] and n.rpc("eth_chainId") == "0x7a69"
        n.timestamp = int(head["timestamp"], 16)
        assert n.timestamp == anchor["timestamp"]
        admin, _, owner, _ = n.actors

        def read(to, sig, *args):
            return D.words(n.call(owner, to, sig, *args))

        def state():
            return [read(pool, "slot0()"), read(pool, "liquidity()")]

        pristine = state()
        n.mine("fund.wrap", admin, F.WETH, D.calldata("deposit()"), 100 * 10**18)
        setup = V3["VenueStudy"](None, "original")

        def approve_funding(label, actor, token, spender):
            n.invoke("fund.approve", actor, token, "approve(address,uint256)", spender, 100 * 10**18)

        setup.seed(n, admin, approve_funding)
        safe = SafeHolder(F, n, owner, read, reference_block=anchor["block"])
        n.invoke("safe.funding", admin, F.USDC, "transfer(address,uint256)", safe.address, CASH)
        expiry = n.timestamp + 86400
        safe.batch(
            "early.approve",
            [
                (F.USDC, D.calldata("approve(address,uint256)", PERMIT2, CASH)),
                (
                    PERMIT2,
                    D.calldata("approve(address,address,uint160,uint48)", F.USDC, ROUTER, CASH, expiry),
                ),
            ],
        )
        assert read(F.USDC, "allowance(address,address)", safe.address, PERMIT2) == [CASH]
        assert read(PERMIT2, "allowance(address,address,address)", safe.address, F.USDC, ROUTER)[:2] == [
            CASH,
            expiry,
        ]
        assert state() == pristine and read(
            V3["FACTORY"], "getPool(address,address,uint24)", F.USDC, F.WETH, fee
        ) == [int(pool, 16)]
        method = "quoteExactInputSingle" if exact_input else "quoteExactOutputSingle"
        amount = cost if exact_input else quantity
        local = read(
            V3["QUOTER"],
            f"{method}((address,address,uint256,uint24,uint160))",
            f"({F.USDC},{F.WETH},{amount},{fee},0)",
        )
        assert local[0] == (quantity if exact_input else cost)

        def wallet():
            return [read(token, "balanceOf(address)", safe.address)[0] for token in (F.WETH, F.USDC)]

        before = wallet()
        owner_wei = int(n.rpc("eth_getBalance", owner, "latest"), 16)
        deadline = anchor["timestamp"] + 120
        safe.execute(
            "early.swap",
            ROUTER,
            swap_call(safe.address, quantity, cost, fee, deadline, exact_input=exact_input),
        )
        after = wallet()
        gas = n.receipts["early.swap"]["gasUsed"]
        assert (
            state()[0][0] == local[1]
            and int(n.rpc("eth_getBalance", owner, "latest"), 16) == owner_wei - gas * F.GAS_PRICE
        )
        assert before == [0, CASH] and after == [quantity, CASH - cost]
        sample = {
            "chainId": 31337,
            "anchor": {k: anchor[k] for k in ("block", "hash", "timestamp")},
            "canonicalPool": pool,
            "safe": safe.address,
            "owner": owner,
            "before": before,
            "after": after,
            "beforeSlot0": pristine[0],
            "afterSlot0": state()[0],
            "deadline": deadline,
            "maxUSDC6": cost,
            "v2Funding": setup.funding,
            "setupGas": {k: r["gasUsed"] for k, r in n.receipts.items() if k != "early.swap"},
            "signed": n.receipts["early.swap"],
            "authorization": safe.envelopes["early.swap"],
        }
    return sample


def pool_address(fee):
    return spot.C["read"](spot.RESEARCH / "rangecall-fork/v3/quotes.json")["tiers"][str(fee)]["address"]


def verify(s, anchor, quantity, cost, venue, *, exact_input):
    assert s["chainId"] == 31337 and s["anchor"] == {
        k: anchor[k] for k in ("block", "hash", "timestamp")
    }
    fee = int(venue.split("-")[1])
    fee_pool = pool_address(fee)
    assert cost == s["maxUSDC6"] and s["canonicalPool"].lower() == fee_pool.lower()
    assert s["before"] == [0, CASH] and s["after"] == [quantity, CASH - cost]
    assert s["afterSlot0"][0] < s["beforeSlot0"][0]
    item, safe, auth = s["signed"], s["safe"], s["authorization"]
    tx, receipt = F.verify_envelope(item), item["receipt"]
    assert tx["to"].lower() == safe.lower() and tx["signer"].lower() == s["owner"].lower()
    assert receipt["transactionHash"] == tx["hash"] and int(receipt["status"], 16) == 1
    assert receipt["blockHash"] == item["blockHash"] and int(receipt["gasUsed"], 16) == item["gasUsed"]
    assert int(receipt["effectiveGasPrice"], 16) == int(tx["gasPrice"], 16) == F.GAS_PRICE
    assert s["anchor"]["timestamp"] < item["timestamp"] < s["deadline"] and auth["nonce"] == 1
    call = swap_call(safe, quantity, cost, fee, s["deadline"], exact_input=exact_input)
    with D.fresh_node() as evm:
        recover_signed_call(evm, safe, s["owner"], auth, ROUTER, call, 0, tx["input"])
    logs = receipt["logs"]
    event(logs, safe, D.cast("keccak", "ExecutionSuccess(bytes32,uint256)"), auth["innerHash"])
    transfer = D.cast("keccak", "Transfer(address,address,uint256)")
    assert D.words(event(logs, F.WETH, transfer, topic(fee_pool), topic(safe))["data"]) == [quantity]
    assert D.words(event(logs, F.USDC, transfer, topic(safe), topic(fee_pool))["data"]) == [cost]
    swap = event(
        logs,
        fee_pool,
        D.cast("keccak", "Swap(address,address,int256,int256,uint160,uint128,int24)"),
        topic(ROUTER),
        topic(safe),
    )
    assert D.words(swap["data"])[:3] == [cost, 2**256 - quantity, s["afterSlot0"][0]]
    return {
        "paidUSDC6": cost,
        "receivedWETH18": quantity,
        "gasUsed": item["gasUsed"],
        "hash": item["hash"],
    }


def budget_plans(floor):
    data = spot.C["read"](spot.HERE / ("floor.json" if floor else "budget.json"))
    budgets = budget.FLOOR if floor else budget.PREMIUMS
    for bps, row in budget.report(data, budgets).items():
        yield (
            bps + ".entry",
            (data["bid"], row["entryWETH18"], row["entryUSDC6"], row["earlyVenue"]),
            True,
        )
        yield (
            bps + ".close",
            (data["close"], row["closingWETH18"], row["closingUSDC6"], row["lateVenue"]),
            False,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--budget",
        action="store_true",
        help="execute or verify the two independently anchored legs per reserve",
    )
    parser.add_argument(
        "--mine", type=Path, help="start a fresh private Anvil per leg and save signed receipts"
    )
    parser.add_argument(
        "--floor",
        action="store_true",
        help="execute or verify ordinary spot using the measured seller floor at entry",
    )
    args = parser.parse_args()
    if args.budget or args.floor:
        samples = (
            {}
            if args.mine
            else spot.C["read"](spot.HERE / ("floor-fills.json" if args.floor else "budget-fills.json"))
        )
        for key, inputs, exact_input in budget_plans(args.floor):
            if args.mine:
                samples[key] = replay(*inputs, exact_input=exact_input)
            print(key, json.dumps(verify(samples[key], *inputs, exact_input=exact_input)), flush=True)
        output = samples
    else:
        quotes = spot.C["read"](spot.HERE / "spot.json")
        cost, venue = spot.report(quotes)["bidDirect"]
        inputs = (quotes["bid"], spot.FULL, cost, venue)
        output = (
            replay(*inputs, exact_input=False) if args.mine else spot.C["read"](spot.HERE / "early.json")
        )
        print(json.dumps(verify(output, *inputs, exact_input=False), indent=2))
    if args.mine:
        with args.mine.open("x") as out:
            json.dump(output, out, indent=2)
            out.write("\n")
