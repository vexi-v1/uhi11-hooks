"""Capture natural first touches, inclusion-block fee bounds and same-day ordinary LP controls."""

import argparse
import json
import os
import runpy
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
R = HERE.parent
O = runpy.run_path(str(R / "v4-october/floor/capture.py"))
V, N, A = (O[k] for k in ("V", "N", "A"))
Q = 2**96


def capture(chain):
    assert int(chain.rpc("eth_chainId", []), 16) == 1

    def anchor(h):
        ts, hash_ = chain.block(h)
        return dict(block=h, hash=hash_, timestamp=ts)

    def slot(h):
        pin = {"blockHash": chain.block(h)[1], "requireCanonical": True}
        return V["WORDS"](
            chain.rpc("eth_call", [{"to": V["STATE"], "data": "0xc815641c" + V["POOL"][2:]}, pin])
        )

    def rates(h):
        d = chain.rpc("eth_feeHistory", ["0x1", hex(h), [50]])
        assert int(d["oldestBlock"], 16) == h
        return dict(
            anchor(h),
            base=int(d["baseFeePerGas"][0], 16),
            tip=int(d["reward"][0][0], 16),
            sqrt=str(slot(h)[0]),
        )

    def index(h, escrow):
        a = anchor(h)
        pin = {"blockHash": a["hash"], "requireCanonical": True}
        g = A["grouped_read"](chain, pin, h)
        imp = chain.rpc("eth_getStorageAt", [A["ATOKEN"], A["EIP_SLOT"], pin])
        assert int(imp, 16) == int("0xadc45df3cf1584624c97338bef33363bf5b97ada", 16)
        assert min(g["virtualUSDC"], g["physicalUSDC"]) >= escrow
        return dict(a, **g)

    def run(start, n):
        days = [start + timedelta(days=i) for i in range(n + 1)]
        mids = [(d - date(1970, 1, 1)).days * 86400 for d in days]
        with ThreadPoolExecutor(4) as pool:
            edges = list(pool.map(chain.before, mids))
        events, digest = V["gather"](chain, edges)

        def day(i):
            midnight, opening, end = mids[i], edges[i], edges[i + 1]
            fund = chain.before(midnight + 5580) + 1
            assert chain.block(fund - 1)[0] < midnight + 5580 <= chain.block(fund)[0] < midnight + 7200
            root, tick, _, fee = slot(opening)
            assert fee == 500
            lo, hi = 10 * (tick // 10) - 840, 10 * (tick // 10) + 840
            sl, sh = map(N["sqrt_tick"], (lo, hi))
            lot, opening_paid = O["portfolio"](root, sl, sh)
            floor = N["floor_x96"](sh)
            escrow = N["escrow"](lot, sl, sh)
            elective = V["exit_block"](chain, events, fund, end, midnight, sh)
            s, t, *_ = slot(fund)
            if t >= hi:
                touch = dict(anchor(fund), sqrt=str(s), atFunding=True, tick=t)
            else:
                touch = None
                prior = s
                for h in sorted(events):
                    if not fund < h <= end:
                        continue
                    for topic, values in events[h]:
                        if topic != V["SWAP"]:
                            continue
                        if values[4] >= hi:
                            touch = trace(chain, h, values, hi, prior)
                            break
                        prior = values[2]
                    if touch:
                        break
            assert not elective or touch and touch["block"] <= elective

            def bounds(a, b):
                if a == b:
                    return [[0, 0], [0, 0]]
                low, high, *_ = V["fee_bounds"](chain, events, a, b, lo, hi)
                return [low, high]

            pre = bounds(opening, fund)

            def ledger(h, p, exc, post):
                principal = N["balances"](max(sl, min(sh, p)), sl, sh, lot)
                pay = principal[1] * floor // Q if exc else 0
                if exc:
                    assert principal[0] == 0 and principal[1] > 0
                return dict(
                    exit=anchor(h),
                    mark=str(p),
                    exercise=exc,
                    principal=principal,
                    floorPaid=pay,
                    post=post,
                    claimGas=rates(h + 1),
                    claimIndex=index(h + 1, escrow),
                )

            longpost = bounds(fund, end)
            endroot = slot(end)[0]
            long = ledger(end, endroot, False, longpost)
            current = (
                ledger(elective, slot(elective)[0], True, bounds(fund, elective)) if elective else long
            )
            if touch:
                h = touch["block"]
                high = bounds(fund, h)
                # No later swaps or donations in the block implies its final growth is already earned.
                lower = (
                    bounds(fund, h - 1)[0]
                    if not touch.get("atFunding") and touch["laterFeeEvents"]
                    else high[0]
                )
                auto = ledger(h, int(touch["sqrt"]), True, [lower, high[1]])
            else:
                auto = long
            return dict(
                date=str(days[i]),
                opening=anchor(opening),
                funding=anchor(fund),
                ticks=[lo, hi],
                openSqrt=str(root),
                openPaid=opening_paid,
                lot=str(lot),
                floorX96=str(floor),
                escrowUSDC=escrow,
                share=100000 + 300000 * (chain.block(fund)[0] - midnight - 3600) // 3600,
                pre=pre,
                fundGas=rates(fund),
                approvalGas=rates(fund - 1) if i % 14 == 0 else None,
                fundIndex=index(fund, escrow),
                touch=touch,
                triggerGas=rates(touch["block"]) if touch else None,
                electiveExerciseGas=rates(elective) if elective else None,
                ordinary=long,
                elective=current if elective else None,
                automatic=auto if touch else None,
            )

        with ThreadPoolExecutor(4) as pool:
            rows = list(pool.map(day, range(n)))
        return dict(start=str(start), digest=digest, rows=rows)

    return [run(date(2026, 10, 8), 28), run(date(2026, 11, 5), 14), run(date(2026, 11, 19), 14)]


def trace(chain, h, selected, hi, prior):
    logs = sorted(chain.events((h, h)), key=lambda x: int(x["logIndex"], 16))
    crossed = [e for e in logs if e["topics"][0] == V["SWAP"] and V["WORDS"](e["data"])[4] >= hi]
    hit = crossed[0]
    data = V["WORDS"](hit["data"])
    assert data == selected and prior < N["sqrt_tick"](hi) <= data[2]
    tx = hit["transactionHash"]
    r = chain.rpc("eth_getTransactionReceipt", [tx])
    ts, hash_ = chain.block(h)
    assert r["status"] == "0x1" and r["blockHash"] == hash_ == hit["blockHash"] and hit in r["logs"]
    siblings = [e for e in logs if int(e["logIndex"], 16) > int(hit["logIndex"], 16)]
    later = [e for e in siblings if e["topics"][0] == V["SWAP"]]
    recovery = next((e for e in later if V["WORDS"](e["data"])[4] < hi), None)
    amount0, amount1 = map(N["C"]["signed"], data[:2])
    return dict(
        block=h,
        hash=hash_,
        timestamp=ts,
        tx=tx,
        logIndex=int(hit["logIndex"], 16),
        txIndex=int(r["transactionIndex"], 16),
        historicalOuterGasUsed=int(r["gasUsed"], 16),
        priorSqrt=str(prior),
        sqrt=str(data[2]),
        tick=data[4],
        eventAmount0=amount0,
        eventAmount1=amount1,
        laterFeeEvents=sum(e["topics"][0] in (V["SWAP"], V["DONATE"]) for e in siblings),
        recoveryAtLogInBlock=int(recovery["logIndex"], 16) if recovery else None,
        recoveryTx=recovery["transactionHash"] if recovery else None,
        recoveredInTriggerTransaction=bool(recovery and recovery["transactionHash"] == tx),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")
    )
    p.add_argument("--cache", type=Path, default=Path("/tmp/uhi-first-touch"))
    a = p.parse_args()
    print(json.dumps(capture(V["Chain"](a.rpc, a.cache)), indent=2))
