"""Mine or independently verify the preselected 10-bp Safe purchase and writer claim."""

import argparse
from fractions import Fraction
import gzip
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
HOLD = HERE.parents[1]
sys.path.insert(0, str(HOLD))
existing = runpy.run_path(str(HOLD / "signed.py"))
f, d, v3 = (existing[k] for k in ("f", "d", "v3"))
topic, recover = existing["topic"], existing["recover_signed_call"]
from safe_order_proof import event

BID = existing["BID"]
OPEN = "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)"
DATE = "2026-10-13"


def day_and_offer():
    day = next(x for x in existing["days"]() if x["date"] == DATE)
    offers = existing["read"](HERE / "results.json.gz")["10"]["offers"]
    return day, next(x["offer"] for x in offers if x["date"] == DATE)


class Minimum(v3.VenueStudy):
    def __init__(self, offer):
        super().__init__(None, "original")
        self.reserve_bps = 10
        self.offer = offer

    def compare(
        self, safe, hook, lens, plain, wallet, quote, close_twins, withdraw, writer, lp, anchors, epoch
    ):
        n, who = safe.n, safe.address

        def state():
            return dict(
                buyer=wallet(who),
                writer=wallet(writer),
                shares=safe.read(hook, "sharesOf(uint256,address)", 1, writer),
                right=safe.read(hook, "balanceOf(address,uint256)", who, 1)[0],
                nonce=safe.nonce(),
            )

        quote = safe.read(hook, "quote(uint256)", 1)[0]
        assert quote == self.offer["displayedAskUSDC6"] and quote <= self.limit
        parent = n.rpc("eth_getBlockByNumber", "latest", False)
        before = state()
        safe.execute("minimum.bid", hook, d.calldata(BID, 1, quote, who))
        middle = state()
        entitlement = d.words(n.call(writer, hook, "claimPremium(uint256)", 1))[0]
        assert entitlement == self.offer["nextBlockPaymentUSDC6"]
        n.invoke("minimum.claim", writer, hook, "claimPremium(uint256)", 1)
        return dict(
            date=DATE,
            safe=who,
            owner=safe.owner,
            hook=hook,
            writer=writer,
            epoch=epoch,
            anchors=anchors,
            parentHash=parent["hash"],
            parentTimestamp=int(parent["timestamp"], 16),
            ask=quote,
            claimable=entitlement,
            before=before,
            afterBid=middle,
            afterClaim=state(),
            auth=safe.envelopes["minimum.bid"],
            tx={
                label: existing["tx"](n, name)
                for label, name in (
                    ("open", "series.open"),
                    ("bid", "minimum.bid"),
                    ("claim", "minimum.claim"),
                )
            },
        )


def mine(day, offer):
    bid = day["bid"]
    raw = dict(
        openingBlock=day["opening"]["block"],
        bidBlock=bid["block"],
        closeBlock=bid["block"],
        bidTimeUTC=bid["timestamp"] % 86400,
        far=day["ticks"][0],
        near=day["ticks"][1],
    )
    with f.fork(bid["block"]) as n:
        study = Minimum(offer)
        return f.run(
            n,
            raw,
            True,
            study=study,
            fund_setup=study.seed,
            safe_funding=25_000_000,
            expected_fork_hash=bid["hash"],
            background_ticks=(197000, 199000),
        )


def verify(a, day, offer):
    safe, owner, hook, writer = (a[k] for k in ("safe", "owner", "hook", "writer"))
    epoch, tx = a["epoch"], a["tx"]
    assert a["date"] == day["date"] == DATE
    for label, source in (("open", "opening"), ("bid", "bid"), ("close", "bid")):
        anchor, raw = a["anchors"][label], day[source]
        assert [anchor[k] for k in ("block", "hash", "timestamp")] == [
            raw[k] for k in ("block", "hash", "timestamp")
        ]
        assert anchor["slot0"][0] == raw["sqrt"]
    paid, ask = offer["nextBlockPaymentUSDC6"], offer["displayedAskUSDC6"]
    assert offer["eligible"] and a["ask"] == ask <= 10_000_000 and paid == a["claimable"]
    assert a["parentTimestamp"] == epoch + offer["bidSecondUTC"] - 1
    assert tx["bid"]["parentHash"] == a["parentHash"] and tx["claim"]["parentHash"] == tx["bid"]["blockHash"]
    assert tx["bid"]["timestamp"] == a["parentTimestamp"] + 1 == tx["claim"]["timestamp"] - 1

    recovered = {}
    for label, t in tx.items():
        decoded, receipt = f.verify_envelope(t), t["receipt"]
        assert t["hash"] == receipt["transactionHash"] and receipt["status"] == "0x1"
        assert receipt["blockHash"] == t["blockHash"] and int(receipt["blockNumber"], 16) == t["block"]
        assert int(receipt["gasUsed"], 16) == t["gasUsed"] > 0
        assert all(
            log["transactionHash"] == t["hash"] and log["blockHash"] == t["blockHash"]
            for log in receipt["logs"]
        )
        assert (
            receipt["from"].lower() == decoded["signer"].lower()
            and receipt["to"].lower() == decoded["to"].lower()
        )
        recovered[label] = decoded
    assert recovered["open"]["to"].lower() == hook.lower()
    assert recovered["open"]["input"] == d.calldata(
        OPEN, *offer["ticks"], epoch + 3600, epoch + 7200, epoch + 86400, 10, 2 * 10**18
    )
    assert (
        recovered["bid"]["to"].lower() == safe.lower() and recovered["bid"]["signer"].lower() == owner.lower()
    )
    assert a["auth"]["nonce"] == 1
    with d.fresh_node() as local:
        digest = recover(
            local, safe, owner, a["auth"], hook, d.calldata(BID, 1, ask, safe), 0, recovered["bid"]["input"]
        )
    assert digest == a["auth"]["innerHash"]
    logs, claims = (tx[k]["receipt"]["logs"] for k in ("bid", "claim"))
    event(logs, safe, d.cast("keccak", "ExecutionSuccess(bytes32,uint256)"), digest)
    assert (
        recovered["claim"]["to"].lower() == hook.lower()
        and recovered["claim"]["signer"].lower() == writer.lower()
    )
    assert recovered["claim"]["input"] == d.calldata("claimPremium(uint256)", 1)

    def words(logs, emitter, sig, *ids):
        return d.words(event(logs, emitter, d.cast("keccak", sig), *(topic(x) for x in ids))["data"])

    assert words(logs, hook, "Sold(uint256,address,address,uint256,uint256,uint256)", 1, safe, safe) == [
        paid,
        offer["lotWETHWei"],
        offer["notionalUSDC6"],
    ]
    assert words(logs, hook, "Transfer(address,address,address,uint256,uint256)", 0, safe, 1) == [
        int(safe, 16),
        1,
    ]
    assert words(logs, f.USDC, "Transfer(address,address,uint256)", safe, f.MANAGER) == [paid]
    assert words(claims, hook, "PremiumClaimed(uint256,address,uint256)", 1, writer) == [paid]
    assert words(claims, f.USDC, "Transfer(address,address,uint256)", f.MANAGER, writer) == [paid]
    prior, mid, end = (a[k] for k in ("before", "afterBid", "afterClaim"))
    assert [v["buyer"] for v in (prior, mid, end)] == [
        [0, 25_000_000],
        [0, 25_000_000 - paid],
        [0, 25_000_000 - paid],
    ]
    assert prior["writer"] == mid["writer"] and end["writer"] == [mid["writer"][0], mid["writer"][1] + paid]
    assert [(v["right"], v["nonce"], v["shares"]) for v in (prior, mid, end)] == [
        (0, 1, [offer["liquidity"], 0]),
        (1, 2, [offer["liquidity"], 0]),
        (1, 2, [offer["liquidity"], 1]),
    ]
    reference = existing["read"](HOLD / "signed.json.gz")
    mark = reference["gasMarks"]["bid"]
    assert mark["hash"] == day["bid"]["hash"] and mark["sqrt"] == day["bid"]["sqrt"]
    print(f"{DATE} ask {ask}, paid and claimed {paid} micro-USDC")
    for label in ("bid", "claim"):
        t = tx[label]
        units = t["gasUsed"]
        usdc = Fraction(units * (mark["base"] + mark["p50Tip"]) * 2**192, mark["sqrt"] ** 2 * 10**6)
        print(f"{label} {t['hash']} | {units:,} gas | October bid-mark estimate {float(usdc):.6f} USDC")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--mine", type=Path, metavar="NEW_RECEIPT_JSON_GZ")
    args = p.parse_args()
    day, offer = day_and_offer()
    if args.mine:
        result = mine(day, offer)
    else:
        result = existing["read"](HERE / "signed.json.gz")
    verify(result, day, offer)
    if args.mine:
        args.mine.write_bytes(gzip.compress((json.dumps(result, indent=2) + "\n").encode(), mtime=0))
