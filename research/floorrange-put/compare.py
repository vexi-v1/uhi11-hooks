"""Matched $1,000 range plus fully prepaid European put; local inputs, no RPC."""

import argparse
import json
from decimal import Decimal as D, getcontext
from pathlib import Path
from statistics import mean

getcontext().prec = 50
Q96 = 2**96
UNIT = D(10**18)
PRICES = (D(".25"), D(".5"), D("1"))


def read(repo, path):
    return json.loads((repo / path).read_text(), parse_float=D)


def signed_example(repo):
    fixture = read(repo, "demo/floorrange/example-receipt.json")
    tx = fixture["exercise"]
    assert tx["from"].lower() == fixture["coveredWallet"].lower()
    assert tx["to"].lower() == fixture["hook"].lower()
    receipts = {r["transactionHash"]: r for r in fixture["selectedReceipts"]}
    for tx_hash in (tx["hash"], fixture["sameBlockPlainExit"]):
        assert receipts[tx_hash]["status"] == "0x1"
        assert receipts[tx_hash]["blockHash"] == fixture["exitBlockHash"]
    e, p = fixture["coveredExit"], fixture["plainExit"]
    assert (
        e["baseDelivered"] == p["basePrincipal"] and e["quotePrincipal"] == p["quotePrincipal"] == 0
    )
    assert fixture["underwriterBookedAfter"]["baseBought"] == e["baseDelivered"]
    spot = D(".75")  # Common recorded closing price of the signed demo.
    base = D(e["baseDelivered"]) / UNIT
    gross = D(e["quotePaidFromEscrow"]) / UNIT - spot * base
    fee = ((p["baseFees"] - e["baseFees"]) * spot + p["quoteFees"] - e["quoteFees"]) / UNIT

    def wallet_delta(role):
        before, after = (
            fixture[k][role] for k in ["walletsBeforeExitBlock", "walletsAfterExitBlock"]
        )
        return ((after["base"] - before["base"]) * spot + after["quote"] - before["quote"]) / UNIT

    assert wallet_delta("coveredLP") - wallet_delta("plainLP") == gross - fee
    return dict(base=base, gross=gross, writerFee=fee, netLP=gross - fee, tx=tx["hash"])


def days(repo):
    early = [r["floor"] for r in read(repo, "research/v4-holdout/results.json")["daily"]]
    terms = early + read(repo, "research/v4-term-replay/results.json")["daily"]
    cash = read(repo, "research/floorrange-cash/results.json")["daily"]
    marks = read(repo, "research/floorrange-entry/marks.json")["daily"]
    assert len(terms) == len(cash) == len(marks) == 28
    for i, (term, costs) in enumerate(zip(terms, cash)):
        day = term["day"]
        assert costs["day"] == day and costs["exercise"] == term["trigger"]
        strike = D(marks[day]["floorX96"]) * 10**12 / Q96
        size = 1000 * term["escrow_deposit"] / strike
        exit_mark = term["marked_eth_exit"]
        if term["trigger"]:
            assert term["terminal"] == terms[i + 1]["opening"]
            expiry_mark = terms[i + 1]["marked_eth_open"]
        else:
            assert term["terminal"] == term["exit"]
            expiry_mark = exit_mark
        protection = D(costs["low"]["protection"])
        intrinsic_at_exit = size * max(strike - exit_mark, D(0))
        assert abs(intrinsic_at_exit - protection) < D("1e-9")
        european = size * max(strike - expiry_mark, D(0))
        fees = [D(costs[side]["writerFee"]) for side in ("low", "high")]
        break_even = [european - protection + fee for fee in fees]
        yield dict(
            day=day,
            trigger=term["trigger"],
            strike=strike,
            size=size,
            exit=exit_mark,
            expiry=expiry_mark,
            floor=protection,
            european=european,
            fees=fees,
            premium=break_even,
        )


def report(rows):
    for group in (rows[:14], rows[14:], rows):
        print(group[0]["day"], group[-1]["day"])
        for name in ("floor", "european", "size"):
            print(name, f"{mean(row[name] for row in group):.6f}")
        for j, side in enumerate(("low", "high")):
            avg = mean(row["premium"][j] for row in group)
            print(
                side,
                "mean threshold",
                f"{avg:.6f}",
                "win counts, net at preset premiums",
                [
                    (p, sum(row["premium"][j] > p for row in group), f"{avg - p:.6f}")
                    for p in PRICES
                ],
            )
    print("coverage sizes", min(r["size"] for r in rows), max(r["size"] for r in rows))
    for r in rows:
        if r["trigger"] or r["day"] == "2026-12-01" or r["european"] > 0:
            print(
                r["day"],
                *(f"{r[k]:.6f}" for k in ("strike", "size", "exit", "expiry", "floor", "european")),
                f"{r['premium'][0]:.6f}",
                f"{r['premium'][1]:.6f}",
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, nargs="?", default=Path(__file__).resolve().parents[2])
    repo = parser.parse_args().repo
    print(signed_example(repo))
    report(list(days(repo)))
