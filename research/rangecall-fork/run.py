#!/usr/bin/env python3
"""Mine the November 15 RangeCall exercise and an executable historical spot control on a private Anvil fork."""
import argparse
from contextlib import contextmanager
from decimal import Decimal
from http.client import IncompleteRead
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "demo/rangecall"))
import run as demo

HISTORICAL_RPC = os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
CLOSE_HASH = "0x3c3a891689e8301ba3b6a5995866e59f2e89e89962ffc5aae5c4babe254c9c3a"
MANAGER = "0x000000000004444c5dc75cb358380d2e3de08a90"
STATE = "0x7ffe42c4a5deea5b0fec41c94c136cf115597227"
QUOTER = "0x99bd42B2B22e531f283b7F8a86dFf631EB16A9D1"
USDC = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
WETH = "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2"
V3_ROUTER = "0x68b3465833fb72A70ecDF485E0e4C7bD8665Fc45"
HISTORICAL_POOL_ID = "0x4f88f7c99022eace4740c6898f59ce6a2e798a1e64ce54589720b7153eb224a7"
RECEIPT_BASE_WEI = 1_198_016_133_099_329_708_316
GAS_PRICE = 1_000_000_000
PRIMARY_ENVELOPES = ("control.spot", "control.twinSpot", "buyer.exercise")
ENVELOPES = PRIMARY_ENVELOPES + ("holder.cashOnly", "holder.spotAfterCash")


def key(spacing, hook):
    return f"({USDC},{WETH},500,{spacing},{hook})"


def pool_id(k):
    return demo.cast("keccak", demo.cast("abi-encode", f"pool({demo.KEY})", k))


def archive(method, *params):
    if method not in ("eth_call", "eth_getBlockByNumber"):
        raise ValueError("Historical transport only accepts block and contract reads")
    payload = json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=params)).encode()
    req = Request(HISTORICAL_RPC, data=payload, headers={"Content-Type": "application/json"})
    anchor = params[-1] if method == "eth_call" else params[0]
    if isinstance(anchor, dict):
        anchor = anchor["blockHash"]
    for attempt in range(1, 4):
        delay = attempt
        try:
            with urlopen(req, timeout=10) as response:
                reply = json.load(response)
        except HTTPError as exc:
            reason = f"HTTP {exc.code}"
            retry = exc.code in (408, 425, 429, 500, 502, 503, 504)
            retry_after = exc.headers.get("Retry-After") if exc.headers is not None else None
            if retry_after is not None:
                if retry_after.isdecimal() and int(retry_after) <= 5:
                    delay = max(delay, int(retry_after))
                else:
                    retry = False  # Stop this rehearsal instead of calling before the requested delay.
        except (URLError, OSError, IncompleteRead, UnicodeDecodeError, json.JSONDecodeError) as exc:
            reason = type(exc).__name__
            retry = True
        else:
            if isinstance(reply, dict) and reply.get("id") == 1 and not reply.get("error") and reply.get("result") is not None:
                return reply["result"]
            error = reply.get("error") if isinstance(reply, dict) else None
            if not isinstance(error, dict):
                reason, retry = "missing JSON-RPC result", False
            else:
                code, message = error.get("code"), str(error.get("message", "")).lower()
                reason = f"JSON-RPC {code}" if isinstance(code, int) else "unknown JSON-RPC error"
                transient = ("rate limit", "timeout", "timed out", "overloaded", "temporarily unavailable")
                retry = "revert" not in message and (
                    code in (-32002, -32005) or code in (-32000, -32603) and any(t in message for t in transient)
                )
        # Keep private endpoint URLs and provider text out of logs. Never retry a write.
        detail = f"Archive {method} at {anchor} failed on attempt {attempt}/3 ({reason})"
        if not retry or attempt == 3:
            raise RuntimeError(detail) from None
        print(detail + ". Retrying the same read.", file=sys.stderr, flush=True)
        time.sleep(delay)


def verify_envelope(item):
    raw = item["rawSigned"]
    decoded = json.loads(demo.cast("decode-transaction", "--json", raw))
    demo.check(demo.cast("keccak", raw) == decoded["hash"] == item["hash"] and
               decoded["signer"].lower() == item["signer"].lower() and
               int(decoded["chainId"], 16) == item["chainId"] == 31337,
               "Offline transaction hash, signer or chain ID mismatch")
    return decoded


def verify_receipts(sample):
    buyer = sample["buyer"]
    amount = buyer["requestWETH"]
    expected = {
        "control.spot": (amount, -buyer["spotPaidUSDC"]),
        "control.twinSpot": (amount, -buyer["twinSpotPaidUSDC"]),
        "buyer.exercise": (amount, buyer["cashClaimUSDC"] - buyer["grossStrikeUSDC"]),
    }
    if "existingHolder" in sample:
        holder = sample["existingHolder"]
        expected["holder.cashOnly"] = (0, holder["sameCashClaimUSDC"])
        expected["holder.spotAfterCash"] = (amount, -holder["spotGrossDebitUSDC"])
    transfer = demo.cast("keccak", "Transfer(address,address,uint256)")
    for label, wallet_change in expected.items():
        item = sample["receipts"][label]
        decoded = verify_envelope(item)
        receipt = item["receipt"]
        signer = decoded["signer"].lower()
        demo.check(receipt["blockHash"] == item["blockHash"] and receipt["transactionHash"] == item["hash"]
                   and receipt["from"].lower() == signer and receipt["to"].lower() == decoded["to"].lower()
                   and int(receipt["status"], 16) == item["status"] == 1
                   and int(receipt["gasUsed"], 16) == item["gasUsed"],
                   f"{label}: receipt differs from signed transaction or reported result")
        net = {WETH.lower(): 0, USDC.lower(): 0}
        for log in receipt["logs"]:
            token = log["address"].lower()
            topics = log["topics"]
            if token not in net or len(topics) != 3 or topics[0] != transfer:
                continue
            sender, recipient = ("0x" + topic[-40:].lower() for topic in topics[1:])
            value = int(log["data"], 16)
            net[token] += (value if recipient == signer else 0) - (value if sender == signer else 0)
        base_change, quote_change = net[WETH.lower()], net[USDC.lower()]
        demo.check((base_change, quote_change) == wallet_change, f"{label}: ERC-20 transfers differ from the quote")
        print(f"{label}  {item['hash']}  {signer}  chain {item['chainId']}  "
              f"{Decimal(base_change).scaleb(-18):+f} WETH  {Decimal(quote_change).scaleb(-6):+f} USDC")


class LocalFork(demo.Node):
    """Transactions go exclusively over the Unix socket our child Anvil created in a private directory."""
    def __init__(self, path):
        super().__init__(path)
        self.receipts = {}
        self.actors = self.rpc("eth_accounts")[:4]

    def rpc(self, method, *params):
        if method in ("eth_sendTransaction", "evm_setNextBlockTimestamp", "evm_snapshot", "evm_revert"):
            demo.check(super().rpc("eth_chainId") == "0x7a69", "Expected disposable Anvil chain ID 31337")
        return super().rpc(method, *params)

    def mine(self, label, actor, to, data, value=0):
        demo.check(actor in self.actors, "Invalid local signer")
        self.timestamp += 1
        self.rpc("evm_setNextBlockTimestamp", self.timestamp)
        tx = dict(data=data, gas=hex(15_000_000), gasPrice=hex(GAS_PRICE), value=hex(value))
        tx["from"] = actor
        if to is not None:
            tx["to"] = to
        tx_hash = self.rpc("eth_sendTransaction", tx)
        for _ in range(300):
            receipt = self.rpc("eth_getTransactionReceipt", tx_hash)
            if receipt:
                break
            time.sleep(0.1)
        demo.check(receipt and receipt["status"] == "0x1", f"Local transaction failed at {label}: {tx_hash}")
        signed = self.rpc("eth_getTransactionByHash", tx_hash)
        demo.check(int(signed["r"], 16) and int(signed["s"], 16) and int(signed["chainId"], 16) == 31337,
                   f"Expected a chain-31337 signature at {label}")
        block = self.rpc("eth_getBlockByHash", receipt["blockHash"], False)
        actual_time = int(block["timestamp"], 16)
        demo.check(actual_time == self.timestamp and block["transactions"] == [tx_hash],
                   f"Unexpected local receipt block or timestamp at {label}")
        item = dict(hash=tx_hash, gasUsed=int(receipt["gasUsed"], 16), block=int(receipt["blockNumber"], 16),
                    blockHash=receipt["blockHash"], parentHash=block["parentHash"], timestamp=actual_time,
                    chainId=int(signed["chainId"], 16), signer=actor, status=1)
        if label in ENVELOPES or label in ("safe.create", "safe.funding", "plain.sameMarkWithdrawal",
                                           "plain.afterHistoricalSplit") or label.startswith("writer.redeem."):
            item["rawSigned"] = self.rpc("eth_getRawTransactionByHash", tx_hash)
            item["receipt"] = receipt
            recovered = verify_envelope(item)
            demo.check(recovered["input"] == data and recovered["to"].lower() == to.lower(),
                       "Signed destination or calldata changed")
        self.receipts[label] = item
        return receipt

    def invoke(self, label, actor, to, signature, *args):
        return self.mine(label, actor, to, demo.calldata(signature, *args))


@contextmanager
def fork(close_block):
    with tempfile.TemporaryDirectory(prefix="uhi-eth-fork-", dir="/tmp") as work:
        ipc = Path(work) / "node.ipc"
        # Resolve the endpoint from Foundry's environment interpolation without putting it in the process arguments.
        (Path(work) / "foundry.toml").write_text('[rpc_endpoints]\nuhi_archive = "${UHI_ARCHIVE_RPC}"\n')
        args = ["anvil", "--fork-url", "uhi_archive", "--fork-block-number", str(close_block), "--chain-id", "31337",
                "--host", "127.0.0.1", "--port", "0", "--ipc", str(ipc), "--mnemonic-random", "12", "--quiet"]
        with subprocess.Popen(args, cwd=work, env={**os.environ, "UHI_ARCHIVE_RPC": HISTORICAL_RPC},
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
            try:
                for _ in range(300):
                    if process.poll() is not None:
                        raise RuntimeError("Anvil could not start. Check archive access and Foundry version.")
                    if ipc.exists():
                        break
                    time.sleep(0.1)
                else:
                    raise RuntimeError("Timed out waiting for Anvil IPC")
                yield LocalFork(ipc)
            finally:
                if process.poll() is None:
                    process.terminate()


def sqrt_even_tick(tick):
    # TickMath uses a ceiling for the Q96 boundary. Here both ticks are positive and even.
    demo.check(tick > 0 and tick % 2 == 0, "Expected fixed positive, even ticks")
    denominator = 10_000 ** (tick // 2)
    return (demo.Q96 * 10_001 ** (tick // 2) + denominator - 1) // denominator


def run(n, row, safe_batch=False, presenter=None, *, study=None, before_safe_bid=None, fund_setup=None, safe_funding=2_000 * 10**6, lot_weth=1, expected_fork_hash=CLOSE_HASH, writer_study=None,
        background_ticks=(200000, 202000), writer_liquidity=None):
    if writer_study is not None and (not safe_batch or study is not None or before_safe_bid is not None):
        raise ValueError("The writer comparison requires its own Safe fork run")
    admin, writer, buyer, plain_lp = n.actors
    head = n.rpc("eth_getBlockByNumber", "latest", False)
    close_block = row["closeBlock"]
    demo.check(n.rpc("eth_chainId") == "0x7a69" and int(head["number"], 16) == close_block and head["hash"] == expected_fork_hash,
               "Fork did not start at the pinned Ethereum block")
    n.timestamp = int(head["timestamp"], 16)
    addresses = dict(manager=MANAGER, stateView=STATE, quoter=QUOTER, USDC=USDC, WETH=WETH,
                     factory=demo.FACTORY, v3Router=V3_ROUTER)
    contracts = {name: {"address": addr, "codeBytes": (len(n.rpc("eth_getCode", addr, "latest")) - 2) // 2}
                 for name, addr in addresses.items()}
    demo.check(all(v["codeBytes"] > 0 for v in contracts.values()), "Missing canonical contract")

    def read(address, signature, *args):
        return demo.words(n.call(buyer, address, signature, *args))

    def wallet(actor):
        return [read(token, "balanceOf(address)", actor)[0] for token in (WETH, USDC)]

    def slot(k):
        return read(STATE, "getSlot0(bytes32)", pool_id(k))

    def quote(k, quantity):
        return read(QUOTER, f"quoteExactOutputSingle(({demo.KEY},bool,uint128,bytes))", f"({k},true,{quantity},0x)")

    for address in (STATE, QUOTER):
        demo.check(read(address, "poolManager()")[0] == int(MANAGER, 16), "Unexpected immutable PoolManager")
    demo.check([read(x, "decimals()")[0] for x in (WETH, USDC)] == [18, 6], "Token decimals differ")
    original = key(10, demo.ZERO)
    demo.check(pool_id(original) == HISTORICAL_POOL_ID, "Incorrect historical currencies, fee or spacing")
    anchors = {}
    for label, number in [("open", row["openingBlock"]), ("bid", row["bidBlock"]), ("close", close_block)]:
        tag = hex(number)
        block = archive("eth_getBlockByNumber", tag, False)
        data = demo.calldata("getSlot0(bytes32)", HISTORICAL_POOL_ID)
        pin = {"blockHash": block["hash"], "requireCanonical": True}
        state = demo.words(archive("eth_call", {"to": STATE, "data": data}, pin))
        anchors[label] = dict(block=number, hash=block["hash"], timestamp=int(block["timestamp"], 16), slot0=state)
    opening, bid_mark, closing = (anchors[name]["slot0"] for name in ("open", "bid", "close"))
    demo.check(anchors["close"]["hash"] == expected_fork_hash and slot(original) == closing, "Archive and fork disagree")
    depth = read(STATE, "getLiquidity(bytes32)", HISTORICAL_POOL_ID)[0]

    lo, hi = row["far"], row["near"]
    span = sqrt_even_tick(hi) - sqrt_even_tick(lo)
    assert isinstance(lot_weth, int) and lot_weth >= 1
    background_liquidity = 10 * (10**18 * demo.Q96 // span)
    lot_liquidity = lot_weth * 10**18 * demo.Q96 // span
    if writer_liquidity is not None:
        if type(writer_liquidity) is not int or not 0 < writer_liquidity <= lot_liquidity:
            raise ValueError("Writer liquidity must fit the original lot")
        lot_liquidity = writer_liquidity
    opening_base = (lot_liquidity * span + demo.Q96 - 1) // demo.Q96
    request = 100 * 10**18 * opening_base // RECEIPT_BASE_WEI
    initial_quote = quote(original, request)

    def deploy(name, constructor, *args):
        return n.mine("deploy." + name, admin, None, demo.initcode(name, constructor, *args))["contractAddress"]

    modify = deploy("PoolModifyLiquidityTest", "address", MANAGER)
    swaps = deploy("PoolSwapTest", "address", MANAGER)
    lens = deploy("RangeCallExerciseLens", "")

    def approve(label, owner, token, spender):
        n.invoke("approval." + label, owner, token, "approve(address,uint256)", spender, demo.MAX)

    for label, owner, amt in [("admin", admin, 200), ("writer", writer, lot_weth + 1), ("plainLP", plain_lp, lot_weth + 1)]:
        n.mine("wrap." + label, owner, WETH, demo.calldata("deposit()"), amt * 10**18)
    if fund_setup:
        fund_setup(n, admin, approve)
    else:
        approve("v3", admin, WETH, V3_ROUTER)
        n.invoke("fund.v3Swap", admin, V3_ROUTER, "exactInputSingle((address,address,uint24,address,uint256,uint256,uint160))",
                 f"({WETH},{USDC},500,{admin},{100 * 10**18},{100_000 * 10**6},0)")
    usdc_proceeds = wallet(admin)[1]
    if safe_batch:
        from safe_batch import SafeHolder
        safe = SafeHolder(sys.modules[__name__], n, buyer, read, reference_block=close_block)
        n.invoke("safe.funding", admin, USDC, "transfer(address,uint256)", safe.address, safe_funding)
    else:
        n.invoke("fund.buyer", admin, USDC, "transfer(address,uint256)", buyer, 1_000 * 10**6)

    spacing = next(s for s in (5, 1, 2) if slot(key(s, demo.ZERO))[0] == 0)
    plain = key(spacing, demo.ZERO)
    code = demo.initcode("RangeCallHook", "address,address,address,uint24,int24,uint160,bool,address,uint256",
                         MANAGER, USDC, WETH, 500, spacing, opening[0], "false", admin, 10**6)
    mined = demo.cast("create2", "--no-random", "--threads", 1, "--deployer", demo.FACTORY,
                      "--ends-with", "2040", "--init-code-hash", demo.cast("keccak", code))
    hook = re.search(r"Address:\s*(0x[0-9a-fA-F]{40})", mined).group(1)
    salt = re.search(r"Salt:\s*(0x[0-9a-fA-F]{64})", mined).group(1)
    demo.check(n.rpc("eth_getCode", hook, "latest") == "0x", "Hook target already occupied")
    n.mine("deploy.RangeCallHook", admin, demo.FACTORY, salt + code[2:])
    managed = key(spacing, hook)
    n.invoke("setup.plainPool", admin, MANAGER, f"initialize({demo.KEY},uint160)", plain, opening[0])
    demo.check(slot(managed) == slot(plain) and slot(managed)[0] == opening[0], "Opening states diverged")
    new_open = slot(managed)
    demo.check(read(hook, "poolManager()")[0] == int(MANAGER, 16), "Hook used an unexpected PoolManager")
    for label, who, token, dest in [
        ("backgroundUSDC", admin, USDC, modify), ("backgroundWETH", admin, WETH, modify),
        ("pathUSDC", admin, USDC, swaps), ("pathWETH", admin, WETH, swaps), ("writer", writer, WETH, hook),
        ("plainLP", plain_lp, WETH, modify), ("buyerHook", buyer, USDC, hook), ("buyerSpot", buyer, USDC, swaps)
    ]:
        if not safe_batch or who != buyer:
            approve(label, who, token, dest)
    if safe_batch and writer_study is None:
        if study:
            study.measure_spot_approval(safe, n.timestamp + 2 * 86400)
        safe.approve(hook, n.timestamp + 2 * 86400, 2_000 * 10**6 * lot_weth)

    def position(label, owner, k, low, high, liquidity):
        return n.invoke(label, owner, modify, demo.MODIFY, k, f"({low},{high},{liquidity},{demo.ZERO_WORD})", "0x")

    before = wallet(admin)
    position("seed.hook", admin, managed, *background_ticks, background_liquidity)
    after = wallet(admin)
    position("seed.plain", admin, plain, *background_ticks, background_liquidity)
    background = [a - b for a, b in zip(before, after)]
    demo.check(background == [a - b for a, b in zip(after, wallet(admin))], "Background deposits diverged")
    epoch = n.timestamp
    n.invoke("series.open", admin, hook, "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)",
             lo, hi, epoch + 3600, epoch + 7200, epoch + 86400, study.reserve_bps if study else 20, 2 * lot_weth * 10**18)
    if writer_study is not None:
        writer_study.deposit(n, safe, wallet, hook, modify, plain, lo, hi, lot_liquidity, opening_base, epoch)
    else:
        before = wallet(writer)
        n.invoke("writer.deposit", writer, hook, "deposit(uint256,uint128,uint256)", 1, lot_liquidity, demo.MAX)
        deposited = [a - b for a, b in zip(before, wallet(writer))]
        before = wallet(plain_lp)
        position("plain.deposit", plain_lp, plain, lo, hi, lot_liquidity)
        demo.check(deposited == [a - b for a, b in zip(before, wallet(plain_lp))] == [opening_base, 0], "LP deposits diverged")

    topic = demo.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")

    def move_twins(label, target, zero_for_one, budget):
        deltas = []
        for which, k in (("hook", managed), ("plain", plain)):
            receipt = n.invoke(f"path.{label}.{which}", admin, swaps, demo.SWAP, k,
                               f"({str(zero_for_one).lower()},{-budget},{target})", "(false,false)", "0x")
            log = next(log for log in receipt["logs"] if log["address"].lower() == MANAGER and log["topics"][0] == topic)
            deltas.append(demo.words(log["data"]))
        demo.check(deltas[0] == deltas[1] and deltas[0][2] == target and slot(plain) == slot(managed),
                   "Matched path or quantities diverged")
        # Currency0 and currency1 deltas are signed ABI words from the manager's Swap event.
        return [x - 2**256 if x >= 2**255 else x for x in deltas[0][:2]]

    # Move both hypothetical pools to the archived bid mark before the buyer decides.
    bid_offset = anchors["bid"]["timestamp"] % 86400
    demo.check(bid_offset == row["bidTimeUTC"], "Incorrect archived bid second")
    n.timestamp = epoch + bid_offset - 3
    bid_down = bid_mark[0] < opening[0]
    bid_move = move_twins("bid", bid_mark[0], bid_down, 100_000 * 10**6 if bid_down else 100 * 10**18)
    new_bid = slot(managed)
    close_offset = anchors["close"]["timestamp"] % 86400
    demo.check(slot(original) == closing and quote(original, request) == initial_quote,
               "Local initialization moved the historical spot market")

    if writer_study is not None:
        return writer_study.finish(anchors)
    if before_safe_bid is not None:
        before_safe_bid(safe, hook, managed, plain, swaps, wallet, quote, epoch + close_offset, closing[0])
    if study:
        def close_twins(label):
            n.timestamp = epoch + close_offset - 3
            return move_twins(label, closing[0], True, 100_000 * 10**6)
        def withdraw_plain(label):
            return position(label, plain_lp, plain, lo, hi, -lot_liquidity)
        return study.compare(safe, hook, lens, plain, wallet, quote, close_twins, withdraw_plain,
                             writer, plain_lp, anchors, epoch)
    if safe_batch:
        previous = wallet(safe.address)
        safe.execute("safe.bid", hook, demo.calldata("bid(uint256,uint256,address)",1,10 * 10**6,safe.address))
        premium = previous[1] - wallet(safe.address)[1]
        demo.check(0 < premium <= 10 * 10**6 and wallet(buyer) == [0,0] and
                   read(hook, "balanceOf(address,uint256)",safe.address,1)[0] == 1,
                   "Safe bid payment or direct mint did not reconcile")
        n.timestamp = epoch + close_offset - 3
        move_twins("close", closing[0], True, 100_000 * 10**6)
        demo.check(slot(managed) == slot(plain) and slot(managed)[0] == slot(original)[0] == closing[0],
                   "Managed and ordinary markets differ from the closing mark")
        mark = Decimal(10)**12 * (Decimal(demo.Q96) / closing[0])**2
        def plain_exit(label):
            before = wallet(plain_lp)
            position(label, plain_lp, plain, lo, hi, -lot_liquidity)
            after = wallet(plain_lp)
            return dict(before=before, after=after, proceeds=[a - b for a, b in zip(after, before)])
        markets = {"twin": plain, "historical": original}
        return safe.decide(hook,lens,markets,quote,wallet,3*10**18//4,mark,anchors,premium,writer,plain_exit,presenter=presenter)

    # Branch before the bid. Both alternatives begin with the same balance and two existing allowances.
    snapshot = n.rpc("evm_snapshot")
    saved_time = n.timestamp
    parent_hash = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    initial = wallet(buyer)
    initial_nonce = n.rpc("eth_getTransactionCount", buyer, "latest")
    n.timestamp = epoch + close_offset - 1
    offer = quote(original, request)
    n.invoke("control.spot", buyer, swaps, demo.SWAP, original, f"(true,{request},4295128740)", "(false,false)", "0x")
    spot_after = wallet(buyer)
    debit = initial[1] - spot_after[1]
    demo.check(spot_after[0] - initial[0] == request and debit == offer[0], "Quoted and paid spot amounts diverged")
    post_spot = slot(original)
    demo.check(n.rpc("evm_revert", snapshot), "Could not restore the pre-bid branch")
    n.timestamp = saved_time
    demo.check(n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent_hash and
               wallet(buyer) == initial and n.rpc("eth_getTransactionCount", buyer, "latest") == initial_nonce
               and slot(original) == closing, "Pre-bid portfolio or historical spot changed")
    n.invoke("buyer.bid", buyer, hook, "bid(uint256,uint256,address)", 1, initial[1], buyer)
    premium = initial[1] - wallet(buyer)[1]

    n.timestamp = epoch + close_offset - 3
    close_move = move_twins("close", closing[0], True, 100_000 * 10**6)
    new_close = slot(managed)
    twin_depth = read(STATE, "getLiquidity(bytes32)", pool_id(plain))[0]
    demo.check(twin_depth == read(STATE, "getLiquidity(bytes32)", pool_id(managed))[0] and
               new_close == slot(plain), "Pre-exercise managed and ordinary liquidity or price differs")
    # Price an exact-output buy on the ordinary twin from the very same pre-exercise parent.
    comparison_parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    comparison_time = n.timestamp
    snapshot = n.rpc("evm_snapshot")
    twin_before = wallet(buyer)
    twin_quote = quote(plain, request)
    n.invoke("control.twinSpot", buyer, swaps, demo.SWAP, plain, f"(true,{request},4295128740)", "(false,false)", "0x")
    twin_after = wallet(buyer)
    twin_debit = twin_before[1] - twin_after[1]
    demo.check(twin_after[0] - twin_before[0] == request and twin_debit == twin_quote[0],
               "Twin quote or exact-output debit diverged")
    twin_after_price = slot(plain)
    demo.check(n.rpc("evm_revert", snapshot), "Could not restore pre-exercise fork")
    n.timestamp = comparison_time
    demo.check(n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == comparison_parent and
               wallet(buyer) == twin_before and slot(plain) == new_close, "Twin swap affected the option branch")
    encoded = n.call(buyer, lens, "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)",
                     hook, 1, request, request, 0, "0x")
    values = demo.words(encoded)
    raw = bytes.fromhex(encoded[2:])
    offset = values[7]
    length = int.from_bytes(raw[offset:offset + 32], "big")
    data = "0x" + raw[offset + 32:offset + 32 + length].hex()
    def holder_right():
        return read(hook, "balanceOf(address,uint256)", buyer, 1)[0]

    def native_wei():
        return int(n.rpc("eth_getBalance", buyer, "latest"), 16)

    # A holder already paid the premium. Execute both ways of receiving equal WETH from this exact parent.
    before = wallet(buyer)
    before_holder = before
    native_before = native_wei()
    nonce_before = n.rpc("eth_getTransactionCount", buyer, "latest")
    demo.check(holder_right() == 1, "Expected a live holder right")
    snapshot = n.rpc("evm_snapshot")
    n.invoke("holder.cashOnly", buyer, hook, "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)",
             1, 0, 0, values[1], 0, "0x")
    cash_wallet = wallet(buyer)
    native_after_cash = native_wei()
    cash_receipt = n.receipts["holder.cashOnly"]
    demo.check(cash_wallet == [before[0], before[1] + values[1]] and holder_right() == 0 and
               slot(plain) == new_close and read(STATE, "getLiquidity(bytes32)", pool_id(plain))[0] == twin_depth,
               "Cash claim, consumed right or untouched twin differs")
    holder_spot_quote = quote(plain, request)[0]
    demo.check(holder_spot_quote == twin_debit, "Cash settlement changed the twin's executable quote")
    n.invoke("holder.spotAfterCash", buyer, swaps, demo.SWAP, plain, f"(true,{request},4295128740)", "(false,false)", "0x")
    holder_spot = n.receipts["holder.spotAfterCash"]
    alternative_wallet = wallet(buyer)
    native_after_alternative = native_wei()
    alternative_gas = cash_receipt["gasUsed"] + holder_spot["gasUsed"]
    demo.check(alternative_wallet == [cash_wallet[0] + request, cash_wallet[1] - holder_spot_quote] and
               holder_right() == 0 and slot(plain) == twin_after_price and
               native_before - native_after_cash == GAS_PRICE * cash_receipt["gasUsed"] and
               native_after_cash - native_after_alternative == GAS_PRICE * holder_spot["gasUsed"] and
               holder_spot["parentHash"] == cash_receipt["blockHash"] and
               holder_spot["timestamp"] == cash_receipt["timestamp"] + 1,
               "Cash-plus-spot balances, gas, mark or block sequence differs")
    demo.check(n.rpc("evm_revert", snapshot), "Could not restore holder choice")
    n.timestamp = comparison_time
    demo.check(n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == comparison_parent and
               wallet(buyer) == before and native_wei() == native_before and holder_right() == 1 and
               n.rpc("eth_getTransactionCount", buyer, "latest") == nonce_before and slot(plain) == slot(managed) == new_close,
               "Original holder portfolio, nonce or decision marks changed")
    n.mine("buyer.exercise", buyer, hook, data)
    after = wallet(buyer)
    bought, claim, strike = values[:3]
    demo.check(bought == after[0] - before[0] == request and before[1] - after[1] == strike - claim,
               "Signed delivery or transfer disagrees with the exercise lens")
    buyer_after = after
    physical = n.receipts["buyer.exercise"]
    native_after_physical = native_wei()
    holder_gas_saved = alternative_gas - physical["gasUsed"]
    holder_usdc_saved = after[1] - alternative_wallet[1]
    demo.check(holder_right() == 0 and after[0] == alternative_wallet[0] and holder_usdc_saved == twin_debit - strike and
               physical["parentHash"] == cash_receipt["parentHash"] == comparison_parent and
               physical["timestamp"] == cash_receipt["timestamp"] and physical["signer"] == cash_receipt["signer"] == holder_spot["signer"] and
               native_before - native_after_physical == GAS_PRICE * physical["gasUsed"],
               "Alternatives lack the same starting holder, mark, delivery or final rights")
    demo.check(n.receipts["buyer.exercise"]["timestamp"] == n.receipts["control.spot"]["timestamp"] == epoch + close_offset
               and n.receipts["buyer.bid"]["timestamp"] == epoch + bid_offset, "Decision timestamps diverged")
    demo.check(n.receipts["buyer.exercise"]["parentHash"] == n.receipts["control.twinSpot"]["parentHash"] and
               n.receipts["control.twinSpot"]["timestamp"] == epoch + close_offset, "Twin decision blocks diverged")
    before = wallet(writer)
    n.invoke("writer.redeem", writer, hook, "redeem(uint256)", 1)
    redemption = [a - b for a, b in zip(wallet(writer), before)]
    before = wallet(plain_lp)
    position("plain.withdraw", plain_lp, plain, lo, hi, -lot_liquidity)
    ordinary = [a - b for a, b in zip(wallet(plain_lp), before)]
    demo.check(redemption == [ordinary[0] - request, ordinary[1] + premium + strike - claim],
               "Matched LP principal, swap fees and option transfer failed to reconcile")
    spot_gas = n.receipts["control.spot"]["gasUsed"]
    option_gas = sum(n.receipts[label]["gasUsed"] for label in ("buyer.bid", "buyer.exercise"))
    mark = Decimal(10)**12 * (Decimal(demo.Q96) / closing[0])**2
    advantage = (Decimal(debit) - (initial[1] - buyer_after[1])) / 10**6
    additional_gas = option_gas - spot_gas
    return dict(chainId=31337, anchors=anchors, contracts=contracts, historicalPoolId=HISTORICAL_POOL_ID,
                historicalLiquidity=depth, hookedPool=managed, plainPool=plain, newPoolOpen=new_open,
                newPoolBid=new_bid, newPoolClose=new_close, localEpoch=epoch, spotAfterPurchase=post_spot, twinActiveLiquidity=twin_depth, twinAfterPurchase=twin_after_price, lotTicks=[lo, hi], lotLiquidity=lot_liquidity,
                pricePathSwapDeltasUSDC_WETH=dict(bid=bid_move, close=close_move), rawUnits="WETH 18 / USDC 6",
                localFunding=dict(adminWrapETH=200, eachLPWrapETH=2, v3InputETH=100, v3OutputUSDC=usdc_proceeds,
                                  buyerWallet=initial, perPoolBackgroundDepositWETH_USDC=background, eachLPDeposit=deposited),
                buyer=dict(requestWETH=request, spotFinalWalletWETH_USDC=spot_after, optionFinalWalletWETH_USDC=buyer_after,
                           twinSpotQuoteUSDC=twin_quote[0], twinSpotPaidUSDC=twin_debit,
                           twinSpotGas=n.receipts["control.twinSpot"]["gasUsed"],
                           historicalMinusTwinSpotUSDC=debit-twin_debit, twinSpotMinusFullOptionUSDC=twin_debit-premium-strike+claim,
                           spotQuoteUSDC=offer[0], spotPaidUSDC=debit, quoterGasEstimate=offer[1],
                           premiumUSDC=premium, grossStrikeUSDC=strike, cashClaimUSDC=claim, exerciseDebitUSDC=strike-claim,
                           bidAndExerciseUSDC=initial[1]-buyer_after[1], spotGas=spot_gas, bidAndExerciseGas=option_gas,
                           markUSDCperWETH=str(mark), advantageBeforeGasUSDC=str(advantage),
                           advantageAt1GweiUSDC=str(advantage-Decimal(additional_gas)*mark/10**9),
                           breakEvenGasGwei=str(advantage*10**9/(additional_gas*mark))),
                existingHolder=dict(signer=buyer, parentHash=comparison_parent, decisionTimestamp=physical["timestamp"],
                                    beforeWETH_USDC=before_holder, afterCashWETH_USDC=cash_wallet,
                                    afterCashAndSpotWETH_USDC=alternative_wallet, afterPhysicalWETH_USDC=buyer_after,
                                    startingSlot0=new_close, twinAfterSpot=twin_after_price, sameCashClaimUSDC=claim,
                                    spotGrossDebitUSDC=holder_spot_quote, cashAndSpotNetDebitUSDC=before_holder[1]-alternative_wallet[1],
                                    physicalNetDebitUSDC=strike-claim, physicalGas=physical["gasUsed"], cashAndSpotGas=alternative_gas,
                                    physicalGasSaving=holder_gas_saved, physicalTokenSavingUSDC=holder_usdc_saved,
                                    nativeBeforeWei=native_before, nativeAfterCashWei=native_after_cash,
                                    nativeAfterCashAndSpotWei=native_after_alternative, nativeAfterPhysicalWei=native_after_physical,
                                    nativeGasPriceWei=GAS_PRICE, physicalNativeGasCostWei=GAS_PRICE*physical["gasUsed"],
                                    cashAndSpotNativeGasCostWei=GAS_PRICE*alternative_gas,
                                    savingAt1GweiUSDC=str(Decimal(holder_usdc_saved)/10**6 + Decimal(holder_gas_saved)*mark/10**9)),
                writer=dict(hookOutputWETH_USDC=redemption, plainOutputWETH_USDC=ordinary),
                gasPriceWei=GAS_PRICE, receipts=n.receipts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", type=Path, metavar="JSON", help="verify the captured signed envelopes offline with cast")
    parser.add_argument("--safe", action="store_true", help="compare two signed atomic Safe batches on the private fork")
    parser.add_argument("--present", action="store_true", help="pause before authorizing the matched-pool Safe exercise")
    parser.add_argument("--evidence", type=Path, metavar="JSON", help="save this run's full evidence in a new file")
    options = parser.parse_args()
    if options.present and (not options.safe or options.verify):
        parser.error("--present requires a live local --safe run")
    if options.evidence and (options.verify or options.evidence.exists()):
        parser.error("--evidence needs a new path for a live run")
    if options.verify:
        sample = json.loads(options.verify.read_text())
        if "safeSignatures" in sample:
            from safe_batch import verify
            verify(sys.modules[__name__], sample)
        else:
            verify_receipts(sample)
        return
    data = json.loads((ROOT / "research/v4-holdout/results.json").read_text())
    physical = next(day["call"]["119"] for day in data["daily"] if day["call"]["119"]["exactOutcome"] == "exercise")
    demo.check(physical["date"] == "2026-11-15" and physical["closeBlock"] == 26423850, "Holdout selection changed")
    subprocess.run(["forge", "build", "--quiet"], cwd=ROOT, env={**os.environ, "FOUNDRY_PROFILE": "default"}, check=True)
    presenter = None
    if options.present:
        import safe_present as presenter
    with fork(physical["closeBlock"]) as node:
        result = run(node, physical, options.safe, presenter)
    if options.evidence:
        with options.evidence.open("x") as output:
            json.dump(result, output, indent=2)
            output.write("\n")
    if presenter is None:
        print(json.dumps(result, indent=2))
    else:
        presenter.report(result)
        if options.evidence:
            print(f"Evidence       {options.evidence}")


if __name__ == "__main__":
    main()
