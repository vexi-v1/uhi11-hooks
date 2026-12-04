#!/usr/bin/env python3
"""Knock-out day 2026-11-23 from the verifier's raw re-run receipts (all branches, including reverted ones):
claim funded (KnockedOut log), escrow (writer A deposit minus writer B deposit), focal strike (Exercised log),
focal minus control at the mark and after premiums, the failing transactions, and the archive latch swap.
Own arithmetic; mark price from out/classify.json (archive slot0). Writes out/ko_check.json.

  python3 research/stock-floor-everyday/check/ko_check.py
"""
from decimal import Decimal, getcontext
import gzip
import json
from pathlib import Path

getcontext().prec = 80
HERE = Path(__file__).resolve().parent
PREREG = json.loads((HERE.parent / "PREREG.json").read_text())
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
T20 = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
SOLD = "0x2938a0a3a4a7c19c3a1fe6ef25340b7acd26dfac11de87836084d42fccc18656"
EXERCISED = "0xc603b0c02638e2a42c87318c53b18aec328aa5a527dd36dc5b55d3f5c650a64e"
KNOCKED = "0xcc871e0c45a61a8daadb525c8f2b6b779c1a65cdda954770370386f353bcc04d"
CLASSIFY = {(c["symbol"], c["day"]): c for c in json.loads((HERE / "out/classify.json").read_text())["days"]}


def words(data):
    h = data[2:]
    return [int(h[i:i + 64], 16) for i in range(0, len(h), 64)]


def net(rc, who, token):
    s = 0
    for l in rc["logs"]:
        if l["topics"] and l["topics"][0] == T20 and len(l["topics"]) == 3 and l["address"].lower() == token:
            v = int(l["data"], 16)
            s += v if "0x" + l["topics"][2][-40:] == who else 0
            s -= v if "0x" + l["topics"][1][-40:] == who else 0
    return s


out = {}
for sym in ("NVDA", "SPCX"):
    raw = json.load(gzip.open(HERE / "out/rerun" / sym / "2026-11-23.raw.json.gz", "rt"))
    stock = PREREG["pools"][sym]["stock"]
    tx = {}
    for e in raw["stream"]:
        if e["event"] == "tx":
            tx.setdefault(e["label"], e)  # first occurrence of each label
    admin, writer_a, writer_b, plain_lp, trader, owner = raw["actors"]
    safe = tx["safe.approvals"]["tx"]["to"].lower()
    hook_a = tx["writerA.deposit"]["tx"]["to"].lower()
    P = Decimal(CLASSIFY[(sym, "2026-11-23")]["decisionUSDG"])
    prem = {l["address"].lower(): words(l["data"])[0] for l in tx["safe.bids"]["receipt"]["logs"] if l["topics"][0] == SOLD}
    ko = [(e["label"], words(l["data"])) for e in raw["stream"] if e["event"] == "tx" for l in e["receipt"]["logs"]
          if l["topics"][0] == KNOCKED]
    escrow = -net(tx["writerA.deposit"]["receipt"], writer_a, stock) + net(tx["writerB.deposit"]["receipt"], writer_b, stock)
    focal = tx["focal.exerciseFloorAfterKnockOut"]
    ctrl = tx["control.claimTwinB"]
    (ex,) = [words(l["data"]) for l in focal["receipt"]["logs"] if l["topics"][0] == EXERCISED]
    f_stock, f_usdg = net(focal["receipt"], safe, stock), net(focal["receipt"], safe, USDG)
    c_usdg = net(ctrl["receipt"], safe, USDG)
    at_mark = Decimal(f_stock) / 10**18 * P + Decimal(f_usdg - c_usdg) / 10**6
    after = at_mark - Decimal(prem[hook_a] - [v for k, v in prem.items() if k != hook_a][0]) / 10**6
    strike_sqrt_tick = CLASSIFY[(sym, "2026-11-23")]["geometry"]["strikeTick"]
    out[sym] = dict(
        knockedOutLogs=[dict(label=k, claimFunded=w[0]) for k, w in ko],
        claimFunded=str(Decimal(ko[0][1][0]) / 10**6),
        escrowFromDeposits=str(Decimal(escrow) / 10**18),
        focalHash=focal["hash"], focalGas=int(focal["receipt"]["gasUsed"], 16),
        focalBaseBought=str(Decimal(ex[0]) / 10**18), focalStrike=str(Decimal(ex[1]) / 10**6), focalClaim=str(Decimal(ex[2]) / 10**6),
        controlHash=ctrl["hash"], controlUSDG=str(Decimal(c_usdg) / 10**6), controlStock=net(ctrl["receipt"], safe, stock),
        markUSDG_archive=str(round(P, 6)), strikeUSDG_archive=CLASSIFY[(sym, "2026-11-23")]["strikeUSDG"][:12],
        focalMinusControlAtMark=str(round(at_mark, 6)), focalMinusControlAfterPremiums=str(round(after, 6)),
        failing={k: dict(hash=tx[k]["hash"], status=tx[k]["receipt"]["status"], logs=len(tx[k]["receipt"]["logs"]),
                         balancesUnchanged=all(b[0] == b[1] for t in tx[k]["balances"].values() for b in t.values()))
                 for k in ("fail.maxStrikeOneAtomLow", "fail.redeemWhileFloorPending")},
        pendingRedeemHashEqualsLapseRedeemHash=tx["fail.redeemWhileFloorPending"]["hash"] == tx["lapse.writerA.redeem"]["hash"],
        archiveCapSwap=CLASSIFY[(sym, "2026-11-23")]["capSwap"])
(HERE / "out/ko_check.json").write_text(json.dumps(out, indent=1) + "\n")
print(json.dumps(out, indent=1))
