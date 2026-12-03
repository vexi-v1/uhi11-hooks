#!/usr/bin/env python3
"""Step 3: QuoterV2 quotes at real size for every eligible term (archive eth_call at the term's own blocks).

Per eligible term and size S (PREREG.json): D = S / opening price stock; A = 0.75 D.
  at the exercise block E: slot0; Q(A); Q(A - u_e); Q(A / 10); on delivery terms also Q(short), Q(short / 10)
  at the bid block B: slot0; exact input of the premium (u_e); Q(A) (descriptive)
Q(x) = QuoterV2.quoteExactOutputSingle(USDG -> stock, x, fee 500): USDG paid, fee and impact included.
Output: results/03-quotes.json (raw integers and decoded USD values per term x size).
"""
import dr_common as D
from callcache import CallCache
from rpcx import Rpc

Q2 = D.QUOTER_V2


def usd_price(sqrt, base0, dec, qdec):
    x = (sqrt / 2 ** 96) ** 2
    return (x if base0 else 1 / x) * 10 ** (dec - qdec)


def main():
    r = Rpc()
    cc = CallCache(r, "quotes")
    terms = D.read_json(D.RESULTS / "02-terms.json")
    pools = D.read_json(D.RESULTS / "00-quoter.json")["pools"]
    plan = []  # (sym, term, S, dict of amounts)
    for t in D.TOKENS:
        sym = t["symbol"]
        dec = pools[sym]["stockDecimals"]
        for tr in terms[sym]:
            if not tr.get("eligible"):
                continue
            for S in D.SIZES:
                Draw = int(S / tr["openPriceUsd"] * 10 ** dec)
                A = Draw * 3 // 4
                phys = tr["physicalBase"]
                short = 0 if phys >= D.TARGET - 1e-12 else max(0, A - int(phys * Draw))
                plan.append((t, tr, S, {"D": Draw, "A": A, "short": short,
                                        "prem": int(round(tr["premium"] * S * 10 ** pools[sym]["quoteDecimals"]))}))

    def q_out(t, amt, blk):
        return (Q2, D.q_exact_output_single(D.USDG, t["token"], amt), blk)

    def q_in(t, amt, blk):
        return (Q2, D.q_exact_input_single(D.USDG, t["token"], amt), blk)

    def slot0(t, blk):
        return (t["pool"], "0x" + D.SEL_SLOT0, blk)

    items = []
    for t, tr, S, a in plan:
        E, B = tr["lateBlock"], tr["bidBlock"]
        items += [slot0(t, E), slot0(t, B), q_in(t, a["prem"], B), q_out(t, a["A"], E), q_out(t, a["A"], B),
                  q_out(t, a["A"] // 10, E)]
        if a["short"] > 0:
            items += [q_out(t, a["short"], E), q_out(t, a["short"] // 10, E)]
    print("phase 1 items", len(items), flush=True)
    cc.fetch(items)

    def val(item):
        v = cc.get(*item)
        if v is None or v.startswith("ERR:"):
            return None, v
        return v, None

    items2 = []
    for t, tr, S, a in plan:
        v, _ = val(q_in(t, a["prem"], tr["bidBlock"]))
        a["ue"] = D.decode_quote(v)[0] if v else 0
        items2.append(q_out(t, a["A"] - a["ue"], tr["lateBlock"]))
    print("phase 2 items", len(items2), flush=True)
    cc.fetch(items2)

    out = {}
    for t, tr, S, a in plan:
        sym = t["symbol"]
        dec, qdec = pools[sym]["stockDecimals"], pools[sym]["quoteDecimals"]
        E, B = tr["lateBlock"], tr["bidBlock"]
        sE = int(D.words(cc.get(*slot0(t, E)))[0], 16)
        sB = int(D.words(cc.get(*slot0(t, B)))[0], 16)
        pE, pB = usd_price(sE, t["base0"], dec, qdec), usd_price(sB, t["base0"], dec, qdec)
        errs = []

        def quote(item):
            v, e = val(item)
            if e:
                errs.append(e)
                return None
            return D.decode_quote(v)[0] / 10 ** qdec

        rec = {"date": tr["date"], "S": S, "outcome": tr["outcome"], "D": a["D"], "A": a["A"], "short": a["short"],
               "ue": a["ue"], "premRaw": a["prem"], "pE": pE, "pB": pB,
               "pEpath": tr["latePriceRatio"] * tr["openPriceUsd"], "pBpath": tr["bidPriceRatio"] * tr["openPriceUsd"],
               "QA_E": quote(q_out(t, a["A"], E)), "QA_B": quote(q_out(t, a["A"], B)),
               "QA10_E": quote(q_out(t, a["A"] // 10, E)), "QAue_E": quote(q_out(t, a["A"] - a["ue"], E))}
        if a["short"] > 0:
            rec["Qshort_E"] = quote(q_out(t, a["short"], E))
            rec["Qshort10_E"] = quote(q_out(t, a["short"] // 10, E))
        else:
            rec["Qshort_E"] = rec["Qshort10_E"] = 0.0
        rec["errors"] = errs
        out.setdefault(sym, []).append(rec)
    D.write_json(D.RESULTS / "03-quotes.json", {"quoter": Q2, "note": "USD = USDG (6 decimals); stock amounts raw (18 decimals)", "tokens": out}, indent=None)
    nerr = sum(bool(x["errors"]) for v in out.values() for x in v)
    print("done; term-sizes", sum(len(v) for v in out.values()), "with quote errors", nerr, "rpc requests", r.n)


if __name__ == "__main__":
    main()
