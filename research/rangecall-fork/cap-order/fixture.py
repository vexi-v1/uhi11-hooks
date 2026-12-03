"""Build the counterfactual historical-sized WETH range and the opposite-order control on private Anvil."""

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from safe_batch import SafeHolder
from safe_order import setup as other_order
from safe_prepared import fork

D = fork.demo
ARCHIVE = fork.ROOT / "research/rangecall-existing-ranges/results.json"
STUDY = json.loads(ARCHIVE.read_text())
DAY = next(t for t in STUDY["terms"] if t["date"] == "2026-11-12")
LOT = next(a for a in DAY["candidates"] if STUDY["positions"][a["positionId"]]["width"] == 480)
POSITION = STUDY["positions"][LOT["positionId"]]
WETH_TARGET = 750_000_000_000_000_000


def historical(n):
    admin, writer, buyer, _ = n.actors
    original = fork.key(10, D.ZERO)
    pid = fork.pool_id(original)
    assert pid == STUDY["pool"] and LOT["nearTouch"] == LOT["capTouch"]

    def rpc(method, *args):
        return fork.archive(method, *args)

    def state(height):
        h = rpc("eth_getBlockByNumber", hex(height), False)
        data = D.calldata("getSlot0(bytes32)", pid)
        slot = D.words(
            rpc(
                "eth_call",
                {"to": fork.STATE, "data": data},
                {"blockHash": h["hash"], "requireCanonical": True},
            )
        )
        return {
            "block": height,
            "hash": h["hash"],
            "timestamp": int(h["timestamp"], 16),
            "sqrt": slot[0],
            "tick": slot[1],
        }

    opening, bid, closing = [state(DAY[k]) for k in ("opening", "bid", "expiryBlock")]
    crossed = LOT["capTouch"]
    hist_rec = n.rpc("eth_getTransactionReceipt", crossed["tx"])
    (swap,) = [l for l in hist_rec["logs"] if int(l["logIndex"], 16) == crossed["logIndex"]]
    topic = D.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
    assert swap["topics"][:2] == [topic, pid] and swap["address"].lower() == fork.MANAGER
    cap_mark = D.words(swap["data"])[2]
    assert D.words(swap["data"])[4] == crossed["tick"] < POSITION["lower"]
    ch = rpc("eth_getBlockByNumber", hex(crossed["block"]), False)
    assert ch["hash"] == hist_rec["blockHash"] == swap["blockHash"]
    cap = {
        "block": crossed["block"],
        "hash": ch["hash"],
        "timestamp": int(ch["timestamp"], 16),
        "swap": crossed["tx"],
        "logIndex": crossed["logIndex"],
        "sqrt": cap_mark,
        "tick": crossed["tick"],
    }
    assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == closing["hash"]
    n.timestamp = closing["timestamp"]

    def read(to, sig, *args):
        return D.words(n.call(buyer, to, sig, *args))

    def deploy(name, constructor, *args):
        return n.mine("deploy." + name, admin, None, D.initcode(name, constructor, *args))["contractAddress"]

    def approve(label, account, token, spender):
        return n.invoke(label, account, token, "approve(address,uint256)", spender, D.MAX)

    safe = SafeHolder(fork, n, buyer, read, reference_block=closing["block"])
    modify = deploy("PoolModifyLiquidityTest", "address", fork.MANAGER)
    swaps = deploy("PoolSwapTest", "address", fork.MANAGER)
    lens = deploy("RangeCallExerciseLens", "")
    n.mine("wrap.admin", admin, fork.WETH, D.calldata("deposit()"), 100 * 10**18)
    n.mine("wrap.writer", writer, fork.WETH, D.calldata("deposit()"), 10**18)
    approve("fund.venue", admin, fork.WETH, fork.V3_ROUTER)
    n.invoke(
        "fund.quote",
        admin,
        fork.V3_ROUTER,
        "exactInputSingle((address,address,uint24,address,uint256,uint256,uint160))",
        f"({fork.WETH},{fork.USDC},500,{admin},{50 * 10**18},{10_000 * 10**6},0)",
    )
    n.invoke("safe.funding", admin, fork.USDC, "transfer(address,uint256)", safe.address, 3_000 * 10**6)
    init = D.initcode(
        "RangeCallHook",
        "address,address,address,uint24,int24,uint160,bool,address,uint256",
        fork.MANAGER,
        fork.USDC,
        fork.WETH,
        500,
        10,
        opening["sqrt"],
        "false",
        admin,
        10**6,
    )
    mined = D.cast(
        "create2",
        "--no-random",
        "--threads",
        1,
        "--deployer",
        D.FACTORY,
        "--ends-with",
        "2040",
        "--init-code-hash",
        D.cast("keccak", init),
    )
    hook = re.search(r"Address:\s*(0x[0-9a-fA-F]{40})", mined).group(1)
    salt = re.search(r"Salt:\s*(0x[0-9a-fA-F]{64})", mined).group(1)
    n.mine("install.range", admin, D.FACTORY, salt + init[2:])
    managed = fork.key(10, hook)
    for token in (fork.WETH, fork.USDC):
        approve("background.approve." + token, admin, token, modify)
        approve("path.approve." + token, admin, token, swaps)
    approve("writer.approve", writer, fork.WETH, hook)
    n.invoke(
        "seed.background", admin, modify, D.MODIFY, managed, f"(193000,207000,{10**15},{D.ZERO_WORD})", "0x"
    )
    epoch = n.timestamp
    expiry = epoch + 86400
    safe.approve(hook, expiry + 86400, 3_000 * 10**6)
    n.invoke(
        "open",
        admin,
        hook,
        "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)",
        POSITION["lower"],
        POSITION["upper"],
        epoch + 3600,
        epoch + 7200,
        expiry,
        20,
        10**18,
    )
    n.invoke("deposit", writer, hook, "deposit(uint256,uint128,uint256)", 1, int(LOT["liquidity"]), D.MAX)

    def move(label, start, end):
        down = end < start
        rec = n.invoke(
            label,
            admin,
            swaps,
            D.SWAP,
            managed,
            f"({str(down).lower()},{-(100_000 * 10**6 if down else 25 * 10**18)},{end})",
            "(false,false)",
            "0x",
        )
        (log,) = [l for l in rec["logs"] if l["topics"][:2] == [topic, fork.pool_id(managed)]]
        assert D.words(log["data"])[2] == end
        return rec

    n.timestamp = epoch + bid["timestamp"] % 86400 - 2
    move("move.bid", opening["sqrt"], bid["sqrt"])
    safe.execute("bid", hook, D.calldata("bid(uint256,uint256,address)", 1, 1_000_000, safe.address))
    n.timestamp = epoch + cap["timestamp"] % 86400 - 1
    cap_receipt = move("move.cap", bid["sqrt"], cap["sqrt"])
    r = read(hook, "receipt(uint256)", 1)
    assert read(hook, "phase(uint256)", 1) == [7] and r[9] == 1_258_477 and r[10] == 0
    assert read(fork.STATE, "getSlot0(bytes32)", pid)[:2] == [closing["sqrt"], closing["tick"]]
    source = {
        "opening": opening,
        "bid": bid,
        "cap": cap,
        "closing": closing,
        "position": POSITION,
        "liquidity": LOT["liquidity"],
        "observedBaseWei": LOT["wethWei"],
        "capReceipt": cap_receipt,
        "translatedExpiry": expiry,
    }
    return safe, hook, lens, original, fork.WETH, fork.USDC, WETH_TARGET, source


def synthetic(n):
    safe, hook, lens, plain, base, quote = other_order(n)
    trader = n.actors[3]
    # Reuse the same pool swapper approved during the ordinary BASE0 setup.
    swaps = n.rpc("eth_getTransactionReceipt", n.receipts["deploy.swaps"]["hash"])["contractAddress"]
    managed = plain.replace(D.ZERO, hook)
    limit = D.Q96 * 105 // 100
    for key in (plain, managed):
        n.invoke(
            "cap." + key,
            trader,
            swaps,
            D.SWAP,
            key,
            f"(false,{-1_000_000 * D.UNIT},{limit})",
            "(false,false)",
            "0x",
        )
    assert safe.read(hook, "phase(uint256)", 1) == [7]
    return safe, hook, lens, plain, base, quote, 800 * D.UNIT, {"synthetic": True, "sourceBlock": 26_423_850}
