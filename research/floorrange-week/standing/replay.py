"""Check whether ordinary LP positions could supply each frozen weekly term."""

import argparse
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import os
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parents[1]
F = runpy.run_path(str(RESEARCH / "floorrange-existing-ranges/replay.py"))
C = F["C"]


def track(events, opening, end, required):
    heights = [item[0] for item in events]
    first, last = (bisect_right(heights, at) for at in (opening, end))
    assert first and first <= last and events[first - 1][3] >= required
    sequence = events[first - 1 : last]
    missing = next((e for e in sequence if e[3] < required), None)
    return {
        "minimum": str(min(e[3] for e in sequence)),
        "ending": str(sequence[-1][3]),
        "firstShortfall": None
        if missing is None
        else {
            "block": missing[0],
            "logIndex": missing[1],
            "delta": str(missing[2]),
            "tx": missing[4],
        },
    }


def calculate(chain):
    weeks = json.loads(
        gzip.decompress((HERE.parent / "observations.json.gz").read_bytes())
    )["weeks"]
    previous = C["read"](RESEARCH / "rangecall-existing-ranges/results.json")["history"]
    prior_end, last = previous["lastBlock"], weeks[-1]["close"]["block"]
    assert prior_end + 1 == last
    changes, history = C["pool_history"](chain, last)
    # Both observations cover the same history when expiry adds no liquidity changes.
    assert previous["fullHistorySha256"] == history["fullHistorySha256"]
    state_checks, receipt_checks = {}, {}
    rows = []

    def boundary(anchor, pid, amount):
        state_checks[anchor["hash"], pid] = int(amount)

    for week in weeks:
        opening, funding, end = (week[k] for k in ("opening", "funding", "close"))
        for anchor in (opening, funding, end, week["exit"]):
            assert chain.block(anchor["block"]) == (anchor["timestamp"], anchor["hash"])
        pin = {"blockHash": opening["hash"], "requireCanonical": True}
        call = {"to": C["STATE"], "data": "0xc815641c" + C["POOL"][2:]}
        root, raw_tick, _, fee = C["V4"]["WORDS"](chain.rpc("eth_call", [call, pin]))
        tick = C["signed"](raw_tick)
        assert root == int(week["openSqrt"]) and fee == 500
        assert week["tickRange"] == [tick // 10 * 10 - 840, tick // 10 * 10 + 840]
        options, exact, fixed_count = [], [], 0
        for key, events in changes.items():
            owner, lo, hi, salt = key
            if not (100 <= tick - lo <= 2500 and 100 <= hi - tick <= 2500):
                continue
            cutoff = bisect_right([e[0] for e in events], opening["block"])
            units = events[cutoff - 1][3] if cutoff else 0
            if not units or F["floor_x96"](F["sqrt_tick"](hi)) < 2**32:
                continue
            assert (
                F["sqrt_tick"](lo) < root < F["sqrt_tick"](hi)
                and lo % 10 == hi % 10 == 0
            )
            pid = C["position_id"](*key)
            term = F["term"](root, lo, hi, [(pid, units)], F["floor_x96"](root))
            boundary(opening, pid, units)
            at_reference_ticks = [lo, hi] == week["tickRange"]
            fixed_count += int(at_reference_ticks)
            if at_reference_ticks and units >= int(week["lot"]):
                lot = int(week["lot"])
                exact.append(
                    {
                        "position": pid,
                        "funding": track(
                            events, opening["block"], funding["block"], lot
                        ),
                        "exit": track(
                            events, opening["block"], week["exit"]["block"], lot
                        ),
                        "expiry": track(events, opening["block"], end["block"], lot),
                    }
                )
            if "studyLiquidity" not in term:
                continue
            required = int(term["studyLiquidity"])
            result = {
                "position": pid,
                "owner": owner,
                "ticks": [lo, hi],
                "salt": salt,
                "openingLiquidity": str(units),
                "openingPrincipalUsdcAtoms": term["valueUsdcAtoms"],
                "requiredLiquidity": str(required),
                "escrowUsdcAtoms": term["studyEscrowUsdcAtoms"],
                "funding": track(events, opening["block"], funding["block"], required),
                "expiry": track(events, opening["block"], end["block"], required),
            }
            options.append(result)
        options.sort(key=lambda r: (-r["openingPrincipalUsdcAtoms"], r["position"]))
        if options:
            for k, a in (("funding", funding), ("expiry", end)):
                boundary(a, options[0]["position"], options[0][k]["ending"])
        for opt in options + exact:
            for field in ("funding", "exit", "expiry"):
                miss = opt.get(field, {}).get("firstShortfall")
                if miss:
                    receipt_checks[miss["tx"], miss["logIndex"]] = (
                        miss,
                        opt["position"],
                    )
        rows.append(
            {
                "date": week["date"],
                "opening": opening["block"],
                "funding": funding["block"],
                "exit": week["exit"]["block"],
                "expiry": end["block"],
                "referenceTicks": week["tickRange"],
                "referenceLot": week["lot"],
                "fixedStandingCount": fixed_count,
                "fixedCandidates": exact,
                "nativeCandidates": options,
                "selected": options[0]["position"] if options else None,
            }
        )

    def check_state(item):
        (block_hash, pid), expected = item
        call = {"to": C["STATE"], "data": "0xf0928f29" + C["POOL"][2:] + pid[2:]}
        value = chain.rpc(
            "eth_call", [call, {"blockHash": block_hash, "requireCanonical": True}]
        )
        assert int(value, 16) == expected

    def check_receipt(item):
        (tx, index), (miss, pid) = item
        receipt = chain.rpc("eth_getTransactionReceipt", [tx])
        assert receipt["transactionHash"] == tx and int(receipt["status"], 16) == 1
        assert chain.block(miss["block"])[1] == receipt["blockHash"]
        (event,) = (log for log in receipt["logs"] if int(log["logIndex"], 16) == index)
        assert event["address"].lower() == C["MANAGER"] and event["topics"][:2] == [
            C["MODIFY"],
            C["POOL"],
        ]
        lo, hi, delta, salt = C["V4"]["WORDS"](event["data"])
        assert C["signed"](delta) == int(miss["delta"]) < 0
        assert (
            C["position_id"](
                "0x" + event["topics"][2][-40:],
                C["signed"](lo),
                C["signed"](hi),
                f"0x{salt:064x}",
            )
            == pid
        )

    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(check_state, state_checks.items()))
        list(executor.map(check_receipt, receipt_checks.items()))
    return {
        "pool": C["POOL"],
        "history": history,
        "verifiedStateReads": len(state_checks),
        "verifiedShortfallLogs": len(receipt_checks),
        "weeks": rows,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", required=True, type=Path)
    p.add_argument(
        "--rpc",
        default=os.environ.get(
            "UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"
        ),
    )
    args = p.parse_args()
    print(json.dumps(calculate(C["V4"]["Chain"](args.rpc, args.cache)), indent=2))
