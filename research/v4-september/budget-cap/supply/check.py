"""Check ordinary v4 LP supply for the two published budget-saving cash payouts."""

import argparse
import gzip
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
SEPT = HERE.parents[1]
RANGES = runpy.run_path(str(SEPT.parent / "rangecall-existing-ranges/replay.py"))
V = RANGES["V4"]
TICK_LIQUIDITY = "0xcaedab54"  # getTickLiquidity(bytes32,int24)
LAST_LOG = 2**32 - 1


def read(path):
    with gzip.open(path, "rt") if path.suffix == ".gz" else path.open() as stream:
        return json.load(stream)


def fixtures():
    study = read(SEPT / "results.json.gz")
    chosen = [
        d
        for d, gaps in study["fundingGapUSDC6"].items()
        if gaps["10"] == gaps["20"] == 0 and min(gaps["wait"], gaps["ordinary25"]) > 0
    ]
    assert chosen == ["2026-09-23", "2026-09-27"]
    holdings = read(SEPT / "writer.json.gz")["days"]
    market = read(SEPT / "market.json.gz")["days"]
    groups = {k: {r["date"]: r for r in g} for k, g in dict(hold=holdings, market=market).items()}
    return chosen, groups, study


def past(seq, height, index=LAST_LOG):
    return next((q[3] for q in reversed(seq) if q[:2] <= (height, index)), 0)


def calldata(tick):
    return TICK_LIQUIDITY + V["POOL"][2:] + f"{tick % 2**256:064x}"


def canonical(chain, height):
    stamp, block_hash = chain.block(height)
    return {"block": height, "hash": block_hash, "timestamp": stamp}


def pin(observation):
    return {"blockHash": observation["hash"], "requireCanonical": True}


def refresh(chain, ledger_chain):
    published = read(SEPT.parent / "rangecall-existing-ranges/results.json")["history"]
    history, source = RANGES["pool_history"](ledger_chain, published["lastBlock"])
    assert source.items() <= published.items() and len(history) == published["distinctCoreKeys"]
    # The existing v4 history scanner first checks the PoolManager state slot before and after initialization.
    slot = RANGES["keccak"](V["POOL"] + f"{6:064x}")
    proof = []
    for h in (source["initBlock"] - 1, source["initBlock"]):
        obs = canonical(chain, h)
        obs["value"] = chain.rpc("eth_getStorageAt", [V["MANAGER"], slot, pin(obs)])
        proof.append(obs)
    chosen, groups, _ = fixtures()
    rows = []
    for date in chosen:
        lot = groups["hold"][date]
        lower, upper = lot["ticks"]
        pair = [seq for (_, lo, hi, _), seq in history.items() if (lo, hi) == (lower, upper)]
        stages = []
        for label, anchor in (("open", lot["opened"]), ("bid", lot["bid"]), ("cap", lot["matched"])):
            height = anchor["block"]
            block = canonical(chain, height)
            assert block["hash"] == anchor["hash"] and block["timestamp"] == anchor["timestamp"]
            balances = {k: past(seq, height) for k, seq in history.items()}
            boundary = []
            for t in (lower, upper):
                data = calldata(t)
                raw = chain.rpc("eth_call", [{"to": V["STATE"], "data": data}, pin(block)])
                gross, net = V["WORDS"](raw)
                computed = [
                    sum(l for (_, lo, hi, _), l in balances.items() if t in (lo, hi)),
                    sum(l * ((t == lo) - (t == hi)) for (_, lo, hi, _), l in balances.items()),
                ]
                assert [gross, RANGES["signed"](net)] == computed
                boundary.append({"calldata": data, "result": raw, "ledgerGrossNet": computed})
            stages.append(
                block
                | dict(
                    stage=label,
                    tickLiquidity=boundary,
                    exactPairAtBlockEnd=sum(past(x, height) for x in pair),
                    exactPairAtStage=sum(
                        past(x, height, anchor.get("logIndex", LAST_LOG)) for x in pair
                    ),
                )
            )
        bid = lot["bid"]
        sizes = []
        for (_, lo, hi, _), seq in history.items():
            l = past(seq, bid["block"])
            if l > 0 and (lo, hi) != (lower, upper) and bid["tick"] >= hi:
                sizes.append(l * (RANGES["sqrt_tick"](hi) - RANGES["sqrt_tick"](lo)) // 2**96)
        rows.append(
            dict(
                date=date,
                ticks=[lower, upper],
                keysEverWithExactPair=len(pair),
                stages=stages,
                otherAllWETHPositionSizesWei=sorted(sizes),
            )
        )
    return dict(
        chainId=1,
        pool=V["POOL"],
        manager=V["MANAGER"],
        stateView=V["STATE"],
        initStorageSlot=slot,
        initStorage=proof,
        history=source,
        distinctCoreKeys=len(history),
        days=rows,
    )


def verify(capture):
    chosen, groups, study = fixtures()
    published = read(SEPT.parent / "rangecall-existing-ranges/results.json")["history"]
    history = published.copy()
    assert capture["distinctCoreKeys"] == history.pop("distinctCoreKeys")
    history.pop("distinctOutstandingAtAnyBid")
    assert capture["history"] == history
    assert (capture["pool"], capture["manager"], capture["stateView"]) == (
        V["POOL"],
        V["MANAGER"],
        V["STATE"],
    )
    assert (
        capture["chainId"] == 1
        and capture["initStorageSlot"]
        == "0x099941226742db5b122b05e5321caf60fb2502b6f2048bc4d45db8403d47f463"
    )
    before, established = capture["initStorage"]
    assert (
        before["block"] + 1 == established["block"] == published["initBlock"]
        and established["hash"] == published["initBlockHash"]
    )
    assert int(before["value"], 16) == 0 and int(established["value"], 16) > 0
    assert [x["date"] for x in capture["days"]] == chosen
    output = []
    for date, example in zip(chosen, capture["days"], strict=True):
        lot, day = (groups[k][date] for k in ("hold", "market"))
        assert lot["outcome"] == "latch" and lot["ticks"] == example["ticks"]
        assert list(s["stage"] for s in example["stages"]) == ["open", "bid", "cap"]
        for stage, expected in zip(
            example["stages"], (lot["opened"], lot["bid"], lot["matched"]), strict=True
        ):
            assert all(stage[k] == expected[k] for k in ("block", "hash", "timestamp"))
            gross = []
            for tick, r in zip(lot["ticks"], stage["tickLiquidity"], strict=True):
                assert r["calldata"] == calldata(tick)
                g, n = V["WORDS"](r["result"])
                assert r["ledgerGrossNet"] == [g, RANGES["signed"](n)] and 0 <= g < 2**128
                gross.append(g)
            assert min(gross) == 0
            assert stage["exactPairAtBlockEnd"] == stage["exactPairAtStage"] == 0
        assert example["keysEverWithExactPair"] == 0
        # In the no-cap sensitivity, retain the public signal and fill marks and the option's original strike.
        below = [
            int(day["anchors"][p]["sqrtPriceX96"]) >= RANGES["sqrt_tick"](lot["ticks"][1])
            for p in ("signal", "late")
        ]
        assert all(below)
        gaps = {}
        for bps in ("10", "20"):
            order = next(r for r in study["reserves"][bps]["days"] if r["date"] == date)
            assert order["contracts"]["accepted"] and order["baseWei"] == 0 and order["claimUSDC6"] > 0
            paid = order["contracts"]["fill"]
            gross = paid + order["costsUSDC6"]["wait"]
            assert (
                gross - order["claimUSDC6"] == order["costsUSDC6"]["bidOnly"] and gross > 2_000_000_000
            )
            gaps[bps] = gross - 2_000_000_000
        output.append(
            dict(
                date=date,
                exactLiquidity=0,
                neededLiquidityInModeledLot=lot["liquidity"],
                otherAllWETHCoreKeyCount=len(example["otherAllWETHPositionSizesWei"]),
                noClaimShortfallUSDC6=gaps,
            )
        )
    return output


def corroborate(url, capture):
    """Read the saved block hashes using a new provider-specific cache for this run."""
    with TemporaryDirectory() as cache:
        chain = V["Chain"](url, Path(cache))
        assert int(chain.rpc("eth_chainId", []), 16) == capture["chainId"]
        for day in capture["days"]:
            for stage in day["stages"]:
                for tick in stage["tickLiquidity"]:
                    call = {"to": capture["stateView"], "data": tick["calldata"]}
                    assert chain.rpc("eth_call", [call, pin(stage)]) == tick["result"]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--capture", type=Path)
    mode.add_argument("--check-state", metavar="ARCHIVE_RPC")
    p.add_argument("--cache", type=Path)
    p.add_argument("--history-cache", type=Path)
    p.add_argument("--rpc", default="https://gateway.tenderly.co/public/mainnet")
    a = p.parse_args()
    if a.capture:
        if a.capture.exists() or not a.cache:
            p.error("supply a new output path and --cache")
        c = V["Chain"](a.rpc, a.cache)
        assert int(c.rpc("eth_chainId", []), 16) == 1
        data = refresh(c, V["Chain"](a.rpc, a.history_cache or a.cache))
        verify(data)
        a.capture.write_text(json.dumps(data, indent=2) + "\n")
    else:
        evidence = read(HERE / "observations.json")
        summary = verify(evidence)
        if a.check_state:
            corroborate(a.check_state, evidence)
        print(json.dumps(summary, indent=2))
