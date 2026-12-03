"""Reprice the exact same native weekly positions at the late Dutch timestamp."""

import argparse
import gzip
import hashlib
import json
import os
from decimal import Decimal
from pathlib import Path
import runpy
from statistics import mean

HERE = Path(__file__).resolve().parent
NATIVE = HERE.parent
WEEK = NATIVE.parents[1]
PRIMARY = NATIVE / "observations.json.gz"
LATE = WEEK / "late/observations.json.gz"
REPORT = runpy.run_path(str(NATIVE / "compare.py"))
HIST = runpy.run_path(str(NATIVE / "capture.py"))


def load(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def inputs():
    return {str(p.relative_to(WEEK)): hashlib.sha256(p.read_bytes()).hexdigest() for p in (PRIMARY, LATE)}


def capture(chain):
    primary = load(PRIMARY)
    market = load(LATE)
    assert market["chainId"] == int(chain.rpc("eth_chainId", []), 16) == 1
    assert market["digests"] == primary["digests"]
    seeds = []
    entries = []
    for source, reference in zip(primary["weeks"], market["records"], strict=True):
        entry = reference["entry"]
        decision = entry["funding"]
        expiry = source["expire"]
        start = expiry - 7 * 86400
        # The frozen time-only late rule previously observed one timely auction block on every date.
        assert entry["date"] == source["date"] and entry["funded"]
        assert entry["parent"]["timestamp"] < start + 119 * 60 <= decision["timestamp"] < start + 120 * 60
        assert (
            source["opening"] == reference["week"]["opening"]
            and source["close"]["hash"] == reference["week"]["close"]["hash"]
        )
        assert chain.block(decision["block"]) == (decision["timestamp"], decision["hash"])
        assert source["shortfall"] is None or source["shortfall"]["block"] > decision["block"]
        here = int(entry["priceX96"])
        assert here == HIST["N"]["floor_x96"](int(entry["sqrt"])) and here >= 1
        # A completed capture has evidence for each of the eight registered funds.
        assert (
            int(reference["week"]["share"])
            == 100000 + 300000 * (decision["timestamp"] - start - 3600) // 3600
        )
        entries.append(
            dict(
                date=source["date"],
                parent=entry["parent"],
                funding=decision,
                entryPriceX96=here,
                meetsNativeFloor=here >= int(source["floorX96"]),
                meetsOpeningPrice=entry["passesOpeningPrice"],
                originalSufficientThroughFunding=True,
            )
        )
        seeds.append(reference["week"])
    measured = HIST["capture"](
        chain,
        {"digests": market["digests"], "weeks": seeds},
        first_exercise_minute=120,
        compare_entries={w["date"]: w for w in primary["weeks"]},
    )
    # Normalize integer pairs returned as Python tuples into the saved archive representation.
    measured = json.loads(json.dumps(measured))
    changes = []
    for prev, nxt in zip(primary["weeks"], measured["weeks"], strict=True):
        for k in (
            "date",
            "opening",
            "openSqrt",
            "floorX96",
            "escrow",
            "lot",
            "openPaid",
            "openingPrincipal",
            "tickRange",
            "position",
            "close",
            "shortfall",
        ):
            assert prev[k] == nxt[k], (prev["date"], k)
        changes.append(
            dict(
                date=nxt["date"],
                replace={k: v for k, v in nxt.items() if k not in prev or v != prev[k]},
                remove=[k for k in prev if k not in nxt],
            )
        )
    return dict(sourceSHA256=inputs(), entries=entries, changes=changes)


def compare(delta):
    primary = load(PRIMARY)
    assert delta["sourceSHA256"] == inputs() and len(delta["changes"]) == len(primary["weeks"]) == 8
    weeks = []
    for old, edit in zip(primary["weeks"], delta["changes"], strict=True):
        assert old["date"] == edit["date"]
        weeks.append({k: v for k, v in old.items() if k not in edit["remove"]} | edit["replace"])
    results = REPORT["compare"](dict(weeks=weeks))
    earlier = load(NATIVE / "results.json.gz")
    unit = load(WEEK / "late/receipt.json.gz")["transaction"]
    assert unit["gasUsed"] == int(unit["receipt"]["gasUsed"], 16) and unit["status"] == 1
    norm = REPORT["W"]["METER"]["guarded_funding"]["gas_used"]
    fee = REPORT["W"]["cost"]
    price_increase = {w["date"]: fee(w["fundGas"], unit["gasUsed"] - norm) for w in weeks}
    for group, g in results["groups"].items():
        for section, part in g.items():
            dates = part["dates"]
            adj = mean(price_increase[d] for d in dates)
            old = earlier["groups"][group][section]
            part["fundingGasSensitivity"] = dict(
                signedUnits=unit["gasUsed"],
                primaryUnits=norm,
                addedUSDCPerOffer=adj,
                atExercise=[
                    part["commonDate"]["exerciseBlock"][s]["writerNet"] - adj for s in ("low", "high")
                ],
                atNext=[part["commonDate"]["nextBlock"][s]["writerNet"] - adj for s in ("low", "high")],
            )
            part["earlierNetAndLPGaps"] = {
                policy: {
                    s: {k: old[policy]["exerciseBlock"][s][k] for k in ("writerNet", "lpMargins")}
                    for s in ("low", "high")
                }
                for policy in ("sameExit", "commonDate")
            }
    results["paired"] = []
    for entry, old, w in zip(delta["entries"], primary["weeks"], weeks, strict=True):
        results["paired"].append(
            dict(
                entry,
                previousShare=old["share"],
                newShare=w["share"],
                previousExercise=old["signal"],
                recoveredBeforeEligibleDecision=w["recoveredBeforeEligibleDecision"],
                newExercise=w["signal"],
                previousExit=old["exit"]["block"],
                newExit=w["exit"]["block"],
                feeIntervals=[r["exact"] is not None for r in w["intervalVerification"]],
                signedFundingCostIncrement=price_increase[w["date"]],
            )
        )
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("capture", "compare"))
    p.add_argument("--cache", type=Path, default=Path.home() / ".cache/uhi-native-week")
    p.add_argument(
        "--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
    )
    args = p.parse_args()
    if args.mode == "capture":
        result = capture(HIST["V"]["Chain"](args.rpc, args.cache))
    else:
        result = compare(load(HERE / "observations.json.gz"))
    print(json.dumps(result, default=lambda x: format(x.quantize(Decimal(".000000001")), "f"), indent=2))
