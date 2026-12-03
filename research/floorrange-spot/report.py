"""Reconcile exact all-quote exit wealth and price the measured and proxy gas separately."""

import json
import subprocess
import sys
from decimal import Decimal as D
from statistics import mean

import compare as c


def value(state, side, row, signed=None):
    prices = state["orders"]
    revenue = {}
    for strategy, field in (("plain", "plainFees"), ("floor", "coveredFees")):
        key = strategy + "." + side
        sell, _venue = c.quoted["best"](prices[key])
        assert prices[key]["amount"] == c.quantities(row)[key]
        revenue[strategy] = (
            sell + row["fees"][side][field][0] + (row["escrow"] if strategy == "floor" else 0)
        )
        if signed is not None:
            assert signed[key]["end"] == [0, revenue[strategy]]
    return {k: D(v) / c.USDC for k, v in revenue.items()}


def run():
    subprocess.run([sys.executable, str(c.HERE / "local/exit.py")], check=True, stdout=sys.stderr)
    rows = c.inputs()
    quotes = c.read(c.HERE / "quotes.json")
    receipts = c.read(c.HERE / "local/receipts.json")
    old = c.read(c.BASE / "floorrange-cash/results.json")["daily"]
    terms = json.loads(
        subprocess.check_output([sys.executable, str(c.BASE / "floorrange-entry/replay.py"), "--json"]),
        parse_float=D,
    )["daily"]
    local = c.read(c.BASE.parent / "demo/floorrange/example-receipt.json")
    matched = {tx["transactionHash"]: int(tx["gasUsed"], 16) for tx in local["selectedReceipts"]}
    exercise, plain = matched[local["exercise"]["hash"]], matched[local["sameBlockPlainExit"]]
    report = {}
    for day, row in rows.items():
        states = quotes[day]
        signed = receipts[day]["paths"]
        before, after = (states[key] for key in ("signal", "exit"))
        assert before["block"] + 1 == after["block"] == row["height"]
        assert before["timestamp"] % 60 == 59 and after["timestamp"] - before["timestamp"] == 12
        for sample in states.values():
            assert int(sample["sqrt"]) > c.boundary(row["range"][1])
        assert int(after["sqrt"]) == row["sqrt"]

        result = {}
        for side in ("low", "high"):
            pnl = value(after, side, row, signed)
            opening = value(before, side, row)
            uk, fk = signed["plain." + side], signed["floor." + side]
            a, b = uk["transactions"]
            (cash_sale,) = fk["transactions"]
            mark = D(10) ** 12 * (D(c.Q96) / row["sqrt"]) ** 2
            hist = (
                (row["gas"]["base_wei"] + row["gas"]["median_tip_wei"]) * row["gas"]["eth_usdc"] / c.ETH
            )
            delta = pnl["floor"] - pnl["plain"]
            incremental = exercise - plain + cash_sale["gasUsed"] - b["gasUsed"]
            floor_gas = exercise + cash_sale["gasUsed"]
            ordinary_gas = plain + b["gasUsed"]
            same = row["fees"][side]
            writer_fees_mark = (
                D(same["writerFees"][0]) / c.USDC + D(same["writerFees"][1]) * mark / c.ETH
            )
            principal, venue = c.quoted["best"](after["orders"]["principal"])
            pool_mark = D(10) ** 12 * (D(c.Q96) / D(after["venueSqrt"][venue])) ** 2
            fraction = D(int(venue.split("-")[1])) / 10**6
            ideal = D(row["principal"]) * pool_mark / c.ETH
            q = after["orders"]
            principal_pivot = principal - row["escrow"]
            pivot = {}
            for label, qty in c.forfeit_orders(row).items():
                assert q[label]["amount"] == qty and q[label]["method"] == "quoteExactInputSingle"
                pivot[label] = c.quoted["best"](q[label])
            gross_lp = (
                pivot["sellReturned." + side][0]
                - row["escrow"]
                - c.quoted["best"](q["floor." + side])[0]
            ) / D(c.USDC)
            writer_lost = (
                pivot["sellWriterWithDelivery." + side][0]
                - pivot["sellWriterUnfilled." + side][0]
                - row["escrow"]
            ) / D(c.USDC)
            # Both portfolios send the same raw WETH to the same direct pool if both parties cash out.
            assert all(
                pivot[key + "." + side][1] == venue
                for key in ("sellReturned", "sellWriterWithDelivery", "sellWriterUnfilled")
            )
            assert c.quoted["best"](q["floor." + side])[1] == venue
            assert c.forfeit_orders(row)["sellWriterWithDelivery." + side] + c.quantities(row)[
                "floor." + side
            ] == (
                c.forfeit_orders(row)["sellWriterUnfilled." + side]
                + c.forfeit_orders(row)["sellReturned." + side]
            )
            result[side] = {
                "forfeitLP": gross_lp,
                "forfeitWriterLost": writer_lost,
                "principalExternalLessEscrow": D(principal_pivot) / c.USDC,
                "forfeitStandaloneSum": gross_lp - writer_lost,
                "floor": pnl["floor"],
                "plain": pnl["plain"],
                "beforeGas": delta,
                "net1": delta - incremental * mark / 10**9,
                "netMedian": delta - incremental * hist,
                "parentBeforeGas": opening["floor"] - opening["plain"],
                "writerFeesMarked": writer_fees_mark,
                "principalOnly": D(principal) / c.USDC,
                "poolMidpoint": pool_mark,
                "actualAverage": D(principal) / c.USDC * c.ETH / row["principal"],
                "midLessSale": ideal - D(principal) / c.USDC,
                "swapFeeAtMid": ideal * fraction,
                "residualImpact": ideal * (1 - fraction) - D(principal) / c.USDC,
                "ordinaryForkGas": a["gasUsed"] + b["gasUsed"],
                "ordinaryMatchedGasProxy": ordinary_gas,
                "floorGasProxy": floor_gas,
                "ordinaryGasUSDC": ordinary_gas * hist,
                "floorGasUSDC": floor_gas * hist,
                "signedOrdinaryHash": b["hash"],
                "withdrawalHash": a["hash"],
            }
        report[day] = result
    print(json.dumps(report, indent=2, default=str))
    for side in ("low", "high"):
        picked = [r[side] for r in report.values()]
        outside = sum(D(r[side]["writerFee"]) for r in old if not r["exercise"])
        total = sum(D(r[side]["writerFee"]) for r in old)
        print(
            side,
            "three-event equal-weight means",
            {
                field: str(mean(p[field] for p in picked).quantize(D(".000001")))
                for field in ("beforeGas", "net1", "netMedian", "parentBeforeGas")
            },
        )
        print(
            side,
            "28 fees",
            total,
            "25 expiry fees",
            outside,
            "28-term marked hybrid before gas",
            (sum(p["beforeGas"] for p in picked) - outside) / 28,
            "after measured-proxy exit gas on 3 days only",
            (sum(p["netMedian"] for p in picked) - outside) / 28,
        )
    print(
        "Writer's 28 term gas (once-per-fortnight approvals) and carry",
        sum(r["fundAndCloseGasUSDC"] + r["standingApprovalUSDC"] for r in terms),
        sum(r["carryUSDC"] for r in terms),
    )
    print("matched synthetic exit units", exercise, plain)


if __name__ == "__main__":
    run()
