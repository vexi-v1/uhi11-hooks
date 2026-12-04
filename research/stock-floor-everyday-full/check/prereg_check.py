#!/usr/bin/env python3
"""PREREG.json timing and day coverage.

- Birth and modification times of PREREG.json, every cache file and every evidence file (macOS stat %B / %m).
- writtenUtc against the file's birth time.
- The PREREG day lists against research/floor-curator/results/terms.csv (every day before 2026-11-04), and every
  listed day against evidence/run1. Writes out/prereg_check.json.
"""
import csv
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
D = HERE.parent
REPO = D.parents[1]


def stat_times(paths):
    res = {}
    paths = [str(p) for p in paths]
    for i in range(0, len(paths), 200):
        out = subprocess.run(["stat", "-f", "%B %m %N", *paths[i:i + 200]], capture_output=True, text=True, check=True).stdout
        for line in out.splitlines():
            b, m, name = line.split(" ", 2)
            res[name] = (int(b), int(m))
    return res


def utc(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


pre = json.loads((D / "PREREG.json").read_text())
st = stat_times([D / "PREREG.json"])[str(D / "PREREG.json")]
written = int(datetime.strptime(pre["writtenUtc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())

ev_files = sorted((D / "evidence").rglob("*.json"))
cache_files = sorted(p for p in (D / "cache").rglob("*") if p.is_file())
ev = stat_times(ev_files)
ca = stat_times(cache_files)
first_ev = min(ev.items(), key=lambda kv: kv[1][0])
first_ca = min(ca.items(), key=lambda kv: kv[1][0])
last_run1 = max(((k, v) for k, v in ev.items() if "/run1/" in k), key=lambda kv: kv[1][1])

terms = list(csv.DictReader(open(REPO / "research/floor-curator/results/terms.csv")))
model_days = {}
for r in terms:
    if r["date"] < "2026-11-04":
        model_days.setdefault(r["asset"], []).append(r["date"])
coverage = {}
for tok, days in pre["days"]["list"].items():
    have = sorted(p.stem for p in (D / "evidence/run1" / tok).glob("20*.json"))
    outcomes = {p.stem: json.loads(p.read_text())["outcome"] for p in (D / "evidence/run1" / tok).glob("20*.json")}
    coverage[tok] = dict(preregCount=len(days), declaredCount=pre["days"]["count"][tok],
                         modelDaysBefore1104=len(model_days.get(tok, [])),
                         listEqualsModel=sorted(days) == sorted(model_days.get(tok, [])),
                         run1Files=len(have), missing=sorted(set(days) - set(have)), extra=sorted(set(have) - set(days)),
                         failed=sorted(k for k, v in outcomes.items() if v == "failed"),
                         notForked=sorted(k for k, v in outcomes.items() if v == "notForked"),
                         consecutive=all((datetime.fromisoformat(b) - datetime.fromisoformat(a)).days == 1
                                         for a, b in zip(sorted(days), sorted(days)[1:])))
res = dict(
    prereg=dict(writtenUtc=pre["writtenUtc"], birthUtc=utc(st[0]), modifiedUtc=utc(st[1]),
                birthMinusWrittenSeconds=st[0] - written, modifiedAfterBirthSeconds=st[1] - st[0]),
    firstEvidenceFile=dict(path=str(Path(first_ev[0]).relative_to(D)), birthUtc=utc(first_ev[1][0]),
                           secondsAfterPreregBirth=first_ev[1][0] - st[0]),
    firstCacheFile=dict(path=str(Path(first_ca[0]).relative_to(D)), birthUtc=utc(first_ca[1][0]),
                        secondsAfterPreregBirth=first_ca[1][0] - st[0]),
    filesOlderThanPrereg=sorted(str(Path(k).relative_to(D)) for k, v in {**ev, **ca}.items() if v[0] < st[0]),
    lastRun1FileModified=dict(path=str(Path(last_run1[0]).relative_to(D)), utc=utc(last_run1[1][1]),
                              minutesAfterWrittenUtc=round((last_run1[1][1] - written) / 60, 1)),
    coverage=coverage,
    totalTokenDays=sum(len(v) for v in pre["days"]["list"].values()))
(HERE / "out").mkdir(exist_ok=True)
(HERE / "out/prereg_check.json").write_text(json.dumps(res, indent=1) + "\n")
print(json.dumps(res, indent=1))
