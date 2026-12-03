#!/usr/bin/env python3
"""Inventory the ordinary pool's funded WETH ranges before each published bid."""
import argparse
import bisect
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from functools import cache
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parent
V4 = runpy.run_path(str(RESEARCH / "v4-term-replay/replay.py"))
POOL, MANAGER, STATE = (V4[k] for k in ("POOL", "MANAGER", "STATE"))
MODIFY, SWAP = V4["MODIFY"], V4["SWAP"]
INIT = "0xdd466e674ea557f56295e2d0218a125ea4b4f0f6f3307b95f85e6110838d6438"
FIRST = 21_695_956
Q96 = 2**96
TARGET = 750_000_000_000_000_000
MIN_LOT = 1_000_000  # USDC atoms; finalist fork deploys minLotQuote=10**6.
TOKEN0 = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
TOKEN1 = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"


def read(path):
    return json.loads(path.read_text())


def keccak(raw):
    return subprocess.check_output(["cast", "keccak", raw], text=True).strip()


def signed(value):
    return value - 2**256 if value >= 2**255 else value


def ceiling(a, b):
    return (a + b - 1) // b


# The twenty Q128 multipliers and rounding order from v4-core TickMath.getSqrtPriceAtTick.
MULTIPLIERS = (
    0xfffcb933bd6fad37aa2d162d1a594001,
    0xfff97272373d413259a46990580e213a,
    0xfff2e50f5f656932ef12357cf3c7fdcc,
    0xffe5caca7e10e4e61c3624eaa0941cd0,
    0xffcb9843d60f6159c9db58835c926644,
    0xff973b41fa98c081472e6896dfb254c0,
    0xff2ea16466c96a3843ec78b326b52861,
    0xfe5dee046a99a2a811c461f1969c3053,
    0xfcbe86c7900a88aedcffc83b479aa3a4,
    0xf987a7253ac413176f2b074cf7815e54,
    0xf3392b0822b70005940c7a398e4b70f3,
    0xe7159475a2c29b7443b29c7fa6e889d9,
    0xd097f3bdfd2022b8845ad8f792aa5825,
    0xa9f746462d870fdf8a65dc1f90e061e5,
    0x70d869a156d2a1b890bb3df62baf32f7,
    0x31be135f97d08fd981231505542fcfa6,
    0x9aa508b5b7a84e1c677de54f3e99bc9,
    0x5d6af8dedb81196699c329225ee604,
    0x2216e584f5fa1ea926041bedfe98,
    0x48a170391f7dc42444e8fa2,
)


@cache
def sqrt_tick(tick):
    price = 1 << 128
    for i, factor in enumerate(MULTIPLIERS):
        if abs(tick) & (1 << i):
            price = price * factor >> 128
    if tick > 0:
        price = (2**256 - 1) // price
    return ceiling(price, 2**32)


@cache
def position_id(owner, lower, upper, salt):
    # Position.calculatePositionKey packs address, int24, int24, bytes32.
    return keccak(owner + f"{lower % 2**24:06x}{upper % 2**24:06x}" + salt[2:])


def log_key(log):
    return int(log["blockNumber"], 16), int(log["logIndex"], 16)


def get_logs(chain, topic, lo, hi):
    rows = chain.rpc("eth_getLogs", [dict(address=MANAGER, topics=[topic, POOL],
                                          fromBlock=hex(lo), toBlock=hex(hi))])
    assert all(lo <= log_key(r)[0] <= hi and not r["removed"] and r["address"].lower() == MANAGER
               and r["topics"][:2] == [topic, POOL] for r in rows)
    return rows


def pool_history(chain, end):
    assert int(chain.rpc("eth_chainId", []), 16) == 1
    pool_slot = keccak(POOL + f"{6:064x}")
    def slot(h):
        return int(chain.rpc("eth_getStorageAt", [MANAGER, pool_slot, hex(h)]), 16)
    assert not slot(FIRST - 1) and slot(FIRST)
    (init,) = get_logs(chain, INIT, FIRST, FIRST)
    assert ["0x" + t[-40:] for t in init["topics"][2:]] == [TOKEN0, TOKEN1]
    assert V4["WORDS"](init["data"])[:3] == [500, 10, 0]
    assert chain.block(FIRST)[1] == init["blockHash"]
    def fetch(start):
        return get_logs(chain, MODIFY, start, min(start + 19_999, end))
    starts = range(FIRST, end + 1, 20_000)
    with ThreadPoolExecutor(max_workers=4) as executor:
        chunks = list(executor.map(fetch, starts))
    assert max(map(len, chunks)) < 1000  # Far below common RPC result-count ceilings.
    logs = sorted((log for group in chunks for log in group), key=log_key)
    assert len({log_key(l) for l in logs}) == len(logs) and log_key(logs[0]) > log_key(init)
    digest = sha256()
    changes = defaultdict(list)
    counts = Counter()
    for log in logs:
        lo, hi, delta, salt = V4["WORDS"](log["data"])
        lo, hi, delta = map(signed, (lo, hi, delta))
        assert lo < hi and lo % 10 == hi % 10 == 0
        k = "0x" + log["topics"][2][-40:], lo, hi, f"0x{salt:064x}"
        seq = changes[k]
        balance = (seq[-1][3] if seq else 0) + delta
        assert 0 <= balance < 2**128
        h, i = log_key(log)
        seq.append((h, i, delta, balance, log["transactionHash"]))
        counts["add" if delta > 0 else "remove" if delta < 0 else "poke"] += 1
        digest.update(json.dumps([h, i, log["blockHash"], log["transactionHash"], log["topics"], log["data"]],
                                 separators=(",", ":")).encode() + b"\n")
    return changes, dict(initBlock=FIRST, initTransaction=init["transactionHash"], initBlockHash=init["blockHash"],
                         lastBlock=end, lastBlockHash=chain.block(end)[1], chunkCount=len(chunks), maxLogsPerChunk=max(map(len, chunks)),
                         modificationCount=len(logs), changes=dict(counts), fullHistorySha256=digest.hexdigest())


def archive_window(chain, days, expected):
    start, end = days[0][0]["openingBlock"] + 1, days[-1][1]
    ordered = []
    for h in range(start, end + 1, 1000):
        ordered.extend(sorted(chain.events((h, min(h + 999, end))), key=log_key))
    digest = sha256()
    swaps, modifications, donations = [], [], []
    for log in ordered:
        h, i = log_key(log)
        assert not log["removed"] and log["address"].lower() == MANAGER and log["topics"][1] == POOL
        topic = log["topics"][0]
        digest.update(f"{h} {log['blockHash']} {log['logIndex']} {topic} {log['data']}\n".encode())
        if topic == SWAP:
            tick = signed(V4["WORDS"](log["data"])[4])
            swaps.append((h, i, tick, log["transactionHash"]))
        elif topic == MODIFY:
            modifications.append((h, i))
        else:
            assert topic == V4["DONATE"]
            donations.append((h, i))
    assert digest.hexdigest() == expected
    return swaps, modifications, donations


def calculate(args):
    chain = V4["Chain"](args.rpc, args.cache)
    early = read(RESEARCH / "v4-holdout/results.json")
    late = read(RESEARCH / "rangecall-v4/results.json")
    ordinary = read(RESEARCH / "v4-term-replay/results.json")
    cohorts = [
        ([(d["call"]["119"], d["floor"]["terminal"]) for d in early["daily"]], early["eventDigest"], args.early_cache),
        (list(zip(late["policies"]["119"], [d["terminal"] for d in ordinary["daily"]])), late["eventDigest"], args.late_cache),
    ]
    changes, history = pool_history(chain, cohorts[-1][0][-1][1])
    heights = {k: [e[0] for e in seq] for k, seq in changes.items()}
    first_open = cohorts[0][0][0][0]["openingBlock"]
    history["distinctCoreKeys"] = len(changes)
    positions, terms, checks = {}, [], []
    outstanding_keys = set()

    for days, digest, local in cohorts:
        source = V4["Chain"](args.rpc, local or args.cache)
        swaps, mods, donations = archive_window(source, days, digest)
        opening, terminal = days[0][0]["openingBlock"], days[-1][1]
        assert sorted(mods) == sorted((e[0], e[1]) for seq in changes.values() for e in seq if opening < e[0] <= terminal)
        assert not donations  # No fee-accruing donate to invalidate an otherwise untouched position.
        for ref, close in days:
            opening, bid = ref["openingBlock"], ref["bidBlock"]
            within = [s for s in swaps if opening < s[0] <= close]
            pre = [s[2] for s in within if s[0] <= bid]
            post = [s for s in within if s[0] > bid]
            def state(h):
                root, tick, _, _ = source.view("0xc815641c", h)
                return root, signed(tick)
            _, ot = state(opening)
            sqrt_bid, bt = state(bid)
            assert (pre[-1] if pre else ot) == bt
            _, last_tick = state(close)
            assert (post[-1][2] if post else bt) == last_tick
            bid_hash = source.block(bid)[1]
            observed = source.view("0xfa6793d5", bid)[0]  # StateView.getLiquidity(bytes32)
            reconstructed = 0
            day = dict(date=ref["date"], opening=opening, openingTick=ot, bid=bid, bidHash=bid_hash, bidTick=bt,
                       expiryBlock=close, outstanding=0, existingAtOpening=0, candidates=[])
            for key, seq in changes.items():
                a, b, z = [bisect.bisect_right(heights[key], h) for h in (opening, bid, close)]
                if b == 0 or seq[b-1][3] == 0:
                    continue
                units = seq[b-1][3]
                owner, lower, upper, salt = key
                day["outstanding"] += 1
                outstanding_keys.add(key)
                if lower <= bt < upper:
                    reconstructed += units
                if a == 0 or not seq[a-1][3] or any(not e[3] for e in seq[a:b]):
                    continue
                day["existingAtOpening"] += 1
                width = upper - lower
                if not (480 <= width <= 1010 and ot - upper >= 100 and bt - upper >= 50
                        and min([ot, *pre]) >= upper):
                    continue
                pid = position_id(*key)
                positions[pid] = dict(owner=owner, lower=lower, upper=upper, salt=salt, width=width,
                                      firstAddition=seq[0][0], firstTransaction=seq[0][4],
                                      quietThroughoutWindow=not any(e[0] > first_open and e[2] for e in seq))
                after = seq[b:z]
                first_zero = next((e for e in after if e[3] == 0), None)
                def touch(boundary):
                    s = next((s for s in post if s[2] < boundary), None)
                    if s is None:
                        return None
                    return dict(block=s[0], logIndex=s[1], tick=s[2], tx=s[3],
                                beforeFirstFullExit=first_zero is None or s[:2] < first_zero[:2])
                sl, su = sqrt_tick(lower), sqrt_tick(upper)
                base = units * (su - sl) // Q96
                notional = ceiling(ceiling(base * Q96, su) * Q96, su)
                increase = 100 * (Decimal(sqrt_bid)**2 / Decimal(su)**2 - 1)
                item = dict(positionId=pid, liquidity=str(units), wethWei=str(base), strikeUsdcAtoms=notional,
                            passesFinalistMinLot=notional >= MIN_LOT, reserveUsdcAtomsAt20Bps=ceiling(notional*20, 10_000),
                            coversTarget=base >= TARGET,
                            ticksFromBid=bt-upper, strikeAboveBidPct=str(increase.quantize(Decimal("0.0001"))),
                            positiveThroughClose=first_zero is None, reductions=sum(e[2]<0 for e in after),
                            additions=sum(e[2]>0 for e in after), firstExit=(dict(block=first_zero[0], logIndex=first_zero[1], tx=first_zero[4])
                                       if first_zero else None),
                            nearTouch=touch(upper), capTouch=touch(lower))
                checks.append((bid_hash, pid, units))
                day["candidates"].append(item)
            assert reconstructed == observed
            day["verifiedActiveLiquidity"] = str(observed)
            day["candidates"].sort(key=lambda k: k["positionId"])
            terms.append(day)
    def verify_position(row):
        bh, pid, expected = row
        data = "0xf0928f29" + POOL[2:] + pid[2:]
        actual = chain.rpc("eth_call", [dict(to=STATE, data=data), dict(blockHash=bh, requireCanonical=True)])
        assert int(actual, 16) == expected
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(verify_position, checks))
    history["distinctOutstandingAtAnyBid"] = len(outstanding_keys)
    return dict(pool=POOL, manager=MANAGER, stateView=STATE, history=history,
                eventDigests=[c[1] for c in cohorts], checkedPositionDays=len(checks),
                positions=positions, terms=terms)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rpc", default=os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet"))
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--early-cache", type=Path)
    parser.add_argument("--late-cache", type=Path)
    args = parser.parse_args()
    print(json.dumps(calculate(args), indent=2))
