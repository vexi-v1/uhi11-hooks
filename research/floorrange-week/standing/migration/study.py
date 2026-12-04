"""Measure a partial two-token NFT migration into FloorRange on the selected private Ethereum fork."""

import argparse
from decimal import Decimal as D
import gzip
import json
from pathlib import Path
import re
import runpy
import sys

HERE = Path(__file__).resolve().parent
WEEK, RESEARCH = HERE.parents[1], HERE.parents[2]
legacy = runpy.run_path(str(RESEARCH / "rangecall-existing-ranges/migration/study.py"))
f, d, PM, PERMIT2, SafeHolder, abi, modify = (
    legacy[k] for k in ("f", "d", "PM", "PERMIT2", "SafeHolder", "abi", "modify")
)
sys.path.insert(0, str(RESEARCH.parent / "tools/rangecall-holder"))
from tick_math import sqrt_tick
from safe_plans import read_endpoint
from compare import rpc_transport

TOKENS = (f.USDC, f.WETH)
Q = 2**96
OPEN = "openTerm((int24,int24,uint40,uint40,uint40,uint24,uint24,uint128,uint128))"
DEPOSIT = "deposit(uint256,uint128,uint256,uint256)"
CORE = "getPositionInfo(bytes32,address,int24,int24,bytes32)"
GROWTH = "getFeeGrowthInside(bytes32,int24,int24)"
V2 = "0x7a250d5630B4cF539739dF2C5dAcb4c659F2488D"
DEFAULT = HERE / "receipts.json.gz"


def amounts(liq, lo, hi, root, up=False):
    lo, hi = sqrt_tick(lo), sqrt_tick(hi)
    p = min(hi, max(root, lo))

    def div(a, b):
        return (a + b - 1) // b if up else a // b

    return [div(liq * (hi - p) * Q, hi * p), div(liq * (p - lo), Q)]


def usdc(a, root):
    return (D(a[0]) + D(a[1]) * Q**2 / D(root) ** 2) / 10**6


def selected():
    w = json.loads(gzip.decompress((WEEK / "observations.json.gz").read_bytes()))["weeks"][0]
    s = json.loads((HERE.parent / "results.json").read_text())["weeks"][0]
    assert w["date"] == s["date"] == "2026-10-08"
    (pos,) = [c for c in s["nativeCandidates"] if c["position"] == s["selected"]]
    assert (
        pos["owner"].lower() == PM
        and pos["ticks"] == [196950, 198970]
        and not pos["expiry"]["firstShortfall"]
    )
    return w, s, pos


def historical():
    w, s, pos = selected()
    lot, L = int(pos["requiredLiquidity"]), int(pos["openingLiquidity"])
    lo, hi = pos["ticks"]
    salt = pos["salt"]
    nft = int(salt, 16)
    anchors = []
    for event in (w["opening"], w["close"]):
        header = f.archive("eth_getBlockByNumber", hex(event["block"]), False)
        assert header["hash"] == event["hash"]
        pin = {"blockHash": event["hash"], "requireCanonical": True}

        def read(to, sig, *args):
            return d.words(f.archive("eth_call", {"to": to, "data": d.calldata(sig, *args)}, pin))

        info = read(PM, "getPoolAndPositionInfo(uint256)", nft)
        assert info[:5] == [*(int(a, 16) for a in TOKENS), 500, 10, 0]
        assert [(info[5] >> k) & (2**24 - 1) for k in (8, 32)] == [lo, hi]
        core = read(f.STATE, CORE, f.HISTORICAL_POOL_ID, PM, lo, hi, salt)
        assert core[0] == read(PM, "getPositionLiquidity(uint256)", nft)[0] >= lot
        growth = read(f.STATE, GROWTH, f.HISTORICAL_POOL_ID, lo, hi)
        root = read(f.STATE, "getSlot0(bytes32)", f.HISTORICAL_POOL_ID)[0]
        principal = amounts(lot, lo, hi, root)
        obj = dict(
            block=event["block"],
            hash=event["hash"],
            timestamp=int(header["timestamp"], 16),
            baseFee=int(header["baseFeePerGas"], 16),
            root=root,
            core=core,
            inside=growth,
            ordinaryLotPrincipal=principal,
            owner=f"0x{read(PM, 'ownerOf(uint256)', nft)[0]:040x}",
        )
        anchors.append(obj)
    op, cl = anchors
    assert op["core"][0] == L and op["root"] == int(w["openSqrt"])
    fees = [((y - x) % (2**256)) * lot // 2**128 for x, y in zip(op["inside"], cl["inside"])]
    accrued = [((i - g) % (2**256)) * L // 2**128 for i, g in zip(op["inside"], op["core"][1:])]
    chain = runpy.run_path(str(RESEARCH / "v4-term-replay/replay.py"))["Chain"]
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as tmp:
        fee = chain(f.HISTORICAL_RPC, Path(tmp)).rpc("eth_feeHistory", ["0x1", hex(op["block"]), [50]])
    assert int(fee["baseFeePerGas"][0], 16) == op["baseFee"] and int(fee["oldestBlock"], 16) == op["block"]
    return dict(
        open=op,
        weekEnd=cl,
        ticks=[lo, hi],
        sourceId=nft,
        sourcePosition=pos["position"],
        originalLiquidity=L,
        lot=lot,
        ordinaryLotFee=fees,
        originalNFTAccruedAtOpen=accrued,
        openingTip=int(fee["reward"][0][0], 16),
        ordinaryWeekEndUSDC=str(usdc([a + b for a, b in zip(cl["ordinaryLotPrincipal"], fees)], cl["root"])),
    )


def exercise(study):
    # Import the preview by its absolute path because the existing Safe harness also uses modules named prepare.
    preview = runpy.run_path(str(HERE / "prepare.py"))["prepare"]
    op = study["open"]
    lo, hi = study["ticks"]
    mark = op["root"]
    L, lot = study["originalLiquidity"], study["lot"]
    cost_rate = op["baseFee"] + study["openingTip"]
    f.GAS_PRICE = cost_rate
    with f.fork(op["block"]) as n:
        header = n.rpc("eth_getBlockByNumber", "latest", False)
        assert n.rpc("eth_chainId") == "0x7a69" and header["hash"] == op["hash"]
        n.timestamp = op["timestamp"]
        n.rpc("anvil_setNextBlockBaseFeePerGas", hex(op["baseFee"]))
        admin, owner, _, _ = n.actors

        def read(to, sig, *args):
            return d.words(n.call(owner, to, sig, *args))

        safe = SafeHolder(f, n, owner, read, reference_block=op["block"])
        who = safe.address
        assert who.lower() != op["owner"].lower() and owner.lower() != op["owner"].lower()

        def wallet():
            return [read(t, "balanceOf(address)", who)[0] for t in TOKENS]

        def signed(label, fn):
            receipt = fn()
            tx = dict(n.receipts[label], receipt=receipt)
            tx["rawSigned"] = n.rpc("eth_getRawTransactionByHash", tx["hash"])
            f.verify_envelope(tx)
            return dict(tx=tx, authorization=safe.envelopes[label]) if label in safe.envelopes else tx

        def batch(label, legs, bad=False):
            if not bad:
                return signed(label, lambda: safe.batch(label, legs))
            tx, frames = safe.batch(label, legs, reject=True)
            return dict(
                tx=tx,
                authorization=tx["safeSignature"],
                errors=[dict(to=x["to"], output=x.get("output", "")) for x in frames if x.get("error")],
            )

        ordinary = f.key(10, d.ZERO)
        assert read(f.STATE, "getSlot0(bytes32)", f.HISTORICAL_POOL_ID)[0] == mark
        mint_caps = amounts(L, lo, hi, mark, True)
        # The draw on v2 funds only the disposable setup, without touching the ordinary v4 market.
        n.mine(
            "fixture.usdc",
            admin,
            V2,
            d.calldata(
                "swapETHForExactTokens(uint256,address[],address,uint256)",
                mint_caps[0] + 10**6,
                f"[{f.WETH},{f.USDC}]",
                admin,
                n.timestamp + 120,
            ),
            10**19,
        )
        n.mine("fixture.weth", admin, f.WETH, d.calldata("deposit()"), mint_caps[1] + 10**16)
        setup = []
        for t, cap in zip(TOKENS, mint_caps):
            n.invoke("fixture.fund." + t, admin, t, "transfer(address,uint256)", who, cap)
            setup += [
                (t, d.calldata("approve(address,uint256)", PERMIT2, cap)),
                (
                    PERMIT2,
                    d.calldata("approve(address,address,uint160,uint48)", t, PM, cap, n.timestamp + 3600),
                ),
            ]
        mint_grants = batch("fixture.NFTgrants", setup)
        nft = read(PM, "nextTokenId()")[0]
        assert nft != study["sourceId"]
        mint_data = modify(
            "0x020d",
            [
                abi(
                    f"{d.KEY},int24,int24,uint256,uint128,uint128,address,bytes",
                    ordinary,
                    lo,
                    hi,
                    L,
                    *mint_caps,
                    who,
                    "0x",
                ),
                abi("address,address", *TOKENS),
            ],
            n.timestamp + 3600,
        )
        mint = signed("fixture.NFTmint", lambda: safe.execute("fixture.NFTmint", PM, mint_data))
        assert wallet() == [0, 0] and read(PM, "getPositionLiquidity(uint256)", nft) == [L]
        code = d.initcode(
            "FloorRangeHook",
            "address,address,address,uint24,int24,address",
            f.MANAGER,
            f.WETH,
            f.USDC,
            500,
            10,
            admin,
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
        n.mine("fixture.hook", admin, d.FACTORY, salt + code[2:])
        destination = f.pool_id(f.key(10, hook))
        n.invoke("fixture.init", admin, f.MANAGER, f"initialize({d.KEY},uint160)", f.key(10, hook), mark)
        epoch = op["timestamp"] + 1
        opened = signed(
            "open",
            lambda: n.invoke(
                "open",
                admin,
                hook,
                OPEN,
                f"({lo},{hi},{epoch + 3600},{epoch + 7200},{epoch + 604800},100000,400000,{lot},{lot})",
            ),
        )
        # This fixture deployed the locally compiled hook itself and knows the deployed runtime.
        hook_runtime = d.cast("keccak", n.rpc("eth_getCode", hook, "latest"))

        def current():
            return n.rpc("eth_getBlockByNumber", "latest", False)["hash"]

        def pinned(rpc, i):
            try:
                return preview(rpc, who, i, hook, 1, lot, current(), hook_runtime)
            except (ValueError, RuntimeError) as err:
                return dict(reason=str(err))

        donate = n.mine("fixture.helper", admin, None, d.initcode("PoolDonateTest", "address", f.MANAGER))[
            "contractAddress"
        ]
        for t in TOKENS:
            n.invoke("fixture.donateGrant." + t, admin, t, "approve(address,uint256)", donate, d.MAX)
        with read_endpoint(n) as url:
            rpc = rpc_transport(url)
            no_fees = pinned(rpc, nft)
            mismatch = pinned(rpc, study["sourceId"])
        assert "safeTransaction" not in no_fees and "safeTransaction" not in mismatch, (no_fees, mismatch)
        donation = signed(
            "fixture.inRangeFee",
            lambda: n.invoke(
                "fixture.inRangeFee",
                admin,
                donate,
                f"donate({d.KEY},uint256,uint256,bytes)",
                ordinary,
                10**6,
                10**16,
                "0x",
            ),
        )
        assert read(f.STATE, "getSlot0(bytes32)", f.HISTORICAL_POOL_ID)[0] == mark
        parent = current()
        with read_endpoint(n) as url:
            plan = pinned(rpc_transport(url), nft)
        assert "safeTransaction" in plan, plan
        legs = [(x["to"], x["data"]) for x in plan["innerCalls"]]
        assert legs[0][0].lower() == PM and sum(a.lower() == hook.lower() for a, _ in legs) == 1
        remove, dep = legs[0], legs[1:]
        max_in = amounts(lot, lo, hi, mark, True)
        min_out = amounts(lot, lo, hi, mark)
        assert all(c - r in (0, 1) for c, r in zip(max_in, min_out))

        def state():
            core = read(f.STATE, CORE, f.HISTORICAL_POOL_ID, PM, lo, hi, f"0x{nft:064x}")
            growth = read(f.STATE, GROWTH, f.HISTORICAL_POOL_ID, lo, hi)
            return dict(
                wallet=wallet(),
                nonce=safe.nonce(),
                owner=f"0x{read(PM, 'ownerOf(uint256)', nft)[0]:040x}",
                liquidity=read(PM, "getPositionLiquidity(uint256)", nft)[0],
                core=core,
                growth=growth,
                accrued=[((ie - last) % (2**256)) * core[0] // 2**128 for ie, last in zip(growth, core[1:])],
                shares=read(hook, "lpAccount(uint256,address)", 1, who)[0],
                term=read(hook, "getTerm(uint256)", 1),
                hookedCore=read(f.STATE, CORE, destination, hook, lo, hi, f"0x{1:064x}"),
                marks=[
                    read(f.STATE, "getSlot0(bytes32)", pid)[0] for pid in (f.HISTORICAL_POOL_ID, destination)
                ],
                allowances=[read(t, "allowance(address,address)", who, hook)[0] for t in TOKENS],
                nftFundingGrants=[
                    [
                        read(t, "allowance(address,address)", who, PERMIT2)[0],
                        read(PERMIT2, "allowance(address,address,address)", who, t, PM),
                    ]
                    for t in TOKENS
                ],
            )

        before = state()
        assert before["wallet"] == [0, 0] and min(before["accrued"]) > 0 and before["marks"] == [mark, mark]
        branches = {}
        for name, atomic, bad in (
            ("atomic", True, False),
            ("separate", False, False),
            ("atomicTight", True, True),
            ("separateTight", False, True),
        ):
            snap, now = n.rpc("evm_snapshot"), n.timestamp
            assert current() == parent and state() == before
            deposit = (
                dep
                if not bad
                else [
                    (
                        to,
                        d.calldata(DEPOSIT, 1, lot, max_in[0] - 1, max_in[1])
                        if to.lower() == hook.lower()
                        else data,
                    )
                    for to, data in dep
                ]
            )
            txs = []
            if not atomic:
                txs.append(signed(name + ".withdraw", lambda: safe.execute(name + ".withdraw", *remove)))
            mid = state()
            txs.append(
                batch(
                    name + (".batch" if atomic else ".deposit"),
                    [remove, *deposit] if atomic else deposit,
                    bad,
                )
            )
            after = state()
            if bad:
                assert after == mid and txs[-1]["tx"]["status"] == 0
            else:
                assert (
                    after["owner"] == who.lower() and after["liquidity"] == L - lot and after["shares"] == lot
                )
                assert after["wallet"] == [
                    r + fee - cap for r, fee, cap in zip(min_out, before["accrued"], max_in)
                ]
                assert (
                    after["allowances"] == [0, 0] and after["nftFundingGrants"] == before["nftFundingGrants"]
                )
            branches[name] = dict(mid=mid, after=after, receipts=txs)
            assert n.rpc("evm_revert", snap)
            n.timestamp = now
        assert branches["atomic"]["receipts"][0]["authorization"]["innerHash"] == plan["safeTransactionHash"]
        return dict(
            history=study,
            root=mark,
            safe=who,
            owner=owner,
            hook=hook,
            tokenId=nft,
            ordinaryPool=f.HISTORICAL_POOL_ID,
            destPool=destination,
            parent=parent,
            artifactRuntime=hook_runtime,
            setup=dict(
                mintGrants=mint_grants,
                mint=mint,
                opening=opened,
                donationReceipt=donation,
                donation=donation["hash"],
                donationAmounts=[10**6, 10**16],
            ),
            negativePreviews=dict(noFeeAndNoCash=no_fees, wrongNFT=mismatch),
            minimumOut=min_out,
            maximumIn=max_in,
            before=before,
            plan=plan,
            branches=branches,
        )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", type=Path, default=DEFAULT)
    args = ap.parse_args()
    h = historical()
    print(
        "Authenticated ordinary position",
        h["sourceId"],
        h["open"]["block"],
        h["ordinaryWeekEndUSDC"],
        flush=True,
    )
    sample = exercise(h)
    args.output.write_bytes(gzip.compress(json.dumps(sample, separators=(",", ":")).encode(), mtime=0))
    for name, row in sample["branches"].items():
        print(name, sum(tx["tx"]["gasUsed"] for tx in row["receipts"]), row["after"]["wallet"])
