#!/usr/bin/env python3
"""Choose the days the verifier re-runs on its own Anvil forks.

Every day whose run1 outcome is knockOut, plus 5 other forked token-days drawn with random.Random(20261208).sample
from all non-knock-out, forked token-days of run1 in (token, day) order. Writes out/rerun_plan.json.
"""
import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUN1 = HERE.parent / "evidence/run1"
SEED = 20261208

ko, other = [], []
for tok in ("NVDA", "QQQ", "SPCX"):
    for f in sorted((RUN1 / tok).glob("20*.json")):
        o = json.loads(f.read_text())["outcome"]
        if o == "knockOut":
            ko.append(f"{tok} {f.stem}")
        elif o in ("lapse", "liveExercise", "void", "unsold"):
            other.append(f"{tok} {f.stem}")
drawn = sorted(random.Random(SEED).sample(other, 5))
plan = dict(seed=SEED, knockOutDays=ko, drawnFrom=len(other), drawn=drawn)
(HERE / "out").mkdir(exist_ok=True)
(HERE / "out/rerun_plan.json").write_text(json.dumps(plan, indent=1) + "\n")
print(json.dumps(plan, indent=1))
