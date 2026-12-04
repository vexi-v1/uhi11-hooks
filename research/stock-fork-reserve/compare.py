#!/usr/bin/env python3
"""Repeatability: compare run1 and run2 of every cell; local Anvil block hashes are the only fields allowed to differ.

  python3 research/stock-fork-reserve/compare.py            # every <cell>-run1 / <cell>-run2 pair under evidence/
  python3 research/stock-fork-reserve/compare.py A B OUT    # one pair, report written to OUT

Copied from research/stock-fork-floorhook/compare.py; the all-pairs mode is new. Exit 0 = no other difference.
"""
import json
import sys
from pathlib import Path

IGNORED = {"blockHash", "parentBlockHash"}
EV = Path(__file__).resolve().parent / "evidence"


def walk(a, b, path, diffs):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k in a and k in b:
                walk(a[k], b[k], f"{path}.{k}", diffs)
            else:
                diffs["other"].append(f"{path}.{k}")
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            walk(x, y, f"{path}[{i}]", diffs)
    elif a != b:
        diffs["ignored" if path.rsplit(".", 1)[-1] in IGNORED else "other"].append(path)


def compare(one, two):
    report = {}
    names = sorted({p.name for p in Path(one).glob("*.json")} | {p.name for p in Path(two).glob("*.json")})
    for f in names:
        if not (Path(one) / f).exists() or not (Path(two) / f).exists():
            report[f] = dict(missingIn=[str(Path(d).name) for d in (one, two) if not (Path(d) / f).exists()])
            continue
        diffs = {"ignored": [], "other": []}
        walk(json.loads((Path(one) / f).read_text()), json.loads((Path(two) / f).read_text()), f, diffs)
        report[f] = dict(byteIdentical=(Path(one) / f).read_bytes() == (Path(two) / f).read_bytes(),
                         differingLocalBlockHashes=len(diffs["ignored"]), otherDifferences=diffs["other"])
    return report


def clean(report):
    return all(not r.get("otherDifferences") and "missingIn" not in r for r in report.values())


def main(argv):
    if argv:
        report = compare(argv[0], argv[1])
        Path(argv[2]).write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))
        return 0 if clean(report) else 1
    allrep = {}
    for one in sorted(EV.glob("*-run1")):
        two = one.with_name(one.name[:-1] + "2")
        cell = one.name[:-len("-run1")]
        allrep[cell] = compare(one, two) if two.exists() else {"missing": two.name}
    ok = all("missing" not in r and clean(r) for r in allrep.values())
    (EV / "repeatability.json").write_text(json.dumps(dict(allCellsClean=ok, cells=allrep), indent=2) + "\n")
    for cell, r in allrep.items():
        print(cell, {f: (v.get("differingLocalBlockHashes"), len(v.get("otherDifferences", [])), v.get("byteIdentical"))
                     for f, v in r.items()} if "missing" not in r else r)
    print("allCellsClean", ok)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
