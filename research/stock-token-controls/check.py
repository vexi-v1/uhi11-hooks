#!/usr/bin/env python3
"""What the issuers of the Robinhood Chain stock tokens and of USDG can do to a balance, read from the chain.

Reads only. For each stock token it finds the proxy's implementation, lists which known control functions the
implementation's dispatcher contains, and reads the pause flags and the multiplier. It also compares each
stock pool's runtime code with a Uniswap v3 pool on Ethereum.

  python3 research/stock-token-controls/check.py [--out research/stock-token-controls/evidence/check.json]

RPC URLs come from the environment: CHAINSTACK_RPC_4663 (Robinhood Chain) and CHAINSTACK_RPC_1 (Ethereum).
They are never printed or written. `cast` (Foundry) computes the selectors.
"""
import argparse, json, os, re, subprocess, urllib.request

CHAIN, REF_CHAIN = "4663", "1"
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
POOL_MANAGER = "0x8366a39cc670b4001a1121b8f6a443a643e40951"  # the official v4 PoolManager on 4663
V3_FACTORY_4663 = "0x1f7d7550b1b028f7571e69a784071f0205fd2efa"
V3_FACTORY_ETH = "0x1F98431c8aD98523631AE4a59f267346ea31F984"
REF_POOL_ETH = "0x88e6A0c2dDD26FEEb64F039a2c41296FcB3f5640"  # USDC/WETH 0.05%
STOCKS = {
    "NVDA": "0xd0601ce157db5bdc3162bbac2a2c8af5320d9eec",
    "SPCX": "0x4a0e65a3eccec6dbe60ae065f2e7bb85fae35eea",
    "QQQ": "0xd5f3879160bc7c32ebb4dc785f8a4f505888de68",
    "ANT": "0xbbb6c29b",  # completed from the pool below
}
ANT_POOL = "0x75ae79fd767a7cc410ab4eed13f8d3498e878d6a"
SLOT_IMPL = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"
SLOT_BEACON = "0xa3f0ad74e5423aebfd80d3ef4346578335a9a72aeaee59ff6cb3582b35133d50"
# Control functions looked for in the stock token implementation. Names are matched by 4-byte selector; the
# implementation's source was not read.
STOCK_CONTROLS = ["pause()", "unpause()", "paused()", "tokenPaused()", "pauseOracle()", "unpauseOracle()", "oraclePaused()",
                  "mint(address,uint256)", "burn(address,uint256)", "adminBurn(address,uint256)",
                  "updateMultiplier(uint256)", "updateMultiplier(uint256,uint256)", "uiMultiplier()", "newUIMultiplier()",
                  "effectiveAt()", "balanceOfUI(address)", "setMetadata(string,string)", "ACCESS_CONTROLLED_REGISTRY()"]
STOCK_ABSENT = ["freeze(address)", "blacklist(address)", "blocklist(address)", "forceTransfer(address,address,uint256)",
                "forcedTransfer(address,address,uint256)", "seize(address,uint256)", "upgradeTo(address)",
                "upgradeToAndCall(address,bytes)"]
USDG_CONTROLS = ["upgradeTo(address)", "upgradeToAndCall(address,bytes)", "setFacet(bytes4,address)",
                 "batchSetFacet((address,bytes4[])[])", "increaseSupply(uint256)", "decreaseSupply(uint256)",
                 "decreaseSupplyFromAddress(uint256,address)", "grantRole(bytes32,address)"]
USDG_FACET_PROBES = ["pause()", "unpause()", "paused()", "freeze(address)", "unfreeze(address)", "isFrozen(address)",
                     "wipeFrozenAddress(address)", "freezeBatch(address[])"]


def sel(sig):
    return subprocess.run(["cast", "sig", sig], capture_output=True, text=True, check=True).stdout.strip()[2:]


class Rpc:
    def __init__(self, var):
        self.url = os.environ.get(var)
        if not self.url:
            raise SystemExit(f"set {var}")

    def __call__(self, method, params):
        req = urllib.request.Request(self.url, json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
                                     {"Content-Type": "application/json", "User-Agent": "curl/8"})
        try:
            j = json.load(urllib.request.urlopen(req, timeout=30))
        except Exception as e:  # never echo the URL
            raise SystemExit(f"RPC {method} failed: {type(e).__name__}")
        return j.get("result")

    def call(self, to, data):
        return self("eth_call", [{"to": to, "data": data}, "latest"])

    def code(self, a):
        return bytes.fromhex(self("eth_getCode", [a, "latest"])[2:])

    def slot(self, a, s):
        return "0x" + self("eth_getStorageAt", [a, s, "latest"])[-40:]


def dispatched(code_hex, s):
    """True when the bytecode pushes this selector and compares it (PUSH4 sel, then EQ or DUP2)."""
    return bool(re.search("63" + s + "(14|81)", code_hex))


def masked(rpc, pool, code):
    """The pool's code with its four address constants (factory, token0, token1, itself) zeroed."""
    consts = [bytes.fromhex(rpc.call(pool, d)[-40:]) for d in ("0xc45a0155", "0x0dfe1681", "0xd21220a7")] + [bytes.fromhex(pool[2:])]
    out, hits = bytearray(code), 0
    for v in consts:
        i = code.find(v)
        while i >= 0:
            out[i:i + 20] = bytes(20)
            hits += 1
            i = code.find(v, i + 1)
    return bytes(out), hits, ["0x" + c.hex() for c in consts[:3]]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out")
    a = ap.parse_args()
    rh, eth = Rpc("CHAINSTACK_RPC_" + CHAIN), Rpc("CHAINSTACK_RPC_" + REF_CHAIN)
    out = {"tool": "research/stock-token-controls/check.py", "chainId": int(rh("eth_chainId", []), 16),
           "block": int(rh("eth_blockNumber", []), 16), "referenceChainId": int(eth("eth_chainId", []), 16)}
    C = {}

    # ---- pools: the same code as a Uniswap v3 pool on Ethereum?
    ref_code = eth.code(REF_POOL_ETH)
    ref_masked, ref_hits, _ = masked(eth, REF_POOL_ETH, ref_code)
    _, _, ant_tokens = masked(rh, ANT_POOL, rh.code(ANT_POOL))
    STOCKS["ANT"] = [t for t in ant_tokens[1:] if t.lower() != USDG][0]
    fa, fb = rh.code(V3_FACTORY_4663), eth.code(V3_FACTORY_ETH)
    own = lambda code, addr: code.replace(bytes.fromhex(addr[2:]), bytes(20))
    out["factory"] = {"address": V3_FACTORY_4663, "bytes": len(fa),
                      "equalToEthereumV3FactoryApartFromItsOwnAddress": own(fa, V3_FACTORY_4663) == own(fb, V3_FACTORY_ETH)}
    C["factoryIsTheUniswapV3Factory"] = out["factory"]["equalToEthereumV3FactoryApartFromItsOwnAddress"]
    out["pools"] = {}
    for name, token in STOCKS.items():
        t0, t1 = sorted([token.lower(), USDG], key=lambda x: int(x, 16))
        pool = "0x" + rh.call(V3_FACTORY_4663, "0x1698ee82" + t0[2:].rjust(64, "0") + t1[2:].rjust(64, "0") + hex(500)[2:].rjust(64, "0"))[-40:]
        code = rh.code(pool)
        m, hits, _ = masked(rh, pool, code)
        out["pools"][name] = {"pool": pool, "fee": 500, "bytes": len(code), "addressConstantsMasked": hits,
                              "equalToEthereumV3PoolApartFromAddressConstants": m == ref_masked and hits == ref_hits}
        C[f"{name}PoolIsTheUniswapV3Pool"] = out["pools"][name]["equalToEthereumV3PoolApartFromAddressConstants"]

    # ---- stock tokens
    out["stockTokens"], impls = {}, set()
    for name, token in STOCKS.items():
        beacon = rh.slot(token, SLOT_BEACON)
        impl = "0x" + rh.call(beacon, "0x" + sel("implementation()"))[-40:]
        impls.add((beacon, impl))
        num = lambda sig: int(rh.call(token, "0x" + sel(sig)), 16)
        out["stockTokens"][name] = {"token": token, "proxyBytes": len(rh.code(token)), "beacon": beacon, "implementation": impl,
                                    "paused": num("paused()"), "tokenPaused": num("tokenPaused()"), "oraclePaused": num("oraclePaused()"),
                                    "uiMultiplierE18": str(num("uiMultiplier()")), "totalSupplyWei": str(num("totalSupply()"))}
    beacon, impl = sorted(impls)[0]
    code_hex = rh.code(impl).hex()
    out["stockImplementation"] = {
        "sharedByAllFour": len(impls) == 1, "beacon": beacon, "implementation": impl, "bytes": len(code_hex) // 2,
        "controlsPresent": [s for s in STOCK_CONTROLS if dispatched(code_hex, sel(s))],
        "controlsLookedForAndAbsent": [s for s in STOCK_CONTROLS + STOCK_ABSENT if not dispatched(code_hex, sel(s))],
    }
    C["oneBeaconAndImplementationForAllFour"] = len(impls) == 1
    C["issuerCanPauseTransfers"] = "pause()" in out["stockImplementation"]["controlsPresent"]
    C["issuerCanBurnFromAnAddress"] = "adminBurn(address,uint256)" in out["stockImplementation"]["controlsPresent"]
    C["noStockTokenIsPausedNow"] = all(t["paused"] == 0 and t["tokenPaused"] == 0 for t in out["stockTokens"].values())

    # ---- USDG
    uimpl = rh.slot(USDG, SLOT_IMPL)
    ucode = rh.code(uimpl).hex()
    facets = {}
    for s in USDG_FACET_PROBES:
        r = rh.call(USDG, "0x" + sel("getFacet(bytes4)") + sel(s).ljust(64, "0"))
        facets[s] = ("0x" + r[-40:]) if r and int(r, 16) else None
    probe = rh.call(USDG, "0x" + sel("getFacet(bytes4)") + "deadbeef".ljust(64, "0"))
    out["usdg"] = {"token": USDG, "implementation": uimpl, "bytes": len(ucode) // 2,
                   "controlsPresent": [s for s in USDG_CONTROLS if dispatched(ucode, sel(s))], "facetFor": facets,
                   "facetForAnUnknownSelector": ("0x" + probe[-40:]) if int(probe, 16) else None,
                   "paused": int(rh.call(USDG, "0x" + sel("paused()")), 16),
                   "poolManagerFrozen": int(rh.call(USDG, "0x" + sel("isFrozen(address)") + POOL_MANAGER[2:].rjust(64, "0")), 16)}
    C["usdgIsUpgradeable"] = "upgradeToAndCall(address,bytes)" in out["usdg"]["controlsPresent"]
    C["usdgIssuerCanPauseAndFreeze"] = (bool(facets["pause()"]) and bool(facets["freeze(address)"])
                                        and out["usdg"]["facetForAnUnknownSelector"] is None)
    C["usdgIsNotPausedAndThePoolManagerIsNotFrozenNow"] = out["usdg"]["paused"] == 0 and out["usdg"]["poolManagerFrozen"] == 0

    out["checks"] = C
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        json.dump(out, open(a.out, "w"), indent=1)
    print(json.dumps({k: out[k] for k in ("block", "factory", "pools", "stockImplementation", "usdg", "checks")}, indent=1))


if __name__ == "__main__":
    main()
