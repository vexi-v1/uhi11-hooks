"""Recover fork signatures, reconcile the two portfolio paths, and calculate adoption thresholds."""

import argparse
import json
import subprocess
import sys
from decimal import Decimal as D
from pathlib import Path

import budget
import early
import spot
from safe_batch import MULTI, ROUTER
from safe_order_proof import multisend, recover_signed_call
from study import HERE, OUT, UNIT, d, f

SHARE = 10**18
SWAP = "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)"
MODIFY = "ModifyLiquidity(bytes32,address,int24,int24,int256,bytes32)"


def verify(sample):
    r = sample["receipts"]
    gas = {key: item["gasUsed"] for key, item in r.items()}
    safe, owner, hook = sample["safe"], sample["owner"], sample["hook"]

    def events(label, address, signature):
        topic = d.cast("keccak", signature)
        return [
            log
            for log in r[label]["receipt"]["logs"]
            if log["topics"][0] == topic and log["address"].lower() == address.lower()
        ]

    def data(label, address, signature):
        (event,) = events(label, address, signature)
        return d.words(event["data"])

    def tokens(label, actor):
        def net(token):
            return sum(
                (
                    int(int(log["topics"][2], 16) == int(actor, 16))
                    - int(int(log["topics"][1], 16) == int(actor, 16))
                )
                * int(log["data"], 16)
                for log in events(label, token, "Transfer(address,address,uint256)")
            )

        return [net(f.WETH), net(f.USDC)]

    safe_calls = {
        "spot.approve": (0, MULTI),
        "safe.approvals": (0, MULTI),
        "early.twin": (1, ROUTER),
        "scale.bid": (1, hook),
        "scale.cover": (2, MULTI),
        "buyerFirst.spot": (1, ROUTER),
        "writerFirst.spot": (1, ROUTER),
    }
    assert set(sample["authorizations"]) == set(safe_calls) and sample["chainId"] == 31337
    txs = {}
    inner = {}
    with d.fresh_node() as evm:
        for label, item in r.items():
            tx = txs[label] = f.verify_envelope(item)
            receipt = item["receipt"]
            assert tx["hash"] == receipt["transactionHash"] and item["blockHash"] == receipt["blockHash"]
            assert int(tx["gasPrice"], 16) == int(receipt["effectiveGasPrice"], 16) == f.GAS_PRICE
            assert (
                item["gasUsed"] == int(receipt["gasUsed"], 16)
                and item["status"] == int(receipt["status"], 16) == 1
            )
            assert (tx.get("to") or "").lower() == (receipt.get("to") or "").lower() and tx[
                "signer"
            ].lower() == receipt["from"].lower()
            if label in safe_calls:
                nonce, dest = safe_calls[label]
                auth = sample["authorizations"][label]
                assert (
                    auth["nonce"] == nonce
                    and tx["to"].lower() == safe.lower()
                    and tx["signer"].lower() == owner.lower()
                )
                body = bytes.fromhex(tx["input"][10:])
                fields = [int.from_bytes(body[i : i + 32], "big") for i in range(0, 320, 32)]
                assert fields[0] == int(dest, 16) and fields[3] == int(dest == MULTI)
                pos = fields[2]
                size = int.from_bytes(body[pos : pos + 32], "big")
                call = "0x" + body[pos + 32 : pos + 32 + size].hex()
                inner[label] = call
                digest = recover_signed_call(evm, safe, owner, auth, dest, call, fields[3], tx["input"])
                assert any(
                    log["topics"][1] == digest
                    for log in events(label, safe, "ExecutionSuccess(bytes32,uint256)")
                )
                if label == "scale.bid":
                    assert call == d.calldata("bid(uint256,uint256,address)", 1, sample["bidCap"], safe)
    assert (
        sample["anchors"]["close"]["hash"] == f.CLOSE_HASH
        and sample["anchors"]["bid"]["block"] == 26_417_262
    )
    opened = data(
        "series.open",
        hook,
        "SeriesOpened(uint256,address,int24,int24,uint40,uint40,uint40,uint16,uint128)",
    )
    assert opened == [
        200840,
        201330,
        sample["epoch"] + 3600,
        sample["epoch"] + 7200,
        sample["epoch"] + 86400,
        sample["seriesReserve"],
        20 * SHARE,
    ]
    assert r["scale.bid"]["timestamp"] == opened[2] + 3551
    assert r["scale.bid"]["parentHash"] == r["early.twin"]["parentHash"] == sample["preBid"]["parent"]
    assert (
        r["buyerFirst.spot"]["parentHash"]
        == r["writerFirst.withdraw"]["parentHash"]
        == sample["controlParent"]
    )
    assert r["buyerFirst.withdraw"]["parentHash"] == r["buyerFirst.spot"]["blockHash"]
    assert r["writerFirst.spot"]["parentHash"] == r["writerFirst.withdraw"]["blockHash"]
    assert r["scale.cover"]["timestamp"] == r["buyerFirst.spot"]["timestamp"]
    assert r["scale.redeem"]["parentHash"] == r["scale.cover"]["blockHash"]
    span = f.sqrt_even_tick(201330) - f.sqrt_even_tick(200840)
    lot = 10 * SHARE * d.Q96 // span
    backing = (lot * span + d.Q96 - 1) // d.Q96
    unit = SHARE * d.Q96 // span
    assert tokens("safe.funding", safe) == [0, 20_000 * UNIT]
    assert data("writer.deposit", hook, "Deposited(uint256,address,uint128,uint256)") == [lot, backing]
    for label, liquidity, ticks in (
        ("seed.hook", 10 * unit, [200000, 202000]),
        ("seed.plain", 10 * unit, [200000, 202000]),
        ("writer.deposit", lot, [200840, 201330]),
        ("plain.deposit", lot, [200840, 201330]),
    ):
        assert data(label, f.MANAGER, MODIFY)[:3] == ticks + [liquidity]
    for name, who in (("writer.deposit", "writer"), ("plain.deposit", "plainLP")):
        assert txs[name]["signer"].lower() == sample[who].lower() and tokens(name, sample[who]) == [
            -backing,
            0,
        ]
    ref = sample["anchors"]
    marker = {}
    for stage in ("bid", "ordinaryClose", "optionClose"):
        vals = [data("path." + stage + "." + pool, f.MANAGER, SWAP) for pool in ("hook", "plain")]
        assert vals[0] == vals[1] and vals[0][2] == ref["bid" if stage == "bid" else "close"]["slot0"][0]
        marker[stage] = [x - 2**256 if x >= 2**255 else x for x in vals[0][:2]]
    assert marker["ordinaryClose"] == marker["optionClose"] == sample["markerDelta"]
    premium, strike, claim = (sample[k] for k in ("premium", "strike", "claim"))
    covered = lot * (ref["close"]["slot0"][0] - f.sqrt_even_tick(200840)) // d.Q96
    assert sample["target"] == OUT["full"] and sample["residual"] == OUT["tail"] == OUT["full"] - covered
    assert data("scale.cover", hook, "Exercised(uint256,address,uint256,uint256,uint256,uint160)") == [
        covered,
        strike,
        claim,
        ref["close"]["slot0"][0],
    ]
    assert data("scale.bid", hook, "Sold(uint256,address,address,uint256,uint256,uint256)")[0] == premium
    assert tokens("scale.bid", safe) == [0, -premium] and premium <= sample["bidCap"]
    assert sample["bidCap"] == (100 if sample["seriesReserve"] == 20 else 250) * UNIT and sample[
        "seriesReserve"
    ] in (20, 134)

    def fill(label, trade, leg, extra):
        route = trade["route"]
        rows = route["inputs"][leg]
        assert set(rows) == {"v3.100", "v3.500", "v3.3000", "v3.10000", "v4.historical", "v4.twin"}
        name = min(rows, key=lambda k: (rows[k], k))
        assert name == route["winner"][leg] == "v3.500"
        amount = rows[name]
        router = early.swap_call(
            safe, OUT[leg], amount, 500, r[label]["timestamp"] + 119, exact_input=False
        )
        if leg == "full":
            assert inner[label] == router
        else:
            exercise = d.calldata(
                "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)",
                1,
                covered,
                covered,
                claim,
                strike,
                "0x",
            )
            assert inner[label] == multisend(
                [{"to": hook, "data": exercise}, {"to": ROUTER, "data": router}]
            )
        pool = sample["census"]["tiers"]["500"]["address"]
        assert data(label, pool, "Swap(address,address,int256,int256,uint160,uint128,int24)")[:2] == [
            amount,
            2**256 - OUT[leg],
        ]
        expected = [OUT["full"], extra - amount]
        assert (
            tokens(label, safe) == expected == [b - a for a, b in zip(trade["before"], trade["after"])]
        )
        return amount

    residual_paid = fill("scale.cover", sample["option"], "tail", claim - strike)
    assert sample["option"]["before"] == [0, 20_000 * UNIT - premium]
    early_twin = sample["earlyTwin"]
    assert tokens("early.twin", safe) == [OUT["full"], -early_twin["cost"]]
    writer = tokens("scale.redeem", sample["writer"])
    assert writer == sample["redemption"]
    fee = json.loads((HERE.parent / "fees/results.json").read_text())["blocks"]
    mark = D(10) ** 12 * (D(d.Q96) / ref["close"]["slot0"][0]) ** 2

    def charge(stage, units, mode):
        if mode == "fixed1":
            return D(units) * mark / 10**9
        row = fee[stage]
        return (
            D(units)
            * (row["baseFeeWei"] + row["effectivePriorityWei"][1])
            * D(row["priceUSDCperWETH"])
            / SHARE
        )

    canonical = json.loads((HERE / "spot.json").read_text())
    bid_cost, _ = spot.report(canonical)["bidDirect"]
    assert bid_cost <= early_twin["cost"]
    ordinary = budget.report(json.loads((HERE / "budget.json").read_text()), budget.PREMIUMS)[
        str(sample["seriesReserve"])
    ]
    assert (
        early_twin["premiumInput"] == premium == ordinary["entryUSDC6"]
        and early_twin["partialWETH"] <= ordinary["entryWETH18"]
    )
    assert sample["deployedBytes"]["RangeCallHook"] <= 24_576
    for contract in ("RangeCallHook", "RangeCallExerciseLens"):
        assert gas["deploy." + contract] == sample["setupGas"]["deploy." + contract]
    summary = {
        "reserve": sample["seriesReserve"],
        "premium": str(D(premium) / UNIT),
        "premiumFreeOutcomeUSDC": str(D(strike - claim + residual_paid) / UNIT),
        "marketMoverSignedDeltas": marker,
    }
    for order in ("buyerFirst", "writerFirst"):
        control = sample["controls"][order]
        full_paid = fill(order + ".spot", control["sale"], "full", 0)
        assert control["sale"]["before"] == [0, 20_000 * UNIT]
        lp = tokens(order + ".withdraw", sample["plainLP"])
        assert lp == control["proceeds"] == [writer[0] + covered, writer[1] - premium - strike + claim]
        route = control["sale"]["route"]
        assert route["twinBudgetRemainder"] >= ordinary["closingUSDC6"]
        grid = {}
        for leg, total in OUT.items():
            twins = {**route["twinSplitQuotes"][leg], str(total): route["inputs"][leg]["v4.twin"]}
            by_qty = {
                qty: {**canonical["late"]["quotesUSDC6"][qty], "v4.twin": price}
                for qty, price in twins.items()
            }
            grid[leg] = spot.best_routes(by_qty, total)
            assert grid[leg]["availablePairAllocations"] == 45
        outputs = {"quarterSplits": grid}
        for mode in ("fixed1", "historicalMedian"):
            buyer_gas = charge("bid", gas["scale.bid"], mode) + charge(
                "close", gas["scale.cover"] - gas[order + ".spot"], mode
            )
            ceiling = D(full_paid - strike + claim - residual_paid) / UNIT - buyer_gas
            floor = (
                (lp[0] - writer[0]) * mark / SHARE
                + D(lp[1] - writer[1] + premium) / UNIT
                + charge("open", gas["writer.deposit"] - gas["plain.deposit"] + gas["series.open"], mode)
                + charge("child", gas["scale.redeem"] - gas[order + ".withdraw"], mode)
            )
            setup = sample["setupGas"]
            incremental_approval = charge("open", gas["safe.approvals"] - gas["spot.approve"], mode)
            hook_and_lens = charge(
                "open", setup["deploy.RangeCallHook"] + setup["deploy.RangeCallExerciseLens"], mode
            )
            actual = D(premium) / UNIT
            stamps = json.loads((HERE / "budget-fills.json").read_text())
            key = str(sample["seriesReserve"])
            entry_gas = stamps[key + ".entry"]["signed"]["gasUsed"]
            close_gas = stamps[key + ".close"]["signed"]["gasUsed"]
            cost = D(premium + strike - claim + residual_paid) / UNIT
            option_gas = charge("bid", gas["scale.bid"], mode) + charge(
                "close", gas["scale.cover"], mode
            )
            partial = (
                D(ordinary["totalUSDC6"]) / UNIT
                + charge("bid", entry_gas, mode)
                + charge("close", close_gas, mode)
            )
            early_gas = json.loads((HERE / "early.json").read_text())["signed"]["gasUsed"]
            full_early = D(bid_cost) / UNIT + charge("bid", early_gas, mode)
            outputs[mode] = {
                k: str(value.quantize(D("0.000001")))
                for k, value in {
                    "buyerVsPartial": partial - cost - option_gas,
                    "buyerVsEarly": full_early - cost - option_gas,
                    "ceiling": ceiling,
                    "floor": floor,
                    "surplus": ceiling - floor,
                    "buyer": ceiling - actual,
                    "writer": actual - floor,
                    "firstUseBuyer": ceiling - actual - incremental_approval,
                    "hookAndLens": hook_and_lens,
                    "firstUseJoint": ceiling - floor - incremental_approval - hook_and_lens,
                }.items()
            }
        measured_floor = D(outputs["fixed1"]["floor"])
        floor_plan = budget.report(json.loads((HERE / "floor.json").read_text()), budget.FLOOR)[
            "sellerFloor"
        ]
        floor_cash = D(floor_plan["entryUSDC6"]) / UNIT
        assert floor_cash == measured_floor
        floor_fills = json.loads((HERE / "floor-fills.json").read_text())
        ordinary_gas = sum(row["signed"]["gasUsed"] for row in floor_fills.values())
        floor_ordinary = D(floor_plan["totalUSDC6"]) / UNIT + charge("close", ordinary_gas, "fixed1")
        # Bound the buyer generously: grant the best observed tail split discount without extra gas.
        active_grid = (
            grid["tail"] if order == "buyerFirst" else summary["buyerFirst"]["quarterSplits"]["tail"]
        )
        tail_discount = max(0, active_grid["direct"][0] - active_grid["grid"][0])
        floor_option = (
            D(strike - claim + residual_paid - tail_discount) / UNIT
            + floor_cash
            + charge("close", gas["scale.bid"] + gas["scale.cover"], "fixed1")
        )
        outputs["sellerFloorBudget"] = {
            "entryUSDC": str(floor_cash),
            "ordinaryGrossUSDC": str(D(floor_plan["totalUSDC6"]) / UNIT),
            "buyerSavingAtFloorWithFreeTailSplit": str(
                (floor_ordinary - floor_option).quantize(D("0.000001"))
            ),
        }
        summary[order] = outputs
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "samples", type=Path, nargs="*", default=[HERE / "original.json", HERE / "repriced.json"]
    )
    parser.add_argument(
        "--mine", type=int, choices=[20, 134], help="mine a fresh single-reserve sample, then verify it"
    )
    parser.add_argument("--output", type=Path, help="destination for the freshly mined sample")
    args = parser.parse_args()
    paths = args.samples
    if args.mine:
        if not args.output or args.output.exists():
            parser.error("--mine requires an unused --output filename")
        subprocess.run(
            [
                sys.executable,
                str(HERE / "study.py"),
                "--reserve",
                str(args.mine),
                "--output",
                str(args.output),
            ],
            check=True,
        )
        paths = [args.output]
    for flags in ([], ["--budget"], ["--floor"]):
        subprocess.run([sys.executable, str(HERE / "early.py"), *flags], check=True)
    for path in paths:
        print(json.dumps(verify(json.loads(path.read_text())), indent=2))
