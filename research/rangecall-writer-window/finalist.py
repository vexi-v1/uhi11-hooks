#!/usr/bin/env python3
"""Read the finalist writer's full-share auction at its deposit block, then check its later actual bid."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
FORK = ROOT / "research/rangecall-fork"
sys.path.insert(0, str(FORK))
spec = importlib.util.spec_from_file_location("writer_ethereum_fork", FORK / "run.py")
fork = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = fork
spec.loader.exec_module(fork)
# Full-share retrospective ordinary-LP break-evens rounded to raw USDC (LP-first, buyer-first).
FLOORS = (23_537_194, 23_808_164)


def preview(safe, hook, *_):
    node = safe.n
    opened, observed = (node.receipts[label]["block"] for label in ("series.open", "writer.deposit"))
    args = ["forge", "script", "script/RangeCallWriterWindow.s.sol:RangeCallWriterWindow",
            "--rpc-url", node.path, "--fork-block-number", str(observed), "--offline", "--json",
            "--sig", "run(address,uint256,uint256,uint256,address,uint128,uint256,uint256)",
            hook, "1", str(opened), str(observed), node.actors[1], "0", "0", str(min(FLOORS))]
    result = subprocess.check_output(args, cwd=ROOT, env={**os.environ, "FOUNDRY_PROFILE": "rangecall"}, text=True)
    logs = json.loads(result)["logs"]
    assert "Even the highest remaining bid price falls short of the LP minimum." in logs
    assert "Current LP premium at next second 14450284" in logs
    assert "Current LP premium at final second 3615582" in logs
    assert 14_450_284 < min(FLOORS)
    print(f"At local deposit block {observed}, the full-share LP could receive 3.615582 to 14.450284 USDC if sold.")
    print("Ex-post writer floors were 23.537194 and 23.808164 USDC before gas.")


if __name__ == "__main__":
    days = json.loads((ROOT / "research/v4-holdout/results.json").read_text())["daily"]
    row = next(day["call"]["119"] for day in days if day["call"]["119"]["exactOutcome"] == "exercise")
    assert row["date"] == "2026-11-15" and row["closeBlock"] == 26_423_850
    subprocess.run(["forge", "build", "--quiet", "--offline"], cwd=ROOT,
                   env={**os.environ, "FOUNDRY_PROFILE": "default"}, check=True)
    with fork.fork(row["closeBlock"]) as node:
        result = fork.run(node, row, safe_batch=True, before_safe_bid=preview)
    assert result["target"] == 750_000_000_000_000_000 and result["premiumUSDC"] == 3_760_085
    print("The later signed Safe bid paid 3.760085 USDC.")
