#!/usr/bin/env python3
"""Compare the days of a re-run with the same days of run1; local Anvil block hashes are the only fields allowed to differ.

  python3 research/stock-floor-everyday/compare.py research/stock-floor-everyday/evidence/run1 \\
      research/stock-floor-everyday/evidence/run2 research/stock-floor-everyday/evidence/repeatability.json

Every <TOKEN>/<day>.json in the second directory is compared with the same file in the first, and so is that day's
entry of <TOKEN>/fork.json. Exit 0 only if nothing but local block hashes differs.
"""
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
    for tok_dir in sorted(p for p in Path(two).iterdir() if p.is_dir()):
        tok = tok_dir.name
        f1, f2 = json.loads((Path(one) / tok / "fork.json").read_text()), json.loads((tok_dir / "fork.json").read_text())
        for f in sorted(p.name for p in tok_dir.glob("20*.json")):
            day = f[:-5]
            a, b = Path(one) / tok / f, tok_dir / f
            diffs = {"ignored": [], "other": []}
            walk(json.loads(a.read_text()), json.loads(b.read_text()), f"{tok}/{f}", diffs)
            fd = {"ignored": [], "other": []}
            walk(f1[day], f2[day], f"{tok}/fork.json[{day}]", fd)
            report[f"{tok}/{day}"] = dict(byteIdentical=a.read_bytes() == b.read_bytes(),
                                          differingLocalBlockHashes=len(diffs["ignored"]),
                                          otherDifferences=diffs["other"], forkEntryOtherDifferences=fd["other"],
                                          forkEntryDifferingLocalBlockHashes=len(fd["ignored"]))
    ok = bool(report) and all(not r["otherDifferences"] and not r["forkEntryOtherDifferences"] for r in report.values())
    res = dict(compared=len(report), pass_=ok, days=report)
    Path(out).write_text(json.dumps(res, indent=2).replace('"pass_"', '"pass"') + "\n")
    print(json.dumps({k: v["otherDifferences"] or "only local block hashes" for k, v in report.items()}, indent=2))
    print("pass" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
