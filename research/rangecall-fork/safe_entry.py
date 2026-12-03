#!/usr/bin/env python3
"""Buy a known 0.75 WETH at bid time or defer procurement with the finalist right."""
import argparse
from decimal import Decimal
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from safe_batch import ROUTER, SafeHolder
from safe_plans import CLI, read_endpoint

TARGET = 750_000_000_000_000_000
BUDGET = 2_000_000_000
# The finalist receipt fixes this amount before the alternative runs. Recheck the actual auction bid.
PREMIUM = 3_760_085
SPOT_FULL = "safe.entry.fullSpot"
SPOT_ASK = "safe.entry.pinnedAskSpot"
SPOT_SMALL = "safe.entry.budgetSpot"
SPOT_REST = "safe.close.budgetTopUp"
BID = "safe.bid"
SPLIT = "safe.twin.split"


def measure(safe, hook, managed, plain, swaps, wallet, quote, close_time, close_sqrt):
    f, n = safe.f, safe.n
    parent_time = n.timestamp
    parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    pool_ids = {name: f.pool_id(key) for name, key in (("hook", managed), ("plain", plain))}

    def pools():
        return {name: dict(slot0=safe.read(f.STATE, "getSlot0(bytes32)", pid),
                           liquidity=safe.read(f.STATE, "getLiquidity(bytes32)", pid)[0])
                for name, pid in pool_ids.items()}

    def account():
        return dict(wallet=wallet(safe.address), right=safe.read(hook, "balanceOf(address,uint256)", safe.address, 1)[0],
                    safeNonce=safe.nonce(), ownerNonce=n.rpc("eth_getTransactionCount", safe.owner, "latest"),
                    ownerWei=int(n.rpc("eth_getBalance", safe.owner, "latest"), 16))

    initial, bid_pools = account(), pools()
    assert initial["wallet"] == [0, BUDGET] and initial["right"] == 0
    assert bid_pools["hook"] == bid_pools["plain"]
    assert safe.read(f.USDC, "allowance(address,address)", safe.address, hook)[0] == BUDGET
    early = dict(parent=parent, initial=initial, pools=bid_pools, ordinaryKey=plain, poolIds=pool_ids,
                 bidTime=parent_time + 1, closeTime=close_time, legs={}, holdings={}, closePaths={})
    receipts, signatures = {}, {}

    def spot(label, quantity):
        before = account()
        cost = quote(plain, quantity)[0]
        deadline = n.timestamp + 120
        safe.execute(label, ROUTER, safe.router(plain, quantity, cost, deadline))
        after = account()
        item = n.receipts[label]
        assert after["wallet"] == [before["wallet"][0] + quantity, before["wallet"][1] - cost]
        assert after["right"] == before["right"] == 0
        assert before["ownerWei"] - after["ownerWei"] == item["gasUsed"] * f.GAS_PRICE
        early["legs"][label] = dict(base=quantity, quote=cost, deadline=deadline, before=before, after=after)
        receipts[label], signatures[label] = item, safe.envelopes[label]

    # Observe the actual Dutch ask before signing. Its next-block fill can be cheaper.
    with read_endpoint(n) as url:
        args = [sys.executable, str(CLI), "--before-bid", "--rpc", url, "--chain-id", "31337",
                "--buyer", safe.address, "--hook", hook, "--series", "1", "--base-raw", str(TARGET),
                "--quoter", f.QUOTER, "--block", parent, "--spot-pool-id", pool_ids["plain"]]
        early["preBid"] = json.loads(subprocess.check_output(args, text=True))
    snapshot = n.rpc("evm_snapshot")
    spot(SPOT_ASK, int(early["preBid"]["spotAtPremium"]["baseReceivedRaw"]))
    assert early["legs"][SPOT_ASK]["quote"] == int(early["preBid"]["bid"]["premiumRaw"])
    assert n.rpc("evm_revert", snapshot)
    n.timestamp = parent_time
    n.receipts.pop(SPOT_ASK)
    safe.envelopes.pop(SPOT_ASK)
    assert account() == initial and pools() == bid_pools

    # The full early spot trade moves its own pool. Reprice each pool independently to the same external close.
    def to_close(branch):
        n.timestamp = close_time - 3
        path = {}
        swap_topic = f.demo.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
        for name, key in (("hook", managed), ("plain", plain)):
            current = safe.read(f.STATE, "getSlot0(bytes32)", pool_ids[name])[0]
            assert current > close_sqrt  # The same up-in-USDC path remains executable after either early purchase.
            label = f"entry.{branch}.reprice.{name}"
            mined = n.invoke(label, n.actors[0], swaps, f.demo.SWAP, key,
                             f"(true,{-100_000 * 10**6},{close_sqrt})", "(false,false)", "0x")
            (event,) = [log for log in mined["logs"] if log["address"].lower() == f.MANAGER and
                        log["topics"][:2] == [swap_topic, pool_ids[name]]]
            amount0, amount1, actual_sqrt = f.demo.words(event["data"])[:3]
            assert actual_sqrt == close_sqrt and amount0 >= 2**255 and amount1 < 2**255
            path[name] = dict(n.receipts[label], startSqrtPriceX96=current,
                              traderPaidUSDC=2**256-amount0, traderReceivedWETH=amount1)
        close_pools = pools()
        assert close_pools["hook"] == close_pools["plain"] and close_pools["plain"]["slot0"][0] == close_sqrt
        early["closePaths"][branch] = dict(pools=close_pools, externalTransactions=path)

    for branch, first_label in (("full", SPOT_FULL), ("budget", SPOT_SMALL)):
        snapshot = n.rpc("evm_snapshot")
        previous_labels = set(n.receipts)
        if branch == "full":
            quantity = TARGET
        else:
            # Spend the bid-sized budget at the ordinary pool, then finish buying at close.
            # The exact-input quote sizes the lot. The exact-output leg must spend precisely the stated budget.
            quantity = safe.read(f.QUOTER, f"quoteExactInputSingle(({f.demo.KEY},bool,uint128,bytes))",
                                 f"({plain},true,{PREMIUM},0x)")[0]
            assert 0 < quantity < TARGET and quote(plain, quantity)[0] == PREMIUM
        spot(first_label, quantity)
        assert receipts[first_label]["parentHash"] == parent and receipts[first_label]["timestamp"] == parent_time + 1
        to_close(branch)
        if branch == "budget":
            spot(SPOT_REST, TARGET - quantity)
        else:
            assert n.rpc("eth_chainId") == "0x7a69"
            n.rpc("evm_setNextBlockTimestamp", close_time)
            n.rpc("evm_mine")
        head = n.rpc("eth_getBlockByNumber", "latest", False)
        assert int(head["timestamp"], 16) == close_time
        terminal = account()
        assert terminal["wallet"][0] == TARGET and terminal["right"] == 0
        if branch == "full":
            assert terminal == early["legs"][SPOT_FULL]["after"]
        early["holdings"][branch] = dict(blockHash=head["hash"], timestamp=close_time, account=terminal)

        assert n.rpc("evm_revert", snapshot)
        n.timestamp = parent_time
        assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent
        assert account() == initial and pools() == bid_pools
        for label in set(n.receipts) - previous_labels:
            n.receipts.pop(label)
            safe.envelopes.pop(label, None)
    return early, receipts, signatures


def comparison(f, sample, control):
    early, spot_receipts, signatures = control
    focal = sample["outcomes"][SPLIT]
    assert sample["target"] == TARGET and sample["premiumUSDC"] == PREMIUM
    receipts = {label: sample["receipts"][label] for label in (BID, SPLIT)}
    receipts.update(spot_receipts)
    assert receipts[BID]["parentHash"] == early["parent"]
    assert receipts[BID]["timestamp"] == early["bidTime"] and receipts[SPLIT]["timestamp"] == early["closeTime"]
    assert early["closePaths"]["full"]["pools"] == early["closePaths"]["budget"]["pools"]
    assert early["closePaths"]["full"]["pools"]["plain"] == {
        k: sample["initial"]["pools"]["twin"][k] for k in ("slot0", "liquidity")
    }
    signatures.update({label: sample["safeSignatures"][label] for label in (BID, SPLIT)})
    result = {k: sample[k] for k in ("chainId", "reference", "contracts", "safe", "owner", "manager", "quoter",
                                      "hook", "parent", "decisionUtc", "initial", "target", "premiumUSDC", "gasPriceWei",
                                      "closingUSDCperWETH")}
    result.update(kind="safe-entry-control", control=early, receipts=receipts, safeSignatures=signatures,
                  outcomes={SPLIT: focal},
                  commonSetupGas={label: sample["receipts"][label]["gasUsed"]
                                  for label in ("safe.create", "safe.funding", "safe.approvals")})
    result["routes"] = route_totals(result)
    result["capital"] = capital_comparison(result)
    verify_totals(result)
    return result


def route_totals(sample):
    c, receipts = sample["control"], sample["receipts"]
    routes = {}
    mark = Decimal(sample["closingUSDCperWETH"])
    for name, labels, entry_spend, terminal in [
        ("earlyFull", (SPOT_FULL,), c["legs"][SPOT_FULL]["quote"], c["holdings"]["full"]["account"]),
        ("earlyPremiumThenTopUp", (SPOT_SMALL, SPOT_REST), c["legs"][SPOT_SMALL]["quote"], c["holdings"]["budget"]["account"]),
        ("bidThenSplit", (BID, SPLIT), sample["premiumUSDC"], sample["outcomes"][SPLIT]["after"]),
    ]:
        gas = sum(receipts[label]["gasUsed"] for label in labels)
        token_cost = BUDGET - terminal["wallet"][1]
        assert terminal["wallet"][0] == TARGET and terminal["right"] == 0
        owner_cost = c["initial"]["ownerWei"] - terminal["ownerWei"]
        assert owner_cost == gas * sample["gasPriceWei"]
        routes[name] = dict(entrySpendUSDC=entry_spend, liquidUSDCAfterEntry=BUDGET-entry_spend,
                            laterSpendUSDC=token_cost-entry_spend, finalWallet=terminal["wallet"],
                            totalUSDC=token_cost, gasUsed=gas, ownerWeiPaid=owner_cost,
                            totalInclGasUSDC=str(Decimal(token_cost)/10**6 + Decimal(owner_cost)/10**18 * mark))
    return routes


def capital_comparison(sample):
    routes = sample["routes"]
    right, early = routes["bidThenSplit"], routes["earlyFull"]
    extra_cash = Decimal(right["liquidUSDCAfterEntry"] - early["liquidUSDCAfterEntry"]) / 10**6
    extra_cost = Decimal(right["totalUSDC"] - early["totalUSDC"]) / 10**6
    extra_all_in = Decimal(right["totalInclGasUSDC"]) - Decimal(early["totalInclGasUSDC"])
    seconds = sample["control"]["closeTime"] - sample["control"]["bidTime"]
    assert seconds == 22 * 3600 and extra_cash > 0
    return dict(extraLiquidUSDC=str(extra_cash), seconds=seconds, assumedSimpleAPR="0.05", daysPerYear=365,
                interestUSDC=str(extra_cash * Decimal("0.05") * seconds / (365 * 86400)),
                requiredPeriodReturnBeforeGas=str(extra_cost / extra_cash),
                requiredPeriodReturnAt1Gwei=str(extra_all_in / extra_cash))


def verify_spot(f, sample):
    c = sample["control"]
    swap_topic = f.demo.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
    transfer = f.demo.cast("keccak", "Transfer(address,address,uint256)")
    for label, leg in c["legs"].items():
        item = sample["receipts"][label]
        # Safe.verify has already checked the outer signature, Safe-signed digest and ExecutionSuccess.
        raw = bytes.fromhex(f.verify_envelope(item)["input"][10:])
        words = [int.from_bytes(raw[i:i + 32], "big") for i in range(0, 320, 32)]
        offset = words[2]
        size = int.from_bytes(raw[offset:offset + 32], "big")
        expected = SafeHolder.router(SimpleNamespace(f=f), c["ordinaryKey"], leg["base"], leg["quote"], leg["deadline"])
        assert words[0] == int(ROUTER, 16) and words[3] == 0 and raw[offset + 32:offset + 32 + size].hex() == expected[2:]
        logs = item["receipt"]["logs"]
        (swap,) = [log for log in logs if log["address"].lower() == f.MANAGER and
                   log["topics"][:2] == [swap_topic, c["poolIds"]["plain"]]]
        usdc, weth = f.demo.words(swap["data"])[:2]
        assert usdc - 2**256 == -leg["quote"] and weth == leg["base"]
        for token, delta in ((f.USDC, -leg["quote"]), (f.WETH, leg["base"])):
            net = 0
            for log in logs:
                topics = log["topics"]
                if log["address"].lower() == token.lower() and len(topics) == 3 and topics[0] == transfer:
                    sender, recipient = [int(topic, 16) == int(sample["safe"], 16) for topic in topics[1:]]
                    net += (int(recipient) - int(sender)) * int(log["data"], 16)
            assert net == delta
        print(label, item["hash"], item["gasUsed"], "gas,", leg["quote"], "raw USDC")
    verify_totals(sample)


def verify_totals(sample):
    c, items = sample["control"], sample["receipts"]
    entry_labels = {BID, SPOT_FULL, SPOT_SMALL}
    if "preBid" in c:
        entry_labels.add(SPOT_ASK)
        proposed = c["preBid"]
        assert proposed["block"]["hash"] == c["parent"] and proposed["block"]["timestamp"] + 1 == c["bidTime"]
        assert proposed["mode"] == "beforeBid" and proposed["phase"] == "Auction"
        assert proposed["chainId"] == sample["chainId"] == 31337
        assert proposed["holder"].lower() == sample["safe"].lower() and proposed["holderRight"] == 0
        assert proposed["hook"].lower() == sample["hook"].lower() and proposed["series"] == "1"
        assert proposed["spot"]["poolId"] == c["poolIds"]["plain"]
        assert proposed["bid"]["status"] == "simulated" and proposed["bid"]["allowanceCoversSpend"]
        assert int(proposed["holderQuoteBalanceRaw"]) == c["initial"]["wallet"][1]
        assert int(proposed["bid"]["premiumRaw"]) == c["legs"][SPOT_ASK]["quote"] >= sample["premiumUSDC"]
        assert int(proposed["bid"]["baseReceivedNowRaw"]) == 0 and int(proposed["requestedBaseRaw"]) == TARGET
        for key, label in (("spotFull", SPOT_FULL), ("spotAtPremium", SPOT_ASK)):
            route, leg = proposed[key], c["legs"][label]
            assert route["status"] == "quoted" and route["balanceCoversSpend"]
            assert leg["before"] == c["initial"]
            assert int(route["quoteSpendRaw"]) == leg["quote"] and int(route["baseReceivedRaw"]) == leg["base"]
            assert int(route["targetRemainingRaw"]) == max(0, TARGET - leg["base"])
    assert set(items) == set(sample["safeSignatures"]) == entry_labels | {SPLIT, SPOT_REST}
    assert set(c["legs"]) == (entry_labels - {BID}) | {SPOT_REST}
    assert c["initial"]["wallet"] == [0, BUDGET] and c["initial"]["right"] == 0
    assert sample["target"] == TARGET and sample["premiumUSDC"] == c["legs"][SPOT_SMALL]["quote"] == PREMIUM
    bid, close = (sample["reference"][name] for name in ("bid", "close"))
    assert c["bidTime"] - bid["timestamp"] == c["closeTime"] - close["timestamp"]
    assert c["pools"]["plain"] == c["pools"]["hook"]
    assert c["pools"]["plain"]["slot0"] == [*bid["slot0"][:2], 0, 500]
    for path in c["closePaths"].values():
        assert path["pools"]["hook"] == path["pools"]["plain"]
        assert path["pools"]["plain"]["slot0"] == [*close["slot0"][:2], 0, 500]
    for label in entry_labels:
        assert items[label]["timestamp"] == c["bidTime"] and items[label]["parentHash"] == c["parent"]
        assert sample["safeSignatures"][label]["nonce"] == c["initial"]["safeNonce"]
    for label in (SPLIT, SPOT_REST):
        assert items[label]["timestamp"] == c["closeTime"]
    assert c["holdings"]["full"]["account"] == c["legs"][SPOT_FULL]["after"]
    assert c["holdings"]["budget"]["account"] == c["legs"][SPOT_REST]["after"]
    assert c["legs"][SPOT_SMALL]["after"] == c["legs"][SPOT_REST]["before"]
    assert c["initial"] == c["legs"][SPOT_SMALL]["before"] == c["legs"][SPOT_FULL]["before"]
    assert sample["initial"]["wallet"] == [0, BUDGET - PREMIUM]
    assert sample["initial"]["ownerWei"] == c["initial"]["ownerWei"] - items[BID]["gasUsed"] * sample["gasPriceWei"]
    for label, leg in c["legs"].items():
        before, after = leg["before"], leg["after"]
        assert after["wallet"] == [before["wallet"][0] + leg["base"], before["wallet"][1] - leg["quote"]]
        assert after["safeNonce"] == before["safeNonce"] + 1 == sample["safeSignatures"][label]["nonce"] + 1
        assert int(after["ownerNonce"], 16) == int(before["ownerNonce"], 16) + 1
        assert before["ownerWei"] - after["ownerWei"] == items[label]["gasUsed"] * sample["gasPriceWei"]
    assert all(int(item["receipt"]["effectiveGasPrice"], 16) == sample["gasPriceWei"] for item in items.values())
    assert sample["routes"] == route_totals(sample)
    assert sample["capital"] == capital_comparison(sample)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path, help="new output JSON path")
    args = parser.parse_args()
    if args.evidence.exists():
        parser.error("use a new evidence file")
    # run.py imports the established demo/run.py under its ordinary name.
    spec = importlib.util.spec_from_file_location("rangecall_ethereum_fork", Path(__file__).with_name("run.py"))
    f = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = f
    spec.loader.exec_module(f)
    data = json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())
    row = next(day["call"]["119"] for day in data["daily"] if day["call"]["119"]["exactOutcome"] == "exercise")
    assert row["date"] == "2026-11-15" and row["closeBlock"] == 26423850
    subprocess.run(["forge", "build", "--quiet"], cwd=f.ROOT, env={**os.environ, "FOUNDRY_PROFILE": "default"}, check=True)
    controls = []
    with f.fork(row["closeBlock"]) as node:
        sample = f.run(node, row, safe_batch=True, before_safe_bid=lambda *ctx: controls.append(measure(*ctx)))
        (control,) = controls
        result = comparison(f, sample, control)
    with args.evidence.open("x") as output:
        json.dump(result, output, indent=2)
        output.write("\n")
    print(json.dumps({key: result[key] for key in ("routes", "capital")}, indent=2))


if __name__ == "__main__":
    main()
