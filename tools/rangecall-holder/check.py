#!/usr/bin/env python3
"""Exercise the read-only CLI against both BASE orders on canonical v4 core/periphery bytecode in local Anvil."""

from contextlib import contextmanager, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "demo/rangecall"))
import run as demo
import compare as holder_cli


@contextmanager
def local_chain():
    with tempfile.TemporaryDirectory(prefix="holder-check-", dir="/tmp") as folder:
        ipc = Path(folder) / "node.ipc"
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        args = [
            "anvil",
            "--port",
            str(port),
            "--host",
            "127.0.0.1",
            "--ipc",
            str(ipc),
            "--chain-id",
            "31337",
            "--hardfork",
            "cancun",
            "--timestamp",
            str(demo.GENESIS),
            "--mnemonic-random",
            "12",
            "--quiet",
        ]
        with subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as child:
            try:
                for _ in range(200):
                    if child.poll() is not None:
                        raise RuntimeError("Local Anvil could not start")
                    if ipc.exists():
                        break
                    time.sleep(0.05)
                node = demo.Node(ipc)
                demo.check(node.rpc("eth_chainId") == "0x7a69", "Unexpected local chain")
                yield node, f"http://127.0.0.1:{port}"
            finally:
                child.terminate()


def check_optional_decimals(url, reference):
    options = SimpleNamespace(
        chain_id=31337,
        quoter=reference["spot"]["quoter"],
        hook=reference["hook"],
        lens=reference["lens"],
        holder=reference["holder"],
        series=1,
        block=reference["block"]["hash"],
        spot_fee=500,
        spot_spacing=10,
        spot_pool_id=None,
        base_raw=reference["requestedBaseRaw"],
        base=None,
    )
    source = holder_cli.rpc_transport(url)
    missing = {reference["baseToken"], reference["quoteToken"]}

    def rpc(method, *params):
        if method == "eth_call" and params[0]["data"] == "0x313ce567" and params[0]["to"] in missing:
            if params[0]["to"] == reference["baseToken"]:
                return "0x"  # Optional selector returned no ABI value.
            raise holder_cli.Reverted("No decimals selector")
        return source(method, *params)

    raw = holder_cli.decision(rpc, options)
    demo.check(
        raw["baseDecimals"] is None
        and raw["quoteDecimals"] is None
        and raw["physical"] == reference["physical"]
        and raw["cashPlusSpot"] == reference["cashPlusSpot"],
        "Metadata changed a raw-unit exercise decision",
    )
    with redirect_stdout(StringIO()) as display:
        holder_cli.present(raw)
    demo.check(
        f"{options.base_raw} raw BASE units" in display.getvalue()
        and f"{raw['physical']['netQuoteRaw']} raw QUOTE units" in display.getvalue(),
        "Missing decimals must leave human amounts unscaled",
    )
    options.base_raw, options.base = None, "100"
    try:
        holder_cli.decision(rpc, options)
    except ValueError as exc:
        demo.check("--base-raw" in str(exc), "Missing BASE decimals did not identify the available input")
    else:
        raise AssertionError("Decimal BASE input needs known BASE decimals")
    missing.remove(reference["baseToken"])
    demo.check(
        holder_cli.decision(rpc, options)["comparison"] == raw["comparison"],
        "Missing QUOTE metadata blocked a decimal BASE order",
    )


def check_order(n, url, base0):
    admin, writer, holder, trader = n.rpc("eth_accounts")[:4]

    def deploy(name, signature, *args):
        return n.tx(admin, demo.initcode(name, signature, *args))["contractAddress"]

    manager = deploy("PoolManager", "address", admin)
    modify = deploy("PoolModifyLiquidityTest", "address", manager)
    swaps = deploy("PoolSwapTest", "address", manager)
    quoter = deploy("V4Quoter", "address", manager)
    lens = deploy("RangeCallExerciseLens", "")
    c0, c1 = sorted(
        [deploy("MockERC20", "string,string,uint8", name, name, 18) for name in ("A", "B")], key=str.lower
    )
    base, quote = (c0, c1) if base0 else (c1, c0)
    code = demo.initcode(
        "RangeCallHook",
        "address,address,address,uint24,int24,uint160,bool,address,uint256",
        manager,
        c0,
        c1,
        500,
        10,
        demo.Q96,
        str(base0).lower(),
        admin,
        10**6,
    )
    mined = demo.cast(
        "create2",
        "--no-random",
        "--threads",
        1,
        "--deployer",
        demo.FACTORY,
        "--ends-with",
        "2040",
        "--init-code-hash",
        demo.cast("keccak", code),
    )
    hook = re.search(r"Address:\s*(0x[0-9a-fA-F]{40})", mined).group(1)
    salt = re.search(r"Salt:\s*(0x[0-9a-fA-F]{64})", mined).group(1)
    n.tx(admin, salt + code[2:], demo.FACTORY)
    managed = f"({c0},{c1},500,10,{hook})"
    plain = f"({c0},{c1},500,10,{demo.ZERO})"
    n.send(admin, manager, f"initialize({demo.KEY},uint160)", plain, demo.Q96)
    for account, token, amount, spenders in [
        (admin, base, 10**7, [modify]),
        (admin, quote, 10**7, [modify]),
        (trader, quote, 10**7, [swaps]),
        (writer, base, 5_000, [modify, hook]),
        (holder, quote, 10_000, [hook, swaps]),
    ]:
        n.send(admin, token, "mint(address,uint256)", account, amount * demo.UNIT)
        for spender in spenders:
            n.send(account, token, "approve(address,uint256)", spender, demo.MAX)

    def position(actor, pool, lo, hi, liquidity):
        return n.send(actor, modify, demo.MODIFY, pool, f"({lo},{hi},{liquidity},{demo.ZERO_WORD})", "0x")

    liquidity = 50_000 * demo.UNIT
    for pool in (plain, managed):
        position(admin, pool, -6000, 6000, 10 * liquidity)
    start = n.timestamp + 3600
    lo, hi = (200, 690) if base0 else (-690, -200)
    n.send(
        admin,
        hook,
        "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)",
        lo,
        hi,
        start,
        start + 3600,
        start + 86400,
        20,
        10_000 * demo.UNIT,
    )
    n.send(writer, hook, "deposit(uint256,uint128,uint256)", 1, liquidity, demo.MAX)
    position(writer, plain, lo, hi, liquidity)
    n.timestamp = start + 1800 - 1
    n.send(holder, hook, "bid(uint256,uint256,address)", 1, demo.MAX, holder)
    request = 100 * demo.UNIT

    def read(to, sig, *args):
        return demo.words(n.call(holder, to, sig, *args))

    def wallet():
        return [read(token, "balanceOf(address)", holder)[0] for token in (base, quote)]

    def compare(amount=request, who=holder, block=None, spacing=10, expected_pool=None):
        head = n.rpc("eth_getBlockByNumber", "latest", False)
        pinned = block or head
        # Historical comparisons revisit an exact hash. Fresh comparisons exercise numeric input.
        reference = pinned["hash"] if block else str(int(head["number"], 16))
        args = [
            sys.executable,
            str(HERE / "compare.py"),
            "--rpc",
            url,
            "--block",
            reference,
            "--hook",
            hook,
            "--lens",
            lens,
            "--holder",
            who,
            "--series",
            "1",
            "--base-raw",
            str(amount),
            "--quoter",
            quoter,
            "--spot-spacing",
            str(spacing),
            "--spot-fee",
            "500",
        ]
        if expected_pool is not None:
            args.extend(["--spot-pool-id", expected_pool])
            mismatch = subprocess.run(args, capture_output=True, text=True)
            demo.check(
                mismatch.returncode != 0 and "Expected spot pool ID" in mismatch.stderr,
                "A foreign expected pool ID was accepted",
            )
            return
        result = json.loads(subprocess.check_output(args, text=True))
        demo.check(result["series"] == "1", "Series id must survive JSON decoding without precision loss")
        for group in (result, result["physical"], result["cashPlusSpot"], result["comparison"]):
            for key, value in group.items():
                if key.endswith("Raw"):
                    demo.check(
                        isinstance(value, str) and value == str(int(value)), "Expected decimal token units"
                    )
                    group[key] = int(value)
        demo.check(
            result["block"]["hash"] == pinned["hash"]
            and n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == head["hash"],
            "CLI mutated the local chain or quoted a different block",
        )
        return result

    first = compare()
    demo.check(
        first["physical"]["status"] == "simulated"
        and first["cashPlusSpot"]["status"] == "unavailable"
        and read(hook, "quote(uint256)", 1)[1] == 0,
        "A zero claim must disable cash-only exercise",
    )

    direction = str(not base0).lower()
    target = demo.Q96 * 102 // 100 if base0 else demo.Q96 * 100 // 102
    for pool in (managed, plain):
        n.send(
            trader,
            swaps,
            demo.SWAP,
            pool,
            f"({direction},{-1_000_000 * demo.UNIT},{target})",
            "(false,false)",
            "0x",
        )

    parent = n.rpc("eth_getBlockByNumber", "latest", False)
    parent_time = n.timestamp
    both = compare()
    if base0:
        check_optional_decimals(url, both)
    p, cs = both["physical"], both["cashPlusSpot"]
    demo.check(
        both["phase"] == "Live"
        and both["holderRight"] == 1
        and both["baseToken"].lower() == base.lower()
        and both["quoteToken"].lower() == quote.lower()
        and both["requestedBaseRaw"] == request
        and both["spot"]["zeroForOne"] == (not base0)
        and p["status"] == "simulated"
        and cs["status"] == "conditional",
        "Wrong asset orientation, owner, amount or executable alternatives",
    )
    before = wallet()
    absent = compare(read(hook, "quote(uint256)", 1)[2] + 1)
    demo.check(
        absent["physical"]["status"] == "unavailable"
        and "transaction" not in absent["physical"]
        and absent["cashPlusSpot"]["status"] == "conditional"
        and "physicalSavingRaw" not in absent["comparison"],
        "A partial fill was treated as comparable to the full-size swap",
    )
    compare(expected_pool=demo.ZERO_WORD)
    no_spot = compare(spacing=11)
    demo.check(
        no_spot["physical"]["status"] == "simulated"
        and no_spot["cashPlusSpot"]["status"] == "unavailable"
        and "physicalSavingRaw" not in no_spot["comparison"],
        "A missing ordinary pool invalidated the wrong route",
    )
    wrong = compare(who=trader)
    demo.check(
        wrong["holderRight"] == 0
        and wrong["physical"]["status"] == wrong["cashPlusSpot"]["status"] == "unavailable",
        "A non-holder was offered an exercise",
    )
    coded_holder = compare(who=hook)
    demo.check(
        "walletExecution" in coded_holder and coded_holder["holderRight"] == 0,
        "An address with code should identify its wallet execution boundary",
    )
    snapshot = n.rpc("evm_snapshot")
    n.send(holder, quote, "transfer(address,uint256)", admin, before[1])
    no_funds = compare()
    demo.check(
        no_funds["physical"]["status"] == no_funds["cashPlusSpot"]["status"] == "unavailable"
        and "physicalSavingRaw" not in no_funds["comparison"],
        "A route exceeded the wallet and available cash claim",
    )
    payout_funded = compare(demo.UNIT)
    demo.check(
        payout_funded["physical"]["status"] == "simulated"
        and payout_funded["cashPlusSpot"]["status"] == "conditional"
        and payout_funded["physical"]["netQuoteRaw"] < 0
        and payout_funded["cashPlusSpot"]["netQuoteRaw"] < 0,
        "A positive cash payout can fund a small spot order despite an empty initial quote wallet",
    )
    demo.check(n.rpc("evm_revert", snapshot), "Could not restore holder balance")
    n.timestamp = parent_time
    # A missed deadline can close without payout even when the swap path had accrued a live cash claim.
    snapshot = n.rpc("evm_snapshot")
    n.timestamp = start + 86401
    n.rpc("evm_setNextBlockTimestamp", n.timestamp)
    n.rpc("evm_mine")
    lapsed = compare()
    demo.check(
        lapsed["phase"] == "Lapsed"
        and lapsed["holderRight"] == 1
        and lapsed["cashPlusSpot"]["status"] == "unavailable",
        "A lapse was presented as a funded cap",
    )
    n.send(trader, hook, "close(uint256)", 1)
    expired = compare()
    demo.check(
        expired["phase"] == "Expired"
        and expired["holderRight"] == 0
        and expired["cashPlusSpot"]["status"] == "unavailable",
        "An expired right was offered a claim",
    )
    demo.check(n.rpc("evm_revert", snapshot), "Could not restore the pre-expiry decision")
    n.timestamp = parent_time

    # Once an ordinary swap crosses the cap, claim() pays the amount frozen in the receipt.
    snapshot = n.rpc("evm_snapshot")
    beyond = demo.Q96 * 104 // 100 if base0 else demo.Q96 * 100 // 104
    for pool in (managed, plain):
        n.send(
            trader,
            swaps,
            demo.SWAP,
            pool,
            f"({direction},{-1_000_000 * demo.UNIT},{beyond})",
            "(false,false)",
            "0x",
        )
    capped = compare()
    cap_route = capped["cashPlusSpot"]
    cap_amount = read(hook, "receipt(uint256)", 1)[9]
    demo.check(
        cap_amount > 0
        and read(hook, "quote(uint256)", 1)[1:4] == [0, 0, 0]
        and capped["phase"] == "KnockedOut"
        and capped["physical"]["status"] == "unavailable"
        and capped["remainingBaseRaw"] == 0
        and "physicalSavingRaw" not in capped["comparison"]
        and cap_route["status"] == "conditional"
        and cap_route["cashAction"] == "claim(uint256)"
        and cap_route["cashClaimRaw"] == cap_amount
        and cap_route["cashTransaction"]
        == {
            "from": holder.lower(),
            "to": hook.lower(),
            "data": demo.calldata("claim(uint256)", 1),
            "value": "0x0",
        },
        "Expected the funded claim and an ordinary spot quote after cap",
    )
    no_pool = compare(spacing=11)["cashPlusSpot"]
    demo.check(
        no_pool["status"] == "unavailable" and no_pool["cashTransaction"] == cap_route["cashTransaction"],
        "A missing ordinary market hid a valid standalone cap claim",
    )
    n.timestamp = start + 86401
    n.rpc("evm_setNextBlockTimestamp", n.timestamp)
    n.rpc("evm_mine")
    demo.check(
        compare()["cashPlusSpot"] == cap_route, "A funded cap payout changed when its original term ended"
    )
    before_cap = wallet()
    claim_receipt = n.tx(holder, cap_route["cashTransaction"]["data"], hook)
    demo.check(
        wallet() == [before_cap[0], before_cap[1] + cap_amount]
        and read(hook, "receipt(uint256)", 1)[10] == 1,
        "Funded claim and signed wallet payout differ",
    )
    paid = compare()
    demo.check(
        paid["phase"] == "KnockedOut"
        and paid["holderRight"] == 0
        and paid["cashPlusSpot"]["status"] == "unavailable"
        and "cashTransaction" not in paid["cashPlusSpot"],
        "A spent cap claim remained available",
    )
    limit = demo.MAX_SQRT_PRICE_MINUS_ONE if base0 else 4295128740
    cap_spot = n.send(
        holder, swaps, demo.SWAP, plain, f"({direction},{request},{limit})", "(false,false)", "0x"
    )
    for receipt, destination, payload in (
        (claim_receipt, hook, cap_route["cashTransaction"]["data"]),
        (
            cap_spot,
            swaps,
            demo.calldata(demo.SWAP, plain, f"({direction},{request},{limit})", "(false,false)", "0x"),
        ),
    ):
        signed = n.rpc("eth_getTransactionByHash", receipt["transactionHash"])
        demo.check(
            signed["from"].lower() == holder.lower()
            and signed["to"].lower() == destination.lower()
            and signed["input"] == payload
            and all(int(signed[field], 16) for field in ("r", "s")),
            "Cap-route transaction signer, destination, calldata or signature differs",
        )
    demo.check(
        wallet() == [before_cap[0] + request, before_cap[1] - cap_route["netQuoteRaw"]]
        and cap_route["spotInputRaw"] - cap_amount == cap_route["netQuoteRaw"],
        "Signed cap-claim plus spot wallet and tool disagree",
    )
    demo.check(n.rpc("evm_revert", snapshot), "Could not restore pre-cap decision")
    n.timestamp = parent_time

    # The lens can quote a price even if the wallet cannot transfer the net strike to the hook.
    snapshot = n.rpc("evm_snapshot")
    n.send(holder, quote, "approve(address,uint256)", hook, 0)
    no_allowance = compare()
    demo.check(
        no_allowance["physical"]["status"] == "unavailable"
        and no_allowance["cashPlusSpot"]["status"] == "conditional",
        "Missing hook allowance was overlooked, or incorrectly blocked a cash payout",
    )
    demo.check(n.rpc("evm_revert", snapshot), "Could not restore holder allowance")
    n.timestamp = parent_time
    snapshot = n.rpc("evm_snapshot")
    physical = n.tx(holder, p["transaction"]["data"], hook)
    after_physical = wallet()
    demo.check(
        after_physical == [before[0] + request, before[1] - p["netQuoteRaw"]],
        "Physical wallet and CLI differ",
    )
    consumed = compare()
    demo.check(
        consumed["phase"] == "Exercised"
        and consumed["physical"]["status"] == consumed["cashPlusSpot"]["status"] == "unavailable",
        "Consumed series remained exercisable",
    )
    demo.check(compare(block=parent) == both, "Delayed evaluation of the pinned decision changed")
    demo.check(n.rpc("evm_revert", snapshot), "Could not restore holder decision parent")
    n.timestamp = parent_time
    cash = n.tx(holder, cs["cashTransaction"]["data"], hook)
    demo.check(
        wallet() == [before[0], before[1] + cs["cashClaimRaw"]],
        "Signed cash-only exercise paid a different claim",
    )
    limit = 4295128740 if not base0 else demo.MAX_SQRT_PRICE_MINUS_ONE
    spot = n.send(holder, swaps, demo.SWAP, plain, f"({direction},{request},{limit})", "(false,false)", "0x")
    after_spot = wallet()
    demo.check(
        after_spot == [before[0] + request, before[1] - cs["netQuoteRaw"]]
        and before[1] + cs["cashClaimRaw"] - after_spot[1] == cs["spotInputRaw"]
        and after_physical[1] - after_spot[1] == both["comparison"]["physicalSavingRaw"]
        and read(hook, "balanceOf(address,uint256)", holder, 1)[0] == 0,
        "Cash-plus-spot wallet and CLI differ",
    )
    blocks = [n.rpc("eth_getBlockByHash", rec["blockHash"], False) for rec in (cash, spot)]
    demo.check(
        blocks[0]["parentHash"] == parent["hash"]
        and blocks[1]["parentHash"] == cash["blockHash"]
        and physical["blockNumber"] == cash["blockNumber"],
        "Holder alternatives were not sibling executions",
    )
    return dict(
        baseIsCurrency0=base0,
        requestedBaseRaw=request,
        physicalNetQuoteRaw=p["netQuoteRaw"],
        cashPlusSpotNetQuoteRaw=cs["netQuoteRaw"],
        physicalSavingRaw=both["comparison"]["physicalSavingRaw"],
        capClaimRaw=cap_amount,
        capSpotInputRaw=cap_route["spotInputRaw"],
        capNetQuoteRaw=cap_route["netQuoteRaw"],
        capClaimGas=int(claim_receipt["gasUsed"], 16),
        capSpotGas=int(cap_spot["gasUsed"], 16),
        signedGas=dict(
            physical=int(physical["gasUsed"], 16),
            cash=int(cash["gasUsed"], 16),
            spot=int(spot["gasUsed"], 16),
        ),
    )


if __name__ == "__main__":
    subprocess.run(
        ["forge", "build", "--quiet"], cwd=ROOT, env={**os.environ, "FOUNDRY_PROFILE": "default"}, check=True
    )
    results = []
    for order in (True, False):
        with local_chain() as (node, endpoint):
            results.append(check_order(node, endpoint, order))
    print(json.dumps(results, indent=2))
