"""Choose among the existing direct pools independently for each required WETH quantity."""

from types import SimpleNamespace
from safe_batch import SafeHolder


def quotes(core, twin, quote, v3, outputs):
    historical = core.key(10, core.demo.ZERO)
    offers = {name: {} for name in outputs}
    for name, qty in outputs.items():
        for fee, row in v3["tiers"].items():
            if row and "usdc" in row["quotes"][name]:
                offers[name]["v3." + fee] = row["quotes"][name]["usdc"]
        for venue, key in [("v4.historical", historical), ("v4.twin", twin)]:
            offers[name][venue] = quote(key, qty)[0]
    return dict(
        inputs=offers,
        winner={k: min(v, key=lambda venue: (v[venue], venue)) for k, v in offers.items()},
        poolKeys={"v4.historical": historical, "v4.twin": twin},
        poolIds={"v4.historical": core.pool_id(historical), "v4.twin": core.pool_id(twin)},
    )


def winning_swap(core, route, name, safe, deadline, qty, v3_router):
    venue = route["winner"][name]
    if venue.startswith("v3."):
        return v3_router(name, safe, deadline)
    return SafeHolder.router(
        SimpleNamespace(f=core), route["poolKeys"][venue], qty, route["inputs"][name][venue], deadline
    )


def check_v4_fill(core, route, name, receipt, qty):
    venue = route["winner"][name]
    pool = route["poolIds"][venue]
    topic = core.demo.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
    (log,) = [
        l
        for l in receipt["logs"]
        if l["address"].lower() == core.MANAGER.lower() and l["topics"][:2] == [topic, pool]
    ]
    got0, got1 = core.demo.words(log["data"])[:2]
    assert got0 - 2**256 == -route["inputs"][name][venue] and got1 == qty


def state(core, safe, wallet, hook):
    n = safe.n
    from safe_batch import PERMIT2, ROUTER

    return dict(
        parent=n.rpc("eth_getBlockByNumber", "latest", False)["hash"],
        safeNonce=safe.nonce(),
        ownerNonce=n.rpc("eth_getTransactionCount", safe.owner, "latest"),
        ownerWei=int(n.rpc("eth_getBalance", safe.owner, "latest"), 16),
        wallet=wallet(safe.address),
        right=safe.read(hook, "balanceOf(address,uint256)", safe.address, 1)[0],
        hookAllowance=safe.read(core.USDC, "allowance(address,address)", safe.address, hook)[0],
        tokenPermit=safe.read(core.USDC, "allowance(address,address)", safe.address, PERMIT2)[0],
        routerPermit=safe.read(
            PERMIT2, "allowance(address,address,address)", safe.address, core.USDC, ROUTER
        ),
    )
