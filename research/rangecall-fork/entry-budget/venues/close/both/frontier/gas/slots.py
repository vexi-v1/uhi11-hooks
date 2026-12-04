"""Inspect the first term's mandatory storage writes on a private official PoolManager fork."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path
import subprocess

from deposit import BOTH, FORK, Q, d, env, f

HERE = Path(__file__).resolve().parent
ROOT = FORK.parents[1]
BID_FIELDS = (
    "series.notionalQuote",
    "series.premium",
    "series.unpaidQuote",
    "holderOf",
    "records.cumNotionalQuote",
    "records.cumPremium",
)
CLOSE_FIELDS = (
    "series.claimFunded",
    "series.baseBought",
    "series.strikePaid",
    "series.lpQuote",
    "series.feeQuote",
    "series.closeSqrtPriceX96",
    "records.cumClaimFunded",
    "records.cumBaseBought",
    "records.cumStrikePaid",
)


def layout():
    out = json.loads(
        subprocess.check_output(
            [
                "forge",
                "inspect",
                "--offline",
                "--json",
                "src/rangecall/RangeCallHook.sol:RangeCallHook",
                "storageLayout",
            ],
            cwd=ROOT,
            text=True,
        )
    )
    slots = {}
    for config in out["storage"]:
        name = config["label"]
        if name not in ("series", "records", "holderOf"):
            continue
        base = int(config["slot"])
        if name == "holderOf":
            slots[name] = [base, 0, 0]
            continue
        members = out["types"][out["types"][config["type"]]["value"]]["members"]
        for entry in members:
            key = name + "." + entry["label"]
            if key in (*BID_FIELDS, *CLOSE_FIELDS):
                slots[key] = [base, int(entry["slot"]), entry["offset"]]
    assert set(slots) == set(BID_FIELDS + CLOSE_FIELDS)
    return slots


def keys(curator, schema):
    def mapping(key, base):
        return int(d.cast("keccak", f"0x{key:064x}{base:064x}"), 16)

    result = {}
    for name, (base, offset, _) in schema.items():
        key = int(curator, 16) if name.startswith("records.") else 1
        result[name] = f"0x{mapping(key, base) + offset:064x}"
    assert len(set(result.values())) == len(result)
    return result


def mine():
    schema = layout()

    class Writes(env["v3"].VenueStudy):
        def compare(
            self, safe, hook, lens, plain, wallet, quote, close_twins, withdraw, writer, lp, anchors, epoch
        ):
            n = safe.n
            curator = n.actors[0]
            storage = keys(curator, schema)

            def observe(names):
                return {
                    key: int(n.rpc("eth_getStorageAt", hook, storage[key], "latest"), 16) for key in names
                }

            def signed(label, code, names):
                parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
                before = observe(names)
                safe.execute(label, hook, code)
                tx = n.receipts[label]
                tree = n.rpc("debug_traceTransaction", tx["hash"], {"tracer": "callTracer"})

                def walk(node):
                    yield node
                    for child in node.get("calls", []):
                        yield from walk(child)

                (frame,) = [
                    x
                    for x in walk(tree)
                    if x.get("to", "").lower() == hook.lower() and x.get("input") == code
                ]
                assert not frame.get("error") and frame["from"].lower() == safe.address.lower()
                after = observe(names)
                changes = {key: [before[key], after[key]] for key in names if before[key] != after[key]}
                return dict(
                    tx=tx,
                    auth=safe.envelopes[label],
                    parent=parent,
                    before=before,
                    after=after,
                    changedWords=changes,
                    hookCall={k: frame[k] for k in ("to", "from", "input", "output")},
                )

            bid = signed(
                "slot.bid",
                d.calldata("bid(uint256,uint256,address)", 1, 25 * 10**6, safe.address),
                BID_FIELDS,
            )
            close_twins("slot.close")
            parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
            time = n.timestamp
            inv = Q["lot"]["inventory"]
            cases = {}
            for qty in (0, 1, inv // 2, inv - 1, inv):
                snap = n.rpc("evm_snapshot")
                assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent
                bought, claim, strike = d.words(
                    n.call(safe.address, lens, env["LENS"], hook, 1, qty, qty, 0, "0x")
                )[:3]
                assert bought == qty
                code = d.calldata(env["EX"], 1, qty, qty, claim, strike, "0x")
                cases[str(qty)] = dict(
                    signed("slot.exercise", code, CLOSE_FIELDS), claim=claim, strike=strike
                )
                assert n.rpc("evm_revert", snap)
                n.timestamp = time
            return dict(
                schema=schema,
                mappingKeys=storage,
                hook=hook,
                curator=curator,
                safe=safe.address,
                owner=safe.owner,
                anchor=anchors["close"],
                bid=bid,
                closes=cases,
            )

    days = json.loads((FORK.parent / "v4-holdout/results.json").read_text())["daily"]
    base = next(r["call"]["119"] for r in days if r["call"]["119"]["date"] == "2026-11-15")
    study = Writes(None, "original")
    with f.fork(base["closeBlock"]) as fork:
        return f.run(fork, base, safe_batch=True, study=study, fund_setup=study.seed)


def verify(sample):
    from safe_order_proof import recover_signed_call

    assert sample["anchor"]["hash"] == f.CLOSE_HASH
    # Pinned to solc 0.8.26's layout for the inspected fields; the replay regenerates it.
    layout_bytes = json.dumps(sample["schema"], sort_keys=True, separators=(",", ":")).encode()
    assert (
        hashlib.sha256(layout_bytes).hexdigest()
        == "868bdb0d5a25bd189eff5a1f61f62378960592ef399be7f876e0b3c85fdc4fc0"
    )
    assert sample["mappingKeys"] == keys(sample["curator"], sample["schema"])
    assert set(sample["schema"]) == set(BID_FIELDS + CLOSE_FIELDS)
    inv = Q["lot"]["inventory"]
    assert set(map(int, sample["closes"])) == {0, 1, inv // 2, inv - 1, inv}
    with d.fresh_node() as vm:

        def check(rec, data, family, positive):
            tx = rec["tx"]
            rc = tx["receipt"]
            outer = f.verify_envelope(tx)
            assert (
                rc["status"] == "0x1"
                and rc["transactionHash"] == tx["hash"]
                and int(rc["gasUsed"], 16) == tx["gasUsed"]
            )
            assert tx["parentHash"] == rec["parent"] and outer["to"].lower() == sample["safe"].lower()
            assert outer["signer"].lower() == sample["owner"].lower() and rc["blockHash"] == tx["blockHash"]
            recover_signed_call(
                vm, sample["safe"], sample["owner"], rec["auth"], sample["hook"], data, 0, outer["input"]
            )
            assert (
                rec["hookCall"]["to"].lower() == sample["hook"].lower()
                and rec["hookCall"]["from"].lower() == sample["safe"].lower()
            )
            assert rec["hookCall"]["input"] == data
            assert rec["before"] == dict.fromkeys(family, 0)
            assert all(
                rec["changedWords"][k] == [0, rec["after"][k]] and rec["after"][k] > 0 for k in positive
            )
            assert all(
                rec["after"][k] == 0 and k not in rec["changedWords"] for k in set(family) - set(positive)
            )

        bid = sample["bid"]
        check(
            bid,
            d.calldata("bid(uint256,uint256,address)", 1, 25 * 10**6, sample["safe"]),
            BID_FIELDS,
            BID_FIELDS,
        )
        assert (
            bid["after"]["holderOf"] == int(sample["safe"], 16) and bid["after"]["series.premium"] == 3760085
        )
        for key, r in sample["closes"].items():
            q = int(key)
            check(
                r,
                d.calldata(env["EX"], 1, q, q, r["claim"], r["strike"], "0x"),
                CLOSE_FIELDS,
                CLOSE_FIELDS
                if q
                else [
                    "series.claimFunded",
                    "series.lpQuote",
                    "series.feeQuote",
                    "series.closeSqrtPriceX96",
                    "records.cumClaimFunded",
                ],
            )
            assert r["claim"] == Q["lot"]["cashClaim"] and r["after"]["series.baseBought"] == q
            assert r["after"]["series.strikePaid"] == r["strike"] and r["after"]["records.cumBaseBought"] == q
            assert (r["after"]["series.feeQuote"] >> 128) == Q["lot"]["accruedFees"][1] > 0
    print("Verified six new bid words and nine new exercise words for each positive delivery.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file", type=Path)
    ap.add_argument("--mine", action="store_true")
    a = ap.parse_args()
    if a.mine:
        if a.file.exists():
            ap.error("Choose a new receipt path")
        s = mine()
        verify(s)
        a.file.write_bytes(gzip.compress(json.dumps(s, separators=(",", ":")).encode(), mtime=0))
    else:
        verify(json.loads(gzip.decompress(a.file.read_bytes())))
