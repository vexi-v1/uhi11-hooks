"""Exercise the remaining funded order on a private fork and measure the matched LP's redemption."""

import argparse
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from execute import CASH, FORK, TARGET, calldata, d, f, load, v3
from safe_batch import MULTI, PERMIT2, ROUTER
from safe_order_proof import event, recover_signed_call, topic
from safe_prepare import multisend

EX = "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)"
LENS = "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)"
HARD = 25 * 10**6
PRICES = HERE / "quotes.json"


def legs(safe, hook, leg, deadline, exercise):
    result = []
    if exercise:
        amount = leg["baseFromRange"]
        result.append((hook, d.calldata(EX, 1, amount, amount, leg["claim"], leg["strike"], "0x")))
    if leg["spotWETH"]:
        row = dict(remaining=leg["spotWETH"], closingCost=leg["spotCost"], winner=leg["winner"])
        result.append((ROUTER, calldata(safe, row, deadline)))
    return result


def signed_payload(items):
    if len(items) == 1:
        return items[0][0], items[0][1], 0
    return MULTI, multisend([dict(to=to, data=data) for to, data in items]), 1


class Evening(v3.VenueStudy):
    def __init__(self, reserve, price):
        super().__init__(None, "original" if reserve == 20 else "repriced")
        self.prices = price

    def compare(
        self, safe, hook, lens, plain, wallet, quote, close_twins, withdraw, writer, lp, anchors, epoch
    ):
        n = safe.n
        sponsor = n.actors[0]
        who = safe.address
        assert wallet(who) == [0, HARD] and safe.nonce() == 1

        def head():
            return n.rpc("eth_getBlockByNumber", "latest", False)["hash"]

        def collect(label, rc):
            row = n.receipts[label]
            row["receipt"] = rc
            row["rawSigned"] = n.rpc("eth_getRawTransactionByHash", row["hash"])
            f.verify_envelope(row)
            return row

        def restored(fn):
            snapshot, t, parent = n.rpc("evm_snapshot"), n.timestamp, head()
            result = fn()
            assert n.rpc("evm_revert", snapshot)
            n.timestamp = t
            assert head() == parent
            return result

        def observation():
            return dict(
                tokens=wallet(who),
                right=safe.read(hook, "balanceOf(address,uint256)", who, 1)[0],
                nonce=safe.nonce(),
                ownerWei=int(n.rpc("eth_getBalance", safe.owner, "latest"), 16),
            )

        def plain_result():
            close_twins("plain.mark")
            old = wallet(lp)
            receipt = collect("plain.exit", withdraw("plain.exit"))
            return dict(tx=receipt, out=[x - y for x, y in zip(wallet(lp), old)])

        control = restored(plain_result)

        def bridge(budget, policy):
            # Two-clock setup. Rebuild the already purchased WETH without a swap on any closing venue.
            # The 25-USDC case moves its actual remaining early cash first, then releases exactly 1,975 USDC.
            if budget > HARD:
                n.invoke(
                    "fixture.earlyFunds", sponsor, f.USDC, "transfer(address,uint256)", who, budget - HARD
                )
            spent = policy["spotSpend"]
            if spent:
                n.invoke(
                    "fixture.earlyWETH",
                    sponsor,
                    f.WETH,
                    "transfer(address,uint256)",
                    who,
                    policy["morningWETH"],
                )
                grant = CASH - spent
                expiry = safe.read(PERMIT2, "allowance(address,address,address)", who, f.USDC, ROUTER)[1]
                safe.batch(
                    "fixture.earlyWallet",
                    [
                        (f.USDC, d.calldata("transfer(address,uint256)", sponsor, spent)),
                        (f.USDC, d.calldata("approve(address,uint256)", PERMIT2, grant)),
                        (
                            PERMIT2,
                            d.calldata(
                                "approve(address,address,uint160,uint48)", f.USDC, ROUTER, grant, expiry
                            ),
                        ),
                    ],
                )
            at_entry = wallet(who)
            assert at_entry == [policy["morningWETH"], max(HARD, budget) - policy["morningSpend"]]
            n.invoke(
                "fixture.release", sponsor, f.USDC, "transfer(address,uint256)", who, CASH - max(HARD, budget)
            )
            assert wallet(who) == [policy["morningWETH"], CASH - policy["morningSpend"]]
            return at_entry

        def buy(policy, leg, has_right):
            before = observation()
            parent = head()
            deadline = n.timestamp + 120
            if has_right:
                qty = leg["baseFromRange"]
                observed = d.words(n.call(who, lens, LENS, hook, 1, qty, qty, 0, "0x"))[:3]
                assert observed == [qty, leg["claim"], leg["strike"]], (observed, leg)
            items = legs(who, hook, leg, deadline, has_right)
            target, data, operation = signed_payload(items)
            safe.execute("close", target, data, operation)
            tx, auth = n.receipts["close"], safe.envelopes["close"]
            after = observation()
            assert after["tokens"] == [TARGET, before["tokens"][1] - leg["netUSDC"]]
            assert (
                before["right"] == int(has_right)
                and after["right"] == 0
                and after["nonce"] == before["nonce"] + 1
            )
            result = dict(before=before, after=after, deadline=deadline, parent=parent, tx=tx, auth=auth)
            if has_right:
                prior = wallet(writer)
                rc = collect("writer.exit", n.invoke("writer.exit", writer, hook, "redeem(uint256)", 1))
                out = [a - b for a, b in zip(wallet(writer), prior)]
                expected = [
                    control["out"][0] - leg["baseFromRange"],
                    control["out"][1] + premium + leg["strike"] - leg["claim"],
                ]
                assert out == expected
                result["writer"] = dict(out=out, tx=rc)
            return result

        rows = {}
        if self.reserve_bps == 20:
            for budget, row in self.prices["budgets"].items():
                r = row["ordinary"]

                def ordinary():
                    bridge(int(budget) * 10**6, r)
                    close_twins("ordinary.mark")
                    return buy(r, r["spot"], False)

                rows["ordinary." + budget] = restored(ordinary)
        initial = observation()
        safe.execute("seed.bid", hook, d.calldata("bid(uint256,uint256,address)", 1, self.limit, who))
        premium = initial["tokens"][1] - wallet(who)[1]
        bid = n.receipts["seed.bid"]
        assert premium == (3760085 if self.reserve_bps == 20 else 24484533)
        for budget, row in self.prices["budgets"].items():
            term = row["terms"][str(self.reserve_bps)]
            if not term["eligible"]:
                continue
            for which, p in term["policies"].items():

                def scenario():
                    at_entry = bridge(int(budget) * 10**6, p)
                    close_twins("holder.mark")
                    return dict(
                        entry=at_entry,
                        **{opt: restored(lambda: buy(p, p[opt], True)) for opt in ("cash", "physical")},
                    )

                rows[budget + "." + which] = restored(scenario)
        setups = {
            name: collect(name, n.rpc("eth_getTransactionReceipt", n.receipts[name]["hash"]))
            for name in ("series.open", "plain.deposit", "writer.deposit")
        }
        return dict(
            reserve=self.reserve_bps,
            safe=who,
            payer=safe.owner,
            hook=hook,
            lens=lens,
            anchors=anchors,
            epoch=epoch,
            setups=setups,
            ordinary=control,
            bid=bid,
            premium=premium,
            rows=rows,
        )


def mine(p):
    all_days = load(FORK.parent / "v4-holdout/results.json")["daily"]
    base = next(row["call"]["119"] for row in all_days if row["call"]["119"]["date"] == "2026-11-15")
    result = {}
    for reserve in (20, 134):
        study = Evening(reserve, p)
        with f.fork(base["closeBlock"]) as fork:
            result[str(reserve)] = f.run(
                fork, base, safe_batch=True, study=study, fund_setup=study.seed, safe_funding=HARD
            )
    return result


def verify(prices, captures):
    with d.fresh_node() as evm:
        for reserve, s in captures.items():
            who = s["safe"]
            hook = s["hook"]
            plain = s["ordinary"]
            assert reserve == str(s["reserve"]) and s["anchors"]["close"]["hash"] == f.CLOSE_HASH

            def checked(tx, recipient):
                env = f.verify_envelope(tx)
                rc = tx["receipt"]
                assert rc["transactionHash"] == tx["hash"] and rc["blockHash"] == tx["blockHash"]
                assert int(rc["gasUsed"], 16) == tx["gasUsed"] and int(rc["status"], 16) == tx["status"] == 1
                assert (
                    rc["from"].lower() == env["signer"].lower()
                    and rc["to"].lower() == env["to"].lower() == recipient.lower()
                )
                assert int(env["gasPrice"], 16) == int(rc["effectiveGasPrice"], 16) == 10**9
                return env

            def net(tx, who):
                t = d.cast("keccak", "Transfer(address,address,uint256)")
                out = []
                for currency in (f.WETH, f.USDC):
                    moved = 0
                    for l in tx["receipt"]["logs"]:
                        if (
                            l["address"].lower() == currency.lower()
                            and len(l["topics"]) == 3
                            and l["topics"][0] == t
                        ):
                            src, dst = [int(q, 16) for q in l["topics"][1:]]
                            moved += (int(dst == int(who, 16)) - int(src == int(who, 16))) * int(
                                l["data"], 16
                            )
                    out.append(moved)
                return out

            for tx in [*s["setups"].values(), plain["tx"], s["bid"]]:
                checked(tx, tx["receipt"]["to"])
            assert plain["out"] == net(plain["tx"], plain["tx"]["signer"]) == prices["lot"]["ordinaryWriter"]
            assert (
                net(s["setups"]["writer.deposit"], s["setups"]["writer.deposit"]["signer"])
                == net(s["setups"]["plain.deposit"], s["setups"]["plain.deposit"]["signer"])
                == [-prices["lot"]["soldBASE"] - 1, 0]
            )
            assert s["setups"]["series.open"]["blockHash"] == s["setups"]["writer.deposit"]["parentHash"]
            assert net(s["bid"], who) == [0, -s["premium"]]
            for label, case in s["rows"].items():
                a, b = label.split(".")
                ordinary = a == "ordinary"
                bucket = prices["budgets"][b if ordinary else a]
                policy = bucket["ordinary"] if ordinary else bucket["terms"][reserve]["policies"][b]
                for mode, row in (
                    [("spot", case)] if ordinary else [(k, case[k]) for k in ("cash", "physical")]
                ):
                    leg = policy[mode]
                    tx = row["tx"]
                    before = row["before"]
                    after = row["after"]
                    env = checked(tx, who)
                    auth = row["auth"]
                    assert env["signer"].lower() == s["payer"].lower() and row["parent"] == tx["parentHash"]
                    assert (
                        row["deadline"] == tx["timestamp"] + 119
                        and auth["nonce"] == before["nonce"] == after["nonce"] - 1
                    )
                    assert before["right"] == int(not ordinary) and after["right"] == 0
                    assert before["tokens"] == [policy["morningWETH"], CASH - policy["morningSpend"]]
                    assert after["tokens"] == [TARGET, CASH - leg["totalUSDC"]]
                    assert before["ownerWei"] - after["ownerWei"] == tx["gasUsed"] * 10**9
                    assert net(tx, who) == [TARGET - before["tokens"][0], -leg["netUSDC"]]
                    to, data, op = signed_payload(legs(who, hook, leg, row["deadline"], not ordinary))
                    digest = recover_signed_call(evm, who, s["payer"], auth, to, data, op, env["input"])
                    event(
                        tx["receipt"]["logs"],
                        who,
                        d.cast("keccak", "ExecutionSuccess(bytes32,uint256)"),
                        digest,
                    )
                    if leg["spotWETH"]:
                        win = leg["winner"]
                        if win["protocol"] == "v4":
                            sig = d.cast(
                                "keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)"
                            )
                            swap = event(tx["receipt"]["logs"], f.MANAGER, sig, win["pool"], topic(ROUTER))
                            assert d.words(swap["data"])[:2] == [2**256 - leg["spotCost"], leg["spotWETH"]]
                        else:
                            sig = d.cast(
                                "keccak", "Swap(address,address,int256,int256,uint160,uint128,int24)"
                            )
                            swap = event(tx["receipt"]["logs"], win["pool"], sig, topic(ROUTER), topic(who))
                            assert d.words(swap["data"])[:2] == [leg["spotCost"], 2**256 - leg["spotWETH"]]
                    if not ordinary:
                        ex = event(
                            tx["receipt"]["logs"],
                            hook,
                            d.cast("keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)"),
                            topic(1),
                            topic(who),
                        )
                        assert d.words(ex["data"]) == [
                            leg["baseFromRange"],
                            leg["strike"],
                            leg["claim"],
                            s["anchors"]["close"]["slot0"][0],
                        ]
                        assert case["entry"] == [
                            policy["morningWETH"],
                            max(HARD, int(a) * 10**6) - policy["morningSpend"],
                        ]
                        w = row["writer"]
                        checked(w["tx"], hook)
                        assert (
                            w["tx"]["parentHash"] == tx["blockHash"]
                            and net(w["tx"], w["tx"]["signer"]) == w["out"]
                        )
                        assert w["out"] == [
                            plain["out"][0] - leg["baseFromRange"],
                            plain["out"][1] + s["premium"] + leg["strike"] - leg["claim"],
                        ]
            print("Verified", reserve, "bps,", len(s["rows"]), "evening policies")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group(required=True)
    args.add_argument("--out", type=Path)
    args.add_argument("--verify", type=Path)
    a = parser.parse_args()
    if not __debug__ or a.out and a.out.exists():
        parser.error("Use a new output path with assertions enabled.")
    p = load(PRICES)
    s = mine(p) if a.out else load(a.verify)
    verify(p, s)
    if a.out:
        with a.out.open("xb") as file:
            file.write(gzip.compress(json.dumps(s, separators=(",", ":")).encode(), mtime=0))
