"""Exercise the original buyer limit against the actual deposit size on a private v4 fork."""

import argparse
import json
import re
from pathlib import Path

from compare import HERE, LIMIT, d, f, v3

# The comparison imports the shared fork harness.
# isort: split
from joint.study import signed
from safe_batch import SafeHolder
from safe_order_proof import recover_signed_call, topic


def setup(n, m, L, needed, *, reserve_bps=20, max_base=None, support_ticks=(198000, 200000)):
    """Fund disposable participants and align the open v4 series with the archived v3 bid mark."""
    mint, bid = m["blockStates"]["mint"], m["blockStates"]["bid"]
    lo, hi = m["mint"]["lower"], m["mint"]["upper"]
    origin = n.rpc("eth_getBlockByNumber", "latest", False)
    assert origin["hash"] == mint["hash"] and n.rpc("eth_chainId") == "0x7a69"
    n.timestamp = int(origin["timestamp"], 16)
    n.rpc("anvil_setNextBlockBaseFeePerGas", "0x0")
    admin, writer, owner, _ = n.actors

    def read(to, sig, *args):
        return d.words(n.call(owner, to, sig, *args))

    safe = SafeHolder(f, n, owner, read, reference_block=mint["height"])
    code = d.initcode(
        "RangeCallHook",
        "address,address,address,uint24,int24,uint160,bool,address,uint256",
        f.MANAGER,
        f.USDC,
        f.WETH,
        500,
        10,
        int(mint["v3"]["sqrt"]),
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
    n.mine("hook", admin, d.FACTORY, salt + code[2:])
    pool = f.key(10, hook)
    pid = f.pool_id(pool)
    swap = n.mine("swap", admin, None, d.initcode("PoolSwapTest", "address", f.MANAGER))["contractAddress"]
    modify = n.mine("modify", admin, None, d.initcode("PoolModifyLiquidityTest", "address", f.MANAGER))[
        "contractAddress"
    ]
    n.mine("wrap.setup", admin, f.WETH, d.calldata("deposit()"), 105 * 10**18)
    n.mine("wrap.writer", writer, f.WETH, d.calldata("deposit()"), needed)

    def approve(label, actor, token, spender):
        n.invoke("approve." + label, actor, token, "approve(address,uint256)", spender, d.MAX)

    v3.VenueStudy(None, "original").seed(n, admin, approve)
    for token in (f.WETH, f.USDC):
        for dest in (swap, modify):
            approve(token + dest, admin, token, dest)
    n.invoke(
        "support",
        admin,
        modify,
        d.MODIFY,
        pool,
        f"({support_ticks[0]},{support_ticks[1]},{10**15},{d.ZERO_WORD})",
        "0x",
    )
    approve("writer", writer, f.WETH, hook)
    n.invoke("fund.safe", admin, f.USDC, "transfer(address,uint256)", safe.address, 2_000_000_000)
    safe.execute("safe.approve", f.USDC, d.calldata("approve(address,uint256)", hook, 2_000_000_000))
    n.invoke(
        "open",
        admin,
        hook,
        "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)",
        lo,
        hi,
        m["auctionStart"],
        m["auctionStart"] + 3600,
        m["expiry"],
        reserve_bps,
        needed if max_base is None else max_base,
    )
    before = read(f.WETH, "balanceOf(address)", writer)[0]
    n.invoke("deposit", writer, hook, "deposit(uint256,uint128,uint256)", 1, L, needed)
    after = read(f.WETH, "balanceOf(address)", writer)[0]
    shares = read(hook, "sharesOf(uint256,address)", 1, writer)[0]
    assert (before - after, shares) == (needed, L), (before, after, needed, shares, L)
    sqrt = int(bid["v3"]["sqrt"])
    assert sqrt > int(mint["v3"]["sqrt"])
    n.invoke("align", admin, swap, d.SWAP, pool, f"(false,{-(10**18)},{sqrt})", "(false,false)", "0x")
    assert read(f.STATE, "getSlot0(bytes32)", pid)[:2] == [sqrt, bid["v3"]["tick"]]
    return hook, safe, writer, admin, owner, read


def mine(m):
    mint, bid = m["blockStates"]["mint"], m["blockStates"]["bid"]
    terms = m["terms"]
    with f.fork(mint["height"]) as n:
        hook, safe, writer, _, owner, read = setup(
            n, m, int(m["mint"]["units"]), int(m["mint"]["paidWethWei"])
        )
        nonce = safe.nonce()
        n.timestamp = bid["timestamp"] - 1
        attempt = d.calldata("bid(uint256,uint256,address)", 1, LIMIT, safe.address)
        failed, trace = safe.execute("decline", hook, attempt, reject=True)
        selector = d.cast("sig", "PriceAboveMax()")
        (hook_frame,) = [
            x for x in trace if x.get("to", "").lower() == hook.lower() and x.get("output") == selector
        ]
        q = read(hook, "quote(uint256)", 1)
        assert read(hook, "phase(uint256)", 1) == [2] and q == [
            terms["bidPremiumUsdcAtoms"],
            0,
            int(terms["totalBaseWei"]),
            terms["notionalUsdcAtoms"],
            1,
        ]
        assert (
            nonce == safe.nonce()
            and read(f.USDC, "balanceOf(address)", safe.address) == [2_000_000_000]
            and read(hook, "balanceOf(address,uint256)", safe.address, 1) == [0]
        )

        def tx(label):
            return signed(f, n, label, n.rpc("eth_getTransactionReceipt", n.receipts[label]["hash"]))

        return {
            "chainId": 31337,
            "source": mint,
            "bidTimestamp": bid["timestamp"],
            "safe": safe.address,
            "owner": owner,
            "writer": writer,
            "hook": hook,
            "quote": q,
            "safeBalance": 2_000_000_000,
            "safeNonce": nonce,
            "error": hook_frame["output"],
            "open": tx("open"),
            "deposit": tx("deposit"),
            "alignment": tx("align"),
            "failedBid": failed,
        }


def verify(m, s):
    row = s["failedBid"]
    raw = f.verify_envelope(row)
    h = s["hook"]
    w = s["safe"]
    receipt = row["receipt"]
    auth = row["safeSignature"]
    assert (
        int(receipt["gasUsed"], 16) == row["gasUsed"]
        and row["hash"] == receipt["transactionHash"]
        and row["blockHash"] == receipt["blockHash"]
    )
    assert (
        s["source"] == m["blockStates"]["mint"]
        and raw["signer"].lower() == s["owner"].lower()
        and raw["to"].lower() == w.lower()
    )
    assert (
        receipt["status"] == "0x0"
        and not receipt["logs"]
        and s["safeNonce"] == auth["nonce"]
        and s["error"] == d.cast("sig", "PriceAboveMax()")
    )
    assert row["timestamp"] == m["blockStates"]["bid"]["timestamp"] and s["quote"] == [
        m["terms"]["bidPremiumUsdcAtoms"],
        0,
        int(m["terms"]["totalBaseWei"]),
        m["terms"]["notionalUsdcAtoms"],
        1,
    ]
    deposit = f.verify_envelope(s["deposit"])
    pos = m["mint"]
    assert (
        deposit["to"].lower() == h.lower()
        and deposit["signer"].lower() == s["writer"].lower()
        and deposit["input"]
        == d.calldata("deposit(uint256,uint128,uint256)", 1, pos["units"], pos["paidWethWei"])
    )
    deposit_logs = s["deposit"]["receipt"]["logs"]
    (paid,) = [
        e
        for e in deposit_logs
        if e["address"].lower() == h.lower()
        and e["topics"]
        == [d.cast("keccak", "Deposited(uint256,address,uint128,uint256)"), topic(1), topic(s["writer"])]
    ]
    assert d.words(paid["data"]) == [int(pos["units"]), int(pos["paidWethWei"])]
    opened = f.verify_envelope(s["open"])
    assert opened["to"].lower() == h.lower() and opened["input"] == d.calldata(
        "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)",
        pos["lower"],
        pos["upper"],
        m["auctionStart"],
        m["auctionStart"] + 3600,
        m["expiry"],
        20,
        pos["paidWethWei"],
    )
    (align_log,) = [
        e
        for e in s["alignment"]["receipt"]["logs"]
        if e["address"].lower() == f.MANAGER.lower()
        and e["topics"][0]
        == d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
    ]
    assert d.words(align_log["data"])[2] == int(m["blockStates"]["bid"]["v3"]["sqrt"])
    assert s["safeBalance"] >= s["quote"][0] > LIMIT
    for item in (s["open"], s["alignment"]):
        f.verify_envelope(item)
        assert item["receipt"]["status"] == "0x1"
    with d.fresh_node() as evm:
        recover_signed_call(
            evm,
            w,
            s["owner"],
            auth,
            h,
            d.calldata("bid(uint256,uint256,address)", 1, LIMIT, w),
            0,
            raw["input"],
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--market", type=Path, default=HERE / "market.json")
    p.add_argument("--mine", type=Path)
    p.add_argument("--verify", type=Path)
    a = p.parse_args()
    market = json.loads(a.market.read_text())
    if a.mine:
        row = mine(market)
        verify(market, row)
        with a.mine.open("x") as output:
            json.dump(row, output, indent=2)
            output.write("\n")
    else:
        row = json.loads((a.verify or HERE / "bid.json").read_text())
        verify(market, row)
    print(
        f"Verified signed Safe rejection at {row['quote'][0]} USDC atoms, cap {LIMIT}; gas {row['failedBid']['gasUsed']}."
    )
