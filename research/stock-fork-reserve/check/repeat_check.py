#!/usr/bin/env python3
"""Verifier: (1) diff evidence run1 against run2 for every cell and count differing leaves by key name; (2) diff the
verifier's own third run (check/out/<cell>/runner, another Anvil port) against evidence run1. Output:
check/out/repeat.json
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
EV = HERE.parent / "evidence"


def leaves(o, p=""):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from leaves(v, f"{p}.{k}" if p else k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from leaves(v, f"{p}[{i}]")
    else:
        yield p, o


def diff(a, b):
    la, lb = dict(leaves(a)), dict(leaves(b))
    keys = set(la) | set(lb)
    return sorted(k for k in keys if la.get(k, "<missing>") != lb.get(k, "<missing>"))


def classify(paths):
    out = {}
    for p in paths:
        last = p.split(".")[-1].split("[")[0]
        out[last] = out.get(last, 0) + 1
    return out


def main():
    res = dict(run1VsRun2={}, verifierVsRun1={})
    for d1 in sorted(EV.glob("*-run1")):
        cell = d1.name[:-5]
        d2 = EV / f"{cell}-run2"
        r = {}
        for f in sorted(d1.glob("*.json")):
            df = diff(json.loads(f.read_text()), json.loads((d2 / f.name).read_text()))
            r[f.name] = dict(differingLeaves=len(df), byKey=classify(df),
                             byteIdentical=f.read_bytes() == (d2 / f.name).read_bytes())
        res["run1VsRun2"][cell] = r
    for v in sorted((HERE / "out").glob("*/runner")):
        cell = v.parent.name
        d1 = EV / f"{cell}-run1"
        if not d1.exists():
            res["verifierVsRun1"][cell] = "no builder evidence for this cell (verifier-only cell)"
            continue
        r = {}
        for f in sorted(d1.glob("*.json")):
            df = diff(json.loads(f.read_text()), json.loads((v / f.name).read_text()))
            r[f.name] = dict(differingLeaves=len(df), byKey=classify(df))
        res["verifierVsRun1"][cell] = r
    (HERE / "out" / "repeat.json").write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
