#!/usr/bin/env python3
"""Every row of ../DAYS.md against out/days.json (written by readme_check.py from the evidence and terms.csv).
Writes out/days_md_check.json."""
import json
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
rows = {(r["token"], r["day"]): r for r in json.loads((HERE / "out/days.json").read_text())}
NAME = dict(lapse="lapse", liveExercise="live exercise", knockOut="knock-out", void="void", unsold="unsold", notForked="notForked")
tok, seen, bad = None, 0, []


def f2(x):
    s = f"{Decimal(x):.2f}"
    return "0.00" if s == "-0.00" else s


for line in (HERE.parent / "DAYS.md").read_text().splitlines():
    if line.startswith("## "):
        tok = line[3:].strip()
        continue
    if not line.startswith("| 20"):
        continue
    c = [x.strip() for x in line.strip().strip("|").split("|")]
    r = rows.get((tok, c[0]))
    seen += 1
    if r is None:
        bad.append(dict(token=tok, day=c[0], why="no evidence row"))
        continue
    errs = []
    src = "here" if r["source"] == "here" else "committed"
    if c[1] != src:
        errs.append(("source", c[1], src))
    if not c[2].startswith(NAME.get(r["outcome"], r["outcome"])):
        errs.append(("outcome", c[2], r["outcome"]))
    if "holderA" in r:
        exp = {3: None, 4: f"{f2(Decimal(r['premiumA'])/10**6)} / {f2(Decimal(r['premiumB'])/10**6)}",
               5: f"{f2(r['holderA'])} / {f2(r['holderB'])}", 6: f"{f2(r['writerA_vsPlain'])} / {f2(r['writerB_vsPlain'])}"}
        for k, v in exp.items():
            if v is not None and c[k] != v:
                errs.append((k, c[k], v))
        fork_bp = f2(r["holderAMinusB_bp"])
        if not c[7].startswith(fork_bp):
            errs.append(("A-B bp fork", c[7], fork_bp))
        if "modelAMinusB_bp" in r and not c[7].endswith(f2(r["modelAMinusB_bp"])):
            errs.append(("A-B bp model", c[7], f2(r["modelAMinusB_bp"])))
    if errs:
        bad.append(dict(token=tok, day=c[0], errors=errs))
res = dict(rowsInDaysMd=seen, evidenceRows=len(rows), differing=bad)
(HERE / "out/days_md_check.json").write_text(json.dumps(res, indent=1) + "\n")
print(seen, len(rows), len(bad), json.dumps(bad[:10]))
