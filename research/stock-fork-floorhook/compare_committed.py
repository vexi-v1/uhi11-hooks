#!/usr/bin/env python3
"""Field-by-field walk of a floorBps 0 run of this folder against the committed research/stock-fork evidence.

  python3 research/stock-fork-floorhook/compare_committed.py research/stock-fork/evidence/run1 \
      research/stock-fork-floorhook/evidence/floor0-run1 research/stock-fork-floorhook/evidence/vs-committed.json

Every leaf that differs is put in exactly one class (rule fixed in PREREG.json before the runs):
  gas          gasUsed, bidGas, focalGas, cashPlusSpotGas, gasSaved, ownerGasPaidWei
  hash         transaction hash, local blockHash, parentBlockHash
  hookAddress  the hook address and what is derived from it: hook, hookSalt, hookPoolId, hookedKey, and any value
               that equals the old hook address / pool id / key (for example a receipt's 'to')
  hookSize     hookRuntimeBytes
  anvilPort    anvilPort
  other        everything else (token amounts included); must be empty
Keys present on only one side are listed separately (the port adds only the top-level key 'port').
Exit 0 when 'other' is empty and the only added key is 'port'.
"""
import json
import sys
from pathlib import Path

GAS = {"gasUsed", "bidGas", "focalGas", "cashPlusSpotGas", "gasSaved", "ownerGasPaidWei"}
HASH = {"hash", "blockHash", "parentBlockHash"}
HOOK = {"hook", "hookSalt", "hookPoolId", "hookedKey"}


def walk(a, b, path, out, hook_values):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k in a and k in b:
                walk(a[k], b[k], f"{path}.{k}", out, hook_values)
            else:
                out["onlyIn" + ("Committed" if k in a else "Port")].append(f"{path}.{k}")
        return
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            walk(x, y, f"{path}[{i}]", out, hook_values)
        return
    out["leaves"] += 1
    if a == b:
        return
    leaf = path.rsplit(".", 1)[-1].split("[")[0]
    if leaf in GAS:
        cls = "gas"
    elif leaf in HASH:
        cls = "hash"
    elif leaf in HOOK or (isinstance(a, str) and a.lower() in hook_values):
        cls = "hookAddress"
    elif leaf == "hookRuntimeBytes":
        cls = "hookSize"
    elif leaf == "anvilPort":
        cls = "anvilPort"
    else:
        cls = "other"
    out["diffs"][cls].append(dict(path=path, committed=a, port=b))


def main(committed, port, report):
    res = {}
    ok = True
    for f in sorted(p.name for p in Path(committed).glob("*.json")):
        a = json.loads((Path(committed) / f).read_text())
        b = json.loads((Path(port) / f).read_text())
        hook_values = set()
        if "contracts" in a:
            c = a["contracts"]
            hook_values = {str(c[k]).lower() for k in ("hook", "hookPoolId", "hookedKey")}
        out = dict(leaves=0, onlyInCommitted=[], onlyInPort=[],
                   diffs={k: [] for k in ("gas", "hash", "hookAddress", "hookSize", "anvilPort", "other")})
        walk(a, b, f, out, hook_values)
        summary = dict(leavesCompared=out["leaves"], onlyInCommitted=out["onlyInCommitted"], onlyInPort=out["onlyInPort"],
                       countsByClass={k: len(v) for k, v in out["diffs"].items()}, other=out["diffs"]["other"],
                       gas=out["diffs"]["gas"], hookAddress=out["diffs"]["hookAddress"], hookSize=out["diffs"]["hookSize"],
                       anvilPort=out["diffs"]["anvilPort"], hashCount=len(out["diffs"]["hash"]))
        res[f] = summary
        ok &= not out["diffs"]["other"] and not out["onlyInCommitted"] and out["onlyInPort"] in ([], [f"{f}.port"])
    Path(report).write_text(json.dumps(res, indent=2) + "\n")
    for f, s in res.items():
        print(f, json.dumps(dict(leavesCompared=s["leavesCompared"], countsByClass=s["countsByClass"],
                                 onlyInCommitted=s["onlyInCommitted"], onlyInPort=s["onlyInPort"])))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
