#!/usr/bin/env python3
"""PREREG.json timing and coverage: file birth times (macOS st_birthtime) of PREREG.json against every cache and
evidence file of the folder, the stated writtenUtc, the repeat draw, and day coverage. Writes out/prereg_check.json
with paths relative to the folder only.

  python3 research/stock-floor-everyday/check/prereg_check.py
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import random

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PREREG = json.loads((ROOT / "PREREG.json").read_text())


def utc(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def times(p):
    st = os.stat(p)
    return st.st_birthtime, st.st_mtime


pb, pm = times(ROOT / "PREREG.json")
stated = datetime.strptime(PREREG["writtenUtc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
groups = {}
for sub in ("cache", "evidence"):
    files = [p for p in (ROOT / sub).rglob("*") if p.is_file()]
    bt = sorted((times(p)[0], str(p.relative_to(ROOT))) for p in files)
    groups[sub] = dict(files=len(files), earliestBirth=utc(bt[0][0]), earliestFile=bt[1 - 1][1],
                       latestBirth=utc(bt[-1][0]), anyBornBeforePrereg=any(t < pb for t, _ in bt))
scripts = {p.name: dict(birth=utc(times(p)[0]), modified=utc(times(p)[1])) for p in ROOT.glob("*.py")}
rng = random.Random(PREREG["repeatability"]["seed"])
L = PREREG["days"]["list"]
draw = dict(NVDA=sorted(rng.sample(L, 5)), SPCX=sorted(rng.sample(L, 5)))
start = datetime(2026, 11, 4, tzinfo=timezone.utc).timestamp()
expect = [utc(start + 86400 * i)[:10] for i in range(30)]
cover = {s: sorted(p.stem for p in (ROOT / "evidence/run1" / s).glob("2026-*.json")) for s in ("NVDA", "SPCX")}
written_day = datetime.fromtimestamp(stated, timezone.utc).date()
out = dict(
    prereg=dict(birth=utc(pb), modified=utc(pm), writtenUtc=PREREG["writtenUtc"],
                birthMinusStatedSeconds=round(pb - stated, 3), modifiedAfterBirth=pm - pb > 1),
    groups=groups, scripts=scripts,
    windowRule=dict(writtenDay=str(written_day), expected=f"{expect[0]}..{expect[-1]}", listEqualsRule=L == expect,
                    dayCount=len(L)),
    coverage={s: dict(files=len(v), equalsList=v == L, missing=sorted(set(L) - set(v))) for s, v in cover.items()},
    repeatDraw=dict(computed=draw, prereg=dict(NVDA=PREREG["repeatability"]["NVDA"], SPCX=PREREG["repeatability"]["SPCX"]),
                    equal=draw == dict(NVDA=PREREG["repeatability"]["NVDA"], SPCX=PREREG["repeatability"]["SPCX"])))
(HERE / "out").mkdir(exist_ok=True)
(HERE / "out/prereg_check.json").write_text(json.dumps(out, indent=1) + "\n")
print(json.dumps(out, indent=1))
