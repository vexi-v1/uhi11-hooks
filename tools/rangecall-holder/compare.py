#!/usr/bin/env python3
"""Compare RangeCall and ordinary v4 choices at one block, before a bid or while holding the right."""

import argparse
from decimal import Decimal, localcontext
from fractions import Fraction
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.request import Request, urlopen

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "demo/rangecall"))
from run import KEY, RECEIPT_WORDS, ZERO, calldata, cast, read_receipt, words

MAINNET_MANAGER = "0x000000000004444c5dc75cb358380d2e3de08a90"
MAINNET_QUOTER = "0x99bd42b2b22e531f283b7f8a86dff631eb16a9d1"
PHASES = ("None", "Open", "Auction", "Void", "Live", "Lapsed", "Exercised", "KnockedOut", "Expired", "Unsold")
EXERCISE = "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)"
PREPARE = "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)"


class Reverted(RuntimeError):
    def __init__(self, message, data=None):
        super().__init__(message)
        self.data = data


def address(text):
    if not re.fullmatch(r"0x[0-9a-fA-F]{40}", text) or int(text, 16) == 0:
        raise ValueError("Expected a nonzero 20-byte address")
    return text.lower()


def rpc_transport(url):
    def read(method, *params):
        if method not in (
            "eth_chainId",
            "eth_getBlockByNumber",
            "eth_getBlockByHash",
            "eth_getCode",
            "eth_getStorageAt",
            "eth_call",
        ):
            raise ValueError("Unsupported read method")
        payload = json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=params)).encode()
        try:
            with urlopen(
                Request(url, data=payload, headers={"Content-Type": "application/json"}), timeout=30
            ) as r:
                reply = json.load(r)
        except (OSError, ValueError):
            raise RuntimeError(f"{method} failed. Check the HTTP endpoint and its archive access.") from None
        if "error" in reply:
            error = reply["error"]
            if error.get("code") == 3 or "revert" in str(error.get("message", "")).lower():
                raise Reverted("Contract reverted at the pinned block", error.get("data"))
            raise RuntimeError(
                f"{method} failed (RPC code {error.get('code')}). Pinned reads require EIP-1898."
            )
        return reply["result"]

    return read


def fixed_amount(text, decimals, token="BASE", raw_flag="--base-raw"):
    if decimals is None:
        raise ValueError(f"{token} decimals are unavailable. Specify the exact quantity with {raw_flag}.")
    if len(text) > 300 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", text):
        raise ValueError("Use a positive decimal amount without exponents")
    whole, _, fraction = text.partition(".")
    fraction = fraction.rstrip("0")
    if len(fraction) > decimals:
        raise ValueError(f"Requested precision exceeds the {token} token decimals")
    return int(whole + fraction.ljust(decimals, "0"))


def human_amount(raw, decimals, token):
    if decimals is None:
        return f"{raw} raw {token} units"
    sign = "-" if raw < 0 else ""
    digits = str(abs(raw)).rjust(decimals + 1, "0")
    if decimals:
        digits = (digits[:-decimals] + "." + digits[-decimals:]).rstrip("0").rstrip(".")
    return f"{sign}{digits} {token}"


def unavailable(reason):
    return {"status": "unavailable", "reason": reason}


def decision(rpc, options):
    chain = int(rpc("eth_chainId"), 16)
    if options.chain_id is not None and chain != options.chain_id:
        raise ValueError("RPC chain differs from --chain-id")
    if chain != 1 and not options.quoter:
        raise ValueError("Specify the trusted V4Quoter deployment with --quoter on this chain")
    quoter = address(options.quoter or MAINNET_QUOTER)
    before_bid = getattr(options, "before_bid", False)
    hook, holder = map(address, (options.hook, options.holder))
    lens = address(options.lens) if options.lens else None
    if not before_bid and not lens:
        raise ValueError("Supply --lens for holder decisions")
    if chain == 1 and quoter != MAINNET_QUOTER:
        raise ValueError("Ethereum mainnet uses the canonical v4 Quoter")
    if options.series < 1 or options.series >= 2**256:
        raise ValueError("Expected a positive uint256 series ID")
    if re.fullmatch(r"0x[0-9a-fA-F]{64}", options.block):
        head = rpc("eth_getBlockByHash", options.block, False)
    elif options.block == "latest":
        head = rpc("eth_getBlockByNumber", "latest", False)
    else:
        height = int(options.block, 16 if options.block.startswith("0x") else 10)
        if height < 0:
            raise ValueError("Block height must be nonnegative")
        head = rpc("eth_getBlockByNumber", hex(height), False)
    if head is None:
        raise ValueError("Block unavailable")
    pin = {"blockHash": head["hash"], "requireCanonical": True}

    def read(to, signature, *args):
        return words(rpc("eth_call", {"from": holder, "to": to, "data": calldata(signature, *args)}, pin))

    def uint(to, signature, *args):
        result = read(to, signature, *args)
        if len(result) != 1:
            raise ValueError(f"Unexpected response to {signature}")
        return result[0]

    def decoded_address(value):
        return address(f"0x{value:040x}")

    for role, addr in [("hook", hook), ("lens", lens), ("quoter", quoter)]:
        if addr and rpc("eth_getCode", addr, pin) == "0x":
            raise ValueError(f"Missing {role} code at requested block")
    manager = decoded_address(uint(hook, "poolManager()"))
    if decoded_address(uint(quoter, "poolManager()")) != manager or (
        chain == 1 and manager != MAINNET_MANAGER
    ):
        raise ValueError("Unexpected PoolManager for the hook or Quoter")
    c0, c1, original_fee, original_spacing, pool_hook = read(hook, "poolKey()")
    if not 0 < c0 < c1 or decoded_address(pool_hook) != hook:
        raise ValueError("Expected a sorted ERC-20 pair and the supplied RangeCall hook in its key")
    currency0, currency1 = decoded_address(c0), decoded_address(c1)
    direction = uint(hook, "baseIsCurrency0()")
    if direction not in (0, 1):
        raise ValueError("Invalid base currency direction")
    base, quote = (currency0, currency1) if direction == 1 else (currency1, currency0)
    fee = original_fee if options.spot_fee is None else options.spot_fee
    spacing = original_spacing if options.spot_spacing is None else options.spot_spacing
    if not 0 <= fee <= 1_000_000 or not 1 <= spacing <= 32767:
        raise ValueError("Expected an ordinary static-fee pool and valid positive tick spacing")
    spot_key = f"({currency0},{currency1},{fee},{spacing},{ZERO})"
    ordinary_id = cast("keccak", cast("abi-encode", f"pool({KEY})", spot_key))
    if options.spot_pool_id and options.spot_pool_id.lower() != ordinary_id:
        raise ValueError(
            "Expected spot pool ID does not match the ordinary key for this pair, fee and spacing"
        )
    liquidate = getattr(options, "liquidate", False)
    zero_for_one = (base == currency0) if liquidate else (base == currency1)

    def token_decimals(token):
        try:
            result = uint(token, "decimals()")
        except (Reverted, ValueError):
            return None
        return result if result <= 255 else None

    base_decimals, quote_decimals = map(token_decimals, (base, quote))
    budget = getattr(options, "quote_budget_raw", None)
    if getattr(options, "quote_budget", None) is not None:
        budget = fixed_amount(options.quote_budget, quote_decimals, "QUOTE", "--quote-budget-raw")
    minimum = getattr(options, "min_base_raw", None)
    if getattr(options, "min_base", None) is not None:
        minimum = fixed_amount(options.min_base, base_decimals, "BASE", "--min-base-raw")
    if budget is not None and (not 0 <= budget < 2**256 or not 0 <= (minimum or 0) < 2**256):
        raise ValueError("Closing budget and minimum BASE must be nonnegative uint256 amounts")
    requested = 0
    if not liquidate and budget is None:
        requested = options.base_raw if options.base_raw is not None else fixed_amount(options.base, base_decimals)
        if not 0 < requested < 2**128:
            raise ValueError("Base request must be a positive uint128 in raw units")
    phase_index = uint(hook, "phase(uint256)", options.series)
    if phase_index >= len(PHASES):
        raise ValueError("Unknown RangeCall phase")
    right = uint(hook, "balanceOf(address,uint256)", holder, options.series)
    phase = PHASES[phase_index]
    out = dict(
        chainId=chain,
        block=dict(number=int(head["number"], 16), hash=head["hash"], timestamp=int(head["timestamp"], 16)),
        holder=holder,
        holderRight=right,
        hook=hook,
        lens=lens,
        series=options.series,
        phase=phase,
        baseToken=base,
        quoteToken=quote,
        baseDecimals=base_decimals,
        quoteDecimals=quote_decimals,
        requestedBaseRaw=requested,
        poolManager=manager,
        spot=dict(quoter=quoter, poolKey=spot_key, poolId=ordinary_id, zeroForOne=zero_for_one),
        comparison={"status": "unavailable"},
        gasBasis="before buyer transaction gas",
    )
    if liquidate:
        out["mode"] = "liquidate"
        out["hold"] = "Taking no action retains any existing right and makes no immediate token or gas payment."
    if rpc("eth_getCode", holder, pin) != "0x":
        out["walletExecution"] = (
            "Holder has code. Simulation uses its address as caller. Verify the wallet's signing and execution path separately."
        )
    compare_v3 = getattr(options, "spot_venues", "v4") == "v3-and-v4"
    v3_pools = None

    def purchase_venues(quantity, v4_amount, *, exact_input=False):
        from spot_venues import find_pools, quote_choices

        nonlocal v3_pools
        if chain not in (1, 31337) or manager != MAINNET_MANAGER or quoter != MAINNET_QUOTER:
            raise ValueError("v3-and-v4 requires Ethereum deployments on Ethereum or a private fork")
        if v3_pools is None:
            v3_pools = find_pools(rpc, pin, read, quote, base)
        v4_venue = dict(protocol="v4", fee=fee, poolId=ordinary_id)
        venue, candidates = quote_choices(read, Reverted, v3_pools, quote, base, quantity, v4_venue,
                                         v4_amount, exact_input=exact_input)
        return venue, dict(spotVenue=venue, spotCandidates=candidates)

    if before_bid:
        return compare_entry(out, read, uint, getattr(options, "entry_budget_raw", None),
                             purchase_venues if compare_v3 else None,
                             getattr(options, "bid_change_gas_quote_raw", None))

    receipt = None
    if budget is not None:
        receipt = read_receipt(read, hook, options.series)
        if len(receipt) != RECEIPT_WORDS:
            raise ValueError("Malformed RangeCall receipt")
        out["holderQuoteBalanceRaw"] = uint(quote, "balanceOf(address)", holder)

        def spot_input(spend):
            amount, _ = read(quoter, f"quoteExactInputSingle(({KEY},bool,uint128,bytes))",
                             f"({spot_key},{str(zero_for_one).lower()},{spend},0x)")
            return amount

    if right != 1 or phase not in ("Live", "KnockedOut"):
        reason = "Wallet does not own this series right" if right != 1 else f"Series phase is {phase}"
        if budget is not None:
            return compare_budget(out, receipt, budget, minimum or 0, spot_input, unavailable(reason),
                                  venues=purchase_venues if compare_v3 else None)
        if liquidate:
            return dict(out, cashOnly=unavailable(reason), exerciseAndSell=unavailable(reason))
        return dict(out, physical=unavailable(reason), cashPlusSpot=unavailable(reason))

    capped = phase == "KnockedOut"
    if capped:
        # The live quote intentionally returns zero after closure. The receipt records the funded payout.
        receipt = receipt or read_receipt(read, hook, options.series)
        if len(receipt) != RECEIPT_WORDS or receipt[0] != 4 or receipt[10] != 0:
            raise ValueError("Expected a closed range with an unpaid knock-out claim")
        if receipt[20]:
            # claim() would forfeit the escrowed floor; floor delivery after a knock-out is not priced here.
            raise ValueError("The knocked-out series still holds an escrowed floor, which this tool does not price")
        claim, inventory = receipt[9], 0
    else:
        _, claim, inventory, _, _ = read(hook, "quote(uint256)", options.series)
    quote_balance = out["holderQuoteBalanceRaw"] if budget is not None else uint(quote, "balanceOf(address)", holder)
    out.update(remainingBaseRaw=inventory, cashClaimRaw=claim, holderQuoteBalanceRaw=quote_balance)
    if not capped:
        allowance = uint(quote, "allowance(address,address)", holder, hook)
        out["holderHookAllowanceRaw"] = allowance

    def simulate(quantity):
        # Fixed minimum delivery, exact minimum claim, exact maximum gross strike, empty callback.
        encoded = rpc(
            "eth_call",
            {
                "from": holder,
                "to": lens,
                "data": calldata(PREPARE, hook, options.series, quantity, quantity, 0, "0x"),
            },
            pin,
        )
        data = bytes.fromhex(encoded.removeprefix("0x"))
        vals = words(encoded)
        if len(vals) < 9:
            raise ValueError("Malformed exercise lens response")
        bought, lens_claim, strike, due, received, min_claim, max_strike, offset = vals[:8]
        if (bought, lens_claim, due, received, min_claim, max_strike) != (
            quantity,
            claim,
            max(strike - claim, 0),
            max(claim - strike, 0),
            claim,
            strike,
        ):
            raise ValueError("Lens guards or quoted amounts disagree with the requested exact outcome")
        prepared = calldata(EXERCISE, options.series, quantity, quantity, claim, strike, "0x")
        end = offset + 32 + len(bytes.fromhex(prepared[2:]))
        if (
            offset != 256
            or len(data) < end
            or int.from_bytes(data[offset : offset + 32], "big") != end - offset - 32
            or data[offset + 32 : end].hex() != prepared[2:]
        ):
            raise ValueError("Lens returned unexpected transaction calldata")
        tx = {"from": holder, "to": hook, "data": prepared, "value": "0x0"}
        try:
            simulated = words(rpc("eth_call", tx, pin))
        except Reverted:
            if due > quote_balance:
                raise Reverted("Quote balance is below the physical exercise payment") from None
            if due > allowance:
                raise Reverted("Quote allowance to the hook is below the physical exercise payment") from None
            raise
        if simulated != [quantity, strike, claim]:
            raise ValueError("Hook simulation and exercise lens disagree")
        return tx, strike


    def with_spot(quantity, exercise_cost):
        # The first transaction affects the hooked pool only. This quote uses the independent ordinary pool.
        try:
            amount_in, _ = read(
                quoter,
                f"quoteExactOutputSingle(({KEY},bool,uint128,bytes))",
                f"({spot_key},{str(zero_for_one).lower()},{quantity},0x)",
            )
        except Reverted:
            if not compare_v3:
                return unavailable("Ordinary pool could not quote the full exact output")
            amount_in = None
        else:
            if not amount_in:
                raise ValueError("Unexpected zero input for nonzero exact output")
        metadata = {}
        if compare_v3:
            venue, metadata = purchase_venues(quantity, amount_in)
            if venue is None:
                return dict(unavailable("No venue could quote the full exact output"), **metadata)
            amount_in = int(venue["inputRaw"])
        if amount_in > quote_balance - exercise_cost:
            route = unavailable(
                "Quote balance after the first transaction is insufficient for the spot purchase"
            )
        else:
            route = dict(
                status="conditional",
                condition="The first transaction consumes the right. A later spot swap depends on its router, authorization and inclusion price and may fail.",
                netQuoteRaw=exercise_cost + amount_in,
            )
        route["spotInputRaw"] = amount_in
        route.update(metadata)
        return route

    def cash_only():
        if not capped and not claim:
            return unavailable("Zero cash claim makes cash-only exercise revert")
        cash_action = "claim(uint256)" if capped else EXERCISE
        try:
            if capped:
                cash_tx = {
                    "from": holder,
                    "to": hook,
                    "data": calldata(cash_action, options.series),
                    "value": "0x0",
                }
                if words(rpc("eth_call", cash_tx, pin)) != [claim]:
                    raise ValueError("Simulated knock-out claim differs from the funded receipt")
            else:
                cash_tx, cash_strike = simulate(0)
                if cash_strike:
                    raise ValueError("Cash-only exercise has a nonzero strike")
        except Reverted:
            return unavailable(f"{cash_action} reverted from the holder at this block")
        else:
            return dict(status="simulated", cashTransaction=cash_tx, cashAction=cash_action,
                        cashClaimRaw=claim, grossStrikeRaw=0, netQuoteRaw=-claim)

    cash = cash_only()
    if budget is not None:
        return compare_budget(out, receipt, budget, minimum or 0, spot_input, cash, None if capped else simulate,
                              venues=purchase_venues if compare_v3 else None)
    if liquidate:
        out["cashOnly"] = cash
        sale = unavailable("No live physical inventory to sell")
        if not capped and 0 < inventory < 2**128:
            try:
                tx, strike = simulate(inventory)
                proceeds, _ = read(quoter, f"quoteExactInputSingle(({KEY},bool,uint128,bytes))",
                                   f"({spot_key},{str(zero_for_one).lower()},{inventory},0x)")
                if not 0 < proceeds < 2**128:
                    raise Reverted("No positive spot output within the v4 router's uint128 guard")
            except (RuntimeError, ValueError) as exc:
                sale = unavailable(str(exc))
            else:
                sale = dict(status="conditional", exerciseTransaction=tx, exerciseBaseRaw=inventory,
                            spotBaseRaw=inventory, minimumQuoteOutRaw=proceeds, grossStrikeRaw=strike,
                            cashClaimRaw=claim, netQuoteRaw=strike - claim - proceeds)
        out["exerciseAndSell"] = sale
        if cash["status"] == "simulated" and sale["status"] == "conditional":
            out["comparison"] = dict(status="conditional_before_gas",
                                     extraQuoteReceivedRaw=cash["netQuoteRaw"] - sale["netQuoteRaw"])
        return out

    physical = unavailable(
        "The cap closed the range; physical inventory is no longer available"
        if capped
        else "Remaining inventory is below the full requested quantity"
    )
    if requested <= inventory:
        try:
            tx, strike = simulate(requested)
        except Reverted as exc:
            physical = unavailable(str(exc))
        else:
            physical = dict(
                status="simulated",
                baseRaw=requested,
                grossStrikeRaw=strike,
                cashClaimRaw=claim,
                netQuoteRaw=strike - claim,
                transaction=tx,
            )
    out["physical"] = physical

    alt = cash
    if cash["status"] == "simulated":
        alt = with_spot(requested, -claim)
        if "spotInputRaw" in alt:
            alt.update(baseRaw=requested, postCashQuoteBalanceRaw=quote_balance + claim)
        alt.update(cashClaimRaw=claim, cashTransaction=cash["cashTransaction"], cashAction=cash["cashAction"])
    elif not capped and not claim:
        alt["standaloneSpot"] = (
            "A standalone spot purchase leaves the right in the wallet, so it has a different terminal payoff."
        )
    out["cashPlusSpot"] = alt
    if physical["status"] == "simulated" and alt["status"] == "conditional":
        out["comparison"] = dict(
            status="conditional_before_gas", physicalSavingRaw=alt["netQuoteRaw"] - physical["netQuoteRaw"]
        )
    if not capped and 0 < inventory < requested:
        deficit = requested - inventory
        try:
            tx, strike = simulate(inventory)
        except Reverted as exc:
            partial = unavailable(str(exc))
        else:
            exercise_cost = strike - claim
            partial = with_spot(deficit, exercise_cost)
            partial.update(
                grossStrikeRaw=strike,
                cashClaimRaw=claim,
                exerciseNetQuoteRaw=exercise_cost,
                postExerciseQuoteBalanceRaw=quote_balance - exercise_cost,
            )
            if partial["status"] == "conditional":
                partial["exerciseTransaction"] = tx
                if alt["status"] == "conditional":
                    out["comparison"] = dict(
                        status="conditional_before_gas",
                        partialPlusSpotSavingRaw=alt["netQuoteRaw"] - partial["netQuoteRaw"],
                    )
        partial.update(exerciseBaseRaw=inventory, spotBaseRaw=deficit)
        out["partialPlusSpot"] = partial
    return out


def compare_budget(out, receipt, budget, minimum, quote_input, cash, simulate=None, *, venues=None):
    from tick_math import inventory_size

    balance = out["holderQuoteBalanceRaw"]
    out.pop("requestedBaseRaw")
    out.update(
        mode="quoteBudget",
        closingBudgetRaw=budget,
        minimumBaseRaw=minimum,
        seriesAuctionPremiumRaw=receipt[8],
        closingBudgetPlusSeriesPremiumRaw=budget + receipt[8],
    )
    phase, owns = out["phase"], out["holderRight"] == 1
    keeps_right = owns and phase in ("Live", "KnockedOut")

    def route(quantity, strike, claim, right_after):
        spot_spend = budget + claim - strike
        if spot_spend < 0:
            raise ValueError("Exercise exceeds the closing budget")
        metadata = {}
        spot_base = 0
        if spot_spend:
            v4_base = None
            if spot_spend < 2**127:
                try:
                    v4_base = quote_input(spot_spend)
                except Reverted:
                    if venues is None:
                        return unavailable("Ordinary pool could not quote the entire exact input")
            elif venues is None:
                return unavailable("Spot input exceeds the supported signed v4 delta")
            if venues is None:
                if not 0 < v4_base < 2**127:
                    return unavailable("Ordinary pool could not return positive BASE within the signed v4 delta")
                spot_base = v4_base
            else:
                venue, metadata = venues(spot_spend, v4_base, exact_input=True)
                if venue is None:
                    return dict(unavailable("No venue could quote the full spot input"), **metadata)
                spot_base = int(venue["outputRaw"])
        received = quantity + spot_base
        if received < minimum:
            status = "below_minimum"
        elif spot_spend:
            status = "conditional"
        elif quantity or claim:
            status = "simulated"
        else:
            status = "hold"
        return dict(
            status=status,
            baseReceivedRaw=received,
            netQuoteRaw=budget,
            exerciseBaseRaw=quantity,
            grossStrikeRaw=strike,
            cashClaimRaw=claim,
            spotInputRaw=spot_spend,
            minimumSpotOutputRaw=max(0, minimum - quantity),
            spotBaseRaw=spot_base,
            keepsUsableRight=right_after,
            **metadata,
        )

    if budget > balance:
        reason = "Wallet QUOTE is below the requested net spend"
        out.update(
            spotOnly=unavailable(reason),
            cashPlusSpot=unavailable(reason),
            inventoryPlusSpot=unavailable(reason),
        )
        return out

    out["spotOnly"] = route(0, 0, 0, keeps_right)
    out["cashPlusSpot"] = cash if cash["status"] != "simulated" else route(0, 0, cash["cashClaimRaw"], False)
    if not simulate:
        out["inventoryPlusSpot"] = unavailable("No owned live physical inventory at this block")
    else:
        claim = out["cashClaimRaw"]
        available = min(budget, out["holderHookAllowanceRaw"]) + claim
        quantity = inventory_size(out["remainingBaseRaw"], available, receipt, not out["spot"]["zeroForOne"])
        if not quantity:
            out["inventoryPlusSpot"] = unavailable(
                "No positive live inventory fits the present budget and hook allowance"
            )
        else:
            try:
                _, strike = simulate(quantity)
            except Reverted as exc:
                out["inventoryPlusSpot"] = unavailable(str(exc))
            else:
                if strike > available:
                    raise ValueError("Rounded hook strike exceeds the authorized spend")
                out["inventoryPlusSpot"] = route(quantity, strike, claim, False)
    valid = {
        k: out[k]["baseReceivedRaw"]
        for k in ("spotOnly", "cashPlusSpot", "inventoryPlusSpot")
        if out[k]["status"] in ("simulated", "conditional", "hold")
    }
    if valid:
        largest = max(valid.values())
        out["comparison"] = dict(
            status="quoted_before_gas",
            mostBaseRaw=largest,
            mostBaseAmongCompared=[k for k, v in valid.items() if v == largest],
        )
    return out


def standalone_spot_cost(spend, bought, base_decimals, quote_decimals, extra_gas=None):
    """Cost of the same positive spot fill relative to keeping its QUOTE with the bid-only route."""
    def price(total):
        row = {"quoteAtoms": str(total), "baseAtoms": str(bought)}
        if base_decimals is not None and quote_decimals is not None:
            rate = Fraction(total * 10**base_decimals, bought * 10**quote_decimals)
            row["quotePerBase"] = {"numerator": str(rate.numerator), "denominator": str(rate.denominator)}
        return row

    cost = {"beforeGas": price(spend)}
    if extra_gas is not None:
        cost["incrementalGasQuoteRaw"] = str(extra_gas)
        cost["withGas"] = price(spend + extra_gas)
    return cost


def compare_entry(out, read, uint, entry_budget=None, purchase_venues=None, extra_gas=None):
    """Price the buyer’s choices from the same wallet, ordinary pool and block."""
    hook, buyer, series, target = out["hook"], out["holder"], out["series"], out["requestedBaseRaw"]
    quote, spot = out["quoteToken"], out["spot"]
    balance = uint(quote, "balanceOf(address)", buyer)
    out.update(mode="beforeBid", holderQuoteBalanceRaw=balance)
    out.pop("comparison")

    def spot_quote(exact_input, amount):
        method = "quoteExactInputSingle" if exact_input else "quoteExactOutputSingle"
        other = None
        details = {}
        reason = "Swap amount is outside the v4 signed delta range"
        if 0 < amount < 2**127:
            try:
                other, _ = read(spot["quoter"], f"{method}(({KEY},bool,uint128,bytes))",
                                f"({spot['poolKey']},{str(spot['zeroForOne']).lower()},{amount},0x)")
                reason = "Ordinary v4 pool returned zero for this trade"
            except Reverted:
                reason = "Ordinary v4 pool could not quote this amount"
        if purchase_venues and amount > 0:
            v4_quote = None if other == 0 and not exact_input else other
            selected, details = purchase_venues(amount, v4_quote, exact_input=exact_input)
            if selected is None:
                return dict(unavailable("No direct venue could quote this purchase"), **details)
            other = int(selected["outputRaw" if exact_input else "inputRaw"])
        if not other:
            return unavailable(reason)
        spent, received = (amount, other) if exact_input else (other, amount)
        return dict(status="quoted", quoteSpendRaw=spent, baseReceivedRaw=received,
                    targetRemainingRaw=max(0, target - received), balanceCoversSpend=balance >= spent, **details)

    full = out["spotFull"] = spot_quote(False, target)
    def spot_with_limit(limit):
        if limit == 0:
            return dict(status="hold", quoteSpendRaw=0, baseReceivedRaw=0,
                        targetRemainingRaw=target, balanceCoversSpend=True)
        if full["status"] == "quoted" and full["quoteSpendRaw"] <= limit:
            return dict(full, swapKind="exactOutput")
        route = spot_quote(True, limit)
        if route["status"] == "quoted":
            if route["baseReceivedRaw"] > target:
                return unavailable("Could not verify a spot purchase bounded by the requested target")
            route["swapKind"] = "exactInput"
        return route

    if entry_budget is not None:
        if not 0 <= entry_budget < 2**256:
            raise ValueError("Entry budget must be a nonnegative uint256 QUOTE amount")
        spendable = min(entry_budget, balance)
        out.update(entryBudgetRaw=entry_budget, spendableAtEntryRaw=spendable,
                   spotAtEntryBudget=spot_with_limit(spendable))
    if out["phase"] != "Auction":
        reason = f"Series phase is {out['phase']}; no current auction ask"
        if entry_budget is not None:
            out["spotWithBidChange"] = unavailable(reason)
        return dict(out, bid=unavailable(reason), spotAtPremium=unavailable(reason))
    premium, _, lot, _, _ = read(hook, "quote(uint256)", series)
    allowance = uint(quote, "allowance(address,address)", buyer, hook)
    bid = dict(premiumRaw=premium, currentLotBaseRaw=lot, baseReceivedNowRaw=0, targetRemainingRaw=target,
               balanceCoversSpend=balance >= premium, allowanceCoversSpend=allowance >= premium)
    if entry_budget is not None:
        bid["withinEntryBudget"] = premium <= entry_budget
    try:
        paid = uint(hook, "bid(uint256,uint256,address)", series, premium, buyer)
    except Reverted:
        bid.update(unavailable("Bid simulation reverted at the quoted ask"))
    else:
        if paid != premium:
            raise ValueError("Auction quote and pinned bid simulation disagree")
        bid["status"] = "simulated"
    if entry_budget is not None:
        if premium > spendable:
            change = unavailable("The displayed bid exceeds the funded entry limit")
        elif bid["status"] != "simulated" or not bid["allowanceCoversSpend"]:
            change = unavailable("The buyer cannot currently place the bid at the displayed ask")
        else:
            change = spot_with_limit(spendable - premium)
            if "quoteSpendRaw" in change:
                maximum = premium + change["quoteSpendRaw"]
                change.update(maxBidPremiumRaw=premium, maxCombinedQuoteSpendRaw=maximum,
                              guaranteedUnspentEntryQuoteRaw=spendable - maximum)
        if change["status"] == "quoted":
            change["standaloneSpotCost"] = standalone_spot_cost(
                change["quoteSpendRaw"], change["baseReceivedRaw"], out.get("baseDecimals"), out.get("quoteDecimals"), extra_gas
            )
        out["spotWithBidChange"] = change
    return dict(out, bid=bid, spotAtPremium=spot_quote(True, premium))


def present_spot_cost(result):
    cost = result.get("spotWithBidChange", {}).get("standaloneSpotCost")
    if cost is None:
        return
    for key, label in (("beforeGas", "before gas"), ("withGas", "including the supplied extra gas")):
        if key not in cost:
            continue
        row = cost[key]
        if "quotePerBase" in row:
            rate = row["quotePerBase"]
            with localcontext() as context:
                context.prec = 9
                display = Decimal(rate["numerator"]) / Decimal(rate["denominator"])
            unit = f"about {display} QUOTE per BASE"
        else:
            unit = f"{row['quoteAtoms']} QUOTE atoms per {row['baseAtoms']} BASE atoms"
        print(f"Break-even mark on the extra spot holding {label}  {unit}")


def present(result):
    if result.get("mode") == "quoteBudget":
        print(f"Block {result['block']['number']} ({result['block']['hash']})")
        quote = lambda x: human_amount(x, result["quoteDecimals"], "QUOTE")
        base = lambda x: human_amount(x, result["baseDecimals"], "BASE")
        print(f"Closing wallet spend {quote(result['closingBudgetRaw'])}, minimum delivery {base(result['minimumBaseRaw'])}")
        print(f"Original series auction premium {quote(result['seriesAuctionPremiumRaw'])}. A transferee can have a different cost basis.")
        for name, label in (("spotOnly","Ordinary spot"),("cashPlusSpot","Claim and buy spot"),
                            ("inventoryPlusSpot","Buy affordable inventory first, then spot")):
            row = result[name]
            if "baseReceivedRaw" in row:
                print(f"{label}  {base(row['baseReceivedRaw'])} ({row['status']}, ordinary spot input {quote(row['spotInputRaw'])})")
                if row.get("spotVenue"):
                    venue = row["spotVenue"]
                    print(f"  Spot venue {venue['protocol']} at {venue['fee']} pips, before gas.")
            else:
                print(f"{label}  {row['reason']}")
        if "mostBaseRaw" in result["comparison"]:
            print("Largest immediate delivery among quoted routes " + base(result["comparison"]["mostBaseRaw"]))
        print("Ordinary spot keeps any existing right. Spot legs require router authorization and inclusion at the quoted price.")
        return
    print(f"Block {result['block']['number']}  {result['block']['hash']}  |  chain {result['chainId']}")
    print(f"Series {result['series']}  {result['phase']}  |  right balance {result['holderRight']}")
    print(
        f"Request {human_amount(result['requestedBaseRaw'], result['baseDecimals'], 'BASE')}  {result['baseToken']}"
    )
    print(f"QUOTE  {result['quoteToken']}")
    if "walletExecution" in result:
        print(result["walletExecution"])
    if result.get("mode") == "beforeBid":
        def amount(value, side):
            return human_amount(value, result[side + "Decimals"], side.upper())
        print(f"Wallet balance  {amount(result['holderQuoteBalanceRaw'], 'quote')}")
        bid = result["bid"]
        if "premiumRaw" in bid:
            print(f"Whole-lot right  {amount(bid['premiumRaw'], 'quote')} premium, "
                  f"{amount(bid['currentLotBaseRaw'], 'base')} in range now, zero BASE received at bid")
            print(f"  Balance covers premium: {bid['balanceCoversSpend']}. Hook allowance covers premium: "
                  f"{bid['allowanceCoversSpend']}. Bid simulation: {bid['status']}.")
        if "reason" in bid:
            print("  " + bid["reason"])
        choices = [("spotFull", "Buy full target now"), ("spotAtPremium", "Spend the premium on spot now")]
        if "spotAtEntryBudget" in result:
            print(f"Entry spending limit  {amount(result['entryBudgetRaw'], 'quote')}. "
                  f"Available from wallet  {amount(result['spendableAtEntryRaw'], 'quote')}.")
            if "withinEntryBudget" in bid:
                print(f"Whole-lot premium within spending limit: {bid['withinEntryBudget']}.")
            choices.append(("spotAtEntryBudget", "Buy up to the target with the available entry budget"))
            if "spotWithBidChange" in result:
                choices.append(("spotWithBidChange", "Spot purchase after reserving the displayed bid maximum"))
        for key, label in choices:
            route = result[key]
            if route["status"] in ("quoted", "hold"):
                print(f"{label}  {amount(route['quoteSpendRaw'], 'quote')} buys "
                      f"{amount(route['baseReceivedRaw'], 'base')}, "
                      f"{amount(route['targetRemainingRaw'], 'base')} still needed. "
                      f"Balance covers spend: {route['balanceCoversSpend']}.")
            else:
                print(f"{label}  {route['reason']}")
            if "maxCombinedQuoteSpendRaw" in route:
                print(f"  Maximum premium plus spot payment {amount(route['maxCombinedQuoteSpendRaw'], 'quote')}. "
                      "An improved bid price stays in the wallet.")
            if route.get("spotVenue"):
                venue = route["spotVenue"]
                print(f"  Spot venue {venue['protocol']} at {venue['fee']} pips, before gas.")
        print("Spot quotes exclude gas and router authorization. Future inventory and top-up cost depend on the path.")
        return
    if result.get("mode") == "liquidate":
        print(result["hold"])
        for key, label in (("cashOnly", "Claim cash"), ("exerciseAndSell", "Exercise and sell all delivered BASE")):
            route = result[key]
            if "netQuoteRaw" in route:
                proceeds = human_amount(-route["netQuoteRaw"], result["quoteDecimals"], "QUOTE")
                print(f"{label}  |  {proceeds} net proceeds before gas")
            else:
                print(f"{label}  |  {route['reason']}")
        if "extraQuoteReceivedRaw" in result["comparison"]:
            difference = human_amount(result["comparison"]["extraQuoteReceivedRaw"], result["quoteDecimals"], "QUOTE")
            print(f"Additional proceeds from selling inventory before gas  |  {difference}")
        return
    for name, label in (
        ("physical", "Physical exercise"),
        ("cashPlusSpot", "Cash-only plus spot"),
        ("partialPlusSpot", "Remaining inventory plus spot"),
    ):
        if name not in result:
            continue
        route = result[name]
        print(f"{label}: {route['status']}")
        if name == "partialPlusSpot":
            exercise_amount = human_amount(route["exerciseBaseRaw"], result["baseDecimals"], "BASE")
            spot_amount = human_amount(route["spotBaseRaw"], result["baseDecimals"], "BASE")
            print(f"  Exercise quantity {exercise_amount}, separate spot quantity {spot_amount}")
        if "netQuoteRaw" in route:
            print(f"  Net quote spent {human_amount(route['netQuoteRaw'], result['quoteDecimals'], 'QUOTE')}")
        if "reason" in route or "condition" in route:
            print("  " + route.get("reason", route.get("condition", "")))
        if "standaloneSpot" in route:
            print("  " + route["standaloneSpot"])
    if "physicalSavingRaw" in result["comparison"]:
        saving = result["comparison"]["physicalSavingRaw"]
        print(
            f"Cash plus spot minus physical, before gas: {human_amount(saving, result['quoteDecimals'], 'QUOTE')}"
        )
    for name in ("partialPlusSpot", "cashPlusSpot"):
        venue = result.get(name, {}).get("spotVenue")
        if venue:
            print(f"{name} uses {venue['protocol']} at {venue['fee']} pips, before gas.")
    if "partialPlusSpotSavingRaw" in result["comparison"]:
        saving = human_amount(
            result["comparison"]["partialPlusSpotSavingRaw"], result["quoteDecimals"], "QUOTE"
        )
        print(f"QUOTE saved by taking remaining inventory and buying the shortfall, before gas: {saving}")
    if "exerciseTransaction" in result.get("partialPlusSpot", {}):
        tx = result["partialPlusSpot"]["exerciseTransaction"]
        print(f"Inventory-only first transaction from {tx['from']} to {tx['to']}, value 0\n{tx['data']}")
    if result["physical"]["status"] == "simulated":
        tx = result["physical"]["transaction"]
        print(f"Physical transaction from {tx['from']} to {tx['to']}, value 0\n{tx['data']}")
    alt = result["cashPlusSpot"]
    if "cashTransaction" in alt:
        tx = alt["cashTransaction"]
        label = "Funded cap claim" if alt["cashAction"] == "claim(uint256)" else "Cash-only exercise"
        amount = human_amount(alt["cashClaimRaw"], result["quoteDecimals"], "QUOTE")
        print(f"{label} pays {amount}")
        print(f"Cash transaction from {tx['from']} to {tx['to']}, value 0\n{tx['data']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--rpc", default=os.getenv("UHI_READ_RPC"), help="HTTP(S) read endpoint; defaults to UHI_READ_RPC"
    )
    parser.add_argument(
        "--block", default="latest", help="block hash, decimal/hex height, or latest (resolved once)"
    )
    parser.add_argument("--chain-id", type=int, help="require this chain")
    parser.add_argument("--lens", help="exercise lens required for holder routes")
    parser.add_argument("--before-bid", action="store_true", help="compare a whole-lot bid and ordinary spot purchases with the current wallet funds")
    parser.add_argument("--entry-budget-raw", type=int,
                        help="optional QUOTE spending limit, in raw units, before bidding")
    parser.add_argument("--bid-change-gas-quote-raw", type=int,
                        help="estimated extra fee or fee ceiling for bid plus spot over bid alone, in QUOTE atoms")
    parser.add_argument("--holder", "--buyer", required=True, help="wallet evaluated at the pinned block")
    parser.add_argument("--hook", required=True)
    parser.add_argument("--series", type=int, required=True)
    amt = parser.add_mutually_exclusive_group(required=True)
    amt.add_argument("--base-raw", type=int, help="exact amount in smallest token units")
    amt.add_argument("--quote-budget-raw", type=int, help="fixed closing net QUOTE spend in token atoms")
    amt.add_argument("--quote-budget", help="fixed closing net QUOTE spend in decimal token units")
    limits = parser.add_mutually_exclusive_group()
    limits.add_argument("--min-base-raw", type=int, help="minimum total BASE atoms for a fixed closing QUOTE spend")
    limits.add_argument("--min-base", help="minimum total decimal BASE for a fixed closing QUOTE spend")
    amt.add_argument("--liquidate", action="store_true", help="compare exits retaining zero new BASE")
    amt.add_argument("--base", help="exact decimal BASE amount")
    parser.add_argument(
        "--quoter", help="trusted official v4 Quoter, defaults to the canonical Ethereum mainnet deployment"
    )
    parser.add_argument("--spot-pool-id", help="require this expected ordinary bytes32 PoolId")
    parser.add_argument(
        "--spot-fee", type=int, help="ordinary pool fee in ppm; default to the series pool fee"
    )
    parser.add_argument(
        "--spot-spacing", type=int, help="ordinary pool tick spacing; default to the series pool spacing"
    )
    parser.add_argument("--spot-venues", choices=("v4", "v3-and-v4"), default="v4",
                        help="compare one-hop purchases on the specified v4 pool and optionally four Ethereum v3 fee tiers")
    parser.add_argument("--safe-route", choices=("physical", "partialPlusSpot", "cashPlusSpot", "inventoryPlusSpot", "cashOnly", "exerciseAndSell", "bidPlusSpot"),
                        help="prepare one unsigned standard Safe transaction from this comparison")
    parser.add_argument("--scoped-spot-approval", action="store_true",
                        help="replace insufficient ordinary grants for one funded cap claim and exact BASE purchase")
    parser.add_argument("--max-close-net-quote-raw", type=int,
                        help="maximum net QUOTE debit in atoms for an exact BASE cashPlusSpot Safe batch")
    parser.add_argument("--deadline-seconds", type=int, default=120,
                        help="router deadline in seconds from the pinned block (default 120)")
    parser.add_argument("--human", action="store_true", help="print a wallet summary instead of JSON")
    options = parser.parse_args()
    fixed_budget = options.quote_budget_raw is not None or options.quote_budget is not None
    if options.max_close_net_quote_raw is not None:
        if options.safe_route != "cashPlusSpot" or fixed_budget or options.before_bid or options.liquidate:
            parser.error("--max-close-net-quote-raw requires an exact BASE cashPlusSpot Safe purchase at close")
        if not 0 <= options.max_close_net_quote_raw < 2**256:
            parser.error("--max-close-net-quote-raw must be a nonnegative uint256 in QUOTE atoms")
    if options.scoped_spot_approval and (options.safe_route != "cashPlusSpot" or fixed_budget):
        parser.error("--scoped-spot-approval requires --safe-route cashPlusSpot and an exact BASE target")
    if options.spot_venues == "v3-and-v4" and options.liquidate:
        parser.error("--spot-venues v3-and-v4 requires a spot purchase")
    if fixed_budget and (options.before_bid or options.safe_route not in (None, "inventoryPlusSpot", "cashPlusSpot")):
        parser.error("Closing QUOTE budgets support inventoryPlusSpot or cashPlusSpot at close")
    if not fixed_budget and options.safe_route == "inventoryPlusSpot":
        parser.error("inventoryPlusSpot requires a closing QUOTE budget")
    if not fixed_budget and (options.min_base_raw is not None or options.min_base is not None):
        parser.error("A minimum BASE requires a fixed closing QUOTE budget")
    if options.entry_budget_raw is not None and not options.before_bid:
        parser.error("--entry-budget-raw requires --before-bid")
    if options.bid_change_gas_quote_raw is not None:
        if not options.before_bid or options.entry_budget_raw is None:
            parser.error("--bid-change-gas-quote-raw requires --before-bid and --entry-budget-raw")
        if not 0 <= options.bid_change_gas_quote_raw < 2**256:
            parser.error("--bid-change-gas-quote-raw must be a nonnegative uint256 in QUOTE atoms")
    if options.safe_route == "bidPlusSpot" and (not options.before_bid or options.entry_budget_raw is None):
        parser.error("bidPlusSpot requires --before-bid and an explicit --entry-budget-raw")
    if options.before_bid and (options.safe_route not in (None, "bidPlusSpot") or options.liquidate):
        parser.error("--before-bid requires a BASE target and supports the bidPlusSpot route")
    if options.safe_route and options.liquidate != (options.safe_route in ("cashOnly", "exerciseAndSell")):
        parser.error("Use --liquidate for cashOnly or exerciseAndSell, and a BASE target for purchase routes")
    if not options.rpc or not options.rpc.startswith(("https://", "http://")):
        parser.error("An HTTP(S) endpoint is required through UHI_READ_RPC or --rpc")
    try:
        rpc = rpc_transport(options.rpc)
        result = decision(rpc, options)
        if options.safe_route:
            from safe_prepare import prepare
            minimum_supplied = options.min_base_raw is not None or options.min_base is not None
            result["safeBatch"] = prepare(rpc, result, options.safe_route, options.deadline_seconds,
                                          minimum_supplied=minimum_supplied, scoped_spot_approval=options.scoped_spot_approval,
                                          max_close_net_quote_raw=options.max_close_net_quote_raw)
        canonical = rpc("eth_getBlockByNumber", hex(result["block"]["number"]), False)
        if not canonical or canonical["hash"] != result["block"]["hash"]:
            raise ValueError("Observation block changed during comparison")
    except (RuntimeError, ValueError, subprocess.SubprocessError) as e:
        parser.exit(2, f"Read failed: {e}\n")
    if options.human and options.safe_route:
        from safe_prepare import present_safe
        present_safe(result["safeBatch"])
        if result["safeBatch"]["status"] == "prepared":
            present_spot_cost(result)
    elif options.human:
        present(result)
        present_spot_cost(result)
    else:
        # JavaScript wallets can parse these amounts as BigInt without losing token atoms.
        result["series"] = str(result["series"])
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
                    group[key] = str(value)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
