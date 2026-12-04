"""Move a disposable Safe's own ordinary NFT into a same-range RangeCall series."""

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
STUDIES = HERE.parents[1]
sys.path.insert(0, str(STUDIES / "rangecall-fork/v3"))
import replay as v3

# The fork harness above installs its sibling modules on the import path.
# isort: split
from joint.study import signed
from safe_batch import PERMIT2, SafeHolder

f, d = v3.f, v3.f.demo
PM = "0xbd216513d74c8cf14cf4747e6aaa6420ff64ee9e"
ID = "0x847ea447dd15a83b84a22346db7fbfaaefdaf56f42c2adeeb20aad29d723fae6"


def fixture():
    s = json.loads((HERE.parent / "results.json").read_text())
    position = s["positions"][ID]
    assert position["owner"].lower() == PM and position["width"] == 480
    row, candidate = next((r, c) for r in s["terms"] for c in r["candidates"] if c["positionId"] == ID)
    market = next(
        v
        for v in json.loads((STUDIES / "rangecall-distance/market.json").read_text())["days"]
        if v["date"] == row["date"]
    )
    assert market["open"]["block"] == row["opening"]
    return position, candidate, market["open"]


def abi(types, *args):
    return d.cast("abi-encode", "x(" + types + ")", *args)


def modify(actions, params, deadline):
    return d.calldata(
        "modifyLiquidities(bytes,uint256)",
        abi("bytes,bytes[]", actions, "[" + ",".join(params) + "]"),
        deadline,
    )


def remove(nft, L, minimum, owner, deadline):
    dec = abi("uint256,uint256,uint128,uint128,bytes", nft, L, 0, minimum, "0x")
    take = abi("address,address,address", f.USDC, f.WETH, owner)
    return modify("0x0111", [dec, take], deadline)


def deposit_legs(hook, L, cap, actual, series=1):
    return [
        (f.WETH, d.calldata("approve(address,uint256)", hook, actual)),
        (hook, d.calldata("deposit(uint256,uint128,uint256)", series, L, cap)),
    ]


def network_fees(anchor):
    day = next(
        v
        for v in json.loads((STUDIES / "rangecall-distance/market.json").read_text())["days"]
        if v["open"] == anchor
    )
    result = {}
    for name in ("open", "bid"):
        row = day[name]
        tag = hex(row["block"])
        body = {"jsonrpc": "2.0", "id": 1, "method": "eth_feeHistory", "params": ["0x1", tag, [50]]}
        with urlopen(
            Request(
                f.HISTORICAL_RPC,
                data=json.dumps(body).encode(),
                headers={"Content-Type": "application/json"},
            ),
            timeout=30,
        ) as reply:
            history = json.load(reply)["result"]
        block = f.archive("eth_getBlockByNumber", tag, False)
        assert (
            block["hash"] == row["hash"]
            and block["baseFeePerGas"] == history["baseFeePerGas"][0]
            and int(history["oldestBlock"], 16) == row["block"]
        )
        result[name] = {
            "hash": row["hash"],
            "height": row["block"],
            "sqrt": row["sqrt"],
            "baseFeeWei": int(block["baseFeePerGas"], 16),
            "gasWeightedP50TipWei": int(history["reward"][0][0], 16),
        }
    return result


def mine():
    src, original, anchor = fixture()
    lo, hi = src["lower"], src["upper"]
    liq = int(original["liquidity"])
    maximum = int(original["wethWei"]) + 1
    with f.fork(anchor["block"]) as n:
        head = n.rpc("eth_getBlockByNumber", "latest", False)
        assert head["hash"] == anchor["hash"] and n.rpc("eth_chainId") == "0x7a69"
        n.timestamp = int(head["timestamp"], 16)
        n.rpc("anvil_setNextBlockBaseFeePerGas", "0x0")
        admin, _, owner, _ = n.actors

        def read(to, sig, *args):
            return d.words(n.call(owner, to, sig, *args))

        assert read(PM, "poolManager()") == [int(f.MANAGER, 16)] and read(PM, "permit2()") == [
            int(PERMIT2, 16)
        ]
        ordinary = f.key(10, d.ZERO)

        def slot(key):
            return read(f.STATE, "getSlot0(bytes32)", f.pool_id(key))

        mark = slot(ordinary)[0]
        assert mark == int(anchor["sqrt"])
        assert read(f.STATE, "getPositionLiquidity(bytes32,bytes32)", f.HISTORICAL_POOL_ID, ID) == [liq]
        safe = SafeHolder(f, n, owner, read, reference_block=anchor["block"])
        who = safe.address
        swaps = n.mine("setup.router", admin, None, d.initcode("PoolSwapTest", "address", f.MANAGER))[
            "contractAddress"
        ]
        n.mine("setup.wrap", admin, f.WETH, d.calldata("deposit()"), 200 * 10**18)
        fund = v3.VenueStudy(None, "original")

        def approve(name, actor, token, dest):
            n.invoke("approve." + name, actor, token, "approve(address,uint256)", dest, d.MAX)

        fund.seed(n, admin, approve)
        approve("path0", admin, f.USDC, swaps)
        approve("path1", admin, f.WETH, swaps)
        code = d.initcode(
            "RangeCallHook",
            "address,address,address,uint24,int24,uint160,bool,address,uint256",
            f.MANAGER,
            f.USDC,
            f.WETH,
            500,
            10,
            mark,
            "false",
            admin,
            10**6,
        )
        data = d.cast(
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
        hook = re.search(r"Address:\s*(0x[0-9a-fA-F]{40})", data).group(1)
        salt = re.search(r"Salt:\s*(0x[0-9a-fA-F]{64})", data).group(1)
        n.mine("setup.hook", admin, d.FACTORY, salt + code[2:])
        destination = f.key(10, hook)
        n.invoke("setup.fundMint", admin, f.WETH, "transfer(address,uint256)", who, maximum)
        deadline = n.timestamp + 3600

        def artifact(label):
            return signed(f, n, label, n.rpc("eth_getTransactionReceipt", n.receipts[label]["hash"]))

        def executed(label, fn):
            fn()
            return {"tx": artifact(label), "authorization": safe.envelopes[label]}

        approval = executed(
            "mint.approve",
            lambda: safe.batch(
                "mint.approve",
                [
                    (f.WETH, d.calldata("approve(address,uint256)", PERMIT2, maximum)),
                    (
                        PERMIT2,
                        d.calldata("approve(address,address,uint160,uint48)", f.WETH, PM, maximum, deadline),
                    ),
                ],
            ),
        )
        nft = read(PM, "nextTokenId()")[0]
        assert nft != int(src["salt"], 16)
        mint = modify(
            "0x020d",
            [
                abi(
                    f"{d.KEY},int24,int24,uint256,uint128,uint128,address,bytes",
                    ordinary,
                    lo,
                    hi,
                    liq,
                    0,
                    maximum,
                    who,
                    "0x",
                ),
                abi("address,address", f.USDC, f.WETH),
            ],
            deadline,
        )
        mint_tx = executed("mint", lambda: safe.execute("mint", PM, mint))
        assert read(PM, "ownerOf(uint256)", nft) == [int(who, 16)] and read(
            PM, "getPositionLiquidity(uint256)", nft
        ) == [liq]
        assert read(f.WETH, "balanceOf(address)", who) == [0]
        n.invoke(
            "series.open",
            admin,
            hook,
            "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)",
            lo,
            hi,
            deadline + 1,
            deadline + 3601,
            deadline + 86400,
            20,
            maximum,
        )

        def state():
            return {
                "nftOwner": f"0x{read(PM, 'ownerOf(uint256)', nft)[0]:040x}",
                "nftLiquidity": read(PM, "getPositionLiquidity(uint256)", nft)[0],
                "ordinaryCore": read(
                    f.STATE,
                    "getPositionInfo(bytes32,address,int24,int24,bytes32)",
                    f.pool_id(ordinary),
                    PM,
                    lo,
                    hi,
                    f"0x{nft:064x}",
                ),
                "hookCore": read(
                    f.STATE,
                    "getPositionInfo(bytes32,address,int24,int24,bytes32)",
                    f.pool_id(destination),
                    hook,
                    lo,
                    hi,
                    f"0x{1:064x}",
                ),
                "shares": read(hook, "sharesOf(uint256,address)", 1, who)[0],
                "balances": [read(t, "balanceOf(address)", who)[0] for t in (f.WETH, f.USDC)],
                "marks": [slot(k)[0] for k in (ordinary, destination)],
                "phase": read(hook, "phase(uint256)", 1)[0],
                "allowances": [
                    read(f.WETH, "allowance(address,address)", who, hook)[0],
                    read(f.WETH, "allowance(address,address)", who, PERMIT2)[0],
                    read(PERMIT2, "allowance(address,address,address)", who, f.WETH, PM)[0],
                ],
                "safeNonce": safe.nonce(),
            }

        withdrawal = (PM, remove(nft, liq, maximum - 1, who, deadline))

        def attempt(label, calls, bad=False):
            if not bad:
                return executed(label, lambda: safe.batch(label, calls))
            row, frames = safe.batch(label, calls, reject=True)
            return {
                "tx": row,
                "authorization": row["safeSignature"],
                "failedCalls": [
                    {"to": x.get("to"), "input": x.get("input", "")[:10], "output": x.get("output", "")}
                    for x in frames
                    if x.get("error")
                ],
            }

        def branch(label, atomic, cap, success, topup=False, prior_allowance=0, reset_grant=False):
            snap = n.rpc("evm_snapshot")
            stamp = n.timestamp
            if topup:
                n.invoke("dust.transfer", admin, f.WETH, "transfer(address,uint256)", who, 1)
            grant = None
            if prior_allowance:
                grant_data = d.calldata("approve(address,uint256)", hook, prior_allowance)
                grant = executed(label + ".grant", lambda: safe.execute(label + ".grant", f.WETH, grant_data))
            start = state()
            txs = []
            intermediate = None
            plan = None
            if label in ("atomic", "dry.empty", "dry.dust") or (prior_allowance and not reset_grant):
                from prepare import preview, rpc_transport
                from safe_plans import read_endpoint

                with read_endpoint(n) as endpoint:
                    plan = preview(rpc_transport(endpoint), who, nft, hook, 1, deadline)
                assert (plan["simulation"]["status"] == "succeeded") == success, plan
                assert ("safeTransaction" in plan) == success
            if not atomic:
                txs.append(
                    executed(label + ".extract", lambda: safe.execute(label + ".extract", *withdrawal))
                )
                intermediate = state()
            calls = ([withdrawal] if atomic else []) + deposit_legs(hook, liq, cap, maximum)
            if prior_allowance >= maximum and not reset_grant:
                calls = [withdrawal, calls[-1]]
            txs.append(attempt(label + ".deposit", calls, bad=not success))
            end = state()
            if not success:
                assert end == (start if atomic else intermediate)
            else:
                assert (
                    end["nftLiquidity"] == 0
                    and end["ordinaryCore"][0] == 0
                    and end["shares"] == end["hookCore"][0] == liq
                )
                residual = (
                    prior_allowance if prior_allowance == 2**256 - 1 else max(0, prior_allowance - maximum)
                )
                if reset_grant:
                    residual = 0
                assert start["marks"] == end["marks"] == [mark, mark] and end["allowances"] == [
                    residual,
                    0,
                    0,
                ]
            out = {"start": start, "intermediate": intermediate, "end": end, "transactions": txs}
            if plan:
                out["preview"] = plan
                if prior_allowance:
                    from safe_prepare import multisend

                    assert success and plan["safeTransaction"]["data"] == multisend(
                        [{"to": to, "data": data} for to, data in calls]
                    )
                    assert plan["expectedHookAllowanceAfter"] == end["allowances"][0]
            if grant:
                out["initialGrant"] = grant
            if label == "atomic" and success:
                # A funded local buyer at the prior finalist bid offset; this only prices the illustrative premium.
                bidder = n.actors[3]
                n.invoke("premium.wallet", admin, f.USDC, "transfer(address,uint256)", bidder, 10**6)
                n.invoke("premium.approve", bidder, f.USDC, "approve(address,uint256)", hook, 10**6)
                n.timestamp = deadline + 3551
                n.invoke("premium.bid", bidder, hook, "bid(uint256,uint256,address)", 1, 10**6, bidder)
                before_quote = read(f.USDC, "balanceOf(address)", who)[0]
                claim = executed(
                    "premium.claim",
                    lambda: safe.execute("premium.claim", hook, d.calldata("claimPremium(uint256)", 1)),
                )
                out["premium"] = {
                    "bid": artifact("premium.bid"),
                    "claim": claim,
                    "paidToLP": read(f.USDC, "balanceOf(address)", who)[0] - before_quote,
                }
            assert n.rpc("evm_revert", snap)
            n.timestamp = stamp
            return out

        zero_failed = branch("dry.empty", True, maximum, False)
        zero_success = branch("dry.dust", True, maximum, True, True)

        def move(label, direction, budget, target):
            n.invoke(
                label,
                admin,
                swaps,
                d.SWAP,
                ordinary,
                f"({str(direction).lower()},{-budget},{target})",
                "(false,false)",
                "0x",
            )
            assert slot(ordinary)[0] == target
            return artifact(label)

        inside = f.sqrt_even_tick((lo + hi) // 2)
        path = [
            move("flow.intoRange", True, 150_000 * 10**6, inside),
            move("flow.backToOpening", False, 90 * 10**18, mark),
        ]
        # Mark restored; the new NFT physically owns fees on both swaps. No fees are sent to the Safe before removal.
        results = {}
        for atomic, name in ((True, "atomic"), (False, "split")):
            results[name] = branch(name, atomic, maximum, True)
            results[name + ".tight"] = branch(name + ".tight", atomic, maximum - 1, False)
        standing = {
            label: branch(label, True, maximum, True, prior_allowance=grant)
            for label, grant in (("finite", maximum + 123), ("short", maximum - 1), ("unlimited", 2**256 - 1))
        }
        standing["finite.reset"] = branch(
            "finite.reset", True, maximum, True, prior_allowance=maximum + 123, reset_grant=True
        )
        assert standing["finite.reset"]["start"] == standing["finite"]["start"]
        original_still = read(f.STATE, "getPositionLiquidity(bytes32,bytes32)", f.HISTORICAL_POOL_ID, ID)[0]
        assert (
            original_still == liq
            and results["atomic"]["end"]["balances"] == results["split"]["end"]["balances"]
        )
        return {
            "chainId": 31337,
            "opening": anchor,
            "networkFees": network_fees(anchor),
            "originalKey": ID,
            "originalLiquidity": original_still,
            "nft": nft,
            "safe": who,
            "owner": owner,
            "hook": hook,
            "plainKey": ordinary,
            "hookKey": destination,
            "sourceTokenId": int(src["salt"], 16),
            "liquidity": liq,
            "requiredWETH": maximum,
            "deadline": deadline,
            "mintApproval": approval,
            "mint": mint_tx,
            "openingTx": artifact("series.open"),
            "setupGas": {
                k: v["gasUsed"] for k, v in n.receipts.items() if k.startswith("setup.") or k == "safe.create"
            },
            "dustlessFailure": zero_failed,
            "oneWeiFunded": zero_success,
            "feeGeneration": path,
            "results": results,
            "standingGrants": standing,
        }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mine", type=Path, required=True)
    args = p.parse_args()
    result = mine()
    with args.mine.open("x") as out:
        json.dump(result, out, indent=2)
        out.write("\n")
