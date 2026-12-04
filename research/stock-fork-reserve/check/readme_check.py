#!/usr/bin/env python3
"""Verifier: compare the README result tables with (a) the verifier's own derivation from raw receipts
(check/out/derived.json; reserves 20 and 70 and the two-bid cell) and (b) the run1 and run2 evidence files read
directly (reserves 35 and 50). Output: check/out/readme_check.json
"""
import json
import re
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
B = HERE.parent
README = (B / "README.md").read_text()
DER = json.loads((HERE / "out" / "derived.json").read_text())


def num(s):
    return Decimal(s.replace(",", "").replace("−", "-").replace("+", "").strip())


def ev_cell(path, r, sym, run):
    e = json.loads((B / "evidence" / f"{path}-r{r}-run{run}" / f"{sym}.json").read_text())
    return e["reserveStudy"]["cell"]


def main():
    checks = []
    for path in ("up", "down"):
        sec = README.split("### UP path" if path == "up" else "### DOWN path")[1]
        rows = re.findall(r"^\| (NVDA|SPCX) \| (\d+) \| ([\d.]+) \(([\d.]+)\) \| ([^|]+) \| ([^|]+) \| ([^|]+) \|$", sec, re.M)[:8]
        for sym, r, prem, bp, holder, after, wc in rows:
            r = int(r)
            got = dict(premium=num(prem), bp=num(bp), holder=num(holder) if holder.strip() != "0" else Decimal(0),
                       after=num(after), wc=num(wc))
            if r in (20, 70):
                d = DER[f"{path}-r{r}"][sym]
                h = d["holder"]
                hv = Decimal(0) if path == "down" else num(h["holderVsAlternativeUSDG"])
                exp = dict(premium=num(d["bid"]["premiumUSDG"]), bp=num(d["bid"]["premiumBpsOfNotional"]), holder=hv,
                           after=num(h["afterOwnPremiumUSDG"]), wc=num(d["writer"]["writerMinusComparatorUSDG"]))
                src = "verifier derivation from raw receipts"
            else:
                c1, c2 = ev_cell(path, r, sym, 1), ev_cell(path, r, sym, 2)
                assert c1 == {**c2}, "run1 != run2"
                exp = dict(premium=num(c1["premiumUSDG"]), bp=num(c1["premiumBpsOfRangeNotional"]),
                           holder=num(c1["holderNetVsAlternativeUSDG"]), after=num(c1["holderNetAfterOwnPremiumUSDG"]),
                           wc=num(c1["writerMinusComparatorUSDG"]))
                src = "evidence run1 and run2 (identical)"
            ok = {k: (abs(got[k] - exp[k]) <= (Decimal("0.05") if k == "bp" else Decimal(0))) for k in got}
            checks.append(dict(path=path, sym=sym, reserve=r, readme={k: str(v) for k, v in got.items()},
                               expected={k: str(v) for k, v in exp.items()}, source=src, allMatch=all(ok.values()), match=ok))
    (HERE / "out" / "readme_check.json").write_text(json.dumps(checks, indent=1) + "\n")
    print(len(checks), "rows; all match:", all(c["allMatch"] for c in checks))
    for c in checks:
        if not c["allMatch"]:
            print("MISMATCH", c)


if __name__ == "__main__":
    main()
