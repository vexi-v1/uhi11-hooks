"""Verify four private last-second bids and LP premium claims against the curator term calculator."""

import argparse
import gzip
import json
import sys
from pathlib import Path

from floor import HERE, cases, plan

OFFER = HERE.parent / "rangecall-new-v3-ranges/first-offer"
sys.path.insert(0, str(OFFER))
from bid import d, f, setup, signed
from safe_order_proof import recover_signed_call, topic


def market(case):
    if case == "nov6Mid":
        return json.loads((OFFER / "market.json").read_text()), (198000, 200000)
    # Feed canonical v4 opening and bid marks into the shared setup's price/tick fields.
    orig = json.loads((HERE.parent / "rangecall-fork/example.json").read_text())

    def point(name):
        s = orig["anchors"][name]
        return {
            "height": s["block"],
            "hash": s["hash"],
            "timestamp": s["timestamp"],
            "v3": {"tick": s["slot0"][1], "sqrt": str(s["slot0"][0])},
        }

    return {
        "mint": dict(zip(("lower", "upper"), orig["lotTicks"])),
        "blockStates": {"mint": point("open"), "bid": point("bid")},
        "auctionStart": 1794704400,
        "expiry": 1794787200,
    }, (200500, 202000)


def mine(case, bps):
    args = cases()[case]
    calc = plan(*args)
    pos = calc["lot"]
    m, bg = market(case)
    # For the comparison, old series permits the original cap; the curator proposal binds the dedicated cap.
    old_cap = 2 * 10**18 if case == "nov15" else pos["writerDeposit"]
    max_base = old_cap if bps == 20 else pos["maxBase"]
    with f.fork(m["blockStates"]["mint"]["height"]) as n:
        h, safe, w, admin, owner, read = setup(
            n,
            m,
            pos["writerShares"],
            pos["writerDeposit"],
            reserve_bps=bps,
            max_base=max_base,
            support_ticks=bg,
        )
        assert read(h, "curator()") == [int(admin, 16)]
        # The real contract checks curator before schedule or watch capacity.
        series = "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)"
        try:
            n.call(w, h, series, *args[:2], args[4], args[5], m["expiry"], bps, max_base)
        except RuntimeError as e:
            assert d.cast("sig", "NotCurator()") in str(e)
        else:
            raise AssertionError("ordinary writer opened a series")

        def holding(who):
            return read(f.USDC, "balanceOf(address)", who)[0]

        before = [holding(safe.address), holding(w)]
        # Read quote and sign bid at identical legal second using a temporary local snapshot.
        t = args[5] - 1
        snap = n.rpc("evm_snapshot")
        n.rpc("evm_setNextBlockTimestamp", t)
        n.rpc("evm_mine")
        ask = read(h, "quote(uint256)", 1)[0]
        assert n.rpc("evm_revert", snap)
        n.timestamp = t - 1
        bidcall = d.calldata("bid(uint256,uint256,address)", 1, args[7], safe.address)
        safe.execute("floor.bid", h, bidcall)
        rc = n.invoke("floor.claim", w, h, "claimPremium(uint256)", 1)
        after = [holding(safe.address), holding(w)]
        assert after == [before[0] - ask, before[1] + ask]

        def tx(label):
            return signed(f, n, label, n.rpc("eth_getTransactionReceipt", n.receipts[label]["hash"]))

        return {
            "hook": h,
            "writer": w,
            "curator": admin,
            "safe": safe.address,
            "owner": owner,
            "maxBase": max_base,
            "before": before,
            "after": after,
            "open": tx("open"),
            "deposit": tx("deposit"),
            "bid": tx("floor.bid"),
            "claim": signed(f, n, "floor.claim", rc),
            "auth": safe.envelopes["floor.bid"],
        }


def verify(case, bps, s):
    a = cases()[case]
    m, _ = market(case)
    r = plan(*a)
    pos = r["lot"]
    term = r["reference20bps"] if bps == 20 else r["recommendation"]
    assert term["reserveBps"] == bps
    ask = term["lastAsk"]
    safe = s["safe"]
    h = s["hook"]
    for k, who in (
        ("open", s["curator"]),
        ("deposit", s["writer"]),
        ("bid", s["owner"]),
        ("claim", s["writer"]),
    ):
        tx = s[k]
        decoded = f.verify_envelope(tx)
        rc = tx["receipt"]
        assert decoded["signer"].lower() == rc["from"].lower() == who.lower()
        assert (
            rc["transactionHash"] == tx["hash"]
            and rc["blockHash"] == tx["blockHash"]
            and tx["status"] == int(rc["status"], 16) == 1
        )
        assert (
            tx["gasUsed"] == int(rc["gasUsed"], 16)
            and decoded["to"].lower() == (safe if k == "bid" else h).lower()
        )
        if k == "open":
            max_base = (
                (2 * 10**18 if case == "nov15" else pos["writerDeposit"]) if bps == 20 else pos["maxBase"]
            )
            assert s["maxBase"] == max_base and decoded["input"] == d.calldata(
                "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)",
                *a[:2],
                a[4],
                a[5],
                m["expiry"],
                bps,
                max_base,
            )
        elif k == "deposit":
            assert decoded["input"] == d.calldata(
                "deposit(uint256,uint128,uint256)", 1, pos["writerShares"], pos["writerDeposit"]
            )
        elif k == "bid":
            assert tx["timestamp"] == a[5] - 1
            with d.fresh_node() as evm:
                recover_signed_call(
                    evm,
                    safe,
                    s["owner"],
                    s["auth"],
                    h,
                    d.calldata("bid(uint256,uint256,address)", 1, a[7], safe),
                    0,
                    decoded["input"],
                )
        else:
            assert decoded["input"] == d.calldata("claimPremium(uint256)", 1)
    transfer = d.cast("keccak", "Transfer(address,address,uint256)")
    for k, from_, to in [("bid", safe, f.MANAGER), ("claim", f.MANAGER, s["writer"])]:
        logs = s[k]["receipt"]["logs"]
        p = [
            int(e["data"], 16)
            for e in logs
            if e["address"].lower() == f.USDC.lower() and e["topics"] == [transfer, topic(from_), topic(to)]
        ]
        assert p == [ask]
    assert [b - a for a, b in zip(s["before"], s["after"])] == [-ask, ask]
    return {
        "case": case,
        "reserve": bps,
        "askAndClaimRawUSDC": ask,
        "bidGas": s["bid"]["gasUsed"],
        "claimGas": s["claim"]["gasUsed"],
    }


# The last legal second is also an observed Ethereum execution block on both selected dates.
# A missing last slot on a different date affects buyer access, not the all-seconds price bound.
HEADERS = {
    "nov6Mid": [
        (26352673, 1793930351, "0x01a99eaa6517c8edb7c5d76f40610409757265b1f88ca460c47685056813015e"),
        (26352677, 1793930399, "0x6736575b2b9e6bb469e1f5bf34d331b36ad317b116d373691f1b6318ccc59160"),
    ],
    "nov15": [
        (26417262, 1794707951, "0x2869c21f334e0bacd461412fdf809637819a96dc857c0ae154e3b9c716ee515a"),
        (26417266, 1794707999, "0xc70b4279fc9d172ab41c1e71310362c603c2ef15875e563ba527febc9cbea4db"),
    ],
}


def check_geometry(refresh):
    for case, a in cases().items():
        other = (-a[1], -a[0], True, *a[3:])
        assert plan(*a) == plan(*other)
        headers = HEADERS["nov6Mid" if case == "nov6Whole" else case]
        assert a[-1] == [row[1] for row in headers] and headers[-1][1] == a[5] - 1
        if refresh:
            for height, timestamp, bh in headers:
                raw = f.archive("eth_getBlockByNumber", hex(height), False)
                assert (int(raw["number"], 16), int(raw["timestamp"], 16), raw["hash"]) == (
                    height,
                    timestamp,
                    bh,
                )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mine", type=Path)
    p.add_argument("--verify", type=Path, default=HERE / "floor-claims.json.gz")
    p.add_argument(
        "--archive", action="store_true", help="refresh pinned Ethereum bid and last-second headers"
    )
    a = p.parse_args()
    check_geometry(a.archive)
    rates = {
        k: [20, plan(*v)["recommendation"]["reserveBps"]] for k, v in cases().items() if k != "nov6Whole"
    }
    if a.mine:
        samples = {k: {str(b): mine(k, b) for b in rs} for k, rs in rates.items()}
        a.mine.write_bytes(gzip.compress(json.dumps(samples, separators=(",", ":")).encode(), mtime=0))
    else:
        samples = json.loads(gzip.decompress(a.verify.read_bytes()))
    print(json.dumps([verify(k, b, samples[k][str(b)]) for k, rs in rates.items() for b in rs], indent=2))
