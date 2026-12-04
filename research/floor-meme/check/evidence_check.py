#!/usr/bin/env python3
"""Recompute every day's lot, premium, claim, floor strike and holder / writer results with exact integer math
written here from docs/rangecall/SPEC.md and src/rangecall/RangeCallMath.sol (nothing imported from ../), then the
14-day means, and compare with the builder's evidence and summary.

  python3 -B research/floor-meme/check/evidence_check.py <evidence dir> <data-check json> --out <json>

Inputs taken from the evidence (state, not arithmetic): range ticks and liquidity, the deposit pulled, the bid
transaction's local timestamp, the decision mark sqrtPriceX96 (itself checked against the chain by data_check.py),
the exit amounts (writer / plain LP / live-exercise transfers). Everything else is recomputed.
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
Q96 = 2**96
D18 = Decimal(10) ** 18


def amount0_down(L, sA, sB):
    return ck.muldiv(L << 96, sB - sA, sB) // sA


def amount1_down(L, sA, sB):
    return ck.muldiv(L, sB - sA, Q96)


def strike_quote(n, sL):  # base is currency0
    return ck.muldiv_up(ck.muldiv_up(n, sL, Q96), sL, Q96)


def cap_quote(b, sL, sU):
    return ck.muldiv(ck.muldiv(b, sL, Q96), sU - sL, Q96)


def value_down(n, sP):
    return ck.muldiv(ck.muldiv(n, sP, Q96), sP, Q96)


def val(stock, quote, sP):
    """Exact rational value in quote units (not rounded) of a signed (stock, quote) vector at sqrt price sP."""
    return (Decimal(stock) * Decimal(sP) ** 2 / Decimal(2) ** 192 + Decimal(quote)) / D18


def auction(notional, cap, t, a0, a1, reserve_bps=20, mult=4):
    R = ck.muldiv_up(notional, reserve_bps, 10_000)
    S = min(cap, mult * R)
    S = max(S, R)
    return S - ck.muldiv(S - R, t - a0, a1 - a0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("evdir")
    ap.add_argument("data")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    ev = Path(a.evdir)
    data = {r["day"]: r for r in json.loads(Path(a.data).read_text())["days"]}
    rows, problems = [], []
    for f in sorted(ev.glob("2026-*.json")):
        e = json.loads(f.read_text())
        day = e["day"]
        rg = e["range"]
        tl, tu = rg["tickLower"], rg["tickUpper"]
        sL, sU = ck.sqrt_at_tick(tl), ck.sqrt_at_tick(tu)
        L = rg["lotLiquidity"]
        dep = e["deposits"]
        base0 = amount0_down(L, sL, sU)
        notional = strike_quote(base0, sL)
        floor_e = ck.muldiv_up(dep["rangeBase"], 2500, 10_000)
        spO = e["pricePath"]["marks"][0]["sqrtPriceX96"]
        assert e["pricePath"]["marks"][0]["kind"] == "opening"
        lot_value = val(dep["rangeBase"], 0, spO)
        row = dict(day=day, outcome=e["outcome"], base0=base0, notional=notional, floor=floor_e,
                   lotValueAtOpen=str(round(lot_value, 12)))
        chk = {}
        chk["floor"] = floor_e == dep["floorEscrowed"]
        chk["lotValue"] = abs(lot_value - Decimal(dep["lotValueAtOpenQuote"])) < Decimal("1e-17")
        au = e["auction"]
        sold = au.get("sold")
        spM = e["decision"]["markSqrtPriceX96"]
        usd = Decimal(data[day]["ethUsdDecision"])
        if sold:
            t = au["transaction"]["timestamp"]
            pA = auction(notional + strike_quote(floor_e, sL), cap_quote(base0 + floor_e, sL, sU), t, au["auctionStart"], au["auctionEnd"])
            pB = auction(notional, cap_quote(base0, sL, sU), t, au["auctionStart"], au["auctionEnd"])
            chk["base0"] = base0 in (au["hookA"]["lotBase0"],) and base0 == au["hookB"]["lotBase0"]
            chk["notional"] = notional == au["hookA"]["lotNotionalQuote"] == au["hookB"]["lotNotionalQuote"]
            chk["premiumA"] = pA == au["hookA"]["premiumPaid"]
            chk["premiumB"] = pB == au["hookB"]["premiumPaid"]
            row.update(premiumA=pA, premiumB=pB, premiumBpsA=float(Decimal(pA) / notional * 10000),
                       premiumBpsB=float(Decimal(pB) / notional * 10000))
        else:
            pA = pB = 0
        above = spM > sL
        oc = e["outcome"]
        if oc in ("void", "unsold"):
            hA = hB = Decimal(0)
            floor_to_holder = 0
        elif oc == "lapse":
            hA, hB = -Decimal(pA) / D18, -Decimal(pB) / D18
            floor_to_holder = 0
        elif oc == "knockOut":
            y = amount1_down(L, sL, sU)
            claim = min(cap_quote(base0, sL, sU), max(0, y - notional))
            ko = e["knockOut"]
            chk["claimA"] = claim == ko["claimFundedA"]
            chk["claimB"] = claim == ko["claimFundedB"]
            strike_floor = strike_quote(floor_e, sL)
            exact = Decimal(floor_e) * Decimal(sL) ** 2 / Decimal(2) ** 192
            focal = e["knockOutProof"]["focal"]
            chk["focalStrike"] = strike_floor == focal["executed"]["strike"] == focal["lensQuote"]["maxStrike"]
            chk["focalClaim"] = claim == focal["executed"]["claim"] == focal["lensQuote"]["claimAmount"]
            chk["strikeRoundsUp"] = Decimal(strike_floor) >= exact and Decimal(strike_floor) - exact < 2
            hB = (Decimal(claim) - pB) / D18
            if above:
                hA = val(floor_e, claim - strike_floor - pA, spM)
                floor_to_holder = floor_e
            else:
                hA = (Decimal(claim) - pA) / D18
                floor_to_holder = 0
            # focal branch numbers even when the rational branch is claim
            row["focalMinusControlAtMark"] = str(round(val(floor_e, -strike_floor, spM), 12))
            row.update(claim=claim, strikeFloor=strike_floor)
        elif oc == "liveExercise":
            def safe_net(tr):
                s = q = 0
                for x in tr:
                    if x["kind"] != "ERC20":
                        continue
                    sgn = 1 if x["to"] == "safe" else (-1 if x["from"] == "safe" else 0)
                    if x["token"] == e["symbol"]:
                        s += sgn * x["amount"]
                    else:
                        q += sgn * x["amount"]
                return s, q
            rA = e["rational"]["exerciseHookA"]
            rB = e["rational"]["exerciseTwinB"]
            sA, qA = safe_net(rA["transfers"])
            sB, qB = safe_net(rB["transfers"])
            hA, hB = val(sA, qA - pA, spM), val(sB, qB - pB, spM)
            floor_to_holder = sA - sB
            row.update(baseA=sA, quoteA=qA, baseB=sB, quoteB=qB)
        else:
            raise SystemExit("unknown outcome " + oc)
        sr = e["summaryRow"]
        chk["holderA"] = abs(hA - Decimal(sr["holderA_Quote"])) < Decimal("1e-17")
        chk["holderB"] = abs(hB - Decimal(sr["holderB_Quote"])) < Decimal("1e-17")
        # writer vs plain LP from the exit vectors
        x = e["rational"].get("exits") or e["rational"].get("writerVsPlainLP") or {}
        if "netA" in x:
            wA = val(x["netA"][0], x["netA"][1], spM) - val(x["netPlain"][0], x["netPlain"][1], spM)
            wB = val(x["netB"][0], x["netB"][1], spM) - val(x["netPlain"][0], x["netPlain"][1], spM)
        else:
            wA = wB = None
        if wA is not None:
            chk["writerA"] = abs(wA - Decimal(sr["writerA_vsPlain_Quote"])) < Decimal("1e-15")
            chk["writerB"] = abs(wB - Decimal(sr["writerB_vsPlain_Quote"])) < Decimal("1e-15")
            chk["pureTransfer"] = abs((hA - hB) + (wA - wB)) < Decimal("1e-15")
        row.update(holderA=hA, holderB=hB, writerA=wA, writerB=wB, floorToHolder=floor_to_holder,
                   holderA_bp=hA / lot_value * 10000, holderB_bp=hB / lot_value * 10000,
                   writerA_bp=(wA / lot_value * 10000) if wA is not None else None,
                   writerB_bp=(wB / lot_value * 10000) if wB is not None else None,
                   holderA_usd=hA * usd, holderB_usd=hB * usd,
                   writerA_usd=(wA * usd) if wA is not None else None, writerB_usd=(wB * usd) if wB is not None else None,
                   markAboveStrike=above, checks=chk)
        row["allChecks"] = all(chk.values())
        if not row["allChecks"]:
            problems.append((day, {k: v for k, v in chk.items() if not v}))
        rows.append(row)

    def mean(k, sub=None):
        xs = [r[k] for r in rows if (sub is None or sub(r))]
        return sum(xs) / len(xs), len(xs)
    sm = {}
    for k in ("holderA", "holderB", "writerA", "writerB", "holderA_bp", "holderB_bp", "writerA_bp", "writerB_bp",
              "holderA_usd", "holderB_usd", "writerA_usd", "writerB_usd"):
        m, n = mean(k)
        ms, ns = mean(k, lambda r: r["outcome"] in ("lapse", "knockOut", "liveExercise"))
        mk, nk = mean(k, lambda r: r["outcome"] == "knockOut") if any(r["outcome"] == "knockOut" for r in rows) else (None, 0)
        sm[k] = dict(all=str(round(m, 6)), n=n, sold=str(round(ms, 6)), nSold=ns,
                     knockOut=(str(round(mk, 6)) if mk is not None else None), nKO=nk)
    counts = {}
    for r in rows:
        counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1
    out = dict(evdir=ev.name, counts=counts, means=sm, floorMatteredDays=[r["day"] for r in rows if r["floorToHolder"]],
               problems=problems, rows=rows)
    Path(a.out).write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(dict(counts=counts, problems=problems, floorMattered=out["floorMatteredDays"]), default=str))
    for k, v in sm.items():
        print(k, v)
    for r in rows:
        print(r["day"], r["outcome"], "A %.6f B %.6f" % (r["holderA"], r["holderB"]),
              "wA", None if r["writerA"] is None else "%.6f" % r["writerA"], "prem bp A/B",
              r.get("premiumBpsA") and round(r["premiumBpsA"], 3), r.get("premiumBpsB") and round(r["premiumBpsB"], 3),
              "ok" if r["allChecks"] else "FAIL")


if __name__ == "__main__":
    main()
