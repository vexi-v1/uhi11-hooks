#!/usr/bin/env python3
"""Compare the days of a re-run with the same days of run1 (no RPC, no fork).

  python3 research/stock-floor-everyday-full/compare_full.py research/stock-floor-everyday-full/evidence/run1 \\
      research/stock-floor-everyday-full/evidence/run2 research/stock-floor-everyday-full/evidence/repeatability.json

Every <TOKEN>/<day>.json of the second directory is compared field by field with the same file of the first, with
walk() of research/stock-floor-everyday/compare.py. Local Anvil block hashes (blockHash, parentBlockHash) and the
wall-clock field runSeconds are the only fields allowed to differ. Exit 0 only if nothing else differs.
"""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stock-floor-everyday"))
import compare as C  # noqa: E402


def main(one, two, out):
    report = {}
    for tok_dir in sorted(p for p in Path(two).iterdir() if p.is_dir()):
        for f in sorted(tok_dir.glob("20*.json")):
            a, b = json.loads((Path(one) / tok_dir.name / f.name).read_text()), json.loads(f.read_text())
            secs = (a.pop("runSeconds", None), b.pop("runSeconds", None))
            diffs = {"ignored": [], "other": []}
            C.walk(a, b, f"{tok_dir.name}/{f.name}", diffs)
            report[f"{tok_dir.name}/{f.stem}"] = dict(outcome=b.get("outcome"), differingLocalBlockHashes=len(diffs["ignored"]),
                                                      otherDifferences=diffs["other"], runSeconds=list(secs))
    ok = bool(report) and all(not r["otherDifferences"] and r["outcome"] != "failed" for r in report.values())
    res = dict(compared=len(report), pass_=ok, days=report)
    Path(out).write_text(json.dumps(res, indent=2).replace('"pass_"', '"pass"') + "\n")
    print(json.dumps({k: (v["outcome"], v["otherDifferences"] or "only local block hashes") for k, v in report.items()},
                     indent=1))
    print("pass" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
