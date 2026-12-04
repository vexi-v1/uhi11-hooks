"""Prepare an unsigned holder transaction for a standard Ethereum Safe 1.4.1."""
import json
import re

from run import KEY, RECEIPT_WORDS, ZERO, calldata, cast, read_receipt, words

SAFE = "0x41675c099f32341bf84bfc5382af534df5c7461a"
MULTISEND = "0x9641d764fc13c8b624c04430c7356c1c7c8102e2"
ROUTER = "0x66a9893cc07d91d95644aedd05d03f95e1dba8af"
PERMIT2 = "0x000000000022d473030f116ddee9f6b43ac78ba3"
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
USDC_IMPLEMENTATION_SLOT = "0x7050c9e0f4ca769c69bd3a8ef740bc37934f8e2c036e5a723fd8ee048ed3f8c3"
USDC_IMPLEMENTATION = "0x43506849d7c04f9138d1a2050bbf3a0c054402dd"
USDC_APPROVAL_RUNTIMES = {
    USDC: "0xd80d4b7c890cb9d6a4893e6b52bc34b56b25335cb13716e0d1d31383e6b41505",
    USDC_IMPLEMENTATION: "0xcdfb7d322961af3acae7a8f7ee8b69c205b36f576cc5b077f170c7eb8ecbe3ea",
}
MANAGER = "0x000000000004444c5dc75cb358380d2e3de08a90"
QUOTER = "0x99bd42b2b22e531f283b7f8a86dff631eb16a9d1"
PROXY_HASH = "0xd7d408ebcd99b2b70be43e20253d6d92a8ea8fab29bd3be7f55b10032331fb4c"
# Verified Ethereum deployment runtime hashes. The same exact contracts support isolated Ethereum forks.
RUNTIMES = {
    SAFE: "0x1fe2df852ba3299d6534ef416eefa406e56ced995bca886ab7a553e6d0c5e1c4",
    MULTISEND: "0xecd5bd14a08c5d2122379900b2f272bdf107a7e92423c10dd5fe3254386c9939",
    ROUTER: "0x6a5f46971b50c6e1b7eef97902311444e479d734e4f80ad88367783cf373fe7f",
    PERMIT2: "0xc67d1657868aa5146eaf24fb879fb1fdec3d2d493b3683a61c9c2f4fb2851131",
    MANAGER: "0x785f1014552b7ce7d5fb7d0c970ca60edee94fd00425d7ca21609acac7ce1293",
    QUOTER: "0x6ea0b89e6ad804a982d971baa5dfbeaad9ecc5ecd5f45371bb88180111eccc5b",
}
HASH_TX = "getTransactionHash(address,uint256,bytes,uint8,uint256,uint256,uint256,address,address,uint256)"


def abi(types, *args):
    return cast("abi-encode", "x(" + types + ")", *args)


def sale_call(pool_key, zero_for_one, base, quote, quantity, minimum, deadline):
    params = abi(f"({KEY},bool,uint128,uint128,bytes)",
                 f"({pool_key},{str(zero_for_one).lower()},{quantity},{minimum},0x)")
    # The preceding exact transfer funds SETTLE on the router. TAKE_ALL pays the Safe.
    settle = abi("address,uint256,bool", base, quantity, "false")
    take = abi("address,uint256", quote, minimum)
    plan = abi("bytes,bytes[]", "0x060b0f", f"[{params},{settle},{take}]")
    return calldata("execute(bytes,bytes[],uint256)", "0x10", f"[{plan}]", deadline)


def router_call(pool_key, zero_for_one, base, quote, quantity, maximum, deadline, *, exact_input=False):
    # Exact input spends QUOTE for at least quantity BASE. Exact output buys quantity BASE.
    specified, limit = (maximum, quantity) if exact_input else (quantity, maximum)
    params = abi(f"({KEY},bool,uint128,uint128,bytes)",
                 f"({pool_key},{str(zero_for_one).lower()},{specified},{limit},0x)")
    settle = abi("address,uint256", quote, maximum)
    take = abi("address,uint256", base, quantity)
    # SETTLE_ALL pulls up to maximum QUOTE via Permit2 and TAKE_ALL sends all BASE to the Safe.
    actions = "0x060c0f" if exact_input else "0x080c0f"
    plan = abi("bytes,bytes[]", actions, f"[{params},{settle},{take}]")
    return calldata("execute(bytes,bytes[],uint256)", "0x10", f"[{plan}]", deadline)


def multisend(calls):
    payload = ""
    for call in calls:
        body = bytes.fromhex(call["data"][2:])
        payload += "00" + call["to"][2:] + "00" * 32 + f"{len(body):064x}" + body.hex()
    return calldata("multiSend(bytes)", "0x" + payload)


def simulate(rpc, holder, data, pin):
    # Safe's simulateAndRevert returns [success, returndata length, raw returndata] via REVERT.
    # MultiSendCallOnly.multiSend has no return value. Accept only its exact success envelope.
    simulation = "simulateAndRevert(address,bytes)"
    try:
        rpc("eth_call", {"from": holder, "to": holder, "data": calldata(simulation, MULTISEND, data)}, pin)
    except RuntimeError as exc:
        raw = getattr(exc, "data", None)
        if raw == "0x" + f"{1:064x}" + "00" * 32:
            return dict(status="succeeded", scope="All inner calls in Safe context at the pinned block. Owner signatures, guards, relayer and future inclusion are outside this simulation.")
        if isinstance(raw, str) and re.fullmatch(r"0x(?:[0-9a-fA-F]{2}){64,}", raw):
            result = bytes.fromhex(raw[2:])
            if int.from_bytes(result[:32], "big") == 0 and int.from_bytes(result[32:64], "big") == len(result) - 64:
                return dict(status="reverted", reason="The Safe delegatecall reverted at the pinned block.")
    return dict(status="unknown", reason="The RPC did not return the expected Safe simulation envelope.")


def authorizations(read, holder, quote, hook_allowance, hook_due, maximum, expiry, deadline, now, *, scoped=False):
    info = dict(hookDueRaw=str(hook_due), hookAllowanceRaw=None if hook_allowance is None else str(hook_allowance),
                routerMaximumQuoteRaw=str(maximum))
    try:
        erc20 = read(quote, "allowance(address,address)", holder, PERMIT2)
        permit = read(PERMIT2, "allowance(address,address,address)", holder, quote, ROUTER)
        if len(erc20) != 1 or len(permit) != 3 or permit[0] >= 2**160 or max(permit[1:]) >= 2**48:
            raise ValueError("Malformed allowance record")
    except (RuntimeError, ValueError):
        return info, "Could not verify ERC-20 and Permit2 allowances at the pinned block."
    info.update(erc20ToPermit2Raw=str(erc20[0]), permit2ToRouterRaw=str(permit[0]),
                permit2Expiry=permit[1], permit2Nonce=str(permit[2]))
    if hook_due and (hook_allowance is None or hook_allowance < hook_due):
        return info, "At least one existing allowance is below its leg's maximum payment."
    last = min(deadline, permit[1])
    if scoped:
        if maximum <= 0 or deadline >= 2**48:
            return info, "Scoped approval requires a positive spot payment and a uint48 deadline."
        info["scopedSpotApproval"] = dict(
            maximumRaw=str(maximum), erc20Replaced=erc20[0] < maximum,
            permit2Replaced=permit[0] < maximum or permit[1] <= now,
            replacedAmountsAfterSwapRaw="0", permit2ReplacementExpiry=deadline,
        )
        # MultiSendCallOnly checks call success but cannot validate an arbitrary token's approve return value.
        if info["scopedSpotApproval"]["erc20Replaced"] and quote.lower() != USDC:
            return info, "Replacing an ERC-20 grant in this batch currently supports Ethereum USDC only."
        if info["scopedSpotApproval"]["permit2Replaced"]:
            last = deadline
    elif min(erc20[0], permit[0]) < maximum:
        return info, "At least one existing allowance is below its leg's maximum payment."
    info["lastValidTimestamp"] = last if expiry is None else min(last, expiry - 1)
    if info["lastValidTimestamp"] <= now:
        return info, "The series, router deadline or Permit2 approval leaves no later valid timestamp."
    return info, None


def known_usdc_approval(rpc, pin):
    """Bind USDC's proxy, implementation and approve behavior to the observed block."""
    implementation = rpc("eth_getStorageAt", USDC, USDC_IMPLEMENTATION_SLOT, pin)
    expected = "0x" + USDC_IMPLEMENTATION[2:].rjust(64, "0")
    if not isinstance(implementation, str) or implementation.lower() != expected:
        return False
    return all(cast("keccak", rpc("eth_getCode", addr, pin)) == digest
               for addr, digest in USDC_APPROVAL_RUNTIMES.items())


def scoped_spot_calls(quote, auth):
    """Temporarily replace only inadequate ordinary grants and clear their residuals."""
    scope = auth["scopedSpotApproval"]
    maximum = scope["maximumRaw"]
    deadline = scope["permit2ReplacementExpiry"]
    before, after = [], []

    def grant(to, action, data):
        return dict(to=to, value="0", operation=0, action=action, data=data)

    if scope["erc20Replaced"]:
        clear = grant(quote, "clear QUOTE allowance to Permit2", calldata("approve(address,uint256)", PERMIT2, 0))
        if int(auth["erc20ToPermit2Raw"]):
            before.append(clear)  # Tokens that require zero before replacing an existing grant.
        before.append(grant(quote, "approve exact spot ceiling to Permit2",
                            calldata("approve(address,uint256)", PERMIT2, maximum)))
        after.append(clear)
    if scope["permit2Replaced"]:
        def router_grant(amount, action):
            data = calldata("approve(address,address,uint160,uint48)", quote, ROUTER, amount, deadline)
            return grant(PERMIT2, action, data)

        before.append(router_grant(maximum, "approve exact spot ceiling to router"))
        after.append(router_grant(0, "clear router allowance in Permit2"))
    return before, after


def prepare(rpc, decision, route_name, ttl_seconds=120, *, minimum_supplied=None, scoped_spot_approval=False,
            max_close_net_quote_raw=None):
    liquidate = decision.get("mode") == "liquidate"
    budgeted = decision.get("mode") == "quoteBudget"
    entry = decision.get("mode") == "beforeBid"
    direct = route_name == "physical"
    allowed = ("physical", "partialPlusSpot", "cashPlusSpot")
    if entry:
        allowed = ("bidPlusSpot",)
    elif budgeted:
        allowed = ("inventoryPlusSpot", "cashPlusSpot")
    elif liquidate:
        allowed = ("cashOnly", "exerciseAndSell")
    if route_name not in allowed:
        raise ValueError("Expected one of these Safe routes: " + ", ".join(allowed))
    if max_close_net_quote_raw is not None:
        if route_name != "cashPlusSpot" or budgeted or entry or liquidate:
            raise ValueError("A net QUOTE limit requires an exact BASE cashPlusSpot Safe purchase at close")
        if not isinstance(max_close_net_quote_raw, int) or not 0 <= max_close_net_quote_raw < 2**256:
            raise ValueError("The maximum closing net QUOTE debit must be a nonnegative uint256")
    if not 0 < ttl_seconds <= 2**48 - 1:
        raise ValueError("The deadline offset must be a positive uint48 in seconds")
    block = decision["block"]
    holder = decision["holder"]
    now = block["timestamp"]
    deadline = now + ttl_seconds
    pin = dict(blockHash=block["hash"], requireCanonical=True)
    out = dict(status="unavailable", route=route_name, chainId=decision["chainId"], block=block,
               safe=holder, hook=decision["hook"], lens=decision["lens"], series=str(decision["series"]),
               deadline=deadline,
               baseToken=decision["baseToken"], quoteToken=decision["quoteToken"],
               baseDecimals=decision["baseDecimals"], quoteDecimals=decision["quoteDecimals"])

    if budgeted:
        out.update(mode="quoteBudget", closingBudgetRaw=str(decision["closingBudgetRaw"]))
    else:
        out["exactRequestedBaseRaw"] = str(decision["requestedBaseRaw"])

    def unavailable(reason):
        return dict(out, reason=reason)

    def read(to, signature, *args):
        return words(rpc("eth_call", {"from": holder, "to": to, "data": calldata(signature, *args)}, pin))

    def uint(to, signature, *args):
        result = read(to, signature, *args)
        if len(result) != 1:
            raise ValueError(f"Unexpected response to {signature}")
        return result[0]

    if decision["chainId"] not in (1, 31337) or decision["poolManager"] != MANAGER or decision["spot"]["quoter"] != QUOTER:
        return unavailable("Requires the supported Ethereum deployments on Ethereum or a chain-31337 fork.")
    funded_claim = route_name in ("cashOnly", "cashPlusSpot") and decision["phase"] == "KnockedOut"
    if scoped_spot_approval and (not funded_claim or budgeted or route_name != "cashPlusSpot"):
        return unavailable("Scoped spot approval requires a funded cap claim and an exact BASE purchase.")
    if entry:
        if decision["phase"] != "Auction" or decision["bid"].get("status") != "simulated":
            return unavailable("The displayed bid is unavailable for this Safe at the pinned block.")
        route = decision.get("spotWithBidChange", {})
        if route.get("status") == "hold":
            return unavailable("The displayed bid uses the entire entry budget. There is no spot leg to batch.")
    else:
        if (decision["phase"] != "Live" and not funded_claim) or decision["holderRight"] != 1:
            return unavailable("The Safe must own a right exercisable by the selected route.")
        route = decision.get(route_name, {})
    if budgeted:
        if route.get("status") == "below_minimum":
            return unavailable("The quoted total BASE is below the requested minimum.")
        direct = route_name == "inventoryPlusSpot" and route.get("spotInputRaw") == 0
    expected = "simulated" if direct or route_name == "cashOnly" else "conditional"
    if entry:
        expected = "quoted"
    if route.get("status") != expected:
        return unavailable(route.get("reason", "This route was unavailable in the pinned comparison."))
    venue = route.get("spotVenue") or {"protocol": "v4"}
    if budgeted:
        budget = decision["closingBudgetRaw"]
        quantity = route["exerciseBaseRaw"]
        strike, claim = route["grossStrikeRaw"], route["cashClaimRaw"]
        spot_input = route["spotInputRaw"]
        predicted = route["baseReceivedRaw"]
        if minimum_supplied is None:
            minimum_supplied = decision["minimumBaseRaw"] != 0
        minimum = decision["minimumBaseRaw"] if minimum_supplied else predicted
        if not 0 <= budget <= decision["holderQuoteBalanceRaw"]:
            return unavailable("The Safe cannot fund the closing wallet budget.")
        input_limit = 2**160 if venue["protocol"] == "v3" else 2**127
        if (spot_input != budget + claim - strike or not 0 <= spot_input < input_limit
                or route["netQuoteRaw"] != budget or predicted != quantity + route["spotBaseRaw"]
                or not 0 <= minimum <= predicted or (direct and quantity == 0)):
            return unavailable("The budget, minimum delivery or quoted payment is inconsistent.")
        spot_minimum = max(0, minimum - quantity)
        out.update(minimumBaseRaw=str(minimum), minimumSource="user" if minimum_supplied else "pinnedQuote",
                   expectedBaseRaw=str(predicted))
    if not direct and not liquidate:
        limit_bits = 160 if venue["protocol"] == "v3" else 128
        spot_payment = route["quoteSpendRaw"] if entry else route["spotInputRaw"]
        if spot_payment >= 2**limit_bits:
            return unavailable(f"The spot quote exceeds its uint{limit_bits} input limit.")
    deployments = [(SAFE, RUNTIMES[SAFE]), (MANAGER, RUNTIMES[MANAGER])] if direct else RUNTIMES.items()
    for addr, expected in [(holder, PROXY_HASH), *deployments]:
        code = rpc("eth_getCode", addr, pin)
        if code == "0x" or cast("keccak", code) != expected:
            return unavailable(f"Unsupported deployed runtime at {addr}.")
    if uint(holder, "masterCopy()") != int(SAFE, 16):
        return unavailable("The Safe singleton differs from the supported deployment.")
    if not direct and uint(ROUTER, "poolManager()") != int(MANAGER, 16):
        return unavailable("The Universal Router uses a different PoolManager.")
    owners = read(holder, "getOwners()")
    threshold = uint(holder, "getThreshold()")
    if len(owners) < 3 or owners[:2] != [32, len(owners)-2] or not 0 < threshold <= len(owners)-2:
        return unavailable("The Safe has no supported owner threshold.")
    nonce = uint(holder, "nonce()")
    hook, base, quote = decision["hook"], decision["baseToken"], decision["quoteToken"]
    receipt = read_receipt(read, hook, decision["series"])
    if len(receipt) != RECEIPT_WORDS:
        return unavailable("Series expiry could not be read.")
    expiry = receipt[4]
    out.update(singleton=SAFE, threshold=threshold, safeNonce=str(nonce), seriesExpiry=expiry,
               ordinaryPool=decision["spot"], router=ROUTER, permit2=PERMIT2, multiSendCallOnly=MULTISEND)
    out["holderQuoteBalanceRaw"] = str(decision["holderQuoteBalanceRaw"])
    if direct:
        if not budgeted:
            quantity, strike, claim = (route[k] for k in ("baseRaw", "grossStrikeRaw", "cashClaimRaw"))
            if quantity != decision["requestedBaseRaw"] or not quantity:
                return unavailable("The range must deliver the complete requested quantity.")
        if expiry - 1 <= now:
            return unavailable("No later exercise timestamp remains.")
        due = max(0, strike - claim)
        allowance = decision.get("holderHookAllowanceRaw")
        if due and (allowance is None or due > min(decision["holderQuoteBalanceRaw"], allowance)):
            return unavailable("The Safe cannot fund the guarded exercise.")
        sig = "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)"
        data = calldata(sig, decision["series"], quantity, quantity, claim, strike, "0x")
        call = {"from": holder, "to": hook, "value": "0x0", "data": data}
        if (not budgeted and route["transaction"] != call) or words(rpc("eth_call", call, pin)) != [quantity, strike, claim]:
            return unavailable("The direct hook call did not deliver its guarded amounts in simulation.")
        tx = dict(to=hook, value="0", data=data, operation=0, safeTxGas="0", baseGas="0", gasPrice="0",
                  gasToken=ZERO, refundReceiver=ZERO, nonce=str(nonce))
        digest = uint(holder, HASH_TX, hook, 0, data, 0, 0, 0, 0, ZERO, ZERO, nonce)
        return dict(out, status="prepared", deadline=None, lastValidTimestamp=expiry-1, router=None,
                    permit2=None, multiSendCallOnly=None, netQuoteRaw=str(strike-claim),
                    authorizations=dict(hookDueRaw=str(due), hookAllowanceRaw=str(allowance) if allowance is not None else None,
                                        newApprovals=[]),
                    innerCalls=[dict(to=hook, value="0", operation=0, data=data, action="guarded exercise",
                                     minimumBaseRaw=str(quantity), minimumClaimRaw=str(claim), maximumGrossStrikeRaw=str(strike))],
                    simulation=dict(status="succeeded", scope="Direct hook CALL from the Safe at the pinned block. Owner signatures, Safe guard policy and inclusion are outside this simulation."),
                    safeTransaction=tx, safeTransactionHash=f"0x{digest:064x}")
    if liquidate:
        first = route["cashTransaction" if route_name == "cashOnly" else "exerciseTransaction"]
        quantity = route.get("exerciseBaseRaw", 0)
        strike = route["grossStrikeRaw"]
        claim = route["cashClaimRaw"]
        due = max(0, strike - claim)
        allowance = decision.get("holderHookAllowanceRaw")
        out["authorizations"] = dict(hookDueRaw=str(due), hookAllowanceRaw=None if allowance is None else str(allowance),
                                     newApprovals=[], basePrefundedToRouterRaw=str(quantity))
        if due and (allowance is None or due > min(allowance, decision["holderQuoteBalanceRaw"])):
            return unavailable("The Safe cannot fund the hook payment before receiving the sale proceeds.")
        if funded_claim:
            out["lastValidTimestamp"] = None
        elif route_name == "cashOnly":
            out["lastValidTimestamp"] = expiry - 1
        else:
            out["lastValidTimestamp"] = min(expiry - 1, deadline)
        if out["lastValidTimestamp"] is not None and out["lastValidTimestamp"] <= now:
            return unavailable("No later admissible timestamp remains for this route.")
        calls = [dict(to=hook, value="0", operation=0, data=first["data"],
                      action="funded cap claim" if funded_claim else "guarded exercise", baseRecipient=holder,
                      minimumBaseRaw=str(quantity), minimumClaimRaw=str(claim), maximumGrossStrikeRaw=str(strike))]
        if quantity:
            minimum = route["minimumQuoteOutRaw"]
            calls.extend([
                dict(to=base, value="0", operation=0, action="transfer exact BASE to router", recipient=ROUTER,
                     exactBaseRaw=str(quantity), data=calldata("transfer(address,uint256)", ROUTER, quantity)),
                dict(to=ROUTER, value="0", operation=0, action="ordinary v4 exact input", quoteRecipient=holder,
                     exactBaseRaw=str(quantity), minimumQuoteRaw=str(minimum),
                     data=sale_call(decision["spot"]["poolKey"], decision["spot"]["zeroForOne"], base, quote,
                                    quantity, minimum, deadline)),
            ])
        else:
            out["deadline"] = None  # A cash claim has no router step and imposes no router deadline.
        out["netQuoteReceivedRaw"] = str(-route["netQuoteRaw"])
    else:
        exact_input = budgeted
        if entry:
            maximum = route["quoteSpendRaw"]
            delivered = route["baseReceivedRaw"]
            premium = decision["bid"]["premiumRaw"]
            if (premium != route["maxBidPremiumRaw"] or premium + maximum != route["maxCombinedQuoteSpendRaw"]
                    or premium + maximum > min(decision["holderQuoteBalanceRaw"], decision["entryBudgetRaw"])
                    or route["swapKind"] not in ("exactInput", "exactOutput")
                    or not 0 < delivered <= decision["requestedBaseRaw"] or maximum <= 0):
                return unavailable("The premium and spot order do not fit the funded entry limits.")
            first_data = calldata("bid(uint256,uint256,address)", decision["series"], premium, holder)
            first_call = dict(to=hook, value="0", operation=0, data=first_data, action="bid for the whole right",
                              rightRecipient=holder, maximumPremiumRaw=str(premium))
            exact_input = route["swapKind"] == "exactInput"
            out.update(mode="beforeBid", maximumCombinedQuoteRaw=str(premium + maximum),
                       entryBudgetRaw=str(decision["entryBudgetRaw"]))
            due = premium
            allowance = uint(quote, "allowance(address,address)", holder, hook)
        elif budgeted:
            base_from_hook, maximum = quantity, spot_input
            first_data = (calldata("claim(uint256)", decision["series"]) if funded_claim else
                          calldata("exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)",
                                   decision["series"], quantity, quantity, claim, strike, "0x"))
        else:
            partial = route_name == "partialPlusSpot"
            first_data = route["exerciseTransaction" if partial else "cashTransaction"]["data"]
            strike = route["grossStrikeRaw"] if partial else 0
            claim = route["cashClaimRaw"]
            shortfall = route["spotBaseRaw"] if partial else decision["requestedBaseRaw"]
            base_from_hook = decision["requestedBaseRaw"] - shortfall
            maximum = route["spotInputRaw"]
            if max_close_net_quote_raw is not None:
                if funded_claim:
                    if receipt[0] != 4 or receipt[9] != claim or receipt[10] != 0 or receipt[20] != 0:
                        return unavailable("The unpaid funded cap receipt does not match the cash leg.")
                    guarded = calldata("claim(uint256)", decision["series"])
                else:
                    guarded = calldata("exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)",
                                       decision["series"], 0, 0, claim, 0, "0x")
                if first_data != guarded:
                    return unavailable("The cash leg does not guarantee the stated minimum claim.")
                net = maximum - claim
                excess = max(0, net - max_close_net_quote_raw)
                out["closeQuoteLimit"] = dict(limitRaw=str(max_close_net_quote_raw), maximumNetDebitRaw=str(net),
                                             maximumSpotInputRaw=str(maximum), minimumClaimRaw=str(claim),
                                             shortfallRaw=str(excess))
                if excess:
                    return unavailable(f"Maximum net closing debit is {net} raw QUOTE, exceeding the "
                                       f"{max_close_net_quote_raw} limit by {excess} raw QUOTE.")
        if not entry:
            due = max(0, strike - claim)
            allowance = decision.get("holderHookAllowanceRaw")
            delivered = spot_minimum if budgeted else shortfall
            first_call = dict(to=hook, value="0", operation=0, data=first_data,
                              action="funded cap claim" if funded_claim else "guarded exercise",
                              baseRecipient=holder, minimumBaseRaw=str(base_from_hook), minimumClaimRaw=str(claim),
                              maximumGrossStrikeRaw=str(strike))
        auth, reason = authorizations(read, holder, quote, allowance, due, maximum,
                                      None if funded_claim else expiry, deadline, now, scoped=scoped_spot_approval)
        out["authorizations"] = auth
        if reason:
            return unavailable(reason)
        if scoped_spot_approval and auth["scopedSpotApproval"]["erc20Replaced"]:
            if not known_usdc_approval(rpc, pin):
                return unavailable("USDC approval proxy or implementation differs from the verified deployment.")
            auth["scopedSpotApproval"]["erc20ApprovalImplementation"] = USDC_IMPLEMENTATION
        out["lastValidTimestamp"] = auth["lastValidTimestamp"]
        if venue["protocol"] == "v3":
            if exact_input:
                path = quote + f"{venue['fee']:06x}" + base[2:]
                command, amount, bound = "0x00", maximum, delivered
            else:
                path = base + f"{venue['fee']:06x}" + quote[2:]
                command, amount, bound = "0x01", delivered, maximum
            payload = abi("address,uint256,uint256,bytes,bool", holder, amount, bound, path, "true")
            spot_data = calldata("execute(bytes,bytes[],uint256)", command, f"[{payload}]", deadline)
        else:
            spot_data = router_call(decision["spot"]["poolKey"], decision["spot"]["zeroForOne"], base, quote,
                                    delivered, maximum, deadline, exact_input=exact_input)
        if "spotVenue" in route:
            out["v4ReferencePool"] = decision["spot"]
            out["spotVenue"] = venue
            out["spotCandidates"] = route["spotCandidates"]
            if venue["protocol"] == "v3":
                from spot_venues import QUOTER_V2
                out["ordinaryPool"] = dict(protocol="v3", pool=venue["pool"], fee=venue["fee"],
                                           quoter=QUOTER_V2, tokenIn=quote, tokenOut=base)
        if exact_input:
            spot_call = dict(action=f"ordinary {venue['protocol']} exact input", exactQuoteRaw=str(maximum),
                             minimumBaseRaw=str(delivered))
        else:
            spot_call = dict(action=f"ordinary {venue['protocol']} exact output", exactBaseRaw=str(delivered),
                             maximumQuoteRaw=str(maximum))
        grants, cleanup = scoped_spot_calls(quote, auth) if scoped_spot_approval else ([], [])
        calls = [
            first_call, *grants,
            dict(to=ROUTER, value="0", operation=0, data=spot_data, baseRecipient=holder, quotePayer=holder,
                 **spot_call), *cleanup,
        ]
    data = multisend(calls)
    simulation = simulate(rpc, holder, data, pin)
    out["simulation"] = simulation
    if simulation["status"] == "reverted" or ((budgeted or entry or scoped_spot_approval) and simulation["status"] != "succeeded"):
        return unavailable(simulation["reason"])
    safe_tx = dict(to=MULTISEND, value="0", data=data, operation=1, safeTxGas="0", baseGas="0", gasPrice="0",
                   gasToken=ZERO, refundReceiver=ZERO, nonce=str(nonce))
    digest = uint(holder, HASH_TX, MULTISEND, 0, data, 1, 0, 0, 0, ZERO, ZERO, nonce)
    if entry:
        out["routerAuthorizationUntil"] = out.pop("lastValidTimestamp")
        out["auctionCondition"] = "The hook also requires the auction to remain open and the lot to be available."
    else:
        out["netQuoteRaw"] = str(route["netQuoteRaw"])
    return dict(out, status="prepared", innerCalls=calls, safeTransaction=safe_tx,
                safeTransactionHash=f"0x{digest:064x}")


def present_safe(plan):
    block = plan["block"]
    direct = plan["route"] == "physical" or plan.get("safeTransaction", {}).get("operation") == 0
    heading = "Unsigned direct Safe call" if direct else "Unsigned Safe batch"
    print(f"{heading}  {plan['status']}  |  {plan['route']}")
    print(f"Chain {plan['chainId']}  |  block {block['number']}  {block['hash']}  |  timestamp {block['timestamp']}")
    print(f"Holder {plan['safe']}")
    if "closeQuoteLimit" in plan:
        check = plan["closeQuoteLimit"]
        print(f"Maximum net closing debit {check['maximumNetDebitRaw']} raw QUOTE "
              f"(spot cap {check['maximumSpotInputRaw']} less guaranteed cash {check['minimumClaimRaw']}). "
              f"Your limit is {check['limitRaw']} raw QUOTE.")
    if plan["status"] != "prepared":
        print(plan["reason"])
        return
    print(f"BASE {plan['baseToken']}  |  QUOTE {plan['quoteToken']}")
    print(f"Original series expiry {plan['seriesExpiry']}")
    if plan["deadline"] is not None:
        print(f"Router deadline {plan['deadline']}")
    if plan.get("mode") == "beforeBid":
        bid, spot = plan["innerCalls"]
        print(f"Bid maximum {bid['maximumPremiumRaw']} raw QUOTE for the right.")
        print(f"Spot {spot['action']}. Minimum delivery {spot.get('minimumBaseRaw', spot.get('exactBaseRaw'))} raw BASE.")
        print(f"Combined payment cap {plan['maximumCombinedQuoteRaw']} raw QUOTE.")
        print(f"Router authorization valid through {plan['routerAuthorizationUntil']}. {plan['auctionCondition']}")
        print(f"Safe-context simulation {plan['simulation']['status']}  |  Safe transaction hash {plan['safeTransactionHash']}")
        return
    if plan["lastValidTimestamp"] is not None:
        print(f"Last valid second {plan['lastValidTimestamp']}")
    else:
        print("The funded cap claim remains collectible after the original expiry.")
    auth = plan["authorizations"]
    if plan.get("mode") == "quoteBudget":
        print(f"Closing wallet cap {plan['closingBudgetRaw']} raw QUOTE. "
              f"Minimum total {plan['minimumBaseRaw']} raw BASE ({plan['minimumSource']}).")
        print(f"Expected delivery at this block {plan['expectedBaseRaw']} raw BASE.")
    if direct:
        call = plan["innerCalls"][0]
        print(f"Direct CALL to {call['to']} for {call['minimumBaseRaw']} raw BASE.")
        print(f"Maximum gross strike {call['maximumGrossStrikeRaw']}, minimum cash claim {call['minimumClaimRaw']} raw QUOTE.")
        print(f"Safe nonce {plan['safeNonce']}  |  Safe transaction hash {plan['safeTransactionHash']}")
        return
    if plan["route"] in ("cashOnly", "exerciseAndSell"):
        print(f"Hook payment due {auth['hookDueRaw']} raw QUOTE. Additional approvals: none.")
        for call in plan["innerCalls"]:
            print(f"CALL {call['to']}  |  {call['action']}")
            if "minimumBaseRaw" in call:
                print(f"  Physical BASE {call['minimumBaseRaw']}, minimum cash {call['minimumClaimRaw']}, maximum strike {call['maximumGrossStrikeRaw']}")
            if "recipient" in call:
                print(f"  Transfer {call['exactBaseRaw']} raw BASE to {call['recipient']} inside the batch")
            if "quoteRecipient" in call:
                print(f"  Minimum {call['minimumQuoteRaw']} raw QUOTE paid to {call['quoteRecipient']}")
        print(f"Net QUOTE received {plan['netQuoteReceivedRaw']} raw units before gas")
    else:
        if auth["hookAllowanceRaw"] is None:
            print(f"Funded claim pays the Safe. ERC-20 allowance to Permit2: {auth['erc20ToPermit2Raw']} raw QUOTE.")
        else:
            print(f"QUOTE allowances in raw units  |  hook {auth['hookAllowanceRaw']}  |  ERC-20 to Permit2 {auth['erc20ToPermit2Raw']}")
        print(f"Permit2 to router {auth['permit2ToRouterRaw']} raw QUOTE  |  expires {auth['permit2Expiry']}")
        if plan.get("spotVenue"):
            venue = plan["spotVenue"]
            print(f"Selected spot venue {venue['protocol']} at {venue['fee']} pips, before gas.")
        exercise = plan["innerCalls"][0]
        spot = next(call for call in plan["innerCalls"] if call["to"] == ROUTER)
        if "scopedSpotApproval" in auth:
            scope = auth["scopedSpotApproval"]
            for name, field in (("ERC-20 to Permit2", "erc20Replaced"), ("Permit2 to router", "permit2Replaced")):
                policy = "replace up to the spot ceiling and clear after the swap" if scope[field] else "use existing grant"
                print(f"{name}: {policy}.")
            expiry_after = scope["permit2ReplacementExpiry"] if scope["permit2Replaced"] else auth["permit2Expiry"]
            print(f"After settlement, replaced allowances end at zero. Permit2 expiry {expiry_after}, nonce {auth['permit2Nonce']}.")
            print(f"Safe QUOTE balance {plan['holderQuoteBalanceRaw']} raw. "
                  f"Net wallet payment after claim {plan['netQuoteRaw']} raw QUOTE, before gas.")
            print(f"Spot ceiling {scope['maximumRaw']} raw QUOTE. The Safe executes all calls atomically.")
        print(f"1. CALL {exercise['to']}  |  {exercise['action']}  |  minimum {exercise['minimumBaseRaw']} raw BASE to Safe")
        print(f"   Minimum claim {exercise['minimumClaimRaw']}  |  maximum gross strike {exercise['maximumGrossStrikeRaw']} raw QUOTE")
        if plan.get("mode") == "quoteBudget":
            print(f"2. CALL {spot['to']}  |  exact input {spot['exactQuoteRaw']} raw QUOTE  |  "
                  f"at least {spot['minimumBaseRaw']} raw BASE to Safe")
        else:
            step = "Spot" if "scopedSpotApproval" in auth else "2."
            print(f"{step} CALL {spot['to']}  |  exact {spot['exactBaseRaw']} raw BASE to Safe  |  at most {spot['maximumQuoteRaw']} raw QUOTE")
    sim = plan["simulation"]
    print(f"Safe-context simulation {sim['status']}  |  {sim.get('scope', sim.get('reason'))}")
    print(f"Review and authorize any execution in your Safe. Threshold {plan['threshold']}  |  SafeTx hash {plan['safeTransactionHash']}")
    print(json.dumps(plan["safeTransaction"], indent=2))
