"""Recover fee growth and confirmed exercises on the eight native, preselected Ethereum ranges."""

import argparse
import gzip
import json
import os
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
WEEK = HERE.parents[1]
old = runpy.run_path(str(WEEK / "capture.py"))
V, N, A = [old[k] for k in ("V", "N", "A")]


def capture(chain, schedule=None, *, first_exercise_minute=94, compare_entries=None):
    if schedule is None:
        schedule = json.loads(gzip.decompress((WEEK / "observations.json.gz").read_bytes()))
    standing = json.loads((HERE.parent / "results.json").read_text())["weeks"]
    events = {}
    for span in schedule["digests"]:
        logs, digest = V["gather"](chain, [span["first"] - 1, span["last"]])
        assert digest == span["sha256"] and set(events).isdisjoint(logs)
        events.update(logs)
    swaps = {h: [e for t, e in runs if t == V["SWAP"]] for h, runs in sorted(events.items())}
    swaps = {h: es for h, es in swaps.items() if es}
    heights = list(swaps)

    def anchor(h):
        ts, b = chain.block(h)
        return dict(block=h, timestamp=ts, hash=b)

    def slot(h):
        return chain.view("0xc815641c", h)

    def rate(h):
        res = chain.rpc("eth_feeHistory", ["0x1", hex(h), [50]])
        assert int(res["oldestBlock"], 16) == h
        return dict(
            anchor(h),
            base=int(res["baseFeePerGas"][0], 16),
            tip=int(res["reward"][0][0], 16),
            sqrt=str(slot(h)[0]),
        )

    def aave(h, escrow):
        at = anchor(h)
        pin = {"blockHash": at["hash"], "requireCanonical": True}
        index = A["grouped_read"](chain, pin, h)
        imp = chain.rpc("eth_getStorageAt", [A["ATOKEN"], A["EIP_SLOT"], pin])
        assert int(imp, 16) == int("0xadc45df3cf1584624c97338bef33363bf5b97ada", 16)
        assert min(index["physicalUSDC"], index["virtualUSDC"]) >= escrow
        return dict(at, **index)

    def week(pair):
        info, seed = pair
        assert info["date"] == seed["date"]
        c = next(r for r in info["nativeCandidates"] if r["position"] == info["selected"])
        lo, hi = c["ticks"]
        sl, sh = map(N["sqrt_tick"], (lo, hi))
        lot = int(c["requiredLiquidity"])
        start, fund, end = [seed[k]["block"] for k in ("opening", "funding", "close")]
        expiry = seed["expire"]
        midnight = expiry - 7 * 86400
        root, tick, _, fee = slot(start)
        assert fee == 500 and 100 <= min(tick - lo, hi - tick) and max(tick - lo, hi - tick) <= 2500
        assert lo % 10 == hi % 10 == 0 and lo < tick < hi and c["funding"]["firstShortfall"] is None

        def amounts(p, L, up=False):
            return N["balances"](max(sl, min(sh, p)), sl, sh, L, up)

        def reaches(L):
            q, b = amounts(root, L)
            return q * root**2 + b * 2**192 >= 1000 * 10**6 * root**2

        assert reaches(lot) and not reaches(lot - 1)
        floor = N["floor_x96"](sh)
        escrow = N["escrow"](lot, sl, sh)
        assert escrow == c["escrowUsdcAtoms"]

        def first_signal(funding, first_minute):
            below = funding if slot(funding)[0] > sh else None
            recoveries = []
            for h in heights[bisect_right(heights, funding) : bisect_right(heights, end - 1)] + [end]:
                lower = h < end and swaps[h][-1][2] > sh
                if lower and below is None:
                    below = h
                if below is None or lower:
                    continue
                stamp = max(midnight + first_minute * 60, (chain.block(below)[0] // 60 + 1) * 60)
                if stamp < expiry and stamp <= chain.block(h)[0]:
                    parent = chain.before(stamp)
                    if parent + 1 < h:
                        assert below <= parent and slot(parent)[0] > sh and slot(parent + 1)[0] > sh
                        return dict(
                            firstBelow=anchor(below),
                            minute=stamp,
                            parent=anchor(parent),
                            eligible=anchor(parent + 1),
                        ), recoveries
                if h < end:
                    # End-of-block price recovered before the first still-eligible decision.
                    recoveries.append([below, h])
                below = None
            return None, recoveries

        signal, recoveries = first_signal(fund, first_exercise_minute)
        exit_h = signal["eligible"]["block"] if signal else end

        def point(h):
            p = slot(h)[0]
            return dict(anchor(h), sqrt=str(p), principal=amounts(p, lot))

        certifications = []

        def bounds(a, b):
            if a == b:
                return [[0, 0], [0, 0], 0, 0, 0, 0, 0]
            f = V["fee_bounds"](chain, events, a, b, lo, hi)
            zero, don = V["liquidity_and_donations"](chain, events, a, b, lo, hi)
            assert not zero and not f[-1] and not any(don)
            # Existing native ticks can certify exact inside growth across the whole period.
            # Tick outside accumulators are valid throughout if neither tick is cleared.
            gross = [chain.view("0xcaedab54", a, t)[0] for t in (lo, hi)]
            least = gross.copy()
            for h, entries in sorted(events.items()):
                if not a < h <= b:
                    continue
                for tp, delta in entries:
                    if tp != V["MODIFY"]:
                        continue
                    for j, target in enumerate((lo, hi)):
                        if target in delta[:2]:
                            gross[j] += delta[2]
                            assert gross[j] >= 0
                            least[j] = min(least[j], gross[j])
            assert gross == [chain.view("0xcaedab54", b, t)[0] for t in (lo, hi)]
            if min(least) > 0:
                exact = V["growth"](chain, a, b, "0x53e9c1fb", lo, hi)
                assert all(lb <= n <= ub for lb, n, ub in zip(f[0], exact, f[1]))
                certifications.append(
                    dict(
                        start=a, end=b, minimumTickLiquidity=least, publishedBounds=[f[0], f[1]], exact=exact
                    )
                )
                return [exact, exact, *f[2:]]
            certifications.append(dict(start=a, end=b, minimumTickLiquidity=least, exact=None))
            return f

        wh = {
            k: seed[k]
            for k in (
                "date",
                "opening",
                "funding",
                "expire",
                "openSqrt",
                "fundGas",
                "fundIndex",
                "share",
                "activationLiquidity",
            )
        }
        wh.update(
            tickRange=[lo, hi],
            openPaid=amounts(root, lot, True),
            openingPrincipal=amounts(root, lot),
            lot=str(lot),
            floorX96=str(floor),
            escrow=escrow,
            signal=signal,
            position=c["position"],
            shortfall=c["expiry"]["firstShortfall"],
            pre=bounds(start, fund),
            post=bounds(fund, exit_h),
            after=bounds(exit_h, end),
            exit=point(exit_h),
            close=point(end),
            closeGas=rate(exit_h),
            exitIndex=aave(exit_h, escrow),
            approvalGas=rate(fund - 1),
        )
        if compare_entries is not None:
            early = compare_entries[seed["date"]]
            early_signal, early_recoveries = first_signal(early["funding"]["block"], 94)
            assert early_signal == early["signal"]
            wh["recoveredBeforeEligibleDecision"] = {"early": early_recoveries, "late": recoveries}
        wh["intervalVerification"] = certifications
        if signal:
            wh.update(nextGas=rate(exit_h + 1), nextIndex=aave(exit_h + 1, escrow))
        assert min(wh["fundIndex"]["physicalUSDC"], wh["fundIndex"]["virtualUSDC"]) >= escrow
        return wh

    with ThreadPoolExecutor(2) as pool:
        result = list(pool.map(week, zip(standing, schedule["weeks"])))
    return dict(digests=schedule["digests"], weeks=result)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=Path.home() / ".cache/uhi-native-week")
    p.add_argument(
        "--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
    )
    args = p.parse_args()
    print(json.dumps(capture(V["Chain"](args.rpc, args.cache)), indent=2))
