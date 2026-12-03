"""Replay the registered first week's positive minimum-price funding on private chain 31337."""

import argparse
import gzip
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "rangecall-fork/v3"))
import replay as v3

f, d = v3.f, v3.f.demo
SIG = "underwriteWithMinPrice(uint256,uint256,uint256)"
ACT = "TermActivated(uint256,address,uint256,uint24,uint128,int24)"
SOURCE_HASH = "0x8f3132606f3faa3f9af05be7e4ef2462950d5a0fb640aa2005e9fc751a88a365"


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def topic(x):
    return f"0x{int(str(x), 0):064x}"


def mine():
    late = read(HERE / "observations.json.gz")["records"][0]
    w = late["week"]
    fund = w["funding"]
    opening = w["opening"]
    lot = int(w["lot"])
    assert w["date"] == "2026-10-08"
    # Seed new, real-token local positions before either contractual timestamp.
    source = opening["block"] - 300
    header = f.archive("eth_getBlockByNumber", hex(source), False)
    with f.fork(source) as n:
        h = n.rpc("eth_getBlockByNumber", "latest", False)
        assert h["hash"] == header["hash"] == SOURCE_HASH and int(h["number"], 16) == source
        assert int(n.rpc("eth_chainId"), 16) == 31337
        n.timestamp = int(h["timestamp"], 16)
        admin, lp, writer, _ = n.actors

        def call(addr, sig, *args):
            return d.words(n.call(writer, addr, sig, *args))

        def balance(tok, who):
            return call(tok, "balanceOf(address)", who)[0]

        n.mine("wrap.funds", admin, f.WETH, d.calldata("deposit()"), 102 * 10**18)

        def approve(label, owner, tok, spender):
            n.invoke("approve." + label, owner, tok, "approve(address,uint256)", spender, d.MAX)

        v3.VenueStudy(None, "original").seed(n, admin, approve)
        n.invoke("fund.lp0", admin, f.USDC, "transfer(address,uint256)", lp, w["openPaid"][0])
        n.invoke("fund.lp1", admin, f.WETH, "transfer(address,uint256)", lp, w["openPaid"][1])
        n.invoke("fund.writer", admin, f.USDC, "transfer(address,uint256)", writer, w["escrow"])
        router = n.mine("deploy.swapper", admin, None, d.initcode("PoolSwapTest", "address", f.MANAGER))[
            "contractAddress"
        ]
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
        salt_info = d.cast(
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
        hook = re.search(r"Address:\s*(0x[0-9a-fA-F]{40})", salt_info)[1]
        salt = re.search(r"Salt:\s*(0x[0-9a-fA-F]{64})", salt_info)[1]
        assert n.rpc("eth_getCode", hook, "latest") == "0x"
        n.mine("deploy.hook", admin, d.FACTORY, salt + code[2:])
        key = f.key(10, hook)
        n.invoke("pool.open", admin, f.MANAGER, f"initialize({d.KEY},uint160)", key, w["openSqrt"])
        for tok in (f.USDC, f.WETH):
            approve("lp" + tok, lp, tok, hook)
            approve("trade" + tok, admin, tok, router)
        n.invoke("writer.allowance", writer, f.USDC, "approve(address,uint256)", hook, w["escrow"])
        expiry = w["expire"]
        midnight = expiry - 7 * 86400
        cutoff = midnight + 7200
        lo, hi = w["tickRange"]
        n.timestamp = opening["timestamp"] - 1
        n.invoke(
            "term",
            admin,
            hook,
            "openTerm((int24,int24,uint40,uint40,uint40,uint24,uint24,uint128,uint128))",
            f"({lo},{hi},{midnight + 3600},{cutoff},{expiry},100000,400000,{lot},0)",
        )
        n.invoke("lp.deposit", lp, hook, "deposit(uint256,uint128,uint256,uint256)", 1, lot, *w["openPaid"])
        assert [balance(t, lp) for t in (f.USDC, f.WETH)] == [0, 0] and call(
            hook, "escrowRequired(uint256)", 1
        ) == [w["escrow"]]
        root = int(late["entry"]["sqrt"])
        z = root < int(w["openSqrt"])
        n.timestamp = fund["timestamp"] - 2
        n.invoke(
            "move.toFundingMark",
            admin,
            router,
            d.SWAP,
            key,
            f"({str(z).lower()},{-(50_000 * 10**6 if z else 10**18)},{root})",
            "(false,false)",
            "0x",
        )
        assert call(f.STATE, "getSlot0(bytes32)", f.pool_id(key))[0] == root
        before = [balance(f.USDC, writer), balance(f.USDC, hook)]

        def write(minimum, when):
            n.timestamp = when - 1
            r = n.tx(writer, d.calldata(SIG, 1, cutoff - 1, minimum), hook, expected_status=0)
            assert r["status"] == "0x0" and [balance(f.USDC, writer), balance(f.USDC, hook)] == before
            return dict(
                hash=r["transactionHash"],
                rawSigned=n.rpc("eth_getRawTransactionByHash", r["transactionHash"]),
                receipt=r,
            )

        parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
        timestamp = n.timestamp
        failures = {}
        for reason, minimum, when in (
            ("higherPrice", int(late["entry"]["priceX96"]) + 1, fund["timestamp"]),
            ("atCutoff", 1, cutoff),
        ):
            snap = n.rpc("evm_snapshot")
            failures[reason] = write(minimum, when)
            assert n.rpc("evm_revert", snap)
            n.timestamp = timestamp
        assert call(hook, "phaseOf(uint256)", 1) == [2]
        r = n.invoke("writer.fund", writer, hook, SIG, 1, cutoff - 1, 1)
        # The price-setting transaction is at T-1, and LocalFork.mine includes funding at T.
        tx = n.receipts["writer.fund"]
        assert tx["timestamp"] == fund["timestamp"] and tx["parentHash"] == parent
        tx.update(rawSigned=n.rpc("eth_getRawTransactionByHash", tx["hash"]), receipt=r)
        after = [balance(f.USDC, writer), balance(f.USDC, hook)]
        assert call(hook, "phaseOf(uint256)", 1) == [3] and after[0] == 0
        return dict(
            date=w["date"],
            source=source,
            sourceHash=header["hash"],
            fundAnchor=fund,
            opening=opening,
            manager=f.MANAGER,
            managerHash=d.cast("keccak", n.rpc("eth_getCode", f.MANAGER, "latest")),
            hook=hook,
            writer=writer,
            lot=lot,
            escrow=w["escrow"],
            share=w["share"],
            tick=late["entry"]["tick"],
            priceX96=late["entry"]["priceX96"],
            deadline=cutoff - 1,
            writerHookBefore=before,
            writerHookAfter=after,
            transaction=tx,
            failures=failures,
        )


def verify(s):
    obs = read(HERE / "observations.json.gz")["records"][0]
    w = obs["week"]
    tx = s["transaction"]
    receipt = tx["receipt"]
    assert (
        s["manager"].lower() == f.MANAGER
        and s["managerHash"] == "0x785f1014552b7ce7d5fb7d0c970ca60edee94fd00425d7ca21609acac7ce1293"
    )
    assert s["date"] == w["date"] and s["fundAnchor"] == w["funding"] and s["opening"] == w["opening"]
    assert s["sourceHash"] == SOURCE_HASH and s["source"] == w["opening"]["block"] - 300
    assert s["deadline"] == w["expire"] - 7 * 86400 + 7200 - 1 and tx["timestamp"] <= s["deadline"]
    assert s["priceX96"] == obs["entry"]["priceX96"] and s["escrow"] == w["escrow"]
    assert s["lot"] == int(w["lot"]) and s["share"] == w["share"] and s["tick"] == obs["entry"]["tick"]
    outer = f.verify_envelope(tx)
    assert (
        outer["input"] == d.calldata(SIG, 1, s["deadline"], 1)
        and outer["to"].lower() == s["hook"].lower()
        and outer["signer"].lower() == s["writer"].lower()
    )
    assert int(receipt["status"], 16) == tx["status"] == 1 and int(receipt["gasUsed"], 16) == tx["gasUsed"]
    assert (
        receipt["transactionHash"] == tx["hash"]
        and receipt["blockHash"] == tx["blockHash"]
        and tx["timestamp"] == w["funding"]["timestamp"]
    )
    (event,) = [
        l
        for l in receipt["logs"]
        if l["address"].lower() == s["hook"].lower()
        and l["topics"] == [d.cast("keccak", ACT), topic(1), topic(s["writer"])]
    ]
    assert d.words(event["data"]) == [w["escrow"], w["share"], int(w["lot"]), obs["entry"]["tick"] % (2**256)]
    (payment,) = [
        l
        for l in receipt["logs"]
        if l["address"].lower() == f.USDC.lower()
        and l["topics"]
        == [d.cast("keccak", "Transfer(address,address,uint256)"), topic(s["writer"]), topic(s["hook"])]
    ]
    assert int(payment["data"], 16) == w["escrow"] == s["writerHookBefore"][0] - s["writerHookAfter"][0]
    assert set(s["failures"]) == {"higherPrice", "atCutoff"} and s["writerHookAfter"][0] == 0
    for label, a in s["failures"].items():
        dec = json.loads(d.cast("decode-transaction", "--json", a["rawSigned"]))
        minimum = int(s["priceX96"]) + 1 if label == "higherPrice" else 1
        assert (
            int(dec["chainId"], 16) == 31337
            and dec["signer"].lower() == s["writer"].lower()
            and dec["to"].lower() == s["hook"].lower()
            and dec["input"] == d.calldata(SIG, 1, s["deadline"], minimum)
        )
        assert (
            dec["hash"] == a["hash"] == a["receipt"]["transactionHash"]
            and a["receipt"]["status"] == "0x0"
            and a["receipt"]["logs"] == []
        )
    print(s["date"], tx["hash"], "escrow", s["escrow"], "share pips", s["share"], "fund gas", tx["gasUsed"])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--mine", type=Path)
    g.add_argument("--verify", type=Path)
    a = p.parse_args()
    if a.mine and a.mine.exists():
        p.error("Choose a new receipt filename")
    s = mine() if a.mine else read(a.verify)
    verify(s)
    if a.mine:
        with a.mine.open("xb") as out:
            out.write(gzip.compress(json.dumps(s, separators=(",", ":")).encode(), mtime=0))
