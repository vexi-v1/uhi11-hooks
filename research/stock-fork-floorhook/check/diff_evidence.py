#!/usr/bin/env python3
"""Verifier's own leaf-by-leaf diff of two evidence directories (fork.json, NVDA.json, SPCX.json).

  python3 check/diff_evidence.py <A dir> <B dir> <out.json>

Every differing leaf is classified by the verifier's own rules: gas, hash, hook (value is either side's hook
address, or a field derived from it: salt, pool id, key), hookSize, anvilPort, or other. Keys present on one side
only are listed. Exit 1 if any 'other' difference exists.
"""
import json
import re
import sys
from pathlib import Path

GAS = re.compile(r"gas", re.I)
HASH = re.compile(r"(hash|Hash)$")


def leaves(x, p=()):
    if isinstance(x, dict):
        for k, v in x.items():
            yield from leaves(v, p + (str(k),))
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from leaves(v, p + (str(i),))
    else:
        yield p, x


def classify(path, a, b, hooks, pids):
    last = path[-1]
    joined = ".".join(path)
    if any(GAS.search(s) for s in path) or last in ("ownerGasPaidWei",):
        return "gas"
    if HASH.search(last) or last == "parentBlockHash":
        return "hash"
    if last in ("hookRuntimeBytes", "hookArtifactDeployedBytecodeBytes"):
        return "hookSize"
    if last == "anvilPort":
        return "anvilPort"
    sa, sb = str(a).lower(), str(b).lower()
    if any(h in sa for h in hooks) or any(h in sb for h in hooks):
        return "hook"
    if last in ("hookSalt", "hookPoolId", "hookRuntimeKeccak") or sa in pids or sb in pids:
        return "hook"
    return "other"


def main():
    A, B, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    report = {}
    bad = 0
    for name in ("fork.json", "NVDA.json", "SPCX.json"):
        a, b = json.loads((A / name).read_text()), json.loads((B / name).read_text())
        hooks = {x["contracts"]["hook"][2:].lower() for x in (a, b) if "contracts" in x}
        pids = {x["contracts"]["hookPoolId"].lower() for x in (a, b) if "contracts" in x}
        la, lb = dict(leaves(a)), dict(leaves(b))
        only_a = sorted(".".join(k) for k in la.keys() - lb.keys())
        only_b = sorted(".".join(k) for k in lb.keys() - la.keys())
        counts, others, examples = {}, [], {}
        for k in la.keys() & lb.keys():
            if la[k] == lb[k]:
                continue
            c = classify(k, la[k], lb[k], hooks, pids)
            counts[c] = counts.get(c, 0) + 1
            examples.setdefault(c, [])
            if len(examples[c]) < 400:
                examples[c].append([".".join(k), la[k], lb[k]])
            if c == "other":
                others.append([".".join(k), la[k], lb[k]])
        top_b = sorted({k[0] for k in lb.keys() - la.keys()})
        report[name] = dict(leavesCommon=len(la.keys() & lb.keys()), leavesA=len(la), leavesB=len(lb),
                            differing=counts, other=others, onlyInA=only_a[:50], onlyInACount=len(only_a),
                            onlyInBTopKeys=top_b, onlyInBCount=len(only_b), examples=examples)
        bad += len(others) + len(only_a)
        print(name, "common", len(la.keys() & lb.keys()), "diff", counts, "onlyA", len(only_a), "onlyB top", top_b)
        for o in others[:20]:
            print("  OTHER", o)
    out.write_text(json.dumps(report, indent=1) + "\n")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
