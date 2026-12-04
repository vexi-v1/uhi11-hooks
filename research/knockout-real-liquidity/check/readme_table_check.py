#!/usr/bin/env python3
"""Verifier: parse the README per-day table and full-history table and compare every cell with check/recompute.json
(my own recomputation from the day files). Prints every cell that differs. Writes check/readme-table-check.json.
"""
import json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
F = os.path.dirname(HERE)
rc = json.load(open(os.path.join(HERE, "recompute.json")))
md = open(os.path.join(F, "README.md")).read()
f2 = lambda x: "-" if x is None else f"{x:.2f}"
cls = {"knockOut": "KO", "liveExercise": "live ex.", "lapse": "lapse"}
bad, n = [], 0
for line in md.splitlines():
    m = re.match(r"\| (SPCX|NVDA|ETH) (\d{4}-\d\d-\d\d) \|(.*)\|$", line)
    if not m:
        continue
    k = f"{m.group(1)} {m.group(2)}"
    cells = [c.strip() for c in m.group(3).split("|")]
    r = rc["days"][k]
    C, R_, L = r["committed"], r["real"], r["realLp"]

    def big(d):  # larger |.| of hook A's pool and the plain pool
        return max((d["A"], d["plain"]), key=abs)

    exp = [
        " / ".join(cls[x["outcome"]] for x in (C, R_, L)),
        " / ".join(f2(x["wA"]) for x in (C, R_, L)),
        " / ".join(f2(x["wB"]) for x in (C, R_, L)),
        " / ".join(f2(x["plainPost"]) for x in (C, R_, L)),
        " / ".join(f2(x["wApre"]) for x in (C, R_, L)),
        f"{R_['maxDrift']} / {L['maxDrift']}",
        f"{big(R_['decDrift'])} / {big(L['decDrift'])}",
    ]
    for i, (got, want) in enumerate(zip(cells, exp)):
        n += 1
        if got != want:
            bad.append({"row": k, "col": i, "readme": got, "recomputed": want})
means = rc["means"]
for line in md.splitlines():
    m = re.match(r"\| (NVDA|SPCX|ETH) \| (A|B) \| (\d+) \|(.*)\|$", line)
    if not m:
        continue
    x = means[f"{m.group(1)} {m.group(2)}"]
    cells = [c.strip() for c in m.group(4).split("|")]
    fs = lambda v: f"{v:+.2f}"
    want = [fs(x["base"]), None if m.group(1) == "ETH" else fs(x["second"]), fs(x["real"]), fs(x["realLp"]), fs(x["realLpSameClass"])]
    for i, (got, w) in enumerate(zip(cells, want)):
        if w is None:
            continue
        n += 1
        if not got.startswith(w):
            bad.append({"row": f"{m.group(1)} {m.group(2)}", "col": i, "readme": got, "recomputed": w})
json.dump({"cellsCompared": n, "different": bad}, open(os.path.join(HERE, "readme-table-check.json"), "w"), indent=1)
print("cells compared", n, "different", len(bad))
for b in bad:
    print(b)
