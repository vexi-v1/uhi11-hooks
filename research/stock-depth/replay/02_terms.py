#!/usr/bin/env python3
"""Step 2 (offline): every daily term per token with the unchanged term() of research/stock-replay/02_replay.py.

Size-independent: eligibility, outcome, premium, marginal gross, physical fraction, blocks. Output:
results/02-terms.json (all offered days per token; money fields are fractions of the opening deposit value).
"""
from datetime import date, timedelta

import dr_common as D

R = D.load_replay_module()


def main():
    days = D.read_json(D.RESULTS / "01-days.json")
    q = D.read_json(D.RESULTS / "00-quoter.json")["pools"]
    last = date.fromisoformat(D.LAST_DAY)
    out = {}
    for t in D.TOKENS:
        sym = t["symbol"]
        rows = D.swaps(sym)
        path = R.Path(rows, t["base0"])
        scale = 10 ** (q[sym]["stockDecimals"] - q[sym]["quoteDecimals"])
        terms = []
        for key in sorted(days):
            d = date.fromisoformat(key)
            nxt = str(d + timedelta(days=1))
            if d > last or nxt not in days or "decision" not in days[key]:
                continue
            row = days[key]
            if row["opening"] < path.b[0]:
                continue
            x = R.term(path, key, row, days[nxt]["opening"], D.FEE)
            rec = {k: v for k, v in x.items() if not k.startswith("_")}
            if x.get("eligible"):
                rec.update(strike=x["_strike"], capCash=x["_capCash"], gross=x["_gross"], premium=x["premiumBp"] / 1e4,
                           cash=x.get("cashClaim", 0.0) / 1e4)
            rec["openPriceUsd"] = x["openPrice"] * scale
            rec["weekend"] = d.weekday() >= 5
            terms.append(rec)
        el = [r for r in terms if r.get("eligible")]
        out[sym] = terms
        print(sym, f"offered {len(terms)} eligible {len(el)} exercise {sum(r['outcome'] == 'exercise' for r in el)} "
                   f"phys>0 {sum(r['outcome'] == 'exercise' and r['physicalBase'] > 0 for r in el)} "
                   f"latch {sum(r['outcome'] == 'latch' for r in el)} lapse {sum(r['outcome'] == 'lapse' for r in el)}", flush=True)
        del rows, path
    D.write_json(D.RESULTS / "02-terms.json", out, indent=None)


if __name__ == "__main__":
    main()
