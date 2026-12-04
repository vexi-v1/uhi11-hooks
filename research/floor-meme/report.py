#!/usr/bin/env python3
"""Print the per-day table and the knock-out proof lines of one evidence directory (for the README).

  python3 research/floor-meme/report.py research/floor-meme/evidence/4663-run1
"""
import json
import sys
from pathlib import Path


def z(x):
    return f"{float(x):.6f}"


def short(h):
    return f"`{h[:10]}…{h[-4:]}`"


def main(ev):
    ev = Path(ev)
    s = json.loads((ev / "summary.json").read_text())
    print("| Day | Outcome | Open | Strike | Cap | Mark (vs open) | Premium A / B | Floor to holder | Holder A / B | Writer A / B vs plain LP |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    days = sorted(p.stem for p in ev.glob("2026-*.json"))
    rows = {r["day"]: r for r in s["rows"]}
    for dday in days:
        r = rows.get(dday)
        if not r:
            x = json.loads((ev / f"{dday}.json").read_text())
            print(f"| {dday} | {x['outcome']} | | | | | | | | |")
            continue
        sel = json.loads((ev / f"{dday}.json").read_text())
        qd = sel["tokenMeta"]["quote"]["decimals"]
        bd = sel["tokenMeta"]["token"]["decimals"]
        prem = "no sale" if not r["sold"] else f"{r['premiumA'] / 10**qd:.6f} / {r['premiumB'] / 10**qd:.6f}"
        out = r["outcome"] + (f" ({r['bidRevertError']})" if r.get("bidRevertError") else "")
        print(f"| {dday} | {out} | {float(r['openQuote']):.6g} | {float(r['strikeQuote']):.6g} | {float(r['capQuote']):.6g} | "
              f"{float(r['markQuote']):.6g} ({float(r['markVsOpenPct']):+.2f}%) | {prem} | "
              f"{r['floorDelivered'] / 10**bd:,.6f} | {z(r['holderA_Quote'])} / {z(r['holderB_Quote'])} | "
              f"{z(r['writerA_vsPlain_Quote'])} / {z(r['writerB_vsPlain_Quote'])} |")
    print()
    print(json.dumps(s["summary"], indent=1))
    for dday in days:
        x = json.loads((ev / f"{dday}.json").read_text())
        if x.get("outcome") != "knockOut":
            continue
        k, pr = x["knockOut"], x["knockOutProof"]
        f = pr["focal"]
        print(f"\n{dday}: latch {k['mark']} real block {k['realBlock']} log {k['realLogIndex']} {k['realUtc']} tx {k['realTransaction']}")
        print(f"  local knock-out A {k['txHookA']['hash']} gas {k['txHookA']['gasUsed']}; claimFunded {k['claimFundedA']}")
        print(f"  focal {f['transaction']['hash']} gas {f['transaction']['gasUsed']} tokens {f['stockReceived']} strike {f['executed']['strike']} claim {f['executed']['claim']}"
              f" quote=exec {f['quoteEqualsExecution']} floorSettled {f['floorSettled']} phaseAfter {f['phaseAfter']}")
        print(f"  conservation {json.dumps({t: v['holds'] for t, v in f['conservation'].items()})}")
        c = pr["controlClaimTwinB"]
        print(f"  control twin B claim {c['transaction']['hash']} tokens {c['stockReceived']} quote {c['quoteNet']}")
        print(f"  fail maxStrike-1 {pr['failMaxStrikeOneAtomLow']['transaction']['hash']} {pr['failMaxStrikeOneAtomLow']['innerCallError']} unchanged {pr['failMaxStrikeOneAtomLow']['stateUnchanged']}")
        print(f"  fail redeem pending {pr['failRedeemWhileFloorPending']['transaction']['hash']} {pr['failRedeemWhileFloorPending']['error']} unchanged {pr['failRedeemWhileFloorPending']['stateUnchanged']}")
        h = pr["holderVsCashOnlyTwin"]
        print(f"  holder A-B at mark {h['focalMinusControlAtMarkQuote']} after premiums {h['focalMinusControlAfterPremiumsQuote']} (mark {h['markQuote']} strike {h['strikeQuote']})")
        w = pr["writerVsPlainLPFocalBranch"]
        print(f"  writer A vs plain+floor {w['writerAMinusPlainLPPlusHeldFloorQuote']} writer B vs plain {w['writerBMinusPlainLPQuote']} A-B {w['writerAMinusWriterBQuote']}")
        lc = pr["lifecycleConservationFocalBranch"]
        print(f"  lifecycle conservation logs {lc['transferLogs']} holds {[v['holds'] for kk, v in lc.items() if isinstance(v, dict) and 'holds' in v]}")
        print(f"  rational branch {x['rational'].get('branch')}")


if __name__ == "__main__":
    main(sys.argv[1])
