"""Check unhooked v4 liquidity modifications against the original two RangeCall sale-to-close schedules."""

import argparse
import json
import runpy
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path


def integer(word, bits=256):
    number = int(word, 16)
    return number - (1 << bits) if number >= 1 << (bits - 1) else number


def key(event):
    return (event["sender"], event["lower"], event["upper"], event["salt"])


def label_key(event):
    return ":".join(str(x) for x in key(event))


def replay(args):
    studies = args.repo / "research"
    model = runpy.run_path(str(studies / "v4-term-replay/replay.py"))

    def read(path):
        return json.loads(path.read_text())

    default_cache = args.cache
    secondary = args.holdout_cache or args.cache

    class Local(model["Chain"]):
        def rpc(self, method, params):
            filename = (
                sha256(
                    json.dumps([method, params], sort_keys=True).encode()
                ).hexdigest()
                + ".json"
            )
            for directory in (self.cache, default_cache, secondary):
                path = directory / filename
                if path.exists():
                    return read(path)
            if not args.rpc:
                raise ValueError(
                    f"{method} input missing locally. Supply original archives or --rpc."
                )
            return super().rpc(method, params)

    early = read(studies / "v4-holdout/results.json")
    late = read(studies / "rangecall-v4/results.json")
    floor = read(studies / "v4-term-replay/results.json")
    assert late["eventDigest"] == floor["event_digest"]
    cohorts = [
        (
            "early",
            [r["floor"] for r in early["daily"]],
            {m: [r["call"][m] for r in early["daily"]] for m in ("90", "119")},
            early["eventDigest"],
            secondary,
        ),
        ("late", floor["daily"], late["policies"], late["eventDigest"], default_cache),
    ]
    result = {"windows": {}, "archive": {}}
    all_scheduled = defaultdict(list)
    for name, floors, schedules, expected, cache in cohorts:
        c = Local(args.rpc, cache)
        first, end = floors[0]["opening"], floors[-1]["terminal"]
        raw = []
        for start in range(first + 1, end + 1, 1000):
            raw += c.events((start, min(start + 999, end)))
        raw.sort(
            key=lambda log: (int(log["blockNumber"], 16), int(log["logIndex"], 16))
        )
        published, full = sha256(), sha256()
        ids = set()
        swaps = []
        events = []
        for log in raw:
            height, index = int(log["blockNumber"], 16), int(log["logIndex"], 16)
            cid = (height, index)
            assert (
                cid not in ids
                and not log["removed"]
                and log["address"].lower() == model["MANAGER"]
                and log["topics"][1] == model["POOL"]
            )
            ids.add(cid)
            topic = log["topics"][0]
            data = log["data"]
            words = [data[i : i + 64] for i in range(2, len(data), 64)]
            published.update(
                f"{height} {log['blockHash']} {log['logIndex']} {topic} {data}\n".encode()
            )
            full.update(
                (
                    json.dumps(
                        [
                            height,
                            log["blockHash"],
                            index,
                            log["transactionHash"],
                            log["topics"],
                            data,
                        ],
                        separators=(",", ":"),
                    )
                    + "\n"
                ).encode()
            )
            if topic == model["SWAP"]:
                swaps.append((height, index, integer(words[4])))
            if topic != model["MODIFY"]:
                continue
            assert len(log["topics"]) == 3 and len(words) == 4
            lo, hi, delta = (integer(words[i]) for i in range(3))
            assert lo < hi and lo % 10 == hi % 10 == 0
            events.append(
                {
                    "height": height,
                    "logIndex": index,
                    "tx": log["transactionHash"],
                    "blockHash": log["blockHash"],
                    "sender": "0x" + log["topics"][2][-40:].lower(),
                    "lower": lo,
                    "upper": hi,
                    "delta": delta,
                    "salt": "0x" + words[3],
                    "kind": "removed"
                    if delta < 0
                    else "added"
                    if delta > 0
                    else "zero",
                }
            )
        assert published.hexdigest() == expected
        result["archive"][name] = {
            "allModifications": dict(Counter(e["kind"] for e in events)),
            "orderedPoolEventDigest": expected,
            "fullContextDigest": full.hexdigest(),
            "poolId": model["POOL"],
            "fromBlock": first + 1,
            "throughBlock": end,
        }
        for policy, rows in schedules.items():
            assert len(rows) == 14
            terms = []
            for r in rows:
                if "buyerNetBp" not in r:
                    terms.append({"date": r["date"], "sold": False, "events": []})
                    continue
                o, b, z = r["openingBlock"], r["bidBlock"], r["closeBlock"]
                lo, hi = r["far"], r["near"]
                assert hi - lo == 490
                opening_tick = c.view("0xc815641c", o)[1]
                bid_tick = c.view("0xc815641c", b)[1]
                min_to_sale = min(
                    [opening_tick] + [t for h, _, t in swaps if o < h <= b]
                )
                assert min_to_sale >= hi and bid_tick - hi >= 50
                zindex = 2**64
                if r["outcome"] == "latch":
                    cap = next((h, i) for h, i, t in swaps if h > b and t < lo)
                    assert cap[0] == z
                    zindex = cap[1]
                matches = []
                additions = Counter()
                for e in events:
                    if not b < e["height"] or (e["height"], e["logIndex"]) > (
                        z,
                        zindex,
                    ):
                        continue
                    evt = dict(e)
                    k = key(e)
                    upper, lower = e["upper"], e["lower"]
                    evt["exactRange"] = (lower, upper) == (lo, hi)
                    evt["oneSpacingOrCloser"] = (
                        max(abs(lower - lo), abs(upper - hi)) <= 10
                    )
                    evt["endpointDistanceTicks"] = max(abs(lower - lo), abs(upper - hi))
                    evt["overlap"] = max(lower, lo) < min(upper, hi)
                    evt["containsReference"] = lower <= lo and upper >= hi
                    evt["sellerShape"] = min_to_sale >= upper and bid_tick - upper >= 50
                    evt["sellerShapeAndSameWidth"] = (
                        evt["sellerShape"] and upper - lower == hi - lo
                    )
                    evt["rangeCallPriceAndWidthRules"] = (
                        evt["sellerShape"]
                        and opening_tick - upper >= 100
                        and 480 <= upper - lower <= 960
                    )
                    # Even if every addition since the sale remained in the position,
                    # a debit exceeding their total must include pre-sale units.
                    delta = e["delta"]
                    evt["preSaleUnitsRequiredByThisEvent"] = max(
                        0, -delta - additions[k]
                    )
                    additions[k] += max(0, delta)
                    matches.append(evt)
                terms.append(
                    {
                        "date": r["date"],
                        "sold": True,
                        "outcome": r["outcome"],
                        "open": o,
                        "bid": b,
                        "close": z,
                        "capLogIndex": zindex if r["outcome"] == "latch" else None,
                        "far": lo,
                        "near": hi,
                        "minObservedTickUntilSale": min_to_sale,
                        "bidTick": bid_tick,
                        "modificationsAtBidBoundary": sum(
                            e["height"] == b for e in events
                        ),
                        "modificationsAtCloseBoundary": sum(
                            e["height"] == z for e in events
                        ),
                        "events": matches,
                    }
                )
            result["windows"].setdefault(name, {})[policy] = analyze(terms)
            all_scheduled[policy] += terms
    result["all"] = {k: analyze(v) for k, v in all_scheduled.items()}
    first, second = (result["all"][m]["events"] for m in ("90", "119"))
    result["sameEventsBothSchedules"] = [(e["tx"], e["logIndex"]) for e in first] == [
        (e["tx"], e["logIndex"]) for e in second
    ]
    return result


def analyze(terms):
    events = [{**e, "day": t["date"]} for t in terms for e in t["events"]]
    neg = [e for e in events if e["delta"] < 0]
    days_by_key = defaultdict(set)
    for e in neg:
        days_by_key[label_key(e)].add(e["day"])
    transaction_keys = defaultdict(list)
    for e in events:
        transaction_keys[e["tx"]].append(e)
    paired = set()
    for e in neg:
        for z in transaction_keys[e["tx"]]:
            if (
                z["delta"] > 0
                and z["sender"] == e["sender"]
                and (e["lower"], e["upper"]) != (z["lower"], z["upper"])
            ):
                paired.add(e["tx"])
    return {
        "offered": len(terms),
        "filled": sum(t["sold"] for t in terms),
        "logCounts": dict(Counter(e["kind"] for e in events)),
        "datesWithRemoval": sorted({e["day"] for e in neg}),
        "distinctTransactionsWithRemoval": len({e["tx"] for e in neg}),
        "distinctModifiedPositions": len({key(e) for e in events}),
        "distinctRemovedPositions": len(days_by_key),
        "distinctRemovedRanges": len({(e["lower"], e["upper"]) for e in neg}),
        "removedPositionAcrossDates": {
            k: sorted(ds) for k, ds in days_by_key.items() if len(ds) > 1
        },
        "allModifiedSenders": dict(Counter(e["sender"] for e in events)),
        "removalSenders": dict(Counter(e["sender"] for e in neg)),
        "sameTransactionRemovalAndOtherRangeAdditionSameCaller": sorted(paired),
        "salesWithBoundaryModification": sum(
            t.get("modificationsAtBidBoundary", 0) > 0
            or t.get("modificationsAtCloseBoundary", 0) > 0
            for t in terms
        ),
        "removalsRequiringSomePreSaleUnits": sum(
            e["preSaleUnitsRequiredByThisEvent"] > 0 for e in neg
        ),
        "rangeScreens": {
            flag: dict(Counter(e["kind"] for e in events if e[flag]))
            for flag in (
                "exactRange",
                "oneSpacingOrCloser",
                "sellerShape",
                "sellerShapeAndSameWidth",
                "rangeCallPriceAndWidthRules",
                "overlap",
                "containsReference",
            )
        },
        "sellerShapeRemovalDays": len({e["day"] for e in neg if e["sellerShape"]}),
        "sellerShapeRemovedKeys": len({key(e) for e in neg if e["sellerShape"]}),
        "closestRemovalMaxEndpointGapTicks": min(
            (e["endpointDistanceTicks"] for e in neg), default=None
        ),
        "terms": [{k: v for k, v in t.items() if k != "events"} for t in terms],
        "events": events,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    p.add_argument(
        "--cache", type=Path, default=Path.home() / ".cache/uhi11-v4-term-replay"
    )
    p.add_argument("--holdout-cache", type=Path)
    p.add_argument("--rpc")
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    r = replay(a)
    if a.json:
        all_events = {}
        for group in r["all"].values():
            for e in group["events"]:
                all_events[(e["tx"], e["logIndex"])] = {
                    k: v
                    for k, v in e.items()
                    if k
                    not in (
                        "sellerShape",
                        "sellerShapeAndSameWidth",
                        "rangeCallPriceAndWidthRules",
                        "preSaleUnitsRequiredByThisEvent",
                    )
                }
        compact = {
            "archive": r["archive"],
            "sameEventsBothSchedules": r["sameEventsBothSchedules"],
            "uniqueEvents": list(all_events.values()),
            "windows": {},
            "all": {},
        }
        for label, group in r["windows"].items():
            compact["windows"][label] = {
                m: {k: v for k, v in stats.items() if k != "events"}
                for m, stats in group.items()
            }
        for schedule, group in r["all"].items():
            compact["all"][schedule] = {
                k: v for k, v in group.items() if k not in ("events", "terms")
            }
            compact["all"][schedule]["oneSidedSellerShapeRemovalLogIds"] = [
                f"{e['height']}:{e['logIndex']}"
                for e in group["events"]
                if e["kind"] == "removed" and e["sellerShape"]
            ]
            compact["all"][schedule]["requiresPreSaleLiquidityRemovalLogIds"] = [
                f"{e['height']}:{e['logIndex']}"
                for e in group["events"]
                if e["kind"] == "removed" and e["preSaleUnitsRequiredByThisEvent"] > 0
            ]
        print(json.dumps(compact, indent=2))
        return
    for m in ("119", "90"):
        for label, group in [
            ("early", r["windows"]["early"][m]),
            ("late", r["windows"]["late"][m]),
            ("all", r["all"][m]),
        ]:
            print(
                m,
                label,
                "negative / zero / positive",
                *[group["logCounts"].get(k, 0) for k in ("removed", "zero", "added")],
                "removal days",
                len(group["datesWithRemoval"]),
                "removed positions",
                group["distinctRemovedPositions"],
                "range matches",
                group["rangeScreens"],
            )
    print(
        "Same underlying modifications at both sale times:",
        r["sameEventsBothSchedules"],
    )


if __name__ == "__main__":
    main()
