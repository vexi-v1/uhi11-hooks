"""Mine the fully deliverable October order as a direct Safe CALL on private chain 31337."""

import argparse
import gzip
import json
from decimal import Decimal
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
R = HERE.parents[2]
sys.path.insert(0, str(R / "rangecall-fork/observed-order"))
import signed as obs
from safe_batch import MULTI, PERMIT2, ROUTER
from safe_plans import CLI, read_endpoint
from safe_order_proof import recover_signed_call, topic
from safe_prepare import multisend

f, d = obs.f, obs.d
TARGET = 750000000000000000
FUNDING = 2000 * 10**6
DATE = "2026-10-13"


def raw(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def inputs():
    day = next(r for r in raw(HERE.parent.parent / "market.json.gz")["days"] if r["date"] == DATE)
    row = next(
        r for r in json.loads((HERE.parent / "results.json").read_text())["days"] if r["date"] == DATE
    )
    quote = next(
        s["late"]["orders"]["full"]["venues"]
        for s in raw(HERE.parent / "quotes.json.gz")
        if s["bid"]["date"] == DATE
    )
    assert row["physicalWei"] == TARGET and min(quote, key=quote.get) == "v3-100"
    return day, row, quote


def record(n, label):
    tx = n.receipts[label].copy()
    if "rawSigned" not in tx:
        tx["rawSigned"] = n.rpc("eth_getRawTransactionByHash", tx["hash"])
        tx["receipt"] = n.rpc("eth_getTransactionReceipt", tx["hash"])
    f.verify_envelope(tx)
    return tx


class FullOrder(obs.v3.VenueStudy):
    def compare(
        self,
        safe,
        hook,
        lens,
        plain,
        wallet,
        quote,
        close_twins,
        withdraw_plain,
        writer,
        ordinary,
        anchors,
        epoch,
    ):
        n = safe.n
        who = safe.address
        day, model, archived = inputs()

        def head():
            return n.rpc("eth_getBlockByNumber", "latest", False)["hash"]

        def state():
            return {
                "wallet": wallet(who),
                "nonce": safe.nonce(),
                "right": safe.read(hook, "balanceOf(address,uint256)", who, 1)[0],
                "permit2": safe.read(f.USDC, "allowance(address,address)", who, PERMIT2)[0],
                "routerAllowance": safe.read(
                    PERMIT2, "allowance(address,address,address)", who, f.USDC, ROUTER
                )[0],
            }

        def revert(snap, stamp, h):
            assert n.rpc("evm_revert", snap)
            n.timestamp = stamp
            assert head() == h

        initial = state()
        root = head()
        start = n.timestamp
        assert initial["wallet"] == [0, FUNDING] and initial["right"] == 0
        snap = n.rpc("evm_snapshot")
        close_twins("control.close")
        finite = obs.direct_quotes(n, {"full": TARGET})["full"]
        assert (
            finite["winner"] == "v3.100"
            and {a.replace(".", "-"): b for a, b in finite["inputs"].items()} == archived
        )
        spot_cost = finite["inputs"][finite["winner"]]
        deadline = n.timestamp + 120
        safe.execute("spot", ROUTER, obs.swap(finite["winner"], who, TARGET, spot_cost, deadline))
        spot = {
            "signed": record(n, "spot"),
            "auth": safe.envelopes["spot"],
            "after": state(),
            "deadline": deadline,
        }
        assert spot["after"]["wallet"] == [TARGET, FUNDING - spot_cost]
        v0 = wallet(ordinary)
        withdraw_plain("control.withdraw")
        v1 = wallet(ordinary)
        plain_withdraw = {"before": v0, "after": v1, "signed": record(n, "control.withdraw")}
        revert(snap, start, root)
        assert state() == initial
        safe.execute("bid", hook, d.calldata("bid(uint256,uint256,address)", 1, 10 * 10**6, who))
        premium = FUNDING - wallet(who)[1]
        assert premium == model["premiumUSDC6"], (premium, model)
        bid = {"signed": record(n, "bid"), "auth": safe.envelopes["bid"]}
        # Another existing holder could take cash and use the ordinary pool for the entire order.
        bid_parent, bid_stamp = head(), n.timestamp
        snap = n.rpc("evm_snapshot")
        close_twins("cash.close")
        claim = model["cashUSDC6"]
        cash_call = d.calldata(
            "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)", 1, 0, 0, claim, 0, "0x"
        )
        cash_deadline = n.timestamp + 120
        cash_spot = obs.swap(finite["winner"], who, TARGET, spot_cost, cash_deadline)
        cash_before = state()
        safe.batch("cash", [(hook, cash_call), (ROUTER, cash_spot)])
        cash = {
            "signed": record(n, "cash"),
            "auth": safe.envelopes["cash"],
            "deadline": cash_deadline,
            "before": cash_before,
            "after": state(),
        }
        assert cash["after"]["wallet"] == [TARGET, FUNDING - premium + claim - spot_cost]
        revert(snap, bid_stamp, bid_parent)
        # The ordinary control needed spot grants. Clear them on the right-holder
        # branch before the physical closing decision.
        safe.batch(
            "holder.removeSpotGrants",
            [
                (f.USDC, d.calldata("approve(address,uint256)", PERMIT2, 0)),
                (PERMIT2, d.calldata("approve(address,address,uint160,uint48)", f.USDC, ROUTER, 0, 0)),
            ],
        )
        close_twins("range.close")
        parent = head()
        now = n.timestamp
        before = state()
        assert before["right"] == 1 and before["permit2"] == before["routerAllowance"] == 0
        with read_endpoint(n) as url:
            decision = json.loads(
                subprocess.check_output(
                    [
                        sys.executable,
                        str(CLI),
                        "--rpc",
                        url,
                        "--chain-id",
                        "31337",
                        "--holder",
                        who,
                        "--hook",
                        hook,
                        "--lens",
                        lens,
                        "--series",
                        "1",
                        "--base",
                        "0.75",
                        "--quoter",
                        f.QUOTER,
                        "--spot-spacing",
                        "10",
                        "--spot-pool-id",
                        f.HISTORICAL_POOL_ID,
                        "--safe-route",
                        "physical",
                        "--block",
                        parent,
                    ],
                    text=True,
                )
            )
        plan = decision["safeBatch"]
        assert plan["status"] == "prepared" and plan["simulation"]["status"] == "succeeded", plan
        tx = plan["safeTransaction"]
        assert (
            tx["operation"] == 0
            and tx["to"].lower() == hook.lower()
            and int(tx["nonce"]) == before["nonce"]
        )
        branches = {}
        for label in ("direct", "wrapped"):
            snap = n.rpc("evm_snapshot")
            if label == "direct":
                safe.execute(label, tx["to"], tx["data"], 0)
            else:
                safe.batch(label, [(tx["to"], tx["data"])])
            signed = record(n, label)
            auth = safe.envelopes[label]
            if label == "direct":
                assert auth["innerHash"] == plan["safeTransactionHash"]
            after = state()
            assert after["wallet"] == [
                TARGET,
                FUNDING - premium - model["strikeUSDC6"] + model["cashUSDC6"],
            ]
            assert after["right"] == 0 and after["nonce"] == before["nonce"] + 1
            w0 = wallet(writer)
            n.invoke("writer.redeem." + label, writer, hook, "redeem(uint256)", 1)
            w1 = wallet(writer)
            branches[label] = {
                "signed": signed,
                "auth": auth,
                "after": after,
                "receipt": safe.read(hook, "receipt(uint256)", 1),
                "writer": {"before": w0, "after": w1, "signed": record(n, "writer.redeem." + label)},
            }
            revert(snap, now, parent)
            assert state() == before
        return {
            "date": DATE,
            "chainId": 31337,
            "historical": anchors,
            "holder": who,
            "owner": safe.owner,
            "hook": hook,
            "writer": writer,
            "ordinary": ordinary,
            "initial": initial,
            "bid": bid,
            "premium": premium,
            "parent": parent,
            "before": before,
            "plan": plan,
            "branches": branches,
            "spot": spot,
            "cashPlusSpot": cash,
            "ordinaryExit": plain_withdraw,
            "historicalLateQuotes": finite["inputs"],
            "deposits": {i: record(n, i) for i in ("writer.deposit", "plain.deposit")},
        }


def verify(s):
    day, row, venues = inputs()
    assert s["date"] == DATE and s["chainId"] == 31337
    for name, phase in (("open", "opening"), ("bid", "bid"), ("close", "late")):
        mark = s["historical"][name]
        a = day["anchors"][phase]
        assert [mark[k] for k in ("block", "hash", "timestamp")] == [
            a[k] for k in ("block", "hash", "timestamp")
        ]
        assert mark["slot0"][0] == int(a["sqrtPriceX96"])
    owner, who, hook = s["owner"], s["holder"], s["hook"]
    premium, claim, strike = (row[k] for k in ("premiumUSDC6", "cashUSDC6", "strikeUSDC6"))
    assert s["premium"] == premium and s["historicalLateQuotes"] == {
        k.replace("-", "."): v for k, v in venues.items()
    }
    spot = venues["v3-100"]
    assert spot == min(venues.values())
    exercise = "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)"
    data = d.calldata(exercise, 1, TARGET, TARGET, claim, strike, "0x")
    cash = d.calldata(exercise, 1, 0, 0, claim, 0, "0x")

    def pack(calls):
        return multisend([{"to": to, "data": call} for to, call in calls])

    def spot_call(branch):
        return obs.swap("v3.100", who, TARGET, spot, branch["deadline"])

    def authenticated(item):
        signed = f.verify_envelope(item)
        receipt = item["receipt"]
        assert (
            signed["signer"].lower() == receipt["from"].lower()
            and signed["to"].lower() == receipt["to"].lower()
        )
        assert receipt["transactionHash"] == item["hash"] and receipt["blockHash"] == item["blockHash"]
        assert (
            receipt["status"] == "0x1"
            and item["status"] == 1
            and int(receipt["gasUsed"], 16) == item["gasUsed"]
        )
        return signed

    def legs(tx, who):
        return [obs.moves(tx, t, who) for t in (f.WETH, f.USDC)]

    def delta(state):
        return [a - b for a, b in zip(state["after"], state["before"])]

    def event(tx, emitter, sig, idx):
        matches = [
            l
            for l in tx["receipt"]["logs"]
            if l["address"].lower() == emitter.lower()
            and l["topics"] == [d.cast("keccak", sig), *(topic(i) for i in idx)]
        ]
        assert len(matches) == 1
        return d.words(matches[0]["data"])

    p = s["plan"]
    assert (
        p["status"] == "prepared" and p["simulation"]["status"] == "succeeded" and p["route"] == "physical"
    )
    assert p["deadline"] is None and p["lastValidTimestamp"] == s["branches"]["direct"]["receipt"][4] - 1
    assert p["safe"].lower() == who.lower() and p["block"]["hash"] == s["parent"]
    assert p["baseToken"].lower() == f.WETH.lower() and p["quoteToken"].lower() == f.USDC.lower()
    assert s["before"]["right"] == 1 and s["before"]["wallet"] == [0, FUNDING - premium]
    assert s["before"]["permit2"] == s["before"]["routerAllowance"] == 0
    assert s["initial"]["wallet"] == [0, FUNDING] and s["initial"]["right"] == 0
    all_paths = {
        "spot": (s["spot"], ROUTER, spot_call(s["spot"]), 0, [TARGET, -spot]),
        "bid": (
            s["bid"],
            hook,
            d.calldata("bid(uint256,uint256,address)", 1, 10 * 10**6, who),
            0,
            [0, -premium],
        ),
        "cash": (
            s["cashPlusSpot"],
            MULTI,
            pack([(hook, cash), (ROUTER, spot_call(s["cashPlusSpot"]))]),
            1,
            [TARGET, claim - spot],
        ),
        "direct": (s["branches"]["direct"], hook, data, 0, [TARGET, claim - strike]),
        "wrapped": (s["branches"]["wrapped"], MULTI, pack([(hook, data)]), 1, [TARGET, claim - strike]),
    }
    with d.fresh_node() as evm:
        for key, (branch, to, call, operation, expected) in all_paths.items():
            item = branch["signed"]
            outer = authenticated(item)
            assert outer["to"].lower() == who.lower() and outer["signer"].lower() == owner.lower()
            digest = recover_signed_call(
                evm, who, owner, branch["auth"], to, call, operation, outer["input"]
            )
            event(item, who, "ExecutionSuccess(bytes32,uint256)", [digest])
            assert legs(item, who) == expected
            if key == "bid":
                continue
            assert branch["after"]["right"] == 0 and branch["after"]["nonce"] == branch["auth"]["nonce"] + 1
            before = s["initial"] if key == "spot" else branch["before"] if key == "cash" else s["before"]
            assert [v - u for u, v in zip(before["wallet"], branch["after"]["wallet"])] == expected
            if key in ("direct", "wrapped", "cash"):
                qty, gross = (0, 0) if key == "cash" else (TARGET, strike)
                assert event(
                    item, hook, "Exercised(uint256,address,uint256,uint256,uint256,uint160)", [1, who]
                ) == [qty, gross, claim, s["historical"]["close"]["slot0"][0]]
            if key in ("direct", "wrapped"):
                assert item["parentHash"] == s["parent"] and branch["auth"]["nonce"] == s["before"]["nonce"]
                assert branch["after"]["permit2"] == branch["after"]["routerAllowance"] == 0
            if key == "direct":
                assert digest == p["safeTransactionHash"]
                tx = p["safeTransaction"]
                assert tx["to"].lower() == hook.lower() and tx["operation"] == 0 and tx["data"] == call
    control = s["ordinaryExit"]
    ordinary = s["ordinary"]
    writer = s["writer"]
    ordinary_tx = authenticated(control["signed"])
    ordinary_delta = delta(control)
    assert ordinary_tx["signer"].lower() == ordinary.lower() and legs(control["signed"], ordinary) == ordinary_delta
    deposits = s["deposits"]
    for tag, addr in (("writer.deposit", writer), ("plain.deposit", ordinary)):
        assert authenticated(deposits[tag])["signer"].lower() == addr.lower()
    assert legs(deposits["writer.deposit"], writer) == legs(deposits["plain.deposit"], ordinary)
    for branch in s["branches"].values():
        w = branch["writer"]
        outer = authenticated(w["signed"])
        assert outer["to"].lower() == hook.lower() and outer["signer"].lower() == writer.lower()
        assert outer["input"] == d.calldata("redeem(uint256)", 1)
        assert legs(w["signed"], writer) == delta(w)
        assert event(w["signed"], hook, "Redeemed(uint256,address,uint256,uint256)", [1, writer]) == delta(
            w
        )
        # On this USDC/WETH pool currency1 is WETH. Remove principal at the signed close.
        receipt = branch["receipt"]
        lower, upper = (f.sqrt_even_tick(tick) for tick in receipt[2:4])
        close = s["historical"]["close"]["slot0"][0]
        assert lower < close < upper
        liquidity = receipt[5]
        weth_principal = liquidity * (close - lower) // d.Q96
        usdc_principal = liquidity * (upper - close) * d.Q96 // (upper * close)
        earned = [ordinary_delta[0] - weth_principal, ordinary_delta[1] - usdc_principal]
        assert earned == receipt[15:17] == [0, 31997]
        diff = [a - b for a, b in zip(delta(w), ordinary_delta)]
        assert diff == [-TARGET, premium + strike - claim]
    mark = Decimal(10**12) * 2**192 / Decimal(s["historical"]["close"]["slot0"][0]) ** 2
    writer_gain = Decimal(diff[0]) * mark / 10**18 + Decimal(diff[1]) / 10**6
    return {
        "directGas": all_paths["direct"][0]["signed"]["gasUsed"],
        "wrappedGas": all_paths["wrapped"][0]["signed"]["gasUsed"],
        "cashPlusSpotGas": all_paths["cash"][0]["signed"]["gasUsed"],
        "ordinarySpotGas": all_paths["spot"][0]["signed"]["gasUsed"],
        "holderSavingBeforeGasUSDC6": spot - strike,
        "fullDaySavingVsSpotUSDC6": spot - strike + claim - premium,
        "writerVsOrdinaryUSDC": format(writer_gain, ".6f"),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mine", type=Path)
    p.add_argument("--verify", type=Path, default=HERE / "receipts.json.gz")
    args = p.parse_args()
    if not args.mine:
        print(json.dumps(verify(raw(args.verify)), indent=2))
        sys.exit(0)
    if args.mine.exists():
        p.error("Choose a new result path")
    day, model, quotes = inputs()
    with f.fork(day["anchors"]["late"]["block"]) as node:
        study = FullOrder(None, "original")
        sample = f.run(
            node,
            day["callTerm"],
            True,
            study=study,
            fund_setup=study.seed,
            safe_funding=FUNDING,
            expected_fork_hash=day["anchors"]["late"]["hash"],
            background_ticks=(197000, 199000),
        )
    results = verify(sample)
    with args.mine.open("xb") as out:
        out.write(gzip.compress(json.dumps(sample, separators=(",", ":")).encode(), mtime=0))
    print(json.dumps(results, indent=2))
