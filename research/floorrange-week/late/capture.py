"""Move only the eight weekly funding decisions to the first block of the final auction minute."""

import argparse
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import os
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
W = runpy.run_path(str(HERE.parent / "capture.py"))
V, N, A = (W[k] for k in ("V", "N", "A"))
ZERO = [[0, 0], [0, 0], 0, 0, 0, 0, 0]


def capture(chain):
    original = json.loads(gzip.decompress((HERE.parent / "observations.json.gz").read_bytes()))
    assert int(chain.rpc("eth_chainId", []), 16) == 1
    events = {}
    for span in original["digests"]:
        e, digest = V["gather"](chain, [span["first"] - 1, span["last"]])
        assert digest == span["sha256"] and not set(e).intersection(events)
        events.update(e)
    swaps = {h: xs for h, row in sorted(events.items()) if (xs := [v for k, v in row if k == V["SWAP"]])}
    heights = list(swaps)

    def anchor(h):
        ts, hash_ = chain.block(h)
        return dict(block=h, timestamp=ts, hash=hash_)

    def slot(h):
        return chain.view("0xc815641c", h)

    def rates(h):
        a = anchor(h)
        fee = chain.rpc("eth_feeHistory", ["0x1", hex(h), [50]])
        assert int(fee["oldestBlock"], 16) == h
        return dict(
            a, base=int(fee["baseFeePerGas"][0], 16), tip=int(fee["reward"][0][0], 16), sqrt=str(slot(h)[0])
        )

    def income(h, escrow):
        a = anchor(h)
        pin = {"blockHash": a["hash"], "requireCanonical": True}
        value = A["grouped_read"](chain, pin, h)
        impl = chain.rpc("eth_getStorageAt", [A["ATOKEN"], A["EIP_SLOT"], pin])
        assert int(impl, 16) == int("0xadc45df3cf1584624c97338bef33363bf5b97ada", 16)
        assert min(value["physicalUSDC"], value["virtualUSDC"]) >= escrow
        return dict(a, **value)

    def week(old):
        start = old["opening"]["block"]
        close = old["close"]["block"]
        midnight = old["expire"] - 7 * 86400
        target = midnight + 119 * 60
        fh = chain.before(target) + 1
        parent = anchor(fh - 1)
        fund = anchor(fh)
        assert parent["timestamp"] < target <= fund["timestamp"]
        # Cross-check the new block's slot by canonical hash, including all swaps in it.
        mark, tick, _, fee = slot(fh)
        pin = {"blockHash": fund["hash"], "requireCanonical": True}
        assert V["WORDS"](
            chain.rpc("eth_call", [{"to": V["STATE"], "data": "0xc815641c" + V["POOL"][2:]}, pin])
        ) == slot(fh)
        assert mark == (swaps[fh][-1][2] if fh in swaps else slot(fh - 1)[0]) and fee == 500
        lo, hi = old["tickRange"]
        sl, sh = map(N["sqrt_tick"], (lo, hi))
        lot = int(old["lot"])
        floor = int(old["floorX96"])
        escrow = N["escrow"](lot, sl, sh)
        price = N["floor_x96"](mark)
        open_price = N["floor_x96"](int(old["openSqrt"]))
        assert escrow == old["escrow"] and floor == N["floor_x96"](sh) and lot > 0
        eligible = fund["timestamp"] <= target + 59 and price >= 1
        entry = dict(
            date=old["date"],
            parent=parent,
            funding=fund,
            tick=tick,
            sqrt=str(mark),
            priceX96=str(price),
            funded=eligible,
            passesOriginalFloor=price >= floor,
            passesOpeningPrice=price >= open_price,
        )
        if not eligible:
            return dict(entry=entry)

        def fees(a, b):
            if a == b:
                return ZERO
            x = V["fee_bounds"](chain, events, a, b, lo, hi)
            inactive, donation = V["liquidity_and_donations"](chain, events, a, b, lo, hi)
            assert not inactive and not x[-1] and donation == [0, 0]
            return list(x)

        def point(h):
            root = slot(h)[0]
            return dict(anchor(h), sqrt=str(root), principal=N["balances"](max(sl, min(root, sh)), sl, sh, lot))

        def signal_at(funding, first_min):
            beyond = funding if slot(funding)[0] > sh else None
            for h in [*heights[bisect_right(heights, funding) : bisect_right(heights, close - 1)], close]:
                if h != close and swaps[h][-1][2] > sh:
                    if beyond is None:
                        beyond = h
                    continue
                if beyond is not None:
                    minute = max(first_min, (chain.block(beyond)[0] // 60 + 1) * 60)
                    if minute < old["expire"] and minute <= chain.block(h)[0]:
                        prev = chain.before(minute)
                        ex = prev + 1
                        if ex < h:
                            assert beyond <= prev and slot(prev)[0] > sh and slot(ex)[0] > sh
                            idx = bisect_right(heights, prev)
                            return dict(
                                minute=minute,
                                parent=anchor(prev),
                                eligible=anchor(ex),
                                firstBelow=anchor(beyond),
                                previousSwap=heights[idx - 1] if idx else None,
                                nextSwap=heights[idx] if idx < len(heights) else None,
                            )
                    beyond = None
            return None

        assert signal_at(old["funding"]["block"], midnight + 94 * 60) == old["signal"]
        signal = signal_at(fh, midnight + 120 * 60)
        exit_h = signal["eligible"]["block"] if signal else close
        w = dict(
            old,
            funding=fund,
            share=100000 + 300000 * (fund["timestamp"] - midnight - 3600) // 3600,
            activationLiquidity=str(chain.view("0xfa6793d5", fh)[0]),
            pre=fees(start, fh),
            post=fees(fh, exit_h),
            after=fees(exit_h, close),
            signal=signal,
            exit=point(exit_h),
            fundGas=rates(fh),
            fundIndex=income(fh, escrow),
            approvalGas=None,
            closeGas=rates(exit_h),
            exitIndex=income(exit_h, escrow),
        )
        w.pop("nextGas", None)
        w.pop("nextIndex", None)
        if signal:
            w.update(nextGas=rates(exit_h + 1), nextIndex=income(exit_h + 1, escrow))
        assert (
            w["share"] < 400000
            and w["fundIndex"]["timestamp"] == fund["timestamp"]
            and w["exit"] == point(exit_h)
        )
        assert not signal or w["exit"]["principal"][0] == 0
        return dict(entry=entry, week=w)

    with ThreadPoolExecutor(3) as pool:
        records = list(pool.map(week, original["weeks"]))
    for section in (records[:4], records[4:]):
        first = next((r for r in section if r["entry"]["funded"]), None)
        if first:
            first["week"]["approvalGas"] = rates(first["entry"]["parent"]["block"])
    return dict(chainId=1, pool=V["POOL"], digests=original["digests"], records=records)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--cache", type=Path, default=Path.home() / ".cache/uhi11-floor-week")
    args = p.parse_args()
    c = V["Chain"](os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"), args.cache)
    result = capture(c)
    with args.output.open("xb") as out:
        out.write(gzip.compress(json.dumps(result, separators=(",", ":")).encode(), mtime=0))
