#!/usr/bin/env python3
"""Field-by-field comparison of two runs of this driver (copied from research/stock-floor-second-driver/repeat.py). usage: python3 repeat.py evidence/run1 evidence/run2 out.json
Ignored fields: wall-clock times and the Anvil process id."""
import json, os, sys, glob

IGNORE = {"startedUtc", "finishedUtc", "anvilPid", "replaySecondsPreBid", "replaySecondsPostBid"}


def flat(o, p=""):
    if isinstance(o, dict):
        for k, v in o.items():
            if k not in IGNORE:
                yield from flat(v, f"{p}.{k}" if p else k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from flat(v, f"{p}[{i}]")
    else:
        yield p, o


a, b, out = sys.argv[1:4]
res = {}
for f in sorted(glob.glob(os.path.join(b, "*.json"))):
    n = os.path.basename(f)
    x, y = dict(flat(json.load(open(os.path.join(a, n))))), dict(flat(json.load(open(f))))
    diffs = sorted(k for k in set(x) | set(y) if x.get(k) != y.get(k))
    res[n] = {"fields": len(y), "differing": diffs}
# The CREATE2 salt is mined afresh each run (cast create2 picks a random start), so the hook addresses and every
# transaction hash that depends on them differ between runs; every other field must be identical.
salt_dep = lambda k: k in ("addresses.hookA", "addresses.hookB", "replayGas") or k.endswith(".tx")
json.dump({"ignored": sorted(IGNORE), "saltDependentFields": "addresses.hookA, addresses.hookB, *.tx, replayGas (the replay calldata carries the mined hook addresses)",
           "days": res, "identical": all(not v["differing"] for v in res.values()),
           "passExceptSaltDependent": all(all(salt_dep(k) for k in v["differing"]) for v in res.values())},
          open(out, "w"), indent=1)
for n, v in res.items():
    print(n, v["fields"], "fields,", len(v["differing"]), "differ", v["differing"][:5])
