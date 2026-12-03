#!/usr/bin/env python3
"""Read a two-LP premium plan at a pinned block, then mine its proposed deposit, sale and both claims on Anvil."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "demo/rangecall"))
import run as demo

U = demo.UNIT
EXISTING, OTHER, ADDITION = 12_345 * U + 7, 30_000 * U + 13, 7_000 * U + 5
PERSONAL_MINIMUM, MAX_BASE = 3 * U, 250 * U
DEPOSIT = "deposit(uint256,uint128,uint256)"
BID = "bid(uint256,uint256,address)"
CLAIM = "claimPremium(uint256)"
TARGET = "script/RangeCallWriterWindow.s.sol:RangeCallWriterWindow"
SIGNATURE = "run(address,uint256,uint256,uint256,address,uint128,uint256,uint256)"


def capture(node, receipt):
    tx_hash = receipt["transactionHash"]
    raw = node.rpc("eth_getRawTransactionByHash", tx_hash)
    header = node.rpc("eth_getBlockByHash", receipt["blockHash"], False)
    assert header["transactions"] == [tx_hash]
    return dict(raw=raw, receipt=receipt, parentHash=header["parentHash"], timestamp=int(header["timestamp"], 16))


def planner(node, hook, opening, height, writer):
    env = {**os.environ, "FOUNDRY_PROFILE": "default"}
    cmd = ["forge", "script", TARGET, "--rpc-url", node.path, "--fork-block-number", str(height),
           "--sig", SIGNATURE, hook, "1", str(opening), str(height), writer,
           str(ADDITION), str(MAX_BASE), str(PERSONAL_MINIMUM), "--offline", "--json"]
    result = subprocess.run(cmd, cwd=ROOT, env=env, text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(f"Planner failed on the local fork:\n{result.stdout}\n{result.stderr}")
    logs = json.loads(result.stdout)["logs"]

    def number(label):
        matches = [re.fullmatch(re.escape(label) + r"\s+(\d+)", line.strip()) for line in logs]
        (match,) = [m for m in matches if m]
        return int(match.group(1))

    return {label: number(label) for label in (
        "Current LP shares", "Current lot liquidity", "Current LP premium at next second",
        "Current LP premium at final second", "Proposed LP shares", "Proposed lot liquidity",
        "Proposed LP premium at next second", "Proposed LP premium at final second", "Simulated BASE paid",
        "Last Unix second meeting the LP minimum")}


def replay(node, base0):
    assert node.rpc("eth_chainId") == "0x7a69"
    curator, writer, other, buyer = node.rpc("eth_accounts")[:4]

    def deploy(name, signature, *args):
        return node.tx(curator, demo.initcode(name, signature, *args))["contractAddress"]

    def read(contract, signature, *args):
        return demo.words(node.call(writer, contract, signature, *args))

    manager = deploy("PoolManager", "address", curator)
    tokens = sorted((deploy("MockERC20", "string,string,uint8", name, name, 18) for name in ("A", "B")), key=str.lower)
    base, quote = tokens if base0 else tokens[::-1]
    init = demo.initcode("RangeCallHook", "address,address,address,uint24,int24,uint160,bool,address,uint256",
                         manager, *tokens, 500, 10, demo.Q96, str(base0).lower(), curator, 10**6)
    mined = demo.cast("create2", "--no-random", "--threads", 1, "--deployer", demo.FACTORY,
                      "--ends-with", "2040", "--init-code-hash", demo.cast("keccak", init))
    hook = re.search(r"Address:\s*(0x[0-9a-fA-F]{40})", mined).group(1)
    salt = re.search(r"Salt:\s*(0x[0-9a-fA-F]{64})", mined).group(1)
    node.tx(curator, salt + init[2:], demo.FACTORY)
    assert read(hook, "baseIsCurrency0()") == [int(base0)]
    for actor, token, amount in ((writer, base, 1_000*U), (other, base, 1_000*U), (buyer, quote, 100*U)):
        node.send(curator, token, "mint(address,uint256)", actor, amount)
        node.send(actor, token, "approve(address,uint256)", hook, amount)
    start = node.timestamp + 3_600
    lo, hi = (200, 690) if base0 else (-690, -200)
    opening = node.send(curator, hook, "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)",
                        lo, hi, start, start+3600, start+86400, 20, 10_000*U)
    node.send(writer, hook, DEPOSIT, 1, EXISTING, 1_000*U)
    node.send(other, hook, DEPOSIT, 1, OTHER, 1_000*U)
    parent = node.rpc("eth_getBlockByNumber", "latest", False)

    def wallet_state():
        return dict(base=read(base, "balanceOf(address)", writer)[0],
                    allowance=read(base, "allowance(address,address)", writer, hook)[0],
                    shares=read(hook, "sharesOf(uint256,address)", 1, writer)[0],
                    lot=read(hook, "receipt(uint256)", 1)[5])

    before = wallet_state()
    opening_number = int(opening["blockNumber"], 16)
    plan = planner(node, hook, opening_number, int(parent["number"], 16), writer)
    assert node.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent["hash"] and wallet_state() == before
    added = capture(node, node.send(writer, hook, DEPOSIT, 1, ADDITION, MAX_BASE))
    after = wallet_state()
    # Check the output's inclusive personal threshold against the funded curve on sibling timestamps.
    last_qualifying = plan["Last Unix second meeting the LP minimum"]
    assert start <= last_qualifying < start+3599
    snapshot = node.rpc("evm_snapshot")
    for when in (last_qualifying, last_qualifying+1):
        node.rpc("evm_setNextBlockTimestamp", when)
        node.rpc("evm_mine")
        price = read(hook, "quote(uint256)", 1)[0]
        if when == last_qualifying:
            boundary_ask = price
        else:
            following_ask = price
    assert node.rpc("evm_revert", snapshot) and wallet_state() == after
    node.timestamp = start - 1
    buyer_before = read(quote, "balanceOf(address)", buyer)[0]
    sale = capture(node, node.send(buyer, hook, BID, 1, 100*U, buyer))
    premium = buyer_before - read(quote, "balanceOf(address)", buyer)[0]
    assert read(hook, "receipt(uint256)", 1)[8] == premium
    claims = []
    for lp in (writer, other):
        balance_before = read(quote, "balanceOf(address)", lp)[0]
        tx = capture(node, node.send(lp, hook, CLAIM, 1))
        balance_after = read(quote, "balanceOf(address)", lp)[0]
        shares, claimed = read(hook, "sharesOf(uint256,address)", 1, lp)
        assert claimed == 1
        claims.append(dict(lp=lp, shares=shares, quoteBefore=balance_before, quoteAfter=balance_after, tx=tx))
    return dict(baseIsCurrency0=base0, manager=manager, hook=hook, base=base, quote=quote, writer=writer, buyer=buyer,
                chainId=31337, openingBlock=opening_number, observedBlock=int(parent["number"], 16),
                observedHash=parent["hash"], observedUnix=int(parent["timestamp"], 16), auctionStart=start,
                minimumRaw=PERSONAL_MINIMUM, maxBaseInRaw=MAX_BASE, plan=plan, before=before, after=after,
                deposit=added, sale=sale, premium=premium, thresholdAsks=[boundary_ask, following_ask], claims=claims)


def verify(case):
    hook, writer = case["hook"], case["writer"]
    assert case["chainId"] == 31337 and case["minimumRaw"] == PERSONAL_MINIMUM
    assert case["baseIsCurrency0"] == (int(case["base"], 16) < int(case["quote"], 16))
    assert case["deposit"]["parentHash"] == case["observedHash"] and case["sale"]["timestamp"] == case["auctionStart"]
    plan, before, after = (case[key] for key in ("plan", "before", "after"))
    assert before["shares"] == plan["Current LP shares"] == EXISTING
    assert before["lot"] == plan["Current lot liquidity"] == EXISTING + OTHER
    assert after["shares"] == plan["Proposed LP shares"] == EXISTING + ADDITION
    assert after["lot"] == plan["Proposed lot liquidity"] == EXISTING + ADDITION + OTHER
    spent = before["base"] - after["base"]
    assert 0 < spent == before["allowance"] - after["allowance"] == plan["Simulated BASE paid"] <= MAX_BASE
    assert plan["Current LP premium at next second"] < PERSONAL_MINIMUM
    assert plan["Proposed LP premium at final second"] < PERSONAL_MINIMUM <= plan["Proposed LP premium at next second"]

    def envelope(item, signer, target_data):
        raw, receipt = item["raw"], item["receipt"]
        decoded = json.loads(demo.cast("decode-transaction", raw, "--json"))
        assert demo.cast("keccak", raw) == receipt["transactionHash"] == decoded["hash"]
        assert int(decoded["chainId"], 16) == case["chainId"] and int(receipt["status"], 16) == 1
        assert decoded["to"].lower() == receipt["to"].lower() == hook.lower()
        assert decoded["signer"].lower() == receipt["from"].lower() == signer.lower()
        assert decoded["input"] == target_data

    last_ask, following_ask = case["thresholdAsks"]
    share = after["shares"]
    lot = after["lot"]
    assert last_ask * share // lot >= PERSONAL_MINIMUM > following_ask * share // lot
    envelope(case["deposit"], writer, demo.calldata(DEPOSIT, 1, ADDITION, MAX_BASE))
    deposit_topic = demo.cast("keccak", "Deposited(uint256,address,uint128,uint256)")
    (deposit,) = [log for log in case["deposit"]["receipt"]["logs"] if log["address"].lower() == hook.lower()
                  and log["topics"][0] == deposit_topic]
    assert int(deposit["topics"][1], 16) == 1 and int(deposit["topics"][2], 16) == int(writer, 16)
    assert demo.words(deposit["data"]) == [ADDITION, spent]
    buyer = case["buyer"]
    envelope(case["sale"], buyer, demo.calldata(BID, 1, 100*U, buyer))
    sold_topic = demo.cast("keccak", "Sold(uint256,address,address,uint256,uint256,uint256)")
    (sold,) = [log for log in case["sale"]["receipt"]["logs"] if log["topics"][0] == sold_topic
               and log["address"].lower() == hook.lower()]
    assert demo.words(sold["data"])[0] == case["premium"]
    claim_topic = demo.cast("keccak", "PremiumClaimed(uint256,address,uint256)")
    transfer = demo.cast("keccak", "Transfer(address,address,uint256)")
    assert len(case["claims"]) == 2
    assert case["claims"][0]["lp"] == writer and case["claims"][0]["shares"] == after["shares"]
    assert case["claims"][1]["lp"] != writer and case["claims"][1]["shares"] == OTHER
    total_claimed = 0
    for claim in case["claims"]:
        who = claim["lp"]
        envelope(claim["tx"], who, demo.calldata(CLAIM, 1))
        observed = claim["quoteAfter"] - claim["quoteBefore"]
        proportional, remainder = divmod(case["premium"] * claim["shares"], after["lot"])
        assert remainder > 0 and observed == proportional
        if who == writer:
            assert observed == plan["Proposed LP premium at next second"]
        logs = claim["tx"]["receipt"]["logs"]
        assert any(log["address"].lower() == hook.lower() and log["topics"][0] == claim_topic
                   and int(log["topics"][1], 16) == 1 and int(log["topics"][2], 16) == int(who, 16)
                   and demo.words(log["data"]) == [observed] for log in logs)
        assert any(log["address"].lower() == case["quote"].lower() and log["topics"][0] == transfer
                   and int(log["topics"][1], 16) == int(case["manager"], 16)
                   and int(log["topics"][2], 16) == int(who, 16) and demo.words(log["data"]) == [observed]
                   for log in logs)
        total_claimed += observed
    assert case["premium"] - total_claimed == 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--evidence", type=Path, help="produce signed local receipts in a new JSON file")
    group.add_argument("--verify", type=Path, help="verify saved plans, transactions, events and wallet arithmetic offline")
    options = parser.parse_args()
    if options.verify:
        cases = json.loads(options.verify.read_text())
    else:
        if options.evidence.exists():
            parser.error("choose a new evidence path")
        subprocess.run(["forge", "build", "--offline", "--quiet"], cwd=ROOT,
                       env={**os.environ, "FOUNDRY_PROFILE": "default"}, check=True)
        cases = []
        for base0 in (True, False):
            with demo.fresh_node() as node:
                cases.append(replay(node, base0))
    assert [c["baseIsCurrency0"] for c in cases] == [True, False]
    for case in cases:
        verify(case)
        print(f"BASE currency{0 if case['baseIsCurrency0'] else 1}  |  premium {case['premium']} raw QUOTE"
              f"  |  writer claimed {case['claims'][0]['quoteAfter']-case['claims'][0]['quoteBefore']} raw QUOTE")
    if options.evidence:
        with options.evidence.open("x") as output:
            json.dump(cases, output, indent=2)
            output.write("\n")


if __name__ == "__main__":
    main()
