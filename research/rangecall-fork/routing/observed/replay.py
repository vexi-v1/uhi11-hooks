"""Replay the fixed real leg on five sibling routes using a disposable Universal Router user."""

import argparse
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FORK = HERE.parents[1]
sys.path.insert(0, str(FORK / "v3"))
spec = importlib.util.spec_from_file_location("v3_routing", FORK / "v3/replay.py")
v3 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v3)
from joint.study import signed
from safe_batch import PERMIT2, ROUTER

f, d = v3.f, v3.f.demo
HEIGHT = 26_417_508
PARENT = "0x13ef18dc4ca3fcff3f99a96ee4ef3783d94da5c1bedb011f2455e42e29a13526"
WETH_IN = 35_993_483_884_664_933
USDC_OUT = 65_131_346
LO, HI = 200840, 201330
LOT = 10**18 * d.Q96 // (f.sqrt_even_tick(HI) - f.sqrt_even_tick(LO))
V4SWAP = d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
V3SWAP = d.cast("keccak", "Swap(address,address,int256,int256,uint160,uint128,int24)")
TRANSFER = d.cast("keccak", "Transfer(address,address,uint256)")


def route_calldata(venue, key, trader, mode, quote, deadline):
    exact_in = mode == "exactInput"

    def enc(types, *args):
        return d.cast("abi-encode", "x(" + types + ")", *args)

    if venue.startswith("v3."):
        fee = int(venue.split(".")[1])
        a, b = (f.WETH, f.USDC) if exact_in else (f.USDC, f.WETH)
        path = a.lower() + f"{fee:06x}" + b[2:].lower()
        payload = enc(
            "address,uint256,uint256,bytes,bool",
            trader,
            WETH_IN if exact_in else USDC_OUT,
            quote,
            path,
            "true",
        )
        return d.calldata(
            "execute(bytes,bytes[],uint256)", "0x00" if exact_in else "0x01", f"[{payload}]", deadline
        )
    qty = WETH_IN if exact_in else USDC_OUT
    swap = enc(f"({d.KEY},bool,uint128,uint128,bytes)", f"({key},false,{qty},{quote},0x)")
    settle = enc("address,uint256", f.WETH, WETH_IN if exact_in else quote)
    take = enc("address,uint256", f.USDC, quote if exact_in else USDC_OUT)
    plan = enc("bytes,bytes[]", "0x060c0f" if exact_in else "0x080c0f", f"[{swap},{settle},{take}]")
    return d.calldata("execute(bytes,bytes[],uint256)", "0x10", f"[{plan}]", deadline)


class Study(v3.VenueStudy):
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
        assert trader not in n.actors and wallet(trader) == [0, 0]
        n.actors.append(trader)

        def rec(label):
            return signed(f, n, label, n.rpc("eth_getTransactionReceipt", n.receipts[label]["hash"]))

        safe.execute(
            "observed.bid", hook, d.calldata("bid(uint256,uint256,address)", 1, 10 * 10**6, safe.address)
        )
        premium = 2000 * 10**6 - wallet(safe.address)[1]
        assert premium == 3_760_085 and safe.read(
            hook, "balanceOf(address,uint256)", safe.address, 1
        ) == [1]
        n.invoke("observed.fund", admin, f.WETH, "transfer(address,uint256)", trader, 2 * WETH_IN)
        n.invoke("observed.approve", trader, f.WETH, "approve(address,uint256)", PERMIT2, 2 * WETH_IN)
        n.invoke(
            "observed.permit",
            trader,
            PERMIT2,
            "approve(address,address,uint160,uint48)",
            f.WETH,
            ROUTER,
            2 * WETH_IN,
            n.timestamp + 86400,
        )
        n.invoke(
            "observed.v3AnchorAllowance",
            admin,
            f.USDC,
            "approve(address,uint256)",
            f.V3_ROUTER,
            2_134 * 10**6,
        )
        movement = close_twins("observedParent")
        keys = {"hook": plain.replace(d.ZERO, hook), "plain": plain, "v4.historical": f.key(10, d.ZERO)}

        def state(k):
            pool = f.pool_id(k)
            return {
                "slot": safe.read(f.STATE, "getSlot0(bytes32)", pool),
                "activeLiquidity": safe.read(f.STATE, "getLiquidity(bytes32)", pool)[0],
            }

        def inside(k):
            return safe.read(f.STATE, "getFeeGrowthInside(bytes32,int24,int24)", f.pool_id(k), LO, HI)

        pool_before = {name: state(k) for name, k in keys.items()}
        assert pool_before["plain"] == pool_before["hook"]
        assert all(r["slot"][0] == anchors["close"]["slot0"][0] for r in pool_before.values())
        assert safe.read(hook, "phase(uint256)", 1) == [4]
        pools = {}
        offers = {}
        fills = {}
        for fee in v3.TIERS:
            raw = safe.read(v3.FACTORY, "getPool(address,address,uint24)", f.USDC, f.WETH, fee)[0]
            pools["v3." + str(fee)] = f"0x{raw:040x}"

        def settle(label):
            n.timestamp = epoch + 86400
            n.invoke(label + ".close", admin, hook, "close(uint256)", 1)
            words = safe.read(hook, "receipt(uint256)", 1)
            before = wallet(writer)
            n.invoke(label + ".redeem", writer, hook, "redeem(uint256)", 1)
            return {
                "receipt": words,
                "before": before,
                "after": wallet(writer),
                "close": rec(label + ".close"),
                "redeem": rec(label + ".redeem"),
            }

        start = n.timestamp
        parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
        snap = n.rpc("evm_snapshot")
        settlement = {"withoutOrder": settle("expiry.noTrade")}
        assert n.rpc("evm_revert", snap)
        n.timestamp = start
        for mode, qty in (("exactInput", WETH_IN), ("exactOutput", USDC_OUT)):
            method = "quoteExactInputSingle" if mode == "exactInput" else "quoteExactOutputSingle"
            quotes = {
                v: safe.read(
                    f.QUOTER, f"{method}(({d.KEY},bool,uint128,bytes))", f"({k},false,{qty},0x)"
                )[0]
                for v, k in keys.items()
            }
            for v in pools:
                fee = int(v.split(".")[1])
                quotes[v] = safe.read(
                    v3.QUOTER,
                    f"{method}((address,address,uint256,uint24,uint160))",
                    f"({f.WETH},{f.USDC},{qty},{fee},0)",
                )[0]
            offers[mode] = quotes
            fills[mode] = {}
            for venue in ("hook", "plain", "background", "v4.historical", *pools, "intrablk.100"):
                snap = n.rpc("evm_snapshot")
                label = "observed." + mode + "." + venue
                key = keys.get("plain" if venue == "background" else venue)
                removed = None
                if venue == "background":
                    withdraw_plain(label + ".withdraw")
                    removed = rec(label + ".withdraw")
                    price = safe.read(
                        f.QUOTER, f"{method}(({d.KEY},bool,uint128,bytes))", f"({key},false,{qty},0x)"
                    )[0]
                    offers[mode]["background"] = price
                elif venue == "intrablk.100":
                    # Replay the only v3-100 pool mutation before the selected v4 leg.
                    addr = pools["v3.100"]
                    end_sqrt = 1_862_258_187_813_355_889_303_941_645_809_050
                    n.invoke(
                        label + ".align",
                        admin,
                        f.V3_ROUTER,
                        "exactInputSingle((address,address,uint24,address,uint256,uint256,uint160))",
                        f"({f.USDC},{f.WETH},100,{admin},2133144217,1178616951831720053,{end_sqrt})",
                    )
                    align = rec(label + ".align")
                    (log,) = [
                        l
                        for l in align["receipt"]["logs"]
                        if l["address"].lower() == addr.lower() and l["topics"][0] == V3SWAP
                    ]
                    assert d.words(log["data"])[:3] == [
                        2133144216,
                        2**256 - 1178616951831720053,
                        end_sqrt,
                    ]
                    price = safe.read(
                        v3.QUOTER,
                        f"{method}((address,address,uint256,uint24,uint160))",
                        f"({f.WETH},{f.USDC},{qty},100,0)",
                    )[0]
                else:
                    price = quotes[venue]
                n.timestamp = start + 1
                assert (
                    wallet(trader) == [2 * WETH_IN, 0]
                    and n.rpc("eth_getTransactionCount", trader, "latest") == "0x2"
                )
                native = int(n.rpc("eth_getBalance", trader, "latest"), 16)
                prior = inside(key) if venue in ("hook", "plain") else None
                calldata = route_calldata(
                    "v3.100" if venue == "intrablk.100" else venue, key, trader, mode, price, start + 120
                )
                n.mine(label, trader, ROUTER, calldata)
                item = rec(label)
                assert (
                    native - int(n.rpc("eth_getBalance", trader, "latest"), 16)
                    == item["gasUsed"] * f.GAS_PRICE
                )
                spent = WETH_IN if mode == "exactInput" else price
                received = price if mode == "exactInput" else USDC_OUT
                assert wallet(trader) == [2 * WETH_IN - spent, received]
                after = inside(key) if prior else None
                fills[mode][venue] = {
                    "paidWETH": spent,
                    "receivedUSDC": received,
                    "signed": item,
                    "plainWithdrawal": removed,
                    "v3Alignment": align if venue == "intrablk.100" else None,
                    "feeGrowthBefore": prior,
                    "feeGrowthAfter": after,
                    "phaseAfter": safe.read(hook, "phase(uint256)", 1)[0],
                }
                if mode == "exactInput" and venue == "hook":
                    settlement["withOrder"] = settle("expiry.withTrade")
                assert n.rpc("evm_revert", snap)
                n.timestamp = start
                assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent
        return {
            "sourceParent": anchors["close"],
            "localParent": parent,
            "localDeadline": start + 120,
            "trader": trader,
            "hook": hook,
            "writer": writer,
            "seriesPremiumUSDC": premium,
            "keys": keys,
            "pubV3Pools": pools,
            "poolBefore": pool_before,
            "localPathMovement": movement,
            "lotLiquidity": LOT,
            "bid": rec("observed.bid"),
            "bidAuthorization": safe.envelopes["observed.bid"],
            "seriesOpen": rec("series.open"),
            "expirySettlement": settlement,
            "setup": {
                k: rec(k)
                for k in (
                    "seed.hook",
                    "seed.plain",
                    "writer.deposit",
                    "plain.deposit",
                    "path.observedParent.hook",
                    "path.observedParent.plain",
                )
            },
            "quotes": offers,
            "fills": fills,
        }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mine", type=Path, required=True)
    args = ap.parse_args()
    rows = json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())["daily"]
    row = next(r["call"]["119"] for r in rows if r["floor"]["day"] == "2026-11-15").copy()
    row["closeBlock"] = HEIGHT
    s = Study(None, "original")
    with f.fork(HEIGHT) as n:
        # Only the private execution fee is normalized; canonical token/pool state stays pinned.
        n.rpc("anvil_setNextBlockBaseFeePerGas", "0x0")
        out = f.run(n, row, safe_batch=True, study=s, fund_setup=s.seed, expected_fork_hash=PARENT)
    with args.mine.open("x") as target:
        json.dump(out, target, indent=2)
        target.write("\n")


if __name__ == "__main__":
    main()
