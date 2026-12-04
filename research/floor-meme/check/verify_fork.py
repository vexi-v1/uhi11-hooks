#!/usr/bin/env python3
"""Recompute the fork results of chosen days from raw receipts and raw calldata captured by capture.py.

  python3 -B research/floor-meme/check/verify_fork.py <raw json> <rerun evidence dir> <builder evidence dir> \
      <evidence_check json> --out <json>

Own decoder (no import from ../). Per day:
  * every replayed path swap on hook A / twin B / plain pool ends at the recorded real mark price (PoolManager Swap
    event sqrtPriceX96 == mark sqrtPriceX96; the marks were matched to the chain by data_check.py);
  * the first KnockedOut on each hook happens on the capSwap step; claimFunded equals the exact recomputation;
  * premiums from the Sold events equal the exact auction recomputation;
  * focal exerciseWithMinBase: inner calldata decoded from the Safe transaction; maxStrike == strikePaid and
    minClaim == claimAmount of the Exercised event (lens quote = execution); baseBought == floor; the Safe's ERC20
    deltas; per-token conservation (PoolManager ERC20 delta == net ERC6909 claims minted - burned);
  * failing transactions: maxStrike one atom low (inner call fails, no token moves), redeem while floor pending
    (status 0);
  * holder A / B at the decision mark from the raw Safe transfers of the rational branch, vs the builder's rows;
  * the rerun's summary rows vs the builder's run1 rows.
"""
import argparse
import json
import sys
from decimal import Decimal, getcontext
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ck  # noqa: E402

getcontext().prec = 80
T_ERC20 = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
T_6909 = "0x1b3d7edb2e9c0b0e7c525b20aaaef0f5940d2ed71663c7d39266ecafac728859"
T_V4SWAP = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"
T_EXER = "0xc603b0c02638e2a42c87318c53b18aec328aa5a527dd36dc5b55d3f5c650a64e"
T_KO = "0xcc871e0c45a61a8daadb525c8f2b6b779c1a65cdda954770370386f353bcc04d"
T_SOLD = "0x2938a0a3a4a7c19c3a1fe6ef25340b7acd26dfac11de87836084d42fccc18656"
T_OK = "0x442e715f626346e8c54381002da614f62bee8d27386535b2521ec8540898556e"
T_FAIL = "0x23428b18acfb3ea64b08dc0c1d296ea9c09702c09083ca5272e64d115b687d23"
PM = "0x8366a39cc670b4001a1121b8f6a443a643e40951"
PM_BY_QUOTE = {"0x0bd7d308f8e1639fab988df18a8011f41eacad73": "0x8366a39cc670b4001a1121b8f6a443a643e40951",
               "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2": "0x000000000004444c5dc75cb358380d2e3de08a90"}
D18 = Decimal(10) ** 18


def a20(t):
    return "0x" + t[-40:].lower()


def erc20(rc, tokens):
    out = []
    for l in rc["logs"]:
        if l["topics"][0] == T_ERC20 and l["address"].lower() in tokens and len(l["topics"]) == 3:
            out.append((l["address"].lower(), a20(l["topics"][1]), a20(l["topics"][2]), int(l["data"], 16)))
    return out


def net_of(rc, who, tokens):
    n = {t: 0 for t in tokens}
    for tok, f, t, amt in erc20(rc, tokens):
        if t == who:
            n[tok] += amt
        if f == who:
            n[tok] -= amt
    return n


def claims_delta(rc, currency_id_of):
    """Net ERC6909 claims minted minus burned on the PoolManager, per token."""
    d = {}
    for l in rc["logs"]:
        if l["address"].lower() == PM and l["topics"][0] == T_6909:
            frm, to, cid = a20(l["topics"][1]), a20(l["topics"][2]), "0x" + l["topics"][3][-40:]
            amt = ck.word(l["data"], 1)
            tok = currency_id_of.get(cid)
            if tok is None:
                continue
            if frm == "0x" + "00" * 20:
                d[tok] = d.get(tok, 0) + amt
            if to == "0x" + "00" * 20:
                d[tok] = d.get(tok, 0) - amt
    return d


def dyn_bytes(data_hex, head_word):
    """ABI dynamic bytes at the offset stored in head word `head_word` of `data_hex` (no selector)."""
    off = ck.word("0x" + data_hex, head_word)
    n = int(data_hex[2 * off: 2 * off + 64], 16)
    return data_hex[2 * off + 64: 2 * off + 64 + 2 * n]


def inner_calls(tx_input):
    """Decode a Safe execTransaction; return a list of (to, calldata hex without 0x). MultiSend is unpacked."""
    assert tx_input[:10] == "0x6a761202"
    body = tx_input[10:]
    to = "0x" + body[24:64]
    data = dyn_bytes(body, 2)
    op = ck.word("0x" + body, 3)
    if data[:8] == "8d80ff0a":  # multiSend(bytes)
        packed = dyn_bytes(data[8:], 0)
        out, i = [], 0
        while i < len(packed):
            tgt = "0x" + packed[i + 2: i + 42]
            ln = int(packed[i + 106: i + 170], 16)
            out.append((tgt, packed[i + 170: i + 170 + 2 * ln]))
            i += 170 + 2 * ln
        return out
    return [(to, data)] if op == 0 else [(to, data)]


def val(stock, quote, sP):
    return (Decimal(stock) * Decimal(sP) ** 2 / Decimal(2) ** 192 + Decimal(quote)) / D18


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("raw")
    ap.add_argument("rerun")
    ap.add_argument("builder")
    ap.add_argument("evcheck")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    raw = json.loads(Path(a.raw).read_text())["days"]
    mine = {r["day"]: r for r in json.loads(Path(a.evcheck).read_text())["rows"]}
    res = {}
    for day, txs in raw.items():
        e = json.loads((Path(a.rerun) / (day + ".json")).read_text())
        b = json.loads((Path(a.builder) / (day + ".json")).read_text())
        tok, quo = e["token"].lower(), e["quote"].lower()
        tokens = {tok, quo}
        global PM
        PM = PM_BY_QUOTE[quo]
        cid = {"0x" + tok[2:].rjust(40, "0")[-40:]: tok, "0x" + quo[2:].rjust(40, "0")[-40:]: quo}
        hookA, hookB = e["contracts"]["hookA"]["address"].lower(), e["contracts"]["hookB"]["address"].lower()
        by = {}
        for x in txs:
            by.setdefault(x["label"], []).append(x)
        out = {"outcome": e["outcome"]}
        # path replay: local post-swap price == recorded real mark price
        marks = {}
        for m in e["pricePath"]["marks"]:
            marks.setdefault(m["kind"], int(m["sqrtPriceX96"]))
        steps, bad, ko = 0, [], {}
        for x in txs:
            lab = x["label"] or ""
            if not lab.startswith("path."):
                continue
            kind = lab.split(".")[2]
            sw = [l for l in x["receipt"]["logs"] if l["address"].lower() == PM and l["topics"][0] == T_V4SWAP]
            if sw:
                steps += 1
                sp = ck.word(sw[-1]["data"], 2)
                if sp != marks[kind]:
                    bad.append(lab)
            for l in x["receipt"]["logs"]:
                if l["topics"][0] == T_KO and l["address"].lower() in (hookA, hookB):
                    ko.setdefault(l["address"].lower(), dict(label=lab, claimFunded=ck.word(l["data"], 0),
                                                             sqrtP=ck.word(l["data"], 1)))
        out["pathSwapsChecked"] = steps
        out["pathMismatches"] = bad
        # premiums
        bids = by.get("safe.bids", [])
        sold = {}
        for x in bids:
            for l in x["receipt"]["logs"]:
                if l["topics"][0] == T_SOLD:
                    sold[l["address"].lower()] = dict(premium=ck.word(l["data"], 0), base0=ck.word(l["data"], 1),
                                                      notional=ck.word(l["data"], 2))
        m = mine[day]
        out["premiums"] = dict(A=sold.get(hookA, {}).get("premium"), B=sold.get(hookB, {}).get("premium"),
                               matchExact=(sold.get(hookA, {}).get("premium") == m.get("premiumA")
                                           and sold.get(hookB, {}).get("premium") == m.get("premiumB")),
                               base0Match=sold.get(hookA, {}).get("base0") == m["base0"],
                               notionalMatch=sold.get(hookA, {}).get("notional") == m["notional"])
        safe = None
        if bids:
            safe = bids[0]["tx"]["to"].lower()
            pay = net_of(bids[0]["receipt"], safe, tokens)
            out["premiums"]["safeQuoteOutEqualsSum"] = -pay[quo] == (sold[hookA]["premium"] + sold[hookB]["premium"])
        spM = int(e["decision"]["markSqrtPriceX96"])
        if e["outcome"] == "knockOut":
            out["knockOut"] = ko
            out["knockOutOnCapSwapStep"] = all(v["label"].split(".")[2] == "capSwap" for v in ko.values()) and len(ko) == 2
            out["claimFundedExact"] = all(v["claimFunded"] == m["claim"] for v in ko.values())
            f = by["focal.exerciseFloorAfterKnockOut"][-1]
            calls = inner_calls(f["tx"]["input"])
            (tgt, cd), = [c for c in calls if c[1][:8] == "4a395768"]
            args = [ck.word("0x" + cd[8:], i) for i in range(5)]
            ex = [l for l in f["receipt"]["logs"] if l["topics"][0] == T_EXER and l["address"].lower() == hookA][0]
            bb, sp_, cl = ck.word(ex["data"], 0), ck.word(ex["data"], 1), ck.word(ex["data"], 2)
            sn = net_of(f["receipt"], safe, tokens)
            pmn = net_of(f["receipt"], PM, tokens)
            cd_ = claims_delta(f["receipt"], cid)
            out["focal"] = dict(
                target=tgt, targetIsHookA=tgt.lower() == hookA, args=dict(id=args[0], baseToBuy=args[1], minBase=args[2],
                                                                          minClaim=args[3], maxStrike=args[4]),
                exercised=dict(baseBought=bb, strikePaid=sp_, claim=cl), safeNet={k: v for k, v in sn.items()},
                lensEqualsExecution=(args[4] == sp_ and args[3] == cl and args[2] == bb),
                floorDelivered=sn[tok] == m["floor"] == bb, strikeExact=sp_ == m["strikeFloor"],
                safeQuoteNet=sn[quo] == cl - sp_,
                success=any(l["topics"][0] == T_OK for l in f["receipt"]["logs"]),
                conservation={t: pmn[t] == cd_.get(t, 0) for t in tokens})
            fl = by["fail.maxStrikeOneAtomLow"][-1]
            fcalls = inner_calls(fl["tx"]["input"])
            (_, fcd), = [c for c in fcalls if c[1][:8] == "4a395768"]
            fmax = ck.word("0x" + fcd[8:], 4)
            out["failMaxStrike"] = dict(maxStrikeIsOneLow=fmax == sp_ - 1, status=fl["receipt"]["status"],
                                        executionFailure=any(l["topics"][0] == T_FAIL for l in fl["receipt"]["logs"]),
                                        tokenMoves=len(erc20(fl["receipt"], tokens)))
            rp = by["fail.redeemWhileFloorPending"][0]
            out["failRedeem"] = dict(status=rp["receipt"]["status"], to=rp["tx"]["to"].lower() == hookA)
            cB = by["control.claimTwinB"][-1]
            out["controlClaimB"] = dict(safeNet=net_of(cB["receipt"], safe, tokens),
                                        ok=net_of(cB["receipt"], safe, tokens) == {tok: 0, quo: m["claim"]})
            # rational branch holder results from raw transfers
            if m["markAboveStrike"]:
                ra, rb = f, by["focalBranch.claimTwinB"][-1]
            else:
                ra, rb = by["rational.claimHookA"][-1], by["rational.claimTwinB"][-1]
            nA, nB = net_of(ra["receipt"], safe, tokens), net_of(rb["receipt"], safe, tokens)
            hA = val(nA[tok], nA[quo] - sold[hookA]["premium"], spM)
            hB = val(nB[tok], nB[quo] - sold[hookB]["premium"], spM)
        elif e["outcome"] == "liveExercise":
            hs = {}
            out["live"] = {}
            for nm, lab, hk in (("A", "live.exercise.hookA", hookA), ("B", "live.exercise.hookB", hookB)):
                x = by[lab][-1]
                calls = inner_calls(x["tx"]["input"])
                (tgt, cd), = [c for c in calls if c[1][:8] in ("4a395768",)]
                args = [ck.word("0x" + cd[8:], i) for i in range(5)]
                ex = [l for l in x["receipt"]["logs"] if l["topics"][0] == T_EXER and l["address"].lower() == hk][0]
                bb, sp_, cl = ck.word(ex["data"], 0), ck.word(ex["data"], 1), ck.word(ex["data"], 2)
                sn = net_of(x["receipt"], safe, tokens)
                pmn = net_of(x["receipt"], PM, tokens)
                cd_ = claims_delta(x["receipt"], cid)
                hs[nm] = val(sn[tok], sn[quo] - sold[hk]["premium"], spM)
                out["live"][nm] = dict(targetIsHook=tgt.lower() == hk, baseBought=bb, strikePaid=sp_, claim=cl,
                                       lensEqualsExecution=(args[4] == sp_ and args[3] == cl and args[2] == bb),
                                       safeBase=sn[tok] == bb, safeQuote=sn[quo] == cl - sp_,
                                       pmMinusClaims={t: pmn[t] - cd_.get(t, 0) for t in tokens})
            out["live"]["floorExtraBase"] = out["live"]["A"]["baseBought"] - out["live"]["B"]["baseBought"]
            out["live"]["floorExtraEqualsEscrow"] = out["live"]["floorExtraBase"] == m["floor"]
            hA, hB = hs["A"], hs["B"]
        elif e["outcome"] == "lapse":
            hA, hB = -Decimal(sold[hookA]["premium"]) / D18, -Decimal(sold[hookB]["premium"]) / D18
            # nothing else reaches the Safe after the bid
            later = [x for x in txs if x["label"] and not x["label"].startswith(("path.", "safe."))
                     and any(t == safe for _, f_, t, _ in erc20(x["receipt"], tokens) for t in [t])]
            out["safeReceivedAfterBid"] = [x["label"] for x in later]
        else:
            hA = hB = Decimal(0)
        out["holderRaw"] = dict(A=str(round(hA, 18)), B=str(round(hB, 18)))
        sr, br = e["summaryRow"], b["summaryRow"]
        out["holderRawMatchesBuilder"] = (abs(hA - Decimal(br["holderA_Quote"])) < Decimal("1e-17")
                                          and abs(hB - Decimal(br["holderB_Quote"])) < Decimal("1e-17"))
        out["rerunRowEqualsBuilderRow"] = sr == br
        # lifecycle: all ERC20 transfers of the day sum to zero per token (no mint/burn of either token)
        tot = {t: 0 for t in tokens}
        zero = 0
        for x in txs:
            for t_, f_, to_, amt in erc20(x["receipt"], tokens):
                if f_ == "0x" + "00" * 20 or to_ == "0x" + "00" * 20:
                    zero += 1
        out["zeroAddressTransfers"] = zero
        res[day] = out
        print(day, json.dumps(out, default=str)[:1500])
    Path(a.out).write_text(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    main()
