"""Fresh local counterfactual pairs on the existing pinned Ethereum fork runner."""

import argparse
import importlib.util
import json
from pathlib import Path
import sys

FORK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FORK))
spec = importlib.util.spec_from_file_location("joint_fork_core", FORK / "run.py")
core = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = core
spec.loader.exec_module(core)
from study import JointStudy

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--terms", choices=["original", "repriced"], default="original")
    a = p.parse_args()
    before, limit = (20, 10_000_000) if a.terms == "original" else (134, 24_484_533)
    data = json.loads((core.ROOT / "research/v4-holdout/results.json").read_text())
    row = next(d["call"]["119"] for d in data["daily"] if d["call"]["119"]["exactOutcome"] == "exercise")
    assert row["date"] == "2026-11-15" and row["closeBlock"] == 26_423_850
    with core.fork(row["closeBlock"]) as n:
        print(json.dumps(core.run(n, row, safe_batch=True, study=JointStudy(before, limit)), indent=2))
