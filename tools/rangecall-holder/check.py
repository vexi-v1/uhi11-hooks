#!/usr/bin/env python3
"""Exercise the read-only CLI against both BASE orders on canonical v4 core/periphery bytecode in local Anvil."""

from contextlib import contextmanager, redirect_stdout
from io import StringIO
from fractions import Fraction
import json
import math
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
        demo.HOOK_CONSTRUCTOR,
        manager,
        c0,
        c1,
        500,
        10,
        demo.Q96,
        str(base0).lower(),
        admin,
        10**6,
        0,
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
    n.rpc("evm_setNextBlockTimestamp", n.timestamp)
    n.rpc("evm_mine")
    request = 100 * demo.UNIT

    def read(to, sig, *args):
        return demo.words(n.call(holder, to, sig, *args))

    def lens_receipt():
        # The lens receipt, cross-checked against the lens-free decoder the user tools use.
        words = read(lens, demo.LENS_RECEIPT, hook, 1)
        demo.check(
            len(words) == demo.RECEIPT_WORDS and demo.read_receipt(read, hook, 1) == words,
            "The seriesSlots decoder disagrees with the lens receipt",
        )
        return words

    def wallet():
        return [read(token, "balanceOf(address)", holder)[0] for token in (base, quote)]

    def compare(amount=request, who=holder, block=None, spacing=10, expected_pool=None, liquidate=False, before_bid=False, entry_budget=None, budget=None, minimum=None, decimal_budget=False, bid_change_gas=None, gas_error=None):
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
            "--holder",
            who,
            "--series",
            "1",
            "--quoter",
            quoter,
            "--spot-spacing",
            str(spacing),
            "--spot-fee",
            "500",
        ]
        args.extend(["--before-bid"] if before_bid else ["--lens", lens])
        if entry_budget is not None:
            args.extend(["--entry-budget-raw", str(entry_budget)])
        if bid_change_gas is not None:
            args.extend(["--bid-change-gas-quote-raw", str(bid_change_gas)])
        if budget is not None:
            args.extend(["--quote-budget" if decimal_budget else "--quote-budget-raw", str(budget)])
            if minimum is not None:
                args.extend(["--min-base-raw", str(minimum)])
        else:
            args.extend(["--liquidate"] if liquidate else ["--base-raw", str(amount)])
        if gas_error:
            rejected = subprocess.run(args, capture_output=True, text=True)
            assert rejected.returncode == 2 and gas_error in rejected.stderr and not rejected.stdout
            return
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
        for group in (
            result,
            result.get("spotOnly", {}),
            result.get("inventoryPlusSpot", {}),
            result.get("physical", {}),
            result.get("cashPlusSpot", {}),
            result.get("cashOnly", {}),
            result.get("exerciseAndSell", {}),
            result.get("partialPlusSpot", {}),
            result.get("comparison", {}),
            result.get("bid", {}),
            result.get("spotFull", {}),
            result.get("spotAtPremium", {}),
            result.get("spotAtEntryBudget", {}),
            result.get("spotWithBidChange", {}),
        ):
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

    def execute_budget(report, names):
        before = wallet()
        for name in names:
            snap, timestamp = n.rpc("evm_snapshot"), n.timestamp
            row = report[name]
            assert row["status"] in ("simulated", "conditional", "hold")
            q, strike, claim = (row[k] for k in ("exerciseBaseRaw", "grossStrikeRaw", "cashClaimRaw"))
            if name != "spotOnly":
                if report["phase"] == "KnockedOut":
                    n.send(holder, hook, "claim(uint256)", 1)
                else:
                    n.send(holder, hook, holder_cli.EXERCISE, 1, q, q, claim, strike, "0x")
            if row["spotInputRaw"]:
                limit = demo.MAX_SQRT_PRICE_MINUS_ONE if base0 else 4295128740
                n.send(
                    holder,
                    swaps,
                    demo.SWAP,
                    plain,
                    f"({str(not base0).lower()},{-row['spotInputRaw']},{limit})",
                    "(false,false)",
                    "0x",
                )
            actual = wallet()
            assert [actual[0] - before[0], before[1] - actual[1]] == [
                row["baseReceivedRaw"],
                report["closingBudgetRaw"],
            ]
            assert read(hook, "balanceOf(address,uint256)", holder, 1)[0] == int(name == "spotOnly")
            assert n.rpc("evm_revert", snap)
            n.timestamp = timestamp

    entry = compare(before_bid=True)
    bid = entry["bid"]
    assert bid["status"] == "simulated" and bid["balanceCoversSpend"] and bid["allowanceCoversSpend"]
    assert bid["baseReceivedNowRaw"] == 0 and bid["targetRemainingRaw"] == request
    assert bid["currentLotBaseRaw"] > request and entry["holderRight"] == 0
    assert entry["spotFull"]["baseReceivedRaw"] == request
    assert entry["spotAtPremium"]["quoteSpendRaw"] == bid["premiumRaw"]
    assert 0 < entry["spotAtPremium"]["targetRemainingRaw"] < request
    assert "entryBudgetRaw" not in entry and "spotAtEntryBudget" not in entry
    assert "withinEntryBudget" not in bid
    zero = compare(before_bid=True, entry_budget=0)
    assert zero["spotAtEntryBudget"]["status"] == "hold" and zero["spotAtEntryBudget"]["targetRemainingRaw"] == request
    assert not zero["bid"]["withinEntryBudget"] and zero["spendableAtEntryRaw"] == 0
    half = compare(before_bid=True, entry_budget=bid["premiumRaw"] // 2)
    assert half["bid"]["status"] == "simulated" and not half["bid"]["withinEntryBudget"]
    budget_route = half["spotAtEntryBudget"]
    assert budget_route["swapKind"] == "exactInput" and budget_route["quoteSpendRaw"] == half["entryBudgetRaw"]
    assert 0 < budget_route["baseReceivedRaw"] < entry["spotAtPremium"]["baseReceivedRaw"]
    equal = compare(before_bid=True, entry_budget=bid["premiumRaw"], bid_change_gas=7)
    assert equal["bid"]["withinEntryBudget"] and equal["spotAtEntryBudget"] == dict(entry["spotAtPremium"], swapKind="exactInput")
    assert equal["spotWithBidChange"]["status"] == "hold"
    assert "standaloneSpotCost" not in equal["spotWithBidChange"]
    assert equal["spotWithBidChange"]["maxCombinedQuoteSpendRaw"] == bid["premiumRaw"]
    change_decision = compare(before_bid=True, entry_budget=2 * bid["premiumRaw"])
    change = change_decision["spotWithBidChange"]
    assert change["maxCombinedQuoteSpendRaw"] == 2 * bid["premiumRaw"]
    assert change["quoteSpendRaw"] == bid["premiumRaw"] and change["baseReceivedRaw"] == entry["spotAtPremium"]["baseReceivedRaw"]
    assert half["spotWithBidChange"]["status"] == "unavailable"
    assert "standaloneSpotCost" not in half["spotWithBidChange"]

    def expected_cost(spent, bought):
        # Both fixture tokens have 18 decimals. Whole-token price equals the reduced raw ratio.
        ratio = Fraction(spent, bought)
        return {"quoteAtoms": str(spent), "baseAtoms": str(bought),
                "quotePerBase": {"numerator": str(ratio.numerator), "denominator": str(ratio.denominator)}}

    assert change["standaloneSpotCost"] == {"beforeGas": expected_cost(change["quoteSpendRaw"], change["baseReceivedRaw"])}
    for budget, gas, kind in ((2 * bid["premiumRaw"], 0, "exactInput"), (2**256-1, 2**256-1, "exactOutput")):
        baseline = change_decision if kind == "exactInput" else compare(before_bid=True, entry_budget=budget)
        total = compare(before_bid=True, entry_budget=budget, bid_change_gas=gas)
        leg = total["spotWithBidChange"]
        cost = leg.pop("standaloneSpotCost")
        original = baseline["spotWithBidChange"].pop("standaloneSpotCost")
        assert total == baseline and leg["swapKind"] == kind  # Displaying gas cannot change the spend or minimum.
        spent, bought = leg["quoteSpendRaw"], leg["baseReceivedRaw"]
        if kind == "exactOutput":
            assert bought == request and spent == entry["spotFull"]["quoteSpendRaw"]
            assert spent < total["spendableAtEntryRaw"] - bid["premiumRaw"]
            change_full = leg
        assert original == {"beforeGas": expected_cost(spent, bought)}
        assert cost == {**original, "incrementalGasQuoteRaw": str(gas), "withGas": expected_cost(spent + gas, bought)}
    if base0:
        for gas in (-1, 2**256):
            compare(before_bid=True, entry_budget=1, bid_change_gas=gas, gas_error="nonnegative uint256")
        for prebid in (False, True):
            compare(before_bid=prebid, bid_change_gas=0, gas_error="--before-bid and --entry-budget-raw")
    for limit in (entry["spotFull"]["quoteSpendRaw"], 2**256 - 1):
        complete = compare(before_bid=True, entry_budget=limit)
        assert complete["spotAtEntryBudget"] == dict(entry["spotFull"], swapKind="exactOutput")
        assert complete["spendableAtEntryRaw"] == min(limit, entry["holderQuoteBalanceRaw"])
    more_than_needed = compare(1, before_bid=True)
    assert more_than_needed["spotAtPremium"]["targetRemainingRaw"] == 0
    empty = compare(who="0x000000000000000000000000000000000000dEaD", before_bid=True)
    assert empty["bid"]["status"] == "unavailable"
    assert all(not empty[key]["balanceCoversSpend"] for key in ("bid", "spotFull", "spotAtPremium"))
    snap, timestamp = n.rpc("evm_snapshot"), n.timestamp
    small_buyer = n.rpc("eth_accounts")[4]
    n.send(holder, quote, "transfer(address,uint256)", small_buyer, bid["premiumRaw"])
    unapproved = compare(who=small_buyer, before_bid=True, entry_budget=2**128)
    assert unapproved["spotWithBidChange"]["status"] == "unavailable"
    assert unapproved["bid"]["balanceCoversSpend"] and not unapproved["bid"]["allowanceCoversSpend"]
    assert unapproved["bid"]["status"] == "unavailable"
    n.send(small_buyer, quote, "approve(address,uint256)", hook, bid["premiumRaw"])
    limited = compare(who=small_buyer, before_bid=True, entry_budget=2**128)
    assert limited["spendableAtEntryRaw"] == limited["holderQuoteBalanceRaw"]
    assert limited["spotAtEntryBudget"]["quoteSpendRaw"] == limited["holderQuoteBalanceRaw"]
    assert limited["bid"]["status"] == "simulated" and limited["spotAtPremium"]["balanceCoversSpend"]
    assert limited["spotFull"]["status"] == "quoted" and not limited["spotFull"]["balanceCoversSpend"]
    assert n.rpc("evm_revert", snap)
    n.timestamp = timestamp
    missing = compare(spacing=30, before_bid=True)
    assert missing["spotFull"]["status"] == missing["spotAtPremium"]["status"] == "unavailable"
    assert missing["bid"] == bid
    entry_wallet = wallet()
    for key, route in [("spotFull", change_full), ("spotAtPremium", change),
                       ("spotAtEntryBudget", budget_route)]:
        snap, timestamp = n.rpc("evm_snapshot"), n.timestamp
        assert route["status"] == "quoted" and route["balanceCoversSpend"]
        direction = str(not base0).lower()
        limit = demo.MAX_SQRT_PRICE_MINUS_ONE if base0 else 4295128740
        quantity = route["baseReceivedRaw"] if key == "spotFull" else -route["quoteSpendRaw"]
        receipt = n.send(holder, swaps, demo.SWAP, plain, f"({direction},{quantity},{limit})", "(false,false)", "0x")
        assert wallet() == [entry_wallet[0] + route["baseReceivedRaw"], entry_wallet[1] - route["quoteSpendRaw"]]
        assert n.rpc("eth_getBlockByHash", receipt["blockHash"], False)["parentHash"] == entry["block"]["hash"]
        assert n.rpc("evm_revert", snap)
        n.timestamp = timestamp
    n.send(holder, hook, "bid(uint256,uint256,address)", 1, bid["premiumRaw"], holder)
    settled_premium = entry_wallet[1] - wallet()[1]
    assert 0 < settled_premium <= bid["premiumRaw"] and wallet()[0] == entry_wallet[0]
    assert read(hook, "balanceOf(address,uint256)", holder, 1) == [1]
    ended = compare(before_bid=True)
    assert ended["bid"]["status"] == ended["spotAtPremium"]["status"] == "unavailable"
    assert ended["spotFull"] == entry["spotFull"]

    first = compare()
    demo.check(
        first["physical"]["status"] == "simulated"
        and first["cashPlusSpot"]["status"] == "unavailable"
        and read(hook, "quote(uint256)", 1)[1] == 0,
        "A zero claim must disable cash-only exercise",
    )

    exit_at_bid = compare(liquidate=True)
    assert exit_at_bid["cashOnly"]["status"] == "unavailable"
    assert exit_at_bid["exerciseAndSell"]["status"] == "conditional"
    assert exit_at_bid["exerciseAndSell"]["netQuoteRaw"] > 0  # Closing now would consume QUOTE.
    zero_cash_budget = compare(budget=800 * demo.UNIT)
    assert zero_cash_budget["cashPlusSpot"]["status"] == "unavailable"
    execute_budget(zero_cash_budget, ["spotOnly","inventoryPlusSpot"])
    zero_claim = compare(1_200 * demo.UNIT)
    demo.check(
        zero_claim["cashClaimRaw"] == 0
        and zero_claim["cashPlusSpot"]["status"] == "unavailable"
        and zero_claim["partialPlusSpot"]["status"] == "conditional"
        and zero_claim["comparison"]["status"] == "unavailable",
        "A zero cash claim should still allow physical inventory plus spot",
    )
    direction = str(not base0).lower()

    def move_both_pools(target):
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

    move_both_pools(demo.Q96 * 102 // 100 if base0 else demo.Q96 * 100 // 102)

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
        and "partialPlusSpot" not in both
        and cs["status"] == "conditional",
        "Wrong asset orientation, owner, amount or executable alternatives",
    )
    # The normal CLI prices and consumes exactly the declared closing wallet amount.
    claim, inventory, full_strike = read(hook, "quote(uint256)", 1)[1:4]
    full_cost = full_strike - claim
    budget_rows = []
    for spend in (0, full_cost // 3, full_cost, full_cost + 100 * demo.UNIT):
        fixed = compare(budget=spend)
        assert fixed["seriesAuctionPremiumRaw"] == settled_premium
        assert fixed["closingBudgetPlusSeriesPremiumRaw"] == spend + settled_premium
        inv = fixed["inventoryPlusSpot"]
        if spend < full_cost:
            assert 0 < inv["exerciseBaseRaw"] < inventory
            next_q = inv["exerciseBaseRaw"] + 1
            next_strike = read(lens, holder_cli.PREPARE, hook, 1, next_q, next_q, 0, "0x")[2]
            assert next_strike - claim > spend
        else:
            assert inv["exerciseBaseRaw"] == inventory
        if spend == full_cost:
            assert inv["spotInputRaw"] == inv["spotBaseRaw"] == 0
        execute_budget(fixed, ["spotOnly", "cashPlusSpot", "inventoryPlusSpot"])
        budget_rows.append([spend, inv["exerciseBaseRaw"], inv["spotInputRaw"], inv["baseReceivedRaw"]])
    decimal = compare(budget="1.25", decimal_budget=True)
    assert decimal["closingBudgetRaw"] == demo.UNIT * 5 // 4
    boundary = compare(budget=full_cost, minimum=inventory)
    assert boundary["inventoryPlusSpot"]["status"] == "simulated"
    one_above = compare(budget=full_cost, minimum=inventory + 1)
    assert one_above["inventoryPlusSpot"]["status"] == "below_minimum"
    assert one_above["inventoryPlusSpot"]["baseReceivedRaw"] == inventory
    assert one_above["inventoryPlusSpot"]["minimumSpotOutputRaw"] == 1
    assert one_above["cashPlusSpot"]["minimumSpotOutputRaw"] == inventory + 1
    missing_pool = compare(budget=full_cost, spacing=11)
    assert missing_pool["inventoryPlusSpot"]["status"] == "simulated"
    assert missing_pool["spotOnly"]["status"] == missing_pool["cashPlusSpot"]["status"] == "unavailable"
    high = compare(budget=full_cost, minimum=fixed["comparison"]["mostBaseRaw"] + demo.UNIT * 100)
    assert all(
        high[k]["status"] == "below_minimum" for k in ("spotOnly", "cashPlusSpot", "inventoryPlusSpot")
    )
    assert high["comparison"]["status"] == "unavailable"
    too_large = compare(budget=wallet()[1] + 1)
    assert all(
        too_large[k]["status"] == "unavailable" for k in ("spotOnly", "cashPlusSpot", "inventoryPlusSpot")
    )
    limited, timestamp = n.rpc("evm_snapshot"), n.timestamp
    n.send(holder, quote, "approve(address,uint256)", hook, full_cost // 4)
    limited_quote = compare(budget=full_cost)
    assert 0 < limited_quote["inventoryPlusSpot"]["exerciseBaseRaw"] < inventory
    assert limited_quote["inventoryPlusSpot"]["spotInputRaw"] >= full_cost - full_cost // 4
    execute_budget(limited_quote, ["inventoryPlusSpot"])
    assert n.rpc("evm_revert", limited)
    n.timestamp=timestamp
    before = wallet()
    absent = compare(read(hook, "quote(uint256)", 1)[2] + 1)
    demo.check(
        absent["physical"]["status"] == "unavailable"
        and "transaction" not in absent["physical"]
        and absent["cashPlusSpot"]["status"] == "conditional"
        and "physicalSavingRaw" not in absent["comparison"],
        "A partial fill was treated as comparable to the full-size swap",
    )
    # Identical parent and output target. The first transaction only delivers the remaining inventory.
    requested = 800 * demo.UNIT
    short = compare(requested)
    route = short["partialPlusSpot"]
    full = short["cashPlusSpot"]
    inventory = short["remainingBaseRaw"]
    deficit = requested - inventory
    demo.check(
        short["physical"]["status"] == "unavailable"
        and route["status"] == full["status"] == "conditional"
        and route["exerciseBaseRaw"] == inventory
        and route["spotBaseRaw"] == deficit
        and route["exerciseTransaction"]["data"]
        == demo.calldata(
            holder_cli.EXERCISE, 1, inventory, inventory, route["cashClaimRaw"], route["grossStrikeRaw"], "0x"
        )
        and route["exerciseNetQuoteRaw"] == route["grossStrikeRaw"] - short["cashClaimRaw"]
        and route["netQuoteRaw"] == route["exerciseNetQuoteRaw"] + route["spotInputRaw"],
        "Inventory guards, leg quantities or settled quote amounts differ",
    )
    demo.check(
        "partialPlusSpot" not in compare(inventory) and absent["partialPlusSpot"]["spotBaseRaw"] == 1,
        "Split route should only be shown for a strictly positive shortfall",
    )
    unavailable_split = compare(requested, spacing=11)["partialPlusSpot"]
    demo.check(
        unavailable_split["status"] == "unavailable" and "exerciseTransaction" not in unavailable_split,
        "The tool suggested consuming the right while it could not quote the top-up",
    )
    limit = demo.MAX_SQRT_PRICE_MINUS_ONE if base0 else 4295128740

    def signed_leg(data, destination):
        receipt = n.tx(holder, data, destination)
        signed = n.rpc("eth_getTransactionByHash", receipt["transactionHash"])
        demo.check(
            signed["from"].lower() == holder.lower()
            and signed["to"].lower() == destination.lower()
            and signed["input"] == data
            and all(int(signed[k], 16) for k in ("r", "s")),
            "The mined holder transaction differs from the proposed leg",
        )
        return receipt

    def buy(quantity):
        data = demo.calldata(demo.SWAP, plain, f"({direction},{quantity},{limit})", "(false,false)", "0x")
        return signed_leg(data, swaps)

    snapshot = n.rpc("evm_snapshot")
    partial_receipt = signed_leg(route["exerciseTransaction"]["data"], hook)
    demo.check(
        n.rpc("eth_getBlockByHash", partial_receipt["blockHash"], False)["parentHash"] == parent["hash"],
        "Inventory route did not begin at the decision parent",
    )
    partial_wallet = wallet()
    demo.check(
        partial_wallet == [before[0] + inventory, before[1] - route["exerciseNetQuoteRaw"]]
        and partial_wallet[1] == route["postExerciseQuoteBalanceRaw"]
        and read(hook, "balanceOf(address,uint256)", holder, 1)[0] == 0
        and lens_receipt()[11] == inventory,
        "First leg must retire the right and supply only the inventory component",
    )
    buy(deficit)
    split_wallet = wallet()
    demo.check(
        split_wallet == [before[0] + requested, before[1] - route["netQuoteRaw"]]
        and partial_wallet[1] - split_wallet[1] == route["spotInputRaw"],
        "Signed spot top-up differs from quote",
    )
    demo.check(n.rpc("evm_revert", snapshot), "Could not restore split decision parent")
    n.timestamp = parent_time
    snapshot = n.rpc("evm_snapshot")
    cash_receipt = signed_leg(full["cashTransaction"]["data"], hook)
    cash_wallet = wallet()
    buy(requested)
    full_wallet = wallet()
    demo.check(
        cash_wallet == [before[0], before[1] + short["cashClaimRaw"]]
        and full_wallet == [before[0] + requested, before[1] - full["netQuoteRaw"]]
        and split_wallet[1] - full_wallet[1] == short["comparison"]["partialPlusSpotSavingRaw"],
        "Cash-only and full spot did not complete the same order or match the modeled saving",
    )
    demo.check(
        n.rpc("eth_getBlockByHash", cash_receipt["blockHash"], False)["parentHash"] == parent["hash"],
        "Cash route did not begin at the decision parent",
    )
    demo.check(n.rpc("evm_revert", snapshot), "Could not restore cash/spot decision parent")
    n.timestamp = parent_time

    # When the first leg can be paid but the ordinary buy cannot, keep the complete route unavailable.
    snapshot = n.rpc("evm_snapshot")
    first_cost = route["exerciseNetQuoteRaw"]
    n.send(holder, quote, "transfer(address,uint256)", admin, before[1] - first_cost)
    no_topup_cash = compare(requested)["partialPlusSpot"]
    demo.check(
        no_topup_cash["status"] == "unavailable"
        and no_topup_cash["postExerciseQuoteBalanceRaw"] == 0
        and no_topup_cash["spotInputRaw"] > 0
        and "exerciseTransaction" not in no_topup_cash,
        "Enough cash for the first leg was incorrectly counted again for the spot purchase",
    )
    n.send(holder, quote, "transfer(address,uint256)", admin, 1)
    liquidation = compare(liquidate=True)
    assert liquidation["cashOnly"]["status"] == "simulated" and "balance" in liquidation["exerciseAndSell"]["reason"]
    no_first_cash = compare(requested)["partialPlusSpot"]
    demo.check(
        no_first_cash["status"] == "unavailable"
        and "balance" in no_first_cash["reason"]
        and "exerciseTransaction" not in no_first_cash,
        "First exercise needs the quoted net payment",
    )
    demo.check(n.rpc("evm_revert", snapshot), "Could not restore full wallet")
    n.timestamp = parent_time

    # Near the cap, the cash claim can fund both legs even with zero initial balance and hook allowance.
    snapshot = n.rpc("evm_snapshot")
    near_cap = demo.Q96 * 103_499 // 100_000 if base0 else demo.Q96 * 100_000 // 103_499
    move_both_pools(near_cap)
    n.send(holder, quote, "transfer(address,uint256)", admin, before[1])
    n.send(holder, quote, "approve(address,uint256)", hook, 0)
    near_request = read(hook, "quote(uint256)", 1)[2] + demo.UNIT
    funded = compare(near_request)["partialPlusSpot"]
    demo.check(
        funded["status"] == "conditional" and funded["exerciseNetQuoteRaw"] < 0 and funded["netQuoteRaw"] < 0,
        "Payout from the inventory exercise should fund the ordinary shortfall",
    )
    n.tx(holder, funded["exerciseTransaction"]["data"], hook)
    buy(demo.UNIT)
    demo.check(
        wallet() == [before[0] + near_request, -funded["netQuoteRaw"]],
        "Funded exact output did not reconcile with the signed legs",
    )
    demo.check(n.rpc("evm_revert", snapshot), "Could not restore pre-cap parent")
    n.timestamp = parent_time

    # Target the final square-root price with one BASE atom left. QUOTE rounding can favor all-spot.
    snapshot = n.rpc("evm_snapshot")
    cap_sqrt = math.ceil(demo.Q96 * Fraction(10_001, 10_000) ** ((hi if base0 else lo) // 2))
    scaled = liquidity * demo.Q96
    last_atom = (
        scaled * cap_sqrt // (scaled + cap_sqrt)
        if base0
        else cap_sqrt + math.ceil(Fraction(demo.Q96, liquidity))
    )
    move_both_pools(last_atom)
    dust = compare(request)
    tiny_sale = compare(liquidate=True)
    assert tiny_sale["cashOnly"]["status"] == "simulated" and tiny_sale["exerciseAndSell"]["status"] == "unavailable"
    dust_saving = dust["comparison"]["partialPlusSpotSavingRaw"]
    demo.check(
        dust["remainingBaseRaw"] == 1
        and dust_saving == dust["cashPlusSpot"]["netQuoteRaw"] - dust["partialPlusSpot"]["netQuoteRaw"]
        and dust_saving < 0,
        "Atom-level costs must retain their sign when cash plus spot is cheaper",
    )
    n.send(holder, hook, "transfer(address,uint256,uint256)", lens, 1, 1)
    code_holder = compare(demo.UNIT, who=lens)
    demo.check(
        "walletExecution" in code_holder
        and code_holder["holderRight"] == 1
        and code_holder["partialPlusSpot"]["status"] == "conditional",
        "A code-bearing holder requires a separate wallet execution check",
    )
    demo.check(n.rpc("evm_revert", snapshot), "Could not restore pre-dust state")
    n.timestamp = parent_time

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
    expired_budget = compare(budget=demo.UNIT)
    assert expired_budget["spotOnly"]["status"] == "conditional" and not expired_budget["spotOnly"]["keepsUsableRight"]
    assert all(expired_budget[k]["status"] == "unavailable" for k in ("inventoryPlusSpot","cashPlusSpot"))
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
    move_both_pools(beyond)
    capped = compare()
    cap_budget = compare(budget=demo.UNIT)
    assert cap_budget["inventoryPlusSpot"]["status"]=="unavailable"
    execute_budget(cap_budget,["cashPlusSpot","spotOnly"])
    cap_route = capped["cashPlusSpot"]
    cap_amount = lens_receipt()[9]
    demo.check(
        cap_amount > 0
        and read(hook, "quote(uint256)", 1)[1:4] == [0, 0, 0]
        and capped["phase"] == "KnockedOut"
        and capped["physical"]["status"] == "unavailable"
        and capped["remainingBaseRaw"] == 0
        and "partialPlusSpot" not in capped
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
    late_budget = compare(budget=demo.UNIT)
    assert late_budget["cashPlusSpot"] == cap_budget["cashPlusSpot"]
    execute_budget(late_budget, ["cashPlusSpot"])
    cap_exit = compare(liquidate=True, spacing=11)  # No ordinary market or remaining term is required.
    assert cap_exit["cashOnly"]["netQuoteRaw"] == -cap_amount and cap_exit["exerciseAndSell"]["status"] == "unavailable"
    assert cap_exit["cashOnly"]["cashTransaction"] == cap_route["cashTransaction"]
    before_cap = wallet()
    claim_receipt = n.tx(holder, cap_route["cashTransaction"]["data"], hook)
    demo.check(
        wallet() == [before_cap[0], before_cap[1] + cap_amount]
        and lens_receipt()[10] == 1,
        "Funded claim and signed wallet payout differ",
    )
    spent_exit = compare(liquidate=True)
    assert all(spent_exit[key]["status"] == "unavailable" for key in ("cashOnly", "exerciseAndSell"))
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
    split_no_allowance = compare(requested)
    demo.check(
        split_no_allowance["partialPlusSpot"]["status"] == "unavailable"
        and "allowance" in split_no_allowance["partialPlusSpot"]["reason"]
        and split_no_allowance["cashPlusSpot"]["status"] == "conditional",
        "Missing inventory payment authorization incorrectly affected ordinary cash settlement",
    )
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
        fixedBudget=[dict(quoteBudgetRaw=row[0], exerciseBaseRaw=row[1], spotInputRaw=row[2], receivedBaseRaw=row[3]) for row in budget_rows],
        preBid=dict(ask=bid["premiumRaw"], nextBlockPremium=settled_premium, spotFull=entry["spotFull"], spotAtPremium=entry["spotAtPremium"]),
        requestedBaseRaw=request,
        physicalNetQuoteRaw=p["netQuoteRaw"],
        cashPlusSpotNetQuoteRaw=cs["netQuoteRaw"],
        physicalSavingRaw=both["comparison"]["physicalSavingRaw"],
        inventoryAndSpot=dict(
            requestedBaseRaw=requested,
            exerciseBaseRaw=inventory,
            spotBaseRaw=deficit,
            grossStrikeRaw=route["grossStrikeRaw"],
            claimRaw=short["cashClaimRaw"],
            spotInputRaw=route["spotInputRaw"],
            netQuoteRaw=route["netQuoteRaw"],
            cashPlusSpotNetQuoteRaw=full["netQuoteRaw"],
            savingRaw=short["comparison"]["partialPlusSpotSavingRaw"],
            oneAtomSavingRaw=dust_saving,
            wallets=dict(
                before=before,
                afterExercise=partial_wallet,
                afterTopup=split_wallet,
                afterCash=cash_wallet,
                afterFullSpot=full_wallet,
            ),
        ),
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


def check_signed_spot_boundary():
    # The official Quoter casts exactAmount to int128 before negating it.
    boundary = 1 << 127
    wallet = dict(holderQuoteBalanceRaw=boundary, requestedBaseRaw=0, holderRight=0,
                  phase="None", comparison={})
    seen = []
    def observe(amount):
        seen.append(amount)
        return 1
    for value in (boundary - 1, boundary):
        result = holder_cli.compare_budget(dict(wallet), [0] * 20, value, 0, observe,
                                           holder_cli.unavailable("No right"))
        assert result["spotOnly"]["status"] == ("conditional" if value < boundary else "unavailable")
    assert seen == [boundary - 1]


if __name__ == "__main__":
    check_signed_spot_boundary()
    subprocess.run(
        ["forge", "build", "--quiet"], cwd=ROOT, env={**os.environ, "FOUNDRY_PROFILE": "default"}, check=True
    )
    results = []
    for order in (True, False):
        with local_chain() as (node, endpoint):
            results.append(check_order(node, endpoint, order))
    print(json.dumps(results, indent=2))
