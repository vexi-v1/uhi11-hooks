#!/usr/bin/env python3
"""Exercise the real presenter entrypoint and observe the order of its private Anvil RPC calls."""
import builtins
import contextlib
import io
import json
from pathlib import Path
import runpy
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "demo/rangecall"))
import run as demo


def check(answer, expected, directory):
    evidence = directory / f"{answer or 'enter'}.json"
    trace = []
    prompt_seen = False
    real_input = builtins.input
    real_rpc = demo.Node.rpc

    def answer_prompt(prompt):
        nonlocal prompt_seen
        assert not prompt_seen
        prompt_seen = True
        return real_input(prompt)

    def observe_rpc(node, method, *params):
        value = real_rpc(node, method, *params)
        if prompt_seen and method in ("eth_signTypedData_v4", "eth_sendTransaction", "eth_sendRawTransaction"):
            trace.append((method, value))
        return value

    log = io.StringIO()
    argv = [str(HERE / "run.py"), "--safe", "--present", "--evidence", str(evidence)]
    with patch.object(sys, "argv", argv), patch.object(sys, "stdin", io.StringIO(answer + "\n")), \
         patch.object(builtins, "input", answer_prompt), patch.object(demo.Node, "rpc", observe_rpc), \
         contextlib.redirect_stdout(log):
        try:
            runpy.run_path(argv[0], run_name="__main__")
        except SystemExit as exc:
            if expected or str(exc) != "Local Safe exercise cancelled before signing.":
                raise
            print(exc)

    assert prompt_seen
    output = log.getvalue()
    print(output, end="")
    prefix, outcome = output.split("Press Enter", 1)
    assert prefix.count("| unsigned 0x") == 2
    if not expected:
        assert not trace and not evidence.exists() and "Mined in block" not in outcome
        print("Observed zero signing or submission RPCs after cancellation.")
        return

    sample = json.loads(evidence.read_text())
    choice = sample["presentationSelection"]
    assert choice["route"] == choice["settlementOrder"][0] == expected
    assert all(plan["safeTransactionHash"] in prefix for plan in sample["presentationPlans"].values())
    (sign, signature), (send, txhash) = trace[:2]
    assert sign == "eth_signTypedData_v4" and send == "eth_sendTransaction"
    assert signature[2:130] == sample["safeSignatures"][expected]["signature"][2:130]
    assert txhash == choice["transactionHash"] == sample["receipts"][expected]["hash"]
    assert outcome.index(txhash) < outcome.index("Fork restored.") < outcome.index("Inventory-route writer control")
    print(f"First signing and submission RPCs matched {expected} and {txhash}.")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("enter", "cash", "cancel"):
        raise SystemExit(f"usage: {Path(sys.argv[0]).name} enter|cash|cancel NEW_EVIDENCE_DIRECTORY")
    response = sys.argv[1]
    directory = Path(sys.argv[2]).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    route = {"enter": "safe.twin.split", "cash": "safe.twin.cashSpot", "cancel": None}[response]
    check("" if response == "enter" else response, route, directory)
