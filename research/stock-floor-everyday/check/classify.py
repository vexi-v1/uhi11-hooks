#!/usr/bin/env python3
"""Re-classify every token-day from the raw archive data that archive.py fetched, and compare with run1.

Own rules, taken from PREREG.json and from src/rangecall/RangeCallHook.sol (_reached, _distance,
MIN_BID_DISTANCE_TICKS = 50); no import of the builder's code. Writes out/classify.json.

  VCHECK_DIR=<scratch> python3 research/stock-floor-everyday/check/classify.py
"""
from decimal import Decimal, getcontext
import gzip
import json
import os
from pathlib import Path

getcontext().prec = 80
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RAW = Path(os.environ["VCHECK_DIR"]) / "raw"
PREREG = json.loads((ROOT / "PREREG.json").read_text())
DAYS = PREREG["days"]["list"]
B0 = {s: PREREG["pools"][s]["stockIsCurrency0"] for s in ("NVDA", "SPCX")}
MIN_BID_DISTANCE = 50
REPLAY_HEAD = 129185073
K = [0xfff97272373d413259a46990580e213a, 0xfff2e50f5f656932ef12357cf3c7fdcc, 0xffe5caca7e10e4e61c3624eaa0941cd0,
     0xffcb9843d60f6159c9db58835c926644, 0xff973b41fa98c081472e6896dfb254c0, 0xff2ea16466c96a3843ec78b326b52861,
     0xfe5dee046a99a2a811c461f1969c3053, 0xfcbe86c7900a88aedcffc83b479aa3a4, 0xf987a7253ac413176f2b074cf7815e54,
     0xf3392b0822b70005940c7a398e4b70f3, 0xe7159475a2c29b7443b29c7fa6e889d9, 0xd097f3bdfd2022b8845ad8f792aa5825,
     0xa9f746462d870fdf8a65dc1f90e061e5, 0x70d869a156d2a1b890bb3df62baf32f7, 0x31be135f97d08fd981231505542fcfa6,
     0x9aa508b5b7a84e1c677de54f3e99bc9, 0x5d6af8dedb81196699c329225ee604, 0x2216e584f5fa1ea926041bedfe98,
     0x48a170391f7dc42444e8fa2]


def sqrt_at(tick):
    """TickMath.getSqrtPriceAtTick (v4-core), exact."""
    a = abs(tick)
    p = 0xfffcb933bd6fad37aa2d162d1a594001 if a & 1 else 1 << 128
    for i, k in enumerate(K):
        if a & (2 << i):
            p = (p * k) >> 128
    if tick > 0:
        p = (2**256 - 1) // p
    return (p + (1 << 32) - 1) >> 32


def usdg(sqrt, b0):
    p = (Decimal(sqrt) / 2**96) ** 2
    return p * 10**12 if b0 else Decimal(10**12) / p


def geometry(open_tick, b0):
    u = open_tick if b0 else -open_tick
    center = -((-u) // 10) * 10  # ceil(u / 10) * 10
    near, far = center + 200, center + 690
    if b0:
        return dict(center=center, tickLower=near, tickUpper=far, strikeTick=near, capTick=far)
    return dict(center=center, tickLower=-far, tickUpper=-near, strikeTick=-near, capTick=-far)


def reached(tick, entry_tick, b0):
    """RangeCallHook._reached."""
    return tick >= entry_tick if b0 else tick < entry_tick


def distance(tick, g, b0):
    """RangeCallHook._distance."""
    return g["tickLower"] - tick if b0 else tick - g["tickUpper"]


def classify(sym, day):
    b0 = B0[sym]
    raw = json.load(gzip.open(RAW / f"{sym}-{day}.json.gz", "rt"))
    bnd = json.loads((RAW / f"bounds-{day}.json").read_text())
    s0 = raw["slot0"]
    swaps = raw["swaps"]
    open_sqrt, open_tick = int(s0["opening"][1]), s0["opening"][2]
    g = geometry(open_tick, b0)
    entry = next((r for r in swaps if r[0] <= bnd["bid"] and reached(r[3], g["strikeTick"], b0)), None)
    bid_tick = s0["bid"][2]
    cap = next((r for r in swaps if r[0] > bnd["bid"] and reached(r[3], g["capTick"], b0)), None)
    dec_sqrt, dec_tick = int(s0["decision"][1]), s0["decision"][2]
    strike_sqrt = sqrt_at(g["strikeTick"])
    above_by_price = dec_sqrt > strike_sqrt if b0 else dec_sqrt < strike_sqrt
    above_by_tick = reached(dec_tick, g["strikeTick"], b0)
    if entry:
        outcome = "void"
    elif distance(bid_tick, g, b0) < MIN_BID_DISTANCE:
        outcome = "unsold"
    elif cap:
        outcome = "knockOut"
    else:
        outcome = "liveExercise" if above_by_tick else "lapse"
    # consistency of the fetched logs with slot0: last swap at or before each mark block
    cont = []
    for k, (blk, sq, tk) in s0.items():
        if k == "opening":
            continue
        before = [r for r in swaps if r[0] <= blk]
        exp = int(before[-1][2]) if before else open_sqrt
        cont.append(exp == int(sq))
    return dict(
        symbol=sym, day=day, outcome=outcome, boundaries={k: bnd[k] for k in ("opening", "bid", "decision")},
        hours=bnd["hours"], headerChecks=bnd["headerChecks"], geometry=g, openTick=open_tick, openSqrt=str(open_sqrt),
        openUSDG=str(usdg(open_sqrt, b0)), strikeUSDG=str(usdg(strike_sqrt, b0)),
        bidTick=bid_tick, bidDistance=distance(bid_tick, g, b0),
        entrySwap=entry and dict(block=entry[0], logIndex=entry[1], sqrt=entry[2], tick=entry[3], tx=entry[5]),
        capSwap=cap and dict(block=cap[0], logIndex=cap[1], sqrt=cap[2], tick=cap[3], tx=cap[5]),
        decisionSqrt=str(dec_sqrt), decisionTick=dec_tick, decisionUSDG=str(usdg(dec_sqrt, b0)),
        markAboveStrikeByPrice=above_by_price, markAboveStrikeByTick=above_by_tick,
        swaps=len(swaps), swapsUpToReplayHead=sum(1 for r in swaps if r[0] <= REPLAY_HEAD),
        slot0=s0, logsMatchSlot0=f"{sum(cont)}/{len(cont)}")


def compare(c, e):
    diffs = []
    pp = e["pricePath"]
    b = pp["boundaries"]
    for k in ("opening", "bid", "decision"):
        if b[k] != c["boundaries"][k]:
            diffs.append(f"boundary {k}: run1 {b[k]} here {c['boundaries'][k]}")
    for k, v in c["hours"].items():
        if b["hours"][k] != v:
            diffs.append(f"boundary {k}: run1 {b['hours'][k]} here {v}")
    if e["outcome"] != c["outcome"]:
        diffs.append(f"outcome: run1 {e['outcome']} here {c['outcome']}")
    g = pp["geometry"]
    if (g["tickLower"], g["tickUpper"]) != (c["geometry"]["tickLower"], c["geometry"]["tickUpper"]):
        diffs.append("geometry")
    marks = {m["kind"]: m for m in pp["marks"]}
    for k, (blk, sq, tk) in c["slot0"].items():
        m = marks[k]
        if (m["block"], m["sqrtPriceX96"], m["tick"]) != (blk, int(sq), tk):
            diffs.append(f"mark {k}: run1 {(m['block'], m['sqrtPriceX96'], m['tick'])} here {(blk, sq, tk)}")
    for k in ("entrySwap", "capSwap"):
        mine, theirs = c[k], marks.get(k)
        if bool(mine) != bool(theirs):
            diffs.append(f"{k} presence: run1 {bool(theirs)} here {bool(mine)}")
        elif mine and ((theirs["block"], theirs["logIndex"], theirs["sqrtPriceX96"], theirs["tick"],
                        theirs.get("transactionHash")) != (mine["block"], mine["logIndex"], int(mine["sqrt"]), mine["tick"], mine["tx"])):
            diffs.append(f"{k}: run1 {(theirs['block'], theirs['logIndex'], theirs['tick'], theirs.get('transactionHash'))} "
                         f"here {(mine['block'], mine['logIndex'], mine['tick'], mine['tx'])}")
    if pp["realSwapPath"]["swapsInTerm"] != c["swaps"]:
        diffs.append(f"swapsInTerm: run1 {pp['realSwapPath']['swapsInTerm']} here {c['swaps']}")
    if e["auction"] and e["auction"].get("distanceToStrikeTicks") is not None and e["auction"]["distanceToStrikeTicks"] != c["bidDistance"]:
        diffs.append(f"bid distance: run1 {e['auction']['distanceToStrikeTicks']} here {c['bidDistance']}")
    if e["outcome"] in ("liveExercise", "lapse", "knockOut"):
        if e["decision"]["markAboveStrike"] != c["markAboveStrikeByPrice"]:
            diffs.append("mark above strike (price) differs")
    return diffs


def main():
    out, summary = [], {}
    for s in ("NVDA", "SPCX"):
        counts = {}
        for d in DAYS:
            c = classify(s, d)
            e = json.loads((ROOT / "evidence/run1" / s / f"{d}.json").read_text())
            c["diffsVsRun1"] = compare(c, e)
            c.pop("slot0")
            out.append(c)
            counts[c["outcome"]] = counts.get(c["outcome"], 0) + 1
        mine = [c for c in out if c["symbol"] == s]
        summary[s] = dict(counts=counts, days=len(mine), daysWithDiffs=[c["day"] for c in mine if c["diffsVsRun1"]],
                          swaps=sum(c["swaps"] for c in mine), swapsUpToReplayHead=sum(c["swapsUpToReplayHead"] for c in mine),
                          logsMatchSlot0=all(c["logsMatchSlot0"].split("/")[0] == c["logsMatchSlot0"].split("/")[1] for c in mine),
                          slot0MarksChecked=sum(int(c["logsMatchSlot0"].split("/")[1]) for c in mine),
                          headerChecks=all(all(c["headerChecks"].values()) for c in mine),
                          priceVsTickRuleDisagree=[c["day"] for c in mine if c["markAboveStrikeByPrice"] != c["markAboveStrikeByTick"]],
                          outcomes={c["day"]: c["outcome"] for c in mine})
    req = json.loads((RAW / "requests.json").read_text()) if (RAW / "requests.json").exists() else None
    (HERE / "out").mkdir(exist_ok=True)
    (HERE / "out" / "classify.json").write_text(json.dumps(dict(summary=summary, archiveRequests=req, days=out), indent=1) + "\n")
    print(json.dumps({s: {k: v for k, v in x.items() if k != "outcomes"} for s, x in summary.items()}, indent=1))
    for c in out:
        if c["diffsVsRun1"]:
            print(c["symbol"], c["day"], c["diffsVsRun1"])


if __name__ == "__main__":
    main()
