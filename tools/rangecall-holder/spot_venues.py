"""Pinned one-hop v3 alternatives to a holder's ordinary v4 purchase quote."""

from run import cast

FACTORY = "0x1f98431c8ad98523631ae4a59f267346ea31f984"
QUOTER_V2 = "0x61ffe014ba17989e743c5f6cb21bf9697530b21e"
TIERS = (100, 500, 3000, 10000)
RUNTIME_HASHES = {
    FACTORY: "0x4d7b8525cd5d14343fa67a732fba5b24cddba11620ca88392f4ec6c52f91fd69",
    QUOTER_V2: "0x06148f47d0f41a68d3bc970030a7150e5d608cfbc28d372440a2e41ce543d92b",
}


def find_pools(rpc, pin, read, quote, base):
    for address, expected in RUNTIME_HASHES.items():
        if cast("keccak", rpc("eth_getCode", address, pin)) != expected:
            raise ValueError(f"Unexpected Ethereum v3 runtime at {address}")
    if read(QUOTER_V2, "factory()") != [int(FACTORY, 16)]:
        raise ValueError("Unexpected v3 QuoterV2 factory")
    pools = {}
    for fee in TIERS:
        result = read(FACTORY, "getPool(address,address,uint24)", quote, base, fee)
        if len(result) != 1 or not 0 <= result[0] < 2**160:
            raise ValueError("Malformed v3 Factory pool address")
        pools[fee] = f"0x{result[0]:040x}" if result[0] else None
    return pools


def quote_choices(
    read, revert_error, pools, quote, base, quantity, v4_venue, v4_amount, *, exact_input=False
):
    # Exact-input spends QUOTE to maximize BASE. Exact-output fixes BASE and minimizes QUOTE.
    amount_field = "outputRaw" if exact_input else "inputRaw"

    def candidate(venue, amount, status):
        row = dict(venue, status=status)
        row[amount_field] = None if amount is None else str(amount)
        if exact_input:
            row["inputRaw"] = str(quantity)
        return row

    v4_status = "reverted" if v4_amount is None else "quoted"
    if exact_input:
        if v4_amount == 0:
            v4_status = "no_output"
        if quantity >= 2**127 or (v4_amount is not None and v4_amount >= 2**127):
            v4_status = "exceeds_router"
    elif v4_amount is not None and v4_amount >= 2**128:
        v4_status = "exceeds_router"
    choices = [candidate(v4_venue, v4_amount, v4_status)]

    function = "quoteExactInputSingle" if exact_input else "quoteExactOutputSingle"
    for fee, pool in pools.items():
        venue = dict(protocol="v3", fee=fee, pool=pool)
        if not pool:
            choices.append(candidate(venue, None, "no_pool"))
            continue
        if exact_input and quantity >= 2**160:
            choices.append(candidate(venue, None, "exceeds_permit2"))
            continue
        try:
            result = read(
                QUOTER_V2,
                function + "((address,address,uint256,uint24,uint160))",
                f"({quote},{base},{quantity},{fee},0)",
            )
        except revert_error:
            choices.append(candidate(venue, None, "reverted"))
            continue
        if (
            len(result) != 4
            or (not exact_input and result[0] == 0)
            or not 0 < result[1] < 2**160
            or result[2] >= 2**32
        ):
            raise ValueError("Malformed v3 purchase quote")
        status = "no_output" if result[0] == 0 else "quoted"
        if not exact_input and result[0] >= 2**160:
            status = "exceeds_permit2"
        # At the v3 router's price limit, a nominal exact input can leave part of that input unspent.
        if exact_input and result[1] in (4295128740, 1461446703485210103287273052203988822378723970341):
            status = "full_input_unconfirmed"
        choices.append(candidate(venue, result[0], status))

    # Stable ties keep the specified v4 pool and then the lower v3 fee.
    viable = [row for row in choices if row["status"] == "quoted"]
    best = max if exact_input else min
    selected = best(viable, key=lambda row: int(row[amount_field])) if viable else None
    return selected, choices
