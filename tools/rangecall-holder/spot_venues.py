"""Pinned one-hop v3 alternatives to a holder's ordinary v4 exact-output quote."""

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


def quote_choices(read, revert_error, pools, quote, base, quantity, v4_venue, v4_input):
    def candidate(venue, cost, status):
        return dict(**venue, status=status, inputRaw=None if cost is None else str(cost))

    v4_status = "reverted" if v4_input is None else "quoted"
    if v4_input is not None and v4_input >= 2**128:
        v4_status = "exceeds_router"
    choices = [candidate(v4_venue, v4_input, v4_status)]
    for fee, pool in pools.items():
        venue = dict(protocol="v3", fee=fee, pool=pool)
        if not pool:
            choices.append(candidate(venue, None, "no_pool"))
            continue
        try:
            result = read(
                QUOTER_V2,
                "quoteExactOutputSingle((address,address,uint256,uint24,uint160))",
                f"({quote},{base},{quantity},{fee},0)",
            )
        except revert_error:
            choices.append(candidate(venue, None, "reverted"))
            continue
        if len(result) != 4 or result[0] <= 0 or not 0 < result[1] < 2**160 or result[2] >= 2**32:
            raise ValueError("Malformed v3 exact-output quote")
        # Settlement pulls at most uint160 from Permit2 and must fit the input limit.
        status = "quoted" if result[0] < 2**160 else "exceeds_permit2"
        choices.append(candidate(venue, result[0], status))

    # v4 comes first, then ascending v3 fee tiers. A tie keeps the earliest candidate.
    viable = [row for row in choices if row["status"] == "quoted"]
    selected = min(viable, key=lambda row: int(row["inputRaw"])) if viable else None
    return selected, choices
