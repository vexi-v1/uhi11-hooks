"""Quote the identical plain and protected exits into USDC on every original exercise date."""

import argparse
import json
import runpy
import sys
from decimal import Decimal as D
from decimal import getcontext
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
quoted = runpy.run_path(str(BASE / "rangecall-procurement-risk/capture.py"))
F = quoted["F"]
sys.path.insert(0, str(BASE / "floorrange-standing-bid"))
from capture import boundary

getcontext().prec = 75
ETH, USDC, Q96 = 10**18, 10**6, 2**96


def read(p):
    return json.loads(p.read_text(), parse_float=D)


def tokens(growth, liq, dilution):
    return [int(D(k) * liq * dilution / 2**128) for k in growth]


def inputs():
    first = read(BASE / "v4-holdout/results.json")["daily"]
    second = read(BASE / "v4-term-replay/results.json")["daily"]
    observations = read(BASE / "floorrange-standing-bid/observations.json")["daily"]
    prefunding = read(BASE / "floorrange-cash/prefees.json")
    rates = [x["writerRates"] for x in first] + read(BASE / "v4-term-replay/gas-marks.json")["daily"]
    terms = [row["floor"] for row in first] + second
    assert len(terms) == len(observations) == len(prefunding) == 28
    output = {}
    for term, obs, pre, rates0 in zip(terms, observations, prefunding, rates):
        if not term["trigger"]:
            continue
        day = term["day"]
        assert day == obs["day"] == pre["day"] and term["exit"] == pre["exitBlock"]
        lo, hi = (boundary(i) for i in term["range"])
        opening = D(obs["openSqrt"])
        liq = int(
            1000
            * USDC
            / (D(Q96) / opening - D(Q96) / hi + (opening - lo) / Q96 * (D(Q96) / opening) ** 2)
        )
        principal = liq * (hi - lo) // Q96
        strike = 2**288 // hi // hi
        escrow_paid = principal * strike // Q96
        depth = term["active_liquidity_equivalent_usdc"]
        dilution = depth / (depth + 1000)
        fee_rows = {}
        for side, word in enumerate(("Low", "High")):
            prior = tokens(pre["feeGrowth" + word + "X128"], liq, dilution)
            after = tokens(obs["broadFeeGrowthX128"][side], liq, dilution)
            writer = [g * 2650 // 10000 for g in after]
            plain = [a + b for a, b in zip(prior, after)]
            covered = [a - b for a, b in zip(plain, writer)]
            fee_rows[word.lower()] = {"plainFees": plain, "coveredFees": covered, "writerFees": writer}
        output[day] = {
            "height": term["exit"],
            "sqrt": int(obs["exitSqrt"]),
            "range": term["range"],
            "liq": liq,
            "principal": principal,
            "strike": strike,
            "escrow": escrow_paid,
            "fees": fee_rows,
            "gas": rates0["settlement"],
        }
    assert list(output) == ["2026-11-05", "2026-11-14", "2026-11-20"]
    return output


def quantities(row):
    nums = {"principal": row["principal"]}
    for key, fees in row["fees"].items():
        nums["plain." + key] = row["principal"] + fees["plainFees"][1]
        nums["floor." + key] = fees["coveredFees"][1]
    return nums


def venue_marks(sample, sqrt):
    pin = {"blockHash": sample["hash"], "requireCanonical": True}
    pools = read(BASE / "rangecall-fork/v3/quotes.json")["tiers"]
    marks = {"v4-500": str(sqrt)}
    for venue in sorted({quoted["best"](order)[1] for order in sample["orders"].values()}):
        if venue.startswith("v3-"):
            address = pools[venue.split("-")[1]]["address"]
            raw = F.archive("eth_call", {"to": address, "data": F.demo.calldata("slot0()")}, pin)
            marks[venue] = str(F.demo.words(raw)[0])
    return marks


def forfeit_orders(row):
    # Exercise N pays principal from escrow. The hypothetical walk-away returns it to the LP in WETH.
    orders = {}
    for key, fees in row["fees"].items():
        orders["sellReturned." + key] = row["principal"] + fees["coveredFees"][1]
        orders["sellWriterWithDelivery." + key] = row["principal"] + fees["writerFees"][1]
        orders["sellWriterUnfilled." + key] = fees["writerFees"][1]
    return orders


def capture(rows):
    pools = read(BASE / "rangecall-fork/v3/quotes.json")["tiers"]
    addresses = {k: v["address"] for k, v in pools.items()}
    out = {}
    for day, row in rows.items():
        print("Quoting " + day, file=sys.stderr, flush=True)
        states = {}
        for name, height in (("signal", row["height"] - 1), ("exit", row["height"])):
            tag = hex(height)
            block = F.archive("eth_getBlockByNumber", tag, False)
            pin = {"blockHash": block["hash"], "requireCanonical": True}
            sqrt = F.demo.words(
                F.archive(
                    "eth_call",
                    {"to": F.STATE, "data": F.demo.calldata("getSlot0(bytes32)", F.HISTORICAL_POOL_ID)},
                    pin,
                )
            )[0]
            assert sqrt > boundary(row["range"][1])
            if name == "exit":
                assert sqrt == row["sqrt"] and states["signal"]["hash"] == block["parentHash"]
            mark = {
                "block": height,
                "hash": block["hash"],
                "timestamp": int(block["timestamp"], 16),
                "sqrt": str(sqrt),
            }
            nums = quantities(row)
            if name == "exit":
                nums.update(forfeit_orders(row))
            orders = [(key, "quoteExactInputSingle", amt) for key, amt in nums.items()]
            data = quoted["capture"](F.HISTORICAL_RPC, day, mark, orders, addresses, sell_weth=True)
            states[name] = {**data, "sqrt": str(sqrt), "venueSqrt": venue_marks(data, sqrt)}
        out[day] = states
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", type=Path)
    args = parser.parse_args()
    inputs0 = inputs()
    if args.refresh:
        data = capture(inputs0)
        with args.refresh.open("x") as out:
            json.dump(data, out, indent=2)
            out.write("\n")
    else:
        data = read(HERE / "quotes.json")
    for day, row in inputs0.items():
        print(day, row["principal"], row["escrow"], row["fees"])
        for epoch, sample in data[day].items():
            assert sample["block"] == row["height"] - (epoch == "signal") and set(
                sample["orders"]
            ) == set(quantities(row)) | (set(forfeit_orders(row)) if epoch == "exit" else set())
            for key, amount in quantities(row).items():
                order = sample["orders"][key]
                assert order["amount"] == amount and order["method"] == "quoteExactInputSingle"
                print(epoch, key, quoted["best"](order))
