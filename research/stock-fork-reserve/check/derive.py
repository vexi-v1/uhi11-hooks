#!/usr/bin/env python3
"""Verifier: recompute each cell's numbers from the raw receipts captured by drive.py only (Transfer, Swap, Sold and
Exercised logs, transaction inputs, eth_call balance reads). Imports nothing from the builder's folder.

  python3 research/stock-fork-reserve/check/derive.py   -> check/out/derived.json
"""
import json
from decimal import Decimal, getcontext
from pathlib import Path

getcontext().prec = 80
HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
STOCK = {"NVDA": "0xd0601ce157db5bdc3162bbac2a2c8af5320d9eec", "SPCX": "0x4a0e65a3eccec6dbe60ae065f2e7bb85fae35eea"}
PM = "0x8366a39cc670b4001a1121b8f6a443a643e40951"
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
SWAP = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"
SOLD = "0x2938a0a3a4a7c19c3a1fe6ef25340b7acd26dfac11de87836084d42fccc18656"
EXERCISED = "0xc603b0c02638e2a42c87318c53b18aec328aa5a527dd36dc5b55d3f5c650a64e"
Q96 = Decimal(2) ** 96


def words(hexdata):
    h = hexdata[2:]
    return [int(h[i:i + 64], 16) for i in range(0, len(h), 64)]


def signed(x):
    return x - 2**256 if x >= 2**255 else x


def addr(topic):
    return "0x" + topic[-40:]


def moves(rc, token):
    out = []
    for l in rc["logs"]:
        if l["address"].lower() == token and l["topics"] and l["topics"][0] == TRANSFER and len(l["topics"]) == 3:
            out.append((addr(l["topics"][1]), addr(l["topics"][2]), int(l["data"], 16)))
    return out


def net(rc, token, who):
    v = 0
    for f, t, a in moves(rc, token):
        if f == who:
            v -= a
        if t == who:
            v += a
    return v


def price(sqrt_x96, stock_is_c0):
    p = (Decimal(sqrt_x96) / Q96) ** 2
    return p * Decimal(10) ** 12 if stock_is_c0 else Decimal(10) ** 12 / p


def usd(x):
    return str((Decimal(x) / 10**6).quantize(Decimal("0.000001")))


def tx_conservation(t, tokens):
    """Per token: sum of log nets over non-zero addresses is 0, and each eth_call balance delta equals the log net."""
    rc = t["receipt"]
    res = {}
    for tok in tokens:
        mv = moves(rc, tok)
        nets = {}
        minted = 0
        for f, to, a in mv:
            if int(f, 16) == 0:
                minted += a
            else:
                nets[f] = nets.get(f, 0) - a
            if int(to, 16) == 0:
                minted -= a
            else:
                nets[to] = nets.get(to, 0) + a
        reads = {r["who"]: r["after"] - r["before"] for r in t["balanceReads"] if r["token"] == tok}
        res[tok] = dict(sumOfNets=sum(nets.values()), mintMinusBurn=minted,
                        ethCallDeltasEqualLogNets=all(reads.get(w, None) == v for w, v in nets.items()),
                        addresses=sorted(nets))
    return res


def derive_symbol(raw, sym):
    txs = [t for t in raw["txs"] if t["label"] and (t["label"].startswith(sym + ".") or t["label"] == "safe.create")]
    by = {}
    for t in raw["txs"]:
        if t["label"] and t["label"].startswith(sym + "."):
            by.setdefault(t["label"], []).append(t)
    one = lambda lab: by[lab][-1]
    acc = raw["post"]["accounts"]
    admin, writer, plain, trader, owner = acc[:5]
    stock = STOCK[sym]
    stock_is_c0 = int(stock, 16) < int(USDG, 16)
    bid = one(f"{sym}.safe.bid")
    safe = bid["to"]
    r = {"safe": safe, "writer": writer, "plainLP": plain}

    # series terms from openSeries calldata: (int24 lo, int24 hi, uint40 start, uint40 end, uint40 expiry, uint16 reserveBps, uint128 cap)
    op = one(f"{sym}.series.open")
    w = words("0x" + op["input"][10:])
    lo, hi, a_start, a_end, expiry, reserve_bps = signed(w[0]), signed(w[1]), w[2], w[3], w[4], w[5]
    strike_edge = lo if stock_is_c0 else hi  # stock price rises with tick if stock is currency0
    r["series"] = dict(tickLower=lo, tickUpper=hi, auctionStart=a_start, auctionEnd=a_end, expiry=expiry,
                       reserveBpsInCalldata=reserve_bps, strikeEdgeTick=strike_edge,
                       strikeK1USDG=str(round(price(int(Decimal(1.0001) ** (Decimal(strike_edge) / 2) * Q96), stock_is_c0), 2)))

    # premium: Safe's USDG out in the bid tx, and the Sold event
    prem = -net(bid["receipt"], USDG, safe)
    (sold,) = [l for l in bid["receipt"]["logs"] if l["topics"][0] == SOLD]
    sw = words(sold["data"])
    r["bid"] = dict(tx=bid["receipt"]["transactionHash"], blockTimestamp=bid["blockTimestamp"],
                    secondsAfterAuctionStart=bid["blockTimestamp"] - a_start, status=int(bid["receipt"]["status"], 16),
                    premiumFromTransferLogs=prem, soldEventPrice=sw[0], base0=sw[1], notional=sw[2],
                    premiumUSDG=usd(prem), premiumBpsOfNotional=str(round(Decimal(prem) * 10000 / sw[2], 4)),
                    gas=int(bid["receipt"]["gasUsed"], 16))
    base0 = sw[1]

    # floor escrow: writer deposit stock minus plain LP deposit stock (Transfer logs)
    wdep = -net(one(f"{sym}.writer.deposit")["receipt"], stock, writer)
    pdep = -net(one(f"{sym}.plain.deposit")["receipt"], stock, plain)
    floor_in = wdep - pdep
    r["deposits"] = dict(writerStock=wdep, plainStock=pdep, floorIn=floor_in,
                         writerUSDG=-net(one(f"{sym}.writer.deposit")["receipt"], USDG, writer),
                         plainUSDG=-net(one(f"{sym}.plain.deposit")["receipt"], USDG, plain))

    # decision mark: last path replay swap on the twin (Swap event sqrtPriceX96, tick)
    path_twin = [t for lab, ts in by.items() if ".path." in lab and lab.endswith(".twin") for t in ts]
    path_twin.sort(key=lambda t: int(t["receipt"]["blockNumber"], 16))
    last = path_twin[-1]
    (sl,) = [l for l in last["receipt"]["logs"] if l["address"].lower() == PM and l["topics"][0] == SWAP]
    sv = words(sl["data"])
    mark_sqrt, mark_tick = sv[2], signed(sv[4])
    mark = price(mark_sqrt, stock_is_c0)
    above = (mark_tick > strike_edge) if stock_is_c0 else (mark_tick < strike_edge)
    r["decision"] = dict(markSqrtPriceX96=mark_sqrt, markTick=mark_tick, markUSDG=str(round(mark, 6)),
                         markAboveStrike=above, pathSwapsOnTwin=len(path_twin))

    pw = one(f"{sym}.plain.withdraw")["receipt"]
    plain_out = [net(pw, stock, plain), net(pw, USDG, plain)]
    rd = one(f"{sym}.writer.redeem")["receipt"]
    writer_out = [net(rd, stock, writer), net(rd, USDG, writer)]
    wc = (Decimal(writer_out[0] - plain_out[0] - floor_in) / 10**18 * mark + Decimal(writer_out[1] - plain_out[1]) / 10**6)
    r["writer"] = dict(writerRedeemed=writer_out, plainWithdrew=plain_out,
                       writerMinusComparatorUSDG=str(round(wc, 6)),
                       writerMinusComparatorMinusPremiumUSDG=str(round(wc - Decimal(prem) / 10**6, 6)),
                       redeemOnFinalChain=None)

    cons = {}
    if above:
        foc = one(f"{sym}.safe.exerciseAndTopUp")
        alt = one(f"{sym}.safe.cashThenSpot")
        f_usdg, f_stock = -net(foc["receipt"], USDG, safe), net(foc["receipt"], stock, safe)
        a_usdg, a_stock = -net(alt["receipt"], USDG, safe), net(alt["receipt"], stock, safe)
        (ex,) = [l for l in foc["receipt"]["logs"] if l["topics"][0] == EXERCISED]
        bought, strike, claim, close_sqrt = words(ex["data"])
        allspot_noright = None
        saving = a_usdg - f_usdg
        r["holder"] = dict(focalTx=foc["receipt"]["transactionHash"], focalGas=int(foc["receipt"]["gasUsed"], 16),
                           focalNetUSDGOut=f_usdg, focalStockIn=f_stock, altNetUSDGOut=a_usdg, altStockIn=a_stock,
                           bothBuyBase0=(f_stock == a_stock == base0),
                           exercised=dict(baseBought=bought, strike=strike, claim=claim),
                           exerciseCloseSqrtEqualsLastPathMark=(close_sqrt == mark_sqrt),
                           holderVsAlternativeUSDG=usd(saving), afterOwnPremiumUSDG=usd(saving - prem),
                           # the holder's result against not buying the right at all: an all-spot buy of base0 costs
                           # (alternative USDG out + claim) at the same parent, since the alternative's cash claim is
                           # itself a payoff of the right
                           vsNoRightAfterPremiumUSDG=usd(a_usdg + claim - f_usdg - prem),
                           writerIdentity=(writer_out == [plain_out[0] + floor_in - bought, plain_out[1] + prem + strike - claim]))
        cons["focal"] = tx_conservation(foc, [stock, USDG])
        cons["alternative"] = tx_conservation(alt, [stock, USDG])
    else:
        foc = one(f"{sym}.safe.allSpot")
        alt = one(f"{sym}.safe.cashThenSpot")
        irr = one(f"{sym}.safe.exerciseAllBelowStrike")
        cl = one(f"{sym}.series.close")
        f_usdg, f_stock = -net(foc["receipt"], USDG, safe), net(foc["receipt"], stock, safe)
        i_usdg, i_stock = -net(irr["receipt"], USDG, safe), net(irr["receipt"], stock, safe)
        (ex,) = [l for l in irr["receipt"]["logs"] if l["topics"][0] == EXERCISED]
        bought, strike, claim, close_sqrt = words(ex["data"])
        r["holder"] = dict(focalTx=foc["receipt"]["transactionHash"], focalGas=int(foc["receipt"]["gasUsed"], 16),
                           focalNetUSDGOut=f_usdg, focalStockIn=f_stock, focalBuysBase0=(f_stock == base0),
                           altStatus=int(alt["receipt"]["status"], 16), altLogs=len(alt["receipt"]["logs"]),
                           altGas=int(alt["receipt"]["gasUsed"], 16),
                           holderVsAlternativeUSDG="0 (the alternative reverts; the effective alternative is the same all-spot buy)",
                           afterOwnPremiumUSDG=usd(-prem),
                           belowStrikeExercise=dict(tx=irr["receipt"]["transactionHash"], gas=int(irr["receipt"]["gasUsed"], 16),
                                                    usdgPaid=i_usdg, stockIn=i_stock, strike=strike, claim=claim,
                                                    strikePerTokenUSDG=str(round(Decimal(strike) / Decimal(i_stock) * 10**12, 6)),
                                                    costVsMidMarkUSDG=str(round(Decimal(i_usdg) / 10**6 - Decimal(i_stock) / 10**18 * mark, 6)),
                                                    allSpotPerTokenUSDG=str(round(Decimal(f_usdg) / Decimal(f_stock) * 10**12, 6))),
                           closeGas=int(cl["receipt"]["gasUsed"], 16), redeemGas=int(rd["gasUsed"], 16),
                           writerIdentity=(writer_out == [plain_out[0] + floor_in, plain_out[1] + prem]))
        cons["focal"] = tx_conservation(foc, [stock, USDG])
        cons["belowStrikeExercise"] = tx_conservation(irr, [stock, USDG])
        cons["close"] = tx_conservation(cl, [stock, USDG])

    # failing/negative txs: status 0 and no logs
    r["statusZeroTxs"] = {t["label"]: dict(status=int(t["receipt"]["status"], 16), logs=len(t["receipt"]["logs"]),
                                           gas=int(t["receipt"]["gasUsed"], 16))
                          for lab, ts in by.items() for t in ts if int(t["receipt"]["status"], 16) == 0}
    # two-bid cell
    if f"{sym}.bidderB.bid" in by:
        b = one(f"{sym}.bidderB.bid")
        r["bidderB"] = dict(status=int(b["receipt"]["status"], 16), gas=int(b["receipt"]["gasUsed"], 16),
                            logs=len(b["receipt"]["logs"]), blockTimestamp=b["blockTimestamp"],
                            secondsAfterAuctionStart=b["blockTimestamp"] - a_start,
                            maxPrice=words("0x" + b["input"][10:])[1])

    # lifecycle: Transfer logs of this symbol's stock and USDG on the final chain, from after funding to the end
    idx = [i for i, t in enumerate(raw["txs"]) if t["label"] and t["label"].startswith(sym + ".")]
    first_blk = int(raw["txs"][idx[0]]["receipt"]["blockNumber"], 16)
    # funding is not a tx; the lifecycle window starts at the first approve of this symbol
    appr = [t for t in by.get(f"{sym}.approve", [])]
    life_from = min(int(t["receipt"]["blockNumber"], 16) for t in appr)
    life_to = max(int(t["receipt"]["blockNumber"], 16) for lab, ts in by.items() for t in ts)
    fl = [l for l in raw["post"]["finalChainTransferLogs"] if life_from <= int(l["blockNumber"], 16) <= life_to
          and l["address"].lower() in (stock, USDG)]
    nets = {}
    for l in fl:
        tok = l["address"].lower()
        a = int(l["data"], 16)
        for who, sg in ((addr(l["topics"][1]), -1), (addr(l["topics"][2]), 1)):
            if int(who, 16):
                nets[(tok, who)] = nets.get((tok, who), 0) + sg * a
    life_sum = {tok: sum(v for (t, _), v in nets.items() if t == tok) for tok in (stock, USDG)}
    cons["lifecycle"] = dict(blocks=[life_from, life_to], transferLogs=len(fl), sumOfNetsStock=life_sum[stock],
                             sumOfNetsUSDG=life_sum[USDG], firstTxBlock=first_blk)
    r["conservation"] = cons
    return r


def main():
    res = {}
    for d in sorted(OUT.iterdir()):
        if not (d / "raw.json").exists():
            continue
        raw = json.loads((d / "raw.json").read_text())
        syms = raw["cell"]["tokens"].split(",")
        res[d.name] = {s: derive_symbol(raw, s) for s in syms}
    (OUT / "derived.json").write_text(json.dumps(res, indent=1) + "\n")
    for cell, v in res.items():
        for s, r in v.items():
            h = r["holder"]
            print(cell, s, "premium", r["bid"]["premiumUSDG"], r["bid"]["premiumBpsOfNotional"], "+%ds" % r["bid"]["secondsAfterAuctionStart"],
                  "| holder", h["holderVsAlternativeUSDG"], "after", h["afterOwnPremiumUSDG"],
                  "| W-C", r["writer"]["writerMinusComparatorUSDG"], "W-C-P", r["writer"]["writerMinusComparatorMinusPremiumUSDG"],
                  "| focal", h["focalTx"][:10], h["focalGas"], "| mark", r["decision"]["markUSDG"], "K1", r["series"]["strikeK1USDG"],
                  "above", r["decision"]["markAboveStrike"], "| life", r["conservation"]["lifecycle"]["blocks"],
                  r["conservation"]["lifecycle"]["transferLogs"])


if __name__ == "__main__":
    main()
