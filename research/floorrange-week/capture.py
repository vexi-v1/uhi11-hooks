"""Reconstruct the eight predeclared weekly terms from the original Ethereum archive."""

import argparse
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import gzip
import json
import os
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
R = HERE.parent
BASE = runpy.run_path(str(R / "v4-october/floor/capture.py"))
V, N, A = (BASE[k] for k in ("V", "N", "A"))
Q = 2**96


def capture(chain):
    src = json.loads(gzip.decompress((R / "floorrange-first-touch/observations.json.gz").read_bytes()))
    assert int(chain.rpc("eth_chainId", []), 16) == 1

    def anchor(h):
        ts, block_hash = chain.block(h)
        return dict(block=h, timestamp=ts, hash=block_hash)

    def slot(h):
        return chain.view("0xc815641c", h)

    def rates(h):
        fee = chain.rpc("eth_feeHistory", ["0x1", hex(h), [50]])
        assert int(fee["oldestBlock"], 16) == h
        return dict(
            anchor(h),
            base=int(fee["baseFeePerGas"][0], 16),
            tip=int(fee["reward"][0][0], 16),
            sqrt=str(slot(h)[0]),
        )

    def index(h, escrow):
        point = anchor(h)
        pin = {"blockHash": point["hash"], "requireCanonical": True}
        amount = A["grouped_read"](chain, pin, h)
        imp = chain.rpc("eth_getStorageAt", [A["ATOKEN"], A["EIP_SLOT"], pin])
        assert int(imp, 16) == int("0xadc45df3cf1584624c97338bef33363bf5b97ada", 16)
        assert min(amount["virtualUSDC"], amount["physicalUSDC"]) >= escrow
        return dict(point, **amount)

    events, rows, digests = {}, [], []
    for group in src:
        days = group["rows"]
        bounds = [days[0]["opening"]["block"], days[-1]["ordinary"]["exit"]["block"]]
        segment, digest = V["gather"](chain, bounds)
        assert digest == group["digest"] and not (set(events) & set(segment))
        events.update(segment)
        rows.extend(days)
        digests.append(dict(first=bounds[0] + 1, last=bounds[1], sha256=digest))
    last = rows[-1]["ordinary"]["exit"]["block"]
    following, digest = V["gather"](chain, [last, last + 1])
    events.update(following)
    digests.append(dict(first=last + 1, last=last + 1, sha256=digest))
    swaps = {
        h: [data for topic, data in records if topic == V["SWAP"]] for h, records in sorted(events.items())
    }
    swaps = {h: xs for h, xs in swaps.items() if xs}
    heights = list(swaps)

    def week(i):
        day = rows[i]
        start, fund = (day[k]["block"] for k in ("opening", "funding"))
        midnight = (date.fromisoformat(day["date"]) - date(1970, 1, 1)).days * 86400
        end = rows[i + 6]["ordinary"]["exit"]["block"]
        expiry, release = midnight + 7 * 86400, end + 1
        assert chain.block(start)[0] < midnight <= chain.block(start + 1)[0]
        assert chain.block(fund - 1)[0] < midnight + 5580 <= chain.block(fund)[0] < midnight + 7200
        assert chain.block(end)[0] < expiry <= chain.block(release)[0]
        r0, tick, _, fee = slot(start)
        lo, hi = day["ticks"]
        sl, sh = map(N["sqrt_tick"], (lo, hi))
        lot, paid = BASE["portfolio"](r0, sl, sh)
        assert [lo, hi] == [10 * (tick // 10) - 840, 10 * (tick // 10) + 840]
        assert (
            fee == 500
            and r0 == int(day["openSqrt"])
            and lot == int(day["lot"])
            and list(paid) == day["openPaid"]
        )
        escrow, floor = N["escrow"](lot, sl, sh), N["floor_x96"](sh)
        assert escrow == day["escrowUSDC"] and floor == int(day["floorX96"])
        share = 100000 + 300000 * (chain.block(fund)[0] - midnight - 3600) // 3600
        deposit_window = midnight + 3600 - chain.block(start)[0]
        assert share == day["share"] and 600 <= deposit_window <= 7 * 86400
        assert 600 <= 3600 <= 86400 and 3600 <= expiry - midnight - 7200 <= 30 * 86400
        assert 100 <= min(tick - lo, hi - tick) and max(tick - lo, hi - tick) <= 2500 and floor >= 2**32
        lower, upper = bisect_right(heights, fund), bisect_right(heights, end)
        runs = []
        beginning = fund if slot(fund)[0] > sh else None
        for h in heights[lower:upper]:
            beyond = swaps[h][-1][2] > sh
            if beyond and beginning is None:
                beginning = h
            elif not beyond and beginning is not None:
                runs.append((beginning, h))
                beginning = None
        if beginning is not None:
            runs.append((beginning, release))
        signal = None
        for first, recovery in runs:
            minute = max(midnight + 94 * 60, (chain.block(first)[0] // 60 + 1) * 60)
            if minute >= expiry or minute > chain.block(recovery)[0]:
                continue
            parent = chain.before(minute)
            h = parent + 1
            if h >= recovery or h > end:
                continue
            assert first <= parent and slot(parent)[0] > sh and slot(h)[0] > sh
            prior = bisect_right(heights, parent)
            signal = dict(
                minute=minute,
                parent=anchor(parent),
                eligible=anchor(h),
                firstBelow=anchor(first),
                previousSwap=heights[prior - 1] if prior else None,
                nextSwap=heights[prior] if prior < len(heights) else None,
            )
            break
        exit_at = signal["eligible"]["block"] if signal else release
        active = chain.view("0xfa6793d5", fund)[0]

        def point(h):
            root = slot(h)[0]
            return dict(
                anchor(h), sqrt=str(root), principal=N["balances"](max(sl, min(sh, root)), sl, sh, lot)
            )

        exit_, close = point(exit_at), point(release)
        assert not signal or exit_["principal"][0] == 0
        data = dict(
            date=day["date"],
            opening=day["opening"],
            funding=day["funding"],
            tickRange=[lo, hi],
            openSqrt=day["openSqrt"],
            openPaid=paid,
            lot=str(lot),
            escrow=escrow,
            floorX96=str(floor),
            share=share,
            activationLiquidity=str(active),
            pre=day["pre"],
            fundGas=day["fundGas"],
            approvalGas=day["approvalGas"] if i % 28 == 0 else None,
            fundIndex=day["fundIndex"],
            signal=signal,
            expire=expiry,
            legacyClose=point(end),
            exit=exit_,
            close=close,
            closeGas=rates(exit_at),
            exitIndex=index(exit_at, escrow),
        )
        if signal:
            data["nextGas"] = rates(exit_at + 1)
            data["nextIndex"] = index(exit_at + 1, escrow)
        print(day["date"], "anchors", fund, exit_at, release, file=sys.stderr, flush=True)
        return data

    with ThreadPoolExecutor(3) as pool:
        weeks = list(pool.map(week, range(0, 56, 7)))

    def fees(w):
        lo, hi = w["tickRange"]

        def bounds(a, b):
            if a == b:
                return [[0, 0], [0, 0], 0, 0, 0, 0, 0]
            v = V["fee_bounds"](chain, events, a, b, lo, hi)
            no_active, donations = V["liquidity_and_donations"](chain, events, a, b, lo, hi)
            assert not no_active and not v[-1] and donations == [0, 0]
            return list(v)

        w["post"] = bounds(w["funding"]["block"], w["exit"]["block"])
        w["after"] = bounds(w["exit"]["block"], w["close"]["block"])
        print(w["date"], "completed fee bounds", file=sys.stderr, flush=True)
        return w

    with ThreadPoolExecutor(2) as pool:
        weeks = list(pool.map(fees, weeks))
    return dict(digests=digests, weeks=weeks)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
    )
    parser.add_argument("--cache", type=Path, default=Path.home() / ".cache/uhi11-floor-week")
    a = parser.parse_args()
    chain = V["Chain"](a.rpc, a.cache)
    data = capture(chain)
    print(json.dumps(data, indent=2))
