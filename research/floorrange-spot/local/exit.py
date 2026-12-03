"""Sign a plain v4 withdrawal and ordinary WETH sale in the same private-fork block."""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import compare as c

f = c.F
d = f.demo
ORDINARY = "PoolModifyLiquidityTest"
XIN = "exactInputSingle((address,address,uint24,address,uint256,uint256,uint160))"


def order(venue, qty, minimum, to, deadline):
    assert venue == "v3-100"  # All archived exit sales picked this canonical pool.
    return f.V3_ROUTER, d.calldata(XIN, f"({f.WETH},{f.USDC},100,{to},{qty},{minimum},0)")


def same_block(n, owner, calls):
    assert n.rpc("eth_chainId") == "0x7a69" and owner in n.actors
    start = int(n.rpc("eth_getTransactionCount", owner, "latest"), 16)
    n.rpc("evm_setAutomine", False)
    pending = []
    n.timestamp += 1
    try:
        n.rpc("evm_setNextBlockTimestamp", n.timestamp)
        for i, (to, data) in enumerate(calls):
            tx = {
                "from": owner,
                "to": to,
                "data": data,
                "gas": hex(2_000_000),
                "gasPrice": hex(f.GAS_PRICE),
                "nonce": hex(start + i),
            }
            pending.append(n.rpc("eth_sendTransaction", tx))
        n.rpc("evm_mine")
    finally:
        n.rpc("evm_setAutomine", True)
    block = n.rpc("eth_getBlockByNumber", "latest", False)
    assert block["transactions"] == pending
    rows = []
    for idx, h in enumerate(pending):
        receipt = n.rpc("eth_getTransactionReceipt", h)
        assert (
            receipt["blockHash"] == block["hash"]
            and int(receipt["status"], 16) == 1
            and int(receipt["transactionIndex"], 16) == idx
        )
        rows.append(
            {
                "hash": h,
                "signer": owner,
                "chainId": 31337,
                "gasUsed": int(receipt["gasUsed"], 16),
                "rawSigned": n.rpc("eth_getRawTransactionByHash", h),
                "receipt": receipt,
            }
        )
    return rows


def replay(day, row, obs):
    f.GAS_PRICE = row["gas"]["base_wei"] + row["gas"]["median_tip_wei"]
    with f.fork(row["height"]) as n:
        header = n.rpc("eth_getBlockByNumber", "latest", False)
        assert header["hash"] == obs["hash"] and int(header["number"], 16) == row["height"]
        n.timestamp = int(header["timestamp"], 16)
        admin, owner = n.actors[:2]

        def read(addr, sig, *args):
            return d.words(n.call(owner, addr, sig, *args))

        def wallet():
            return [read(asset, "balanceOf(address)", owner)[0] for asset in (f.WETH, f.USDC)]

        def state():
            return [
                read(f.STATE, "getSlot0(bytes32)", f.HISTORICAL_POOL_ID),
                read(f.STATE, "getLiquidity(bytes32)", f.HISTORICAL_POOL_ID)[0],
            ]

        initial = state()
        assert initial[0][0] == row["sqrt"]
        core = f.key(10, d.ZERO)
        modify = n.mine("deploy.modify", admin, None, d.initcode(ORDINARY, "address", f.MANAGER))[
            "contractAddress"
        ]
        vlo, vhi = row["range"]
        slot = lambda amount: d.calldata(d.MODIFY, core, f"({vlo},{vhi},{amount},{d.ZERO_WORD})", "0x")
        n.mine("setup.wrap", admin, f.WETH, d.calldata("deposit()"), 101 * 10**18)
        v3 = c.quoted["V3"]
        fund = v3["VenueStudy"](None, "original")

        def approve(name, who, token, spender):
            n.invoke("setup.v2Approve", who, token, "approve(address,uint256)", spender, 100 * 10**18)

        fund.seed(n, admin, approve)
        n.invoke(
            "setup.weth.modify", owner, f.WETH, "approve(address,uint256)", modify, row["principal"] + 1
        )
        n.invoke("setup.weth.v3", owner, f.WETH, "approve(address,uint256)", f.V3_ROUTER, 10**18)
        assert wallet() == [0, 0] and state() == initial
        snap = n.rpc("evm_snapshot")
        t = n.timestamp
        results = {}
        for name in ("plain.low", "floor.low", "plain.high", "floor.high"):
            kind, bound = name.split(".")
            fees = row["fees"][bound]["plainFees" if kind == "plain" else "coveredFees"]
            cash = fees[0] + (0 if kind == "plain" else row["escrow"])
            weth = fees[1] + (row["principal"] + 1 if kind == "plain" else 0)
            n.invoke("fixture.cash", admin, f.USDC, "transfer(address,uint256)", owner, cash)
            n.invoke("fixture.inventory", admin, f.WETH, "transfer(address,uint256)", owner, weth)
            if kind == "plain":
                receipt = n.mine("fixture.position", owner, modify, slot(row["liq"]))
                position_tx = {
                    "rawSigned": n.rpc("eth_getRawTransactionByHash", receipt["transactionHash"]),
                    "receipt": receipt,
                    "hash": receipt["transactionHash"],
                    "signer": owner,
                    "chainId": 31337,
                }
            else:
                position_tx = None
            assert wallet() == [fees[1], cash] and state() == initial
            quote = obs["orders"][name]
            minimum, venue = c.quoted["best"](quote)
            gas_before = int(n.rpc("eth_getBalance", owner, "latest"), 16)
            calls = [(modify, slot(-row["liq"]))] if kind == "plain" else []
            swap = order(venue, quote["amount"], minimum, owner, n.timestamp + 120)
            sent = same_block(n, owner, calls + [swap])
            assert wallet() == [0, cash + minimum]
            assert (
                gas_before - int(n.rpc("eth_getBalance", owner, "latest"), 16)
                == sum(tx["gasUsed"] for tx in sent) * f.GAS_PRICE
            )
            results[name] = {
                "start": [fees[1], cash],
                "end": wallet(),
                "blockTime": n.timestamp,
                "venue": venue,
                "position": position_tx,
                "transactions": sent,
            }
            assert n.rpc("evm_revert", snap)
            n.timestamp = t
            snap = n.rpc("evm_snapshot")
        return {
            "day": day,
            "anchor": obs["hash"],
            "height": row["height"],
            "canonicalPool": f.HISTORICAL_POOL_ID,
            "owner": owner,
            "modify": modify,
            "liquidity": row["liq"],
            "funding": fund.funding,
            "paths": results,
        }


def verify(sample, row, obs):
    owner = sample["owner"]
    assert (
        sample["anchor"] == obs["hash"]
        and sample["height"] == row["height"]
        and sample["canonicalPool"] == f.HISTORICAL_POOL_ID
    )

    def transfers(receipt):
        out = []
        for asset in (f.WETH, f.USDC):
            value = 0
            for log in receipt["logs"]:
                topics = log["topics"]
                if log["address"].lower() == asset.lower() and topics[0] == d.cast(
                    "keccak", "Transfer(address,address,uint256)"
                ):
                    value += (
                        int(int(topics[2], 16) == int(owner, 16))
                        - int(int(topics[1], 16) == int(owner, 16))
                    ) * int(log["data"], 16)
            out.append(value)
        return out

    lo, hi = row["range"]

    def check_mod(item, liq):
        tx = f.verify_envelope(item)
        assert (
            tx["hash"] == item["receipt"]["transactionHash"]
            and tx["signer"].lower() == owner.lower()
            and item["receipt"]["status"] == "0x1"
        )
        assert tx["to"].lower() == sample["modify"].lower() and tx["input"] == d.calldata(
            d.MODIFY, f.key(10, d.ZERO), f"({lo},{hi},{liq},{d.ZERO_WORD})", "0x"
        )
        (log,) = [
            log
            for log in item["receipt"]["logs"]
            if log["address"].lower() == f.MANAGER
            and log["topics"][:2]
            == [
                d.cast("keccak", "ModifyLiquidity(bytes32,address,int24,int24,int256,bytes32)"),
                f.HISTORICAL_POOL_ID,
            ]
        ]
        assert d.words(log["data"]) == [lo, hi, liq % 2**256, 0]

    assert set(sample["paths"]) == {"plain.low", "plain.high", "floor.low", "floor.high"}
    for name, path in sample["paths"].items():
        kind, bound = name.split(".")
        fees = row["fees"][bound]["plainFees" if kind == "plain" else "coveredFees"]
        qty = c.quantities(row)[name]
        best, venue = c.quoted["best"](obs["orders"][name])
        txs = path["transactions"]
        for i, item in enumerate(txs):
            tx = f.verify_envelope(item)
            receipt = item["receipt"]
            assert (
                tx["signer"].lower() == owner.lower()
                and tx["hash"] == receipt["transactionHash"]
                and receipt["status"] == "0x1"
            )
            assert (
                int(tx["gasPrice"], 16)
                == int(receipt["effectiveGasPrice"], 16)
                == row["gas"]["base_wei"] + row["gas"]["median_tip_wei"]
            )
            assert (
                item["gasUsed"] == int(receipt["gasUsed"], 16)
                and int(receipt["transactionIndex"], 16) == i
            )
        if kind == "plain":
            assert len(txs) == 2 and txs[0]["receipt"]["blockHash"] == txs[1]["receipt"]["blockHash"]
            check_mod(path["position"], row["liq"])
            check_mod(txs[0], -row["liq"])
            assert transfers(path["position"]["receipt"]) == [-row["principal"] - 1, 0]
            assert transfers(txs[0]["receipt"]) == [row["principal"], 0]
        else:
            assert len(txs) == 1 and path["position"] is None
        tx = f.verify_envelope(txs[-1])
        to, data = order(venue, qty, best, owner, path["blockTime"] + 119)
        assert tx["to"].lower() == to.lower() and tx["input"] == data and path["venue"] == venue
        receipt = txs[-1]["receipt"]
        if venue.startswith("v3-"):
            fee = venue.split("-")[1]
            pool = c.read(c.BASE / "rangecall-fork/v3/quotes.json")["tiers"][fee]["address"]
            (log,) = [
                x
                for x in receipt["logs"]
                if x["address"].lower() == pool.lower()
                and x["topics"][0]
                == d.cast("keccak", "Swap(address,address,int256,int256,uint160,uint128,int24)")
            ]
            assert d.words(log["data"])[:2] == [2**256 - best, qty]
        assert transfers(receipt) == [-qty, best]
        cash = fees[0] + (0 if kind == "plain" else row["escrow"])
        assert path["start"] == [fees[1], cash] and path["end"] == [0, cash + best]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mine", type=Path)
    args = parser.parse_args()
    rows = c.inputs()
    quotes = c.read(HERE.parent / "quotes.json")
    samples = {} if args.mine else c.read(HERE / "receipts.json")
    for day, row in rows.items():
        obs = quotes[day]["exit"]
        if args.mine:
            samples[day] = replay(day, row, obs)
        verify(samples[day], row, obs)
        print(day, "reconciled the signed ordinary two-call exit and both fee-only sales", flush=True)
    if args.mine:
        with args.mine.open("x") as out:
            json.dump(samples, out, indent=2)
            out.write("\n")
