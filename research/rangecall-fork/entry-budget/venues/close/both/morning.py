"""Sign the hard morning-budget alternatives on a disposable private Ethereum fork."""

import argparse
import gzip
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
study = runpy.run_path(str(HERE / "price.py"))
prices, FORK = study["prices"], study["FORK"]
f, d, v3 = (prices[name] for name in ("f", "d", "v3"))
sys.path.insert(0, str(FORK))
from safe_batch import ROUTER
from safe_order_proof import recover_signed_call, topic

BID = "bid(uint256,uint256,address)"


def buy(holder, policy, deadline):
    # Each selected exact-input venue in this hard-budget sample is on v3.
    win = policy["morningWinner"]
    assert win["protocol"] == "v3"
    path = f.USDC.lower() + f"{win['fee']:06x}" + f.WETH[2:].lower()
    params = d.cast(
        "abi-encode",
        "x(address,uint256,uint256,bytes,bool)",
        holder,
        policy["spotSpend"],
        policy["morningWETH"],
        path,
        "true",
    )
    return d.calldata("execute(bytes,bytes[],uint256)", "0x00", f"[{params}]", deadline)


def capture(*, underfunded=False):
    q = study["load"](HERE, "quotes.json")
    refs = study["load"](HERE.parent, "market.json")
    anchor = q["anchors"]["bid"]
    row = next(
        x["call"]["119"]
        for x in study["load"](FORK.parent, "v4-holdout/results.json")["daily"]
        if x["call"]["119"]["date"] == "2026-11-15"
    )
    assert row["bidBlock"] == anchor["block"]
    rates = study["load"](FORK, "fees/results.json")["blocks"]["bid"]
    rate = rates["baseFeeWei"] + rates["effectivePriorityWei"][1]
    f.GAS_PRICE = rate

    class HardMorning(v3.VenueStudy):
        def compare(
            self, safe, hook, lens, plain, wallet, quote, close_twins, withdraw, writer, lp, anchors, epoch
        ):
            assert anchors["bid"] == anchors["close"] == anchor
            n = safe.n
            who = safe.address
            term = budget["terms"][str(self.reserve_bps)]
            now = n.timestamp
            parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
            ask = safe.read(hook, "quote(uint256)", 1)[0]
            assert ask == term["ask"] and now - epoch == row["bidTimeUTC"] - 1
            assert prices["states"](safe.read, anchor) == refs["venueStates"]["bid"]

            def state():
                return dict(
                    tokens=wallet(who),
                    right=safe.read(hook, "balanceOf(address,uint256)", who, 1)[0],
                    nonce=safe.nonce(),
                    allowance=safe.read(f.USDC, "allowance(address,address)", who, hook)[0],
                )

            def signed(label, who_to, data, reject=False):
                before = state()
                payer = int(n.rpc("eth_getBalance", safe.owner, "latest"), 16)
                if reject:
                    tx, frames = safe.execute(label, who_to, data, reject=True)
                    auth = tx["safeSignature"]
                else:
                    safe.execute(label, who_to, data)
                    tx, auth = n.receipts[label], safe.envelopes[label]
                after = state()
                assert payer - int(n.rpc("eth_getBalance", safe.owner, "latest"), 16) == tx["gasUsed"] * rate
                record = dict(tx=tx, auth=auth, before=before, after=after)
                if reject:
                    reason = d.calldata("PriceAboveMax()")
                    assert after == before and any(
                        node.get("to", "").lower() == hook.lower()
                        and node.get("error")
                        and node.get("output") == reason
                        for node in frames
                    )
                    record["hookRevert"] = reason
                return record

            initial = state()
            assert initial["tokens"] == [0, funds] and initial["right"] == 0
            result = dict(
                safe=who,
                owner=safe.owner,
                hook=hook,
                anchor=anchor,
                parent=parent,
                timestamp=now,
                deadline=now + 120,
                epoch=epoch,
                ask=ask,
                premium=term["premium"],
                seed=self.funding,
                opening=anchors["open"],
                gasPriceWei=rate,
                initial=initial,
            )

            if underfunded:
                assert not term["eligible"] and funds < term["premium"] <= ask
                return insufficient_balance(safe, result, state)
            assert ask <= funds

            def reset(snapshot):
                assert n.rpc("evm_revert", snapshot)
                n.timestamp = now
                assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent and state() == initial

            for label in ("ordinary", "rejected", "bid"):
                snap = n.rpc("evm_snapshot")
                if label == "ordinary":
                    result[label] = signed(label, ROUTER, buy(who, budget["ordinary"], now + 120))
                elif label == "rejected":
                    result[label] = signed(label, hook, d.calldata(BID, 1, term["premium"] - 1, who), True)
                else:
                    # Sign the displayed ask as the maximum, cap matches information available before the bid.
                    result[label] = signed(label, hook, d.calldata(BID, 1, ask, who))
                    result["spend"] = signed("spend", ROUTER, buy(who, term["policies"]["spend"], now + 120))
                reset(snap)
            return result

    groups = {}
    with f.fork(anchor["block"]) as node:
        for limit in (10,) if underfunded else (25, 10, 100, 500):
            budget = q["budgets"][str(limit)]
            funds = limit * 10**6
            terms = {}
            for reserve, label in ((20, "original"), (134, "repriced")):
                if budget["terms"][str(reserve)]["eligible"] == underfunded:
                    continue
                snap = node.rpc("evm_snapshot")
                case = HardMorning(None, label)
                terms[str(reserve)] = f.run(
                    node,
                    dict(row, closeBlock=anchor["block"]),
                    safe_batch=True,
                    study=case,
                    fund_setup=case.seed,
                    safe_funding=funds,
                    expected_fork_hash=anchor["hash"],
                )
                assert node.rpc("evm_revert", snap)
            if underfunded:
                result = terms["134"]
                verify_insufficient(result)
                return result
            groups[str(limit)] = terms
            print(
                "Mined",
                limit,
                [(r, o["bid"]["tx"]["gasUsed"], o["spend"]["tx"]["gasUsed"]) for r, o in terms.items()],
                flush=True,
            )
    result = dict(budgets=groups, terms=groups["25"])
    verify(result)
    return result


def insufficient_balance(safe, group, wallet):
    hook, who, n = group["hook"], safe.address, safe.n
    key = safe.read(hook, "poolKey()")
    assert key[:3] == [int(f.USDC, 16), int(f.WETH, 16), 500] and key[4] == int(hook, 16)
    pool = f.pool_id(f.key(key[3], hook))

    def observed():
        series = safe.read(hook, "receipt(uint256)", 1)
        lower, upper = series[2:4]
        return dict(
            wallet=wallet(),
            series=series,
            core=safe.read(
                f.STATE,
                "getPositionInfo(bytes32,address,int24,int24,bytes32)",
                pool,
                hook,
                lower,
                upper,
                topic(1),
            ),
            quoteInventory=safe.read(hook, "quote(uint256)", 1)[1:],
            curatorRecord=safe.read(hook, "record(address)", f"0x{series[1]:040x}"),
            managerUSDC=safe.read(f.USDC, "balanceOf(address)", f.MANAGER)[0],
            spot=safe.read(f.STATE, "getSlot0(bytes32)", pool),
        )

    before = observed()
    owner_wei = int(n.rpc("eth_getBalance", safe.owner, "latest"), 16)
    # Deliberately allow the complete ask: this control reaches the token balance check.
    tx, frames = safe.execute("insufficientBalance", hook, d.calldata(BID, 1, group["ask"], who), reject=True)
    (token_frame,) = [
        node
        for node in frames
        if node.get("to", "").lower() == f.USDC.lower()
        and node.get("input")
        == d.calldata("transferFrom(address,address,uint256)", who, f.MANAGER, group["premium"])
    ]
    return dict(
        group,
        before=before,
        after=observed(),
        pool=pool,
        tx=tx,
        auth=tx["safeSignature"],
        tokenFailure={k: token_frame.get(k) for k in ("type", "from", "to", "input", "output", "error")},
        ownerGasWei=owner_wei - int(n.rpc("eth_getBalance", safe.owner, "latest"), 16),
    )


def verify_insufficient(s):
    quotes = study["load"](HERE, "quotes.json")
    term = quotes["budgets"]["10"]["terms"]["134"]
    assert not term["eligible"] and s["anchor"] == quotes["anchors"]["bid"] and not term["policies"]
    assert s["ask"] == term["ask"] and s["premium"] == term["premium"]
    tx, auth = s["tx"], s["auth"]
    r = tx["receipt"]
    outer = f.verify_envelope(tx)
    assert (
        tx["hash"] == r["transactionHash"]
        and tx["blockHash"] == r["blockHash"]
        and tx["parentHash"] == s["parent"]
    )
    assert (
        tx["timestamp"] == s["timestamp"] + 1 and tx["status"] == int(r["status"], 16) == 0 and not r["logs"]
    )
    assert outer["to"].lower() == s["safe"].lower() and outer["signer"].lower() == s["owner"].lower()
    assert auth == tx["safeSignature"] and int(r["gasUsed"], 16) == tx["gasUsed"]
    rate = study["load"](FORK, "fees/results.json")["blocks"]["bid"]
    assert (
        s["gasPriceWei"]
        == rate["baseFeeWei"] + rate["effectivePriorityWei"][1]
        == int(r["effectiveGasPrice"], 16)
    )
    assert s["ownerGasWei"] == s["gasPriceWei"] * tx["gasUsed"]
    before = s["before"]
    assert s["after"] == before and before["wallet"] == s["initial"] and before["curatorRecord"][1] == 0
    w = before["wallet"]
    assert w["tokens"] == [0, 10_000_000] and w["right"] == 0 and w["nonce"] == auth["nonce"]
    assert w["tokens"][1] < s["premium"] <= s["ask"] <= w["allowance"] == 2_000_000_000
    assert before["series"][0] == 1 and before["core"][0] == before["series"][5] == quotes["lot"]["liquidity"]
    assert before["quoteInventory"][1] == quotes["lot"]["soldBASE"]
    failure = s["tokenFailure"]
    assert (
        failure["type"] == "CALL"
        and failure["from"].lower() == s["hook"].lower()
        and failure["to"].lower() == f.USDC.lower()
    )
    assert failure["error"] and failure["input"] == d.calldata(
        "transferFrom(address,address,uint256)", s["safe"], f.MANAGER, s["premium"]
    )
    assert failure["output"] == d.calldata("Error(string)", "ERC20: transfer amount exceeds balance")
    with d.fresh_node() as evm:
        recover_signed_call(
            evm,
            s["safe"],
            s["owner"],
            auth,
            s["hook"],
            d.calldata(BID, 1, s["ask"], s["safe"]),
            0,
            outer["input"],
        )


def verify(result):
    q = study["load"](HERE, "quotes.json")
    assert result["terms"] == result["budgets"]["25"]
    assert set(result["budgets"]) == {str(x) for x in study["BUDGETS"]}
    for label, values in result["budgets"].items():
        verify_budget(q, int(label), values)


def verify_budget(q, limit, values):
    funds = limit * 10**6
    budget = q["budgets"][str(limit)]
    assert set(values) == {r for r, plan in budget["terms"].items() if plan["eligible"]}
    if "134" in values:
        assert all(
            values["20"][key] == values["134"][key]
            for key in ("safe", "owner", "hook", "deadline", "timestamp", "epoch", "initial", "anchor")
        )
        assert values["20"]["ordinary"]["tx"]["rawSigned"] == values["134"]["ordinary"]["tx"]["rawSigned"]
    transfer = d.cast("keccak", "Transfer(address,address,uint256)")
    right = d.cast("keccak", "Transfer(address,address,address,uint256,uint256)")
    swap = d.cast("keccak", "Swap(address,address,int256,int256,uint160,uint128,int24)")
    with d.fresh_node() as evm:
        for reserve, group in values.items():
            term = budget["terms"][reserve]
            who, hook = group["safe"], group["hook"]
            assert (
                group["ask"] == term["ask"]
                and group["premium"] == term["premium"]
                and group["anchor"] == q["anchors"]["bid"]
            )
            rates = study["load"](FORK, "fees/results.json")["blocks"]["bid"]
            assert group["gasPriceWei"] == rates["baseFeeWei"] + rates["effectivePriorityWei"][1]
            for label in ("ordinary", "rejected", "bid", "spend"):
                obs = group[label]
                item, auth = obs["tx"], obs["auth"]
                expected_before = group["initial"] if label != "spend" else group["bid"]["after"]
                assert obs["before"] == expected_before and auth["nonce"] == expected_before["nonce"]
                prev = group["bid"]["tx"]["blockHash"] if label == "spend" else group["parent"]
                assert item["parentHash"] == prev and item["timestamp"] == group["timestamp"] + (
                    2 if label == "spend" else 1
                )
                outer = f.verify_envelope(item)
                assert (
                    outer["signer"].lower() == group["owner"].lower() and outer["to"].lower() == who.lower()
                )
                receipt = item["receipt"]
                assert (
                    receipt["transactionHash"] == item["hash"] and receipt["blockHash"] == item["blockHash"]
                )
                assert (
                    int(receipt["gasUsed"], 16) == item["gasUsed"]
                    and int(receipt["effectiveGasPrice"], 16) == group["gasPriceWei"]
                )
                if label in ("ordinary", "spend"):
                    policy = budget["ordinary"] if label == "ordinary" else term["policies"]["spend"]
                    target, data = ROUTER, buy(who, policy, group["deadline"])
                    weth_delta, usdc_delta = policy["morningWETH"], -policy["spotSpend"]
                    expected_right = 0 if label == "ordinary" else 1
                    (fill,) = [
                        log
                        for log in receipt["logs"]
                        if log["address"].lower() == policy["morningWinner"]["pool"]
                        and log["topics"] == [swap, topic(ROUTER), topic(who)]
                    ]
                    assert d.words(fill["data"])[:2] == [-usdc_delta, 2**256 - weth_delta]
                else:
                    limit = term["ask"] if label == "bid" else term["premium"] - 1
                    target, data = hook, d.calldata(BID, 1, limit, who)
                    weth_delta, usdc_delta = 0, -term["premium"]
                    expected_right = 1
                recover_signed_call(evm, who, group["owner"], auth, target, data, 0, outer["input"])
                if label == "rejected":
                    assert (
                        item["status"] == int(receipt["status"], 16) == 0
                        and not receipt["logs"]
                        and obs["after"] == obs["before"]
                    )
                    assert obs["hookRevert"] == d.calldata("PriceAboveMax()")
                    continue
                assert (
                    item["status"] == int(receipt["status"], 16) == 1
                    and obs["after"]["nonce"] == auth["nonce"] + 1
                )
                assert obs["after"]["right"] == expected_right
                if label == "bid":
                    assert any(
                        log["address"].lower() == hook.lower()
                        and log["topics"] == [right, topic(0), topic(who), topic(1)]
                        and d.words(log["data"])[-1] == 1
                        for log in receipt["logs"]
                    )
                for idx, (token, delta) in enumerate(((f.WETH, weth_delta), (f.USDC, usdc_delta))):
                    flow = sum(
                        int(log["data"], 16)
                        * (int(log["topics"][2] == topic(who)) - int(log["topics"][1] == topic(who)))
                        for log in receipt["logs"]
                        if log["address"].lower() == token.lower()
                        and len(log["topics"]) == 3
                        and log["topics"][0] == transfer
                    )
                    assert obs["after"]["tokens"][idx] - obs["before"]["tokens"][idx] == delta == flow
                assert group["initial"]["tokens"] == [0, funds] and group["initial"]["right"] == 0
            assert group["spend"]["after"]["tokens"] == [term["policies"]["spend"]["morningWETH"], 0]
            assert group["ordinary"]["after"]["tokens"] == [budget["ordinary"]["morningWETH"], 0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--mine", action="store_true")
    parser.add_argument(
        "--underfunded",
        action="store_true",
        help="Use the separate 10-USDC, 134-bp insufficient-balance control.",
    )
    arg = parser.parse_args()
    if not __debug__:
        parser.error("Use Python with assertions enabled for the fork and verifier.")
    if arg.mine:
        if arg.file.exists():
            parser.error("Supply a new receipt path.")
        sample = capture(underfunded=arg.underfunded)
        arg.file.write_bytes(gzip.compress(json.dumps(sample, separators=(",", ":")).encode(), mtime=0))
    else:
        sample = json.loads(gzip.decompress(arg.file.read_bytes()))
        (verify_insufficient if arg.underfunded else verify)(sample)
    if arg.underfunded:
        print("Verified insufficient USDC balance", sample["tx"]["hash"], sample["tx"]["gasUsed"])
        sys.exit(0)
    for basis, g in sample["terms"].items():
        print(basis, [(key, g[key]["tx"]["gasUsed"]) for key in ("ordinary", "bid", "spend", "rejected")])
