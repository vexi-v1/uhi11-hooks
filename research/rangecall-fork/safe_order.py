"""Execute the holder CLI with BASE as currency0 on a disposable Ethereum fork."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

from safe_batch import PERMIT2, ROUTER, SafeHolder
from safe_prepared import CLI, fork, read_endpoint


def setup(n, *, bounded_bid=None, seed_writers=None):
    d = fork.demo
    admin, writer, owner, trader = n.actors

    def deploy(name, label, constructor="", *args):
        return n.mine(label, admin, None, d.initcode(name, constructor, *args))["contractAddress"]

    def read(address, signature, *args):
        return d.words(n.call(owner, address, signature, *args))

    safe = SafeHolder(fork, n, owner, read)
    tokens = [deploy("MockERC20", "token." + symbol, "string,string,uint8", symbol, symbol, 18)
              for symbol in ("Left", "Right")]
    base, quote = sorted(tokens, key=str.lower)
    modify = deploy("PoolModifyLiquidityTest", "deploy.modify", "address", fork.MANAGER)
    swaps = deploy("PoolSwapTest", "deploy.swaps", "address", fork.MANAGER)
    lens = deploy("RangeCallExerciseLens", "deploy.lens")
    init = d.initcode("RangeCallHook", "address,address,address,uint24,int24,uint160,bool,address,uint256",
                      fork.MANAGER, base, quote, 500, 10, d.Q96, "true", admin, 10**6)
    mined = d.cast("create2", "--no-random", "--threads", 1, "--deployer", d.FACTORY,
                   "--ends-with", "2040", "--init-code-hash", d.cast("keccak", init))
    hook = re.search(r"Address:\s*(0x[0-9a-fA-F]{40})", mined).group(1)
    salt = re.search(r"Salt:\s*(0x[0-9a-fA-F]{64})", mined).group(1)
    assert n.rpc("eth_getCode", hook, "latest") == "0x"
    n.mine("deploy.hook", admin, d.FACTORY, salt + init[2:])
    managed = f"({base},{quote},500,10,{hook})"
    plain = f"({base},{quote},500,10,{d.ZERO})"
    n.invoke("setup.plain", admin, fork.MANAGER, f"initialize({d.KEY},uint160)", plain, d.Q96)
    for label, token, who, maximum, spenders in [
        ("depthBase", base, admin, 10**7, [modify]),
        ("depthQuote", quote, admin, 10**7, [modify]),
        ("trader", quote, trader, 10**7, [swaps]),
        ("writer", base, writer, 5000, [modify, hook]),
        ("holder", quote, safe.address, 10000, []),
    ]:
        n.invoke("mint." + label, admin, token, "mint(address,uint256)", who, maximum * d.UNIT)
        for spender in spenders:
            n.invoke("approve." + label + "." + spender, who, token, "approve(address,uint256)",
                     spender, maximum * d.UNIT)
    balance = 10000 * d.UNIT
    if bounded_bid is None:
        safe.batch("wallet.approve", [
            (quote, d.calldata("approve(address,uint256)", hook, balance)),
            (quote, d.calldata("approve(address,uint256)", PERMIT2, balance)),
            (PERMIT2, d.calldata("approve(address,address,uint160,uint48)", quote, ROUTER, balance, n.timestamp + 172800)),
        ])
    liquidity = 50000 * d.UNIT
    for label, pool in [("plain", plain), ("hook", managed)]:
        n.invoke("background." + label, admin, modify, d.MODIFY, pool,
                 f"(-6000,6000,{10 * liquidity},{d.ZERO_WORD})", "0x")
    start = n.timestamp + 3600
    n.invoke("open", admin, hook, "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)",
             200, 690, start, start + 3600, start + 86400, 20, 10000 * d.UNIT)
    if seed_writers is None:
        n.invoke("deposit", writer, hook, "deposit(uint256,uint128,uint256)", 1, liquidity, d.MAX)
        n.invoke("plain.deposit", writer, modify, d.MODIFY, plain, f"(200,690,{liquidity},{d.ZERO_WORD})", "0x")
    else:
        seed_writers(safe, hook, base, modify, plain, liquidity)
    n.timestamp = start + 1800 - 1
    if bounded_bid is None:
        safe.execute("bid", hook, d.calldata("bid(uint256,uint256,address)", 1, balance, safe.address))
    else:
        bounded_bid(safe, hook, base, quote)
    for label, pool in [("plain", plain), ("hook", managed)]:
        n.invoke("move." + label, trader, swaps, d.SWAP, pool,
                 f"(false,{-1000000 * d.UNIT},{d.Q96 * 102 // 100})", "(false,false)", "0x")

    return safe, hook, lens, plain, base, quote


def measure(n):
    d = fork.demo
    safe, hook, lens, plain, base, quote = setup(n)
    read = safe.read

    def wallet():
        return [read(token, "balanceOf(address)", safe.address)[0] for token in (base, quote)]

    before = wallet()
    parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    timestamp = n.timestamp
    target = 800 * d.UNIT
    results = {}
    with read_endpoint(n) as url:
        for route in ("partialPlusSpot", "cashPlusSpot"):
            cmd = [sys.executable, str(CLI), "--rpc", url, "--chain-id", "31337", "--block", parent,
                   "--holder", safe.address, "--hook", hook, "--lens", lens, "--series", "1",
                   "--base-raw", str(target), "--quoter", fork.QUOTER, "--spot-spacing", "10",
                   "--spot-fee", "500", "--safe-route", route]
            decision = json.loads(subprocess.check_output(cmd, text=True))
            plan = decision["safeBatch"]
            assert decision["spot"]["zeroForOne"] is False and decision["baseToken"].lower() == base.lower()
            assert plan["status"] == "prepared" and plan["simulation"]["status"] == "succeeded", plan
            snap = n.rpc("evm_snapshot")
            tx = plan["safeTransaction"]
            assert int(tx["nonce"]) == safe.nonce() and wallet() == before
            receipt = safe.execute(route, tx["to"], tx["data"], tx["operation"])
            after = wallet()
            assert safe.envelopes[route]["innerHash"] == plan["safeTransactionHash"]
            assert after == [before[0] + target, before[1] - int(plan["netQuoteRaw"])]
            assert read(hook, "balanceOf(address,uint256)", safe.address, 1)[0] == 0
            topic = d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
            (swap,) = [l for l in receipt["logs"] if l["address"].lower() == fork.MANAGER.lower()
                       and l["topics"][:2] == [topic, fork.pool_id(plain)]]
            delta0, delta1 = d.words(swap["data"])[:2]
            order = plan["innerCalls"][1]
            assert delta0 == int(order["exactBaseRaw"]) and delta1 - 2**256 == -int(order["maximumQuoteRaw"])
            results[route] = dict(before=before, after=after, plan=plan, transaction=n.receipts[route],
                                  authorization=safe.envelopes[route])
            assert n.rpc("evm_revert", snap)
            n.timestamp = timestamp
            assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent
    return dict(sourceBlock=26423850, chainId=31337, manager=fork.MANAGER, base=base, quote=quote,
                safe=safe.address, owner=safe.owner, hook=hook, ordinaryPoolId=fork.pool_id(plain), routes=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path, help="new JSON output")
    args = parser.parse_args()
    if args.evidence.exists():
        parser.error("Choose a new evidence filename")
    with fork.fork(26423850) as node:
        result = measure(node)
    with args.evidence.open("x") as output:
        json.dump(result, output, indent=2)
        output.write("\n")
    for route, outcome in result["routes"].items():
        print(route, outcome["plan"]["netQuoteRaw"], outcome["transaction"]["gasUsed"], outcome["transaction"]["hash"])
