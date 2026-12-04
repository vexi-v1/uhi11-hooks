#!/usr/bin/env python3
"""Step 3: verify the infrastructure a v4 hook demo on Robinhood Chain 4663 needs, at the pinned head.

For every address: eth_getCode (size in bytes, keccak256 code hash via `cast keccak`, offline), plus one identity call
where the contract has one (poolManager(), VERSION(), decimals() ...). Addresses are the canonical / documented ones:
Uniswap v4 deployments page for Robinhood Chain (as recorded in vexi-spec tk-419-dependency-manifest-v1.json,
read 2026-10-20), Permit2 and Multicall3 canonical CREATE2 addresses, Safe 1.4.1 canonical addresses
(safe-deployments; expected code hashes copied from the same manifest where it had them). 'absent' = no code.
Writes results/03-infra.json.
"""
import subprocess
import sys

from common import *  # noqa: F401,F403

ADDRS = [
    ("Uniswap v4 PoolManager", PM, [("owner()", "0x8da5cb5b", "address")]),
    ("Uniswap v4 StateView", STATE_VIEW, [("poolManager()", "0xdc4c90d3", "address")]),
    ("Uniswap v4 V4Quoter", "0x8dc178efb8111bb0973dd9d722ebeff267c98f94", [("poolManager()", "0xdc4c90d3", "address")]),
    ("Uniswap v4 PositionManager", "0x58daec3116aae6d93017baaea7749052e8a04fa7", [("poolManager()", "0xdc4c90d3", "address"), ("permit2()", "0x12261ee7", "address")]),
    ("Universal Router 2.1.1", "0x8876789976decbfcbbbe364623c63652db8c0904", [("poolManager()", "0xdc4c90d3", "address")]),
    ("Universal Router 2.1.2", "0x204faca1764b154221e35c0d20abb3c525710498", [("poolManager()", "0xdc4c90d3", "address")]),
    ("Permit2", "0x000000000022d473030f116ddee9f6b43ac78ba3", [("DOMAIN_SEPARATOR()", "0x3644e515", "bytes32")]),
    ("Safe 1.4.1 singleton (Safe, L1)", "0x41675c099f32341bf84bfc5382af534df5c7461a", [("VERSION()", "0xffa1ad74", "string")]),
    ("SafeL2 1.4.1 singleton", "0x29fcb43b46531bca003ddc8fcb67ffe91900c762", [("VERSION()", "0xffa1ad74", "string")]),
    ("SafeProxyFactory 1.4.1", "0x4e1dcf7ad4e460cfd30791ccc4f9c8a4f820ec67", [("proxyCreationCode() length", "0x53e5d935", "bytes")]),
    ("CompatibilityFallbackHandler 1.4.1", "0xfd0732dc9e303f09fcef3a7388ad10a83459ec99", []),
    ("Multicall3", MC3, [("getBlockNumber()", "0x42cbb15c", "uint")]),
    ("USDG", USDG, [("name()", "0x06fdde03", "string"), ("symbol()", "0x95d89b41", "string"), ("decimals()", "0x313ce567", "uint")]),
    ("WETH", WETH, [("symbol()", "0x95d89b41", "string"), ("decimals()", "0x313ce567", "uint")]),
    ("Uniswap v3 factory (factory() of NVDA/USDG 0.05 % pool)", None, [("owner()", "0x8da5cb5b", "address")]),
]
EXPECTED_CODEHASH = {  # from vexi-spec docs/50-release/tk-419-dependency-manifest-v1.json (safe-deployments registry)
    "0x29fcb43b46531bca003ddc8fcb67ffe91900c762": "0xb1f926978a0f44a2c0ec8fe822418ae969bd8c3f18d61e5103100339894f81ff",
    "0x4e1dcf7ad4e460cfd30791ccc4f9c8a4f820ec67": "0x50c3cdc4074750a7a974204a716c999edd37482f907608d960b2b025ee0b3317",
    "0xfd0732dc9e303f09fcef3a7388ad10a83459ec99": "0x7c6007a5d711cea8dfd5d91f5940ec29c7f200fe511eb1fc1397b367af3c42f9",
}


def keccak(hexdata):
    return subprocess.run(["cast", "keccak", hexdata], capture_output=True, text=True, check=True).stdout.strip()


def decode(kind, res):
    if res is None or res == "0x":
        return None
    if kind == "address":
        return addr(res)
    if kind == "uint":
        return int(res, 16)
    if kind == "string":
        return dec_string(res)
    if kind == "bytes":
        w = words(res)
        return int(w[1], 16)
    return res


def main():
    rpc = Rpc("CHAINSTACK_RPC_4663", chain_id=4663)
    U = read_json(RESULTS / "01-universe.json")
    head = U["pin"]["head"]
    rows = []
    for name, a, calls in ADDRS:
        a = a or U["v3Factory"]
        code = rpc.call("eth_getCode", [a, hex(head)])
        size = (len(code) - 2) // 2
        row = {"name": name, "address": a, "codeBytes": size, "status": "present" if size else "absent"}
        if size:
            row["codeHash"] = keccak(code)
            if a in EXPECTED_CODEHASH:
                row["expectedCodeHash"] = EXPECTED_CODEHASH[a]
                row["codeHashMatches"] = row["codeHash"] == EXPECTED_CODEHASH[a]
            if code.startswith("0xef0100"):
                row["note"] = "EIP-7702 delegation designator"
        row["calls"] = {}
        for label, sel, kind in calls:
            try:
                res = rpc.call("eth_call", [{"to": a, "data": sel}, hex(head)], tries=8)
                row["calls"][label] = decode(kind, res)
            except RpcError as e:
                row["calls"][label] = f"reverted/failed: {str(e)[:80]}"
        rows.append(row)
        print(f"{name:55} {a} {row['status']:8} {size:6} B {row['calls']}")
    out = {"chainId": 4663, "block": head, "headUtc": U["pin"]["headUtc"], "rows": rows,
           "usdgDecimals": next(r for r in rows if r["name"] == "USDG")["calls"].get("decimals()"),
           "rpcRequests": rpc.n}
    write_json(RESULTS / "03-infra.json", out)


if __name__ == "__main__":
    sys.exit(main())
