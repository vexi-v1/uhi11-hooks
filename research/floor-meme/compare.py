#!/usr/bin/env python3
"""Compare two evidence directories of run.py; local Anvil block hashes are the only fields allowed to differ."""
import json
import sys
from pathlib import Path

IGNORED = {"blockHash", "parentBlockHash"}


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


def main(one, two, out):
    report = {}
    for f in sorted(p.name for p in Path(one).glob("*.json")):
        diffs = {"ignored": [], "other": []}
        walk(json.loads((Path(one) / f).read_text()), json.loads((Path(two) / f).read_text()), f, diffs)
        report[f] = dict(byteIdentical=(Path(one) / f).read_bytes() == (Path(two) / f).read_bytes(),
                         differingLocalBlockHashes=len(diffs["ignored"]), otherDifferences=diffs["other"])
    Path(out).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0 if all(not r["otherDifferences"] for r in report.values()) else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
