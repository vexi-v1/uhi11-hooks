"""Sign same-parent alternatives with a freshly minted test NFT on a disposable private fork."""

import argparse
import gzip
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
R = HERE.parents[1]
sys.path.insert(0, str(R.parent / "tools/rangecall-holder"))
import v3_migration as plan
from compare import rpc_transport

sys.path.insert(0, str(R / "rangecall-fork/v3"))
import replay as v3
from safe_batch import SafeHolder
from safe_plans import read_endpoint

f, d = v3.f, v3.f.demo
TARGET = 750_000_000_000_000_000
MINT = "mint((address,address,uint24,int24,int24,uint256,uint256,uint256,uint256,address,uint256))"
SWAP = "exactInputSingle((address,address,uint24,address,uint256,uint256,uint160))"


def historical():
    mint = next(
        x
        for x in json.loads((HERE.parent / "mints.json").read_text())["eligible"]
        if x["transaction"] == "0xd8e97a241d11899dad881d299b956b584b7eb4c1972e8ea3f2e0ce0eb1e6e890"
    )
    height = mint["block"]
    bh = mint["blockHash"]
    block = f.archive("eth_getBlockByNumber", hex(height), False)
    assert block["hash"] == bh
    pin = {"blockHash": bh, "requireCanonical": True}

    def read(to, sig, *args):
        return d.words(f.archive("eth_call", {"to": to, "data": d.calldata(sig, *args)}, pin))

    pos = plan.position_data(read, 1409991)
    v4 = read(f.STATE, "getSlot0(bytes32)", f.HISTORICAL_POOL_ID)
    lo, hi = pos["ticks"]
    assert pos["liquidity"] == int(mint["units"]) and [lo, hi] == [mint["lower"], mint["upper"]]
    assert pos["v3Tick"] >= hi and v4[1] - hi >= 100 and 480 <= hi - lo <= 960
    return dict(
        height=height,
        hash=bh,
        mintTx=mint["transaction"],
        timestamp=int(block["timestamp"], 16),
        tokenId=1409991,
        owner=f"0x{read(plan.PM, 'ownerOf(uint256)', 1409991)[0]:040x}",
        v4Tick=v4[1],
        v4Sqrt=v4[0],
        v3USDCperETH=str(10**12 * (f.Decimal(plan.Q96) / pos["v3Sqrt"]) ** 2),
        v4USDCperETH=str(10**12 * (f.Decimal(plan.Q96) / v4[0]) ** 2),
        **pos,
    )


def mine(h):
    with f.fork(h["height"]) as n:
        assert (
            n.rpc("eth_chainId") == "0x7a69"
            and n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == h["hash"]
        )
        n.timestamp = h["timestamp"]
        n.rpc("anvil_setNextBlockBaseFeePerGas", "0x0")
        admin, _, owner, _ = n.actors

        def read(to, sig, *args):
            return d.words(n.call(owner, to, sig, *args))

        safe = SafeHolder(f, n, owner, read, reference_block=h["height"])
        who = safe.address
        assert who.lower() != h["owner"]
        lo, hi = h["ticks"]
        units = h["liquidity"]
        liquidity, principal, cap, _mid = plan.opening_lot(lo, hi, TARGET)
        code = d.initcode(
            "RangeCallHook",
            "address,address,address,uint24,int24,uint160,bool,address,uint256",
            f.MANAGER,
            f.USDC,
            f.WETH,
            500,
            10,
            h["v4Sqrt"],
            "false",
            admin,
            10**6,
        )
        mined = d.cast(
            "create2",
            "--no-random",
            "--threads",
            1,
            "--deployer",
            d.FACTORY,
            "--ends-with",
            "2040",
            "--init-code-hash",
            d.cast("keccak", code),
        )
        hook = re.search(r"Address:\s*(0x[0-9a-fA-F]{40})", mined).group(1)
        salt = re.search(r"Salt:\s*(0x[0-9a-fA-F]{64})", mined).group(1)
        n.mine("setup.hook", admin, d.FACTORY, salt + code[2:])
        pid = f.pool_id(f.key(10, hook))
        assert read(f.STATE, "getSlot0(bytes32)", pid)[:2] == [h["v4Sqrt"], h["v4Tick"]]
        n.mine("wrap", admin, f.WETH, d.calldata("deposit()"), 4000 * 10**18)

        def approve(token, spender):
            n.invoke("approve." + token + spender, admin, token, "approve(address,uint256)", spender, d.MAX)

        approve(f.WETH, v3.V2)
        deadline = n.timestamp + 3600
        n.invoke(
            "setup.usdc",
            admin,
            v3.V2,
            "swapExactTokensForTokens(uint256,uint256,address[],address,uint256)",
            2000 * 10**18,
            1600000 * 10**6,
            f"[{f.WETH},{f.USDC}]",
            admin,
            deadline,
        )
        for t in (f.USDC, f.WETH):
            approve(t, f.V3_ROUTER)
        # Additional staging units are removed before comparison to put ordinary principal in tokensOwed.
        extra = 10000000000
        need = plan.ceiling((units + extra) * (plan.sqrt_tick(hi) - plan.sqrt_tick(lo)), plan.Q96)
        n.invoke("fund.nft", admin, f.WETH, "transfer(address,uint256)", who, need)
        safe.execute("nft.approve", f.WETH, d.calldata("approve(address,uint256)", plan.PM, need))
        receipt = safe.execute(
            "nft.mint",
            plan.PM,
            d.calldata(MINT, f"({f.USDC},{f.WETH},500,{lo},{hi},0,{need},0,{need},{who},{deadline})"),
        )
        (t,) = [
            e
            for e in receipt["logs"]
            if e["address"].lower() == plan.PM
            and e["topics"][0] == d.cast("keccak", "Transfer(address,address,uint256)")
            and len(e["topics"]) == 4
        ]
        nft = int(t["topics"][3], 16)
        assert nft != h["tokenId"] and read(plan.PM, "ownerOf(uint256)", nft) == [int(who, 16)]
        assert plan.position_data(read, nft)["liquidity"] == units + extra
        assert read(f.WETH, "balanceOf(address)", who) == [0]
        opening = n.invoke(
            "open",
            admin,
            hook,
            "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)",
            lo,
            hi,
            deadline,
            deadline + 3600,
            deadline + 86400,
            20,
            principal,
        )
        open_item = n.receipts["open"]
        open_item.update(receipt=opening, rawSigned=n.rpc("eth_getRawTransactionByHash", open_item["hash"]))
        snap = n.rpc("evm_snapshot")
        start = n.timestamp
        with read_endpoint(n) as ep:
            rpc = rpc_transport(ep)
            try:
                plan.preview(rpc, who, nft, hook, 1, TARGET, cap, deadline)
            except ValueError as exc:
                no_dust = str(exc)
                assert "rounding shortfall" in no_dust
            else:
                raise AssertionError("Empty NFT and wallet still produced a funded plan")
            n.invoke("one.wei", admin, f.WETH, "transfer(address,uint256)", who, 1)
            fresh = plan.preview(rpc, who, nft, hook, 1, TARGET, cap, deadline)
            assert (
                fresh["safeWethBeforeWei"] == 1
                and fresh["newFees"] == fresh["storedOwed"] == [0, 0]
                and fresh["fromOlderOwedOrFeesWei"] == 0
            )
            safe.batch("clean", [(z["to"], z["data"]) for z in fresh["innerCalls"]])
            clean = {
                "emptyDenial": no_dust,
                "plan": fresh,
                "tx": n.receipts["clean"],
                "auth": safe.envelopes["clean"],
                "walletAfter": read(f.WETH, "balanceOf(address)", who)[0],
                "nftAfter": plan.position_data(read, nft),
                "hookShares": read(hook, "sharesOf(uint256,address)", 1, who)[0],
            }
            assert (
                clean["walletAfter"] == 0
                and clean["hookShares"] == liquidity
                and clean["nftAfter"]["storedOwed"] == [0, 0]
            )
        assert n.rpc("evm_revert", snap)
        n.timestamp = start

        def swap(label, token_in, token_out, maximum, limit):
            n.invoke(
                label, admin, f.V3_ROUTER, SWAP, f"({token_in},{token_out},500,{admin},{maximum},0,{limit})"
            )
            assert read(plan.POOL, "slot0()")[0] == limit

        def round_trip(round_name):
            swap(round_name + ".into", f.USDC, f.WETH, 1600000 * 10**6, plan.sqrt_tick(hi - 40))
            swap(round_name + ".back", f.WETH, f.USDC, 1200 * 10**18, h["v3Sqrt"])

        round_trip("owed")
        safe.execute("nft.stagedDecrease", plan.PM, plan.decrease(nft, extra, 0, deadline))
        before_fresh = plan.position_data(read, nft)
        assert (
            all(before_fresh["storedOwed"])
            and before_fresh["newFees"] == [0, 0]
            and before_fresh["liquidity"] == units
        )
        round_trip("fresh")

        def state():
            info = plan.position_data(read, nft)
            return dict(
                **info,
                owner=f"0x{read(plan.PM, 'ownerOf(uint256)', nft)[0]:040x}",
                wallet=[read(t, "balanceOf(address)", who)[0] for t in (f.USDC, f.WETH)],
                hookShares=read(hook, "sharesOf(uint256,address)", 1, who)[0],
                hookLiquidity=read(hook, "receipt(uint256)", 1)[5],
                hookAllowance=read(f.WETH, "allowance(address,address)", who, hook)[0],
                safeNonce=safe.nonce(),
                hookTick=read(f.STATE, "getSlot0(bytes32)", pid)[1],
            )

        initial = state()
        assert (
            all(initial["newFees"])
            and initial["storedOwed"] == before_fresh["storedOwed"]
            and initial["owner"].lower() == who.lower()
        )
        head = n.rpc("eth_getBlockByNumber", "latest", False)
        stamp = n.timestamp
        with read_endpoint(n) as ep:
            rpc = rpc_transport(ep)
            command = [
                sys.executable,
                plan.__file__,
                "--rpc",
                ep,
                "--safe",
                who,
                "--nft",
                str(nft),
                "--hook",
                hook,
                "--series",
                "1",
                "--midpoint-weth-wei",
                str(TARGET),
                "--max-deposit-wei",
                str(cap),
                "--deadline",
                str(deadline),
                "--block-hash",
                head["hash"],
            ]
            proposal = json.loads(subprocess.check_output(command, text=True))
            assert proposal["simulation"]["status"] == "succeeded", proposal
            denials = {}
            for name, budget, end, reason in [
                ("budget", cap - 1, deadline, "budget"),
                ("deadline", cap, stamp, "Deadline"),
            ]:
                try:
                    plan.preview(rpc, who, nft, hook, 1, TARGET, budget, end, head["hash"])
                except ValueError as exc:
                    assert reason in str(exc)
                    denials[name] = str(exc)
                    continue
                raise AssertionError("Planner offered a rejected guard")
        legs = [(z["to"], z["data"]) for z in proposal["innerCalls"]]
        assert proposal["fromOlderOwedOrFeesWei"] == 1 and len(legs) == 4
        results = {}
        for label in ("atomic", "split", "tight", "expired", "split.tight"):
            snap = n.rpc("evm_snapshot")
            txs = []
            intermediate = None
            assert (
                state() == initial and n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == head["hash"]
            )

            def go(name, calls, reject=False):
                if reject:
                    row, trace = safe.batch(name, calls, reject=True)
                    return {
                        "tx": row,
                        "auth": row["safeSignature"],
                        "failed": [
                            {
                                "to": x.get("to"),
                                "selector": x.get("input", "")[:10],
                                "output": x.get("output"),
                            }
                            for x in trace
                            if x.get("error")
                        ],
                    }
                safe.batch(name, calls)
                return {"tx": n.receipts[name], "auth": safe.envelopes[name]}

            if label == "atomic":
                txs.append(go(label, legs))
                assert txs[-1]["auth"]["innerHash"] == proposal["safeDigest"]
            if label.startswith("split"):
                txs.append(go("release", legs[:2]))
                intermediate = state()
                last = (
                    legs[2:-1]
                    + [(hook, d.calldata("deposit(uint256,uint128,uint256)", 1, liquidity, cap - 1))]
                    if label == "split.tight"
                    else legs[2:]
                )
                txs.append(go("deposit", last, label == "split.tight"))
            if label == "tight":
                bad = legs[:-1] + [
                    (hook, d.calldata("deposit(uint256,uint128,uint256)", 1, liquidity, cap - 1))
                ]
                txs.append(go(label, bad, True))
            if label == "expired":
                bad = [(plan.PM, plan.decrease(nft, liquidity, principal, stamp))] + legs[1:]
                txs.append(go(label, bad, True))
            final = state()
            if label in ("tight", "expired"):
                assert final == initial
            elif label == "split.tight":
                assert (
                    final == intermediate
                    and final["wallet"] == [0, cap]
                    and final["liquidity"] == units - liquidity
                    and final["hookShares"] == 0
                )
            else:
                assert (
                    final["liquidity"] == units - liquidity
                    and final["owner"] == initial["owner"]
                    and final["wallet"] == [0, 0]
                )
                assert final["storedOwed"] == proposal["expectedRemainingOwedRaw"] and final["newFees"] == [
                    0,
                    0,
                ]
                assert (
                    final["hookShares"] == final["hookLiquidity"] == liquidity and final["hookAllowance"] == 0
                )
            results[label] = {
                "txs": txs,
                "intermediate": intermediate,
                "final": final,
                "gas": sum(t["tx"]["gasUsed"] for t in txs),
            }
            assert n.rpc("evm_revert", snap)
            n.timestamp = stamp
        return {
            "historical": h,
            "cleanRounding": clean,
            "disposableNft": nft,
            "safe": who,
            "signer": owner,
            "hook": hook,
            "initial": initial,
            "sourceMint": n.receipts["nft.mint"],
            "parentTimestamp": stamp,
            "plannerDenials": denials,
            "priorStagedDecrease": n.receipts["nft.stagedDecrease"],
            "opening": n.receipts["open"],
            "unsigned": proposal,
            "branches": results,
        }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    opts = p.parse_args()
    hist = historical()
    print("Historical v3/v4 ticks:", hist["v3Tick"], hist["v4Tick"], flush=True)
    result = mine(hist)
    opts.out.write_bytes(gzip.compress(json.dumps(result, separators=(",", ":")).encode(), mtime=0))
    print({k: v["gas"] for k, v in result["branches"].items()})
