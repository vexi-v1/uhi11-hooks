#!/usr/bin/env python3
"""Execute the public holder CLI's two unsigned Safe routes on sibling snapshots of the private Ethereum fork."""
import argparse
import ast
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from unittest.mock import patch

import safe_batch

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("range_prepared_fork", HERE / "run.py")
fork = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = fork
SPEC.loader.exec_module(fork)
CLI = fork.ROOT / "tools/rangecall-holder/compare.py"
ROUTES = {"safe.twin.split": "partialPlusSpot", "safe.twin.cashSpot": "cashPlusSpot"}
READS = {"eth_call", "eth_chainId", "eth_getBlockByHash", "eth_getBlockByNumber", "eth_getCode", "eth_getStorageAt"}


@contextmanager
def read_endpoint(node):
    """Expose only chain reads from our Anvil IPC so the unchanged HTTP CLI can resolve pinned state."""
    class ReadOnly(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = request["method"]
            response = {"jsonrpc": "2.0", "id": request["id"]}
            if method not in READS:
                response["error"] = {"code": -32601, "message": "Read method required"}
            else:
                try:
                    response["result"] = node.rpc(method, *request["params"])
                except RuntimeError as exc:
                    # The parent IPC helper includes the original structured Anvil error after the method.
                    response["error"] = ast.literal_eval(str(exc).removeprefix(method + ": "))
            data = json.dumps(response).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), ReadOnly) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


class PreparedHolder(safe_batch.SafeHolder):
    """Use the original fixture for setup, bidding, pricing and validation; replace only the two orders."""
    def decide(self, hook, lens, markets, quote, wallet, quantity, *remaining, **kwargs):
        n = self.n
        assert n.rpc("eth_chainId") == "0x7a69"
        parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
        ordinary_id = fork.pool_id(markets["twin"])
        self.plans = {}
        self.hand_controls = {}
        self.split_control = None
        self.wallet = wallet
        with read_endpoint(n) as url:
            for label, route in ROUTES.items():
                args = [sys.executable, str(CLI), "--rpc", url, "--chain-id", "31337", "--holder", self.address,
                        "--hook", hook, "--lens", lens, "--series", "1", "--base-raw", str(quantity),
                        "--quoter", fork.QUOTER, "--block", parent, "--spot-pool-id", ordinary_id,
                        "--safe-route", route, "--deadline-seconds", "120"]
                decision = json.loads(subprocess.check_output(args, text=True))
                assert decision["block"]["hash"] == parent and decision["spot"]["poolId"] == ordinary_id
                plan = decision["safeBatch"]
                assert plan["status"] == "prepared" and plan["simulation"]["status"] == "succeeded", plan
                self.plans[label] = plan
        sample = super().decide(hook, lens, markets, quote, wallet, quantity, *remaining, **kwargs)
        sample["kind"] = "safe-prepared-routes"
        sample["prepared"] = self.plans
        sample["handControls"] = self.hand_controls
        sample["twoSeparateSafeTransactions"] = self.split_control
        for container in ("outcomes", "safeSignatures", "receipts"):
            sample[container] = {label: sample[container][label] for label in ROUTES}
        for key in ("rejection", "spreads", "plainWriterControl", "ordinaryPoolId"):
            sample.pop(key)
        return sample

    def batch(self, label, calls, reject=False):
        if label not in ROUTES:
            return super().batch(label, calls, reject=reject)
        plan = self.plans[label]
        actual = [(call["to"].lower(), call["data"].lower()) for call in plan["innerCalls"]]
        assert actual == [(to.lower(), data.lower()) for to, data in calls]
        assert all(int(call["operation"]) == 0 and int(call["value"]) == 0 for call in plan["innerCalls"])

        # Mine the manually constructed reference from the same Safe, nonce, timestamp and parent.
        n = self.n
        parent_time = n.timestamp
        snapshot = n.rpc("evm_snapshot")
        control_label = "manual." + label
        super().batch(control_label, calls)
        reference = n.receipts.pop(control_label)
        reference_signature = self.envelopes.pop(control_label)
        assert n.rpc("evm_revert", snapshot)
        n.timestamp = parent_time

        # A holder using the old one-leg CLI can also submit exercise and spot as separate Safe transactions.
        if label == "safe.twin.split":
            split_snapshot = n.rpc("evm_snapshot")
            individual = []
            for name, (to, data) in zip(("exercise", "ordinarySpot"), calls):
                leg_label = "separate." + name
                before = self.wallet(self.address)
                native_before = int(n.rpc("eth_getBalance", self.owner, "latest"), 16)
                self.execute(leg_label, to, data)
                native_after = int(n.rpc("eth_getBalance", self.owner, "latest"), 16)
                individual.append(dict(name=name, before=before, after=self.wallet(self.address),
                                       ownerWeiBefore=native_before, ownerWeiAfter=native_after,
                                       signed=n.receipts.pop(leg_label), safeSignature=self.envelopes.pop(leg_label)))
            self.split_control = dict(legs=individual, gasUsed=sum(leg["signed"]["gasUsed"] for leg in individual))
            assert n.rpc("evm_revert", split_snapshot)
            n.timestamp = parent_time

        unsigned = plan["safeTransaction"]
        assert int(unsigned["nonce"]) == self.nonce()
        assert all(int(unsigned[field]) == 0 for field in ("value", "safeTxGas", "baseGas", "gasPrice"))
        assert all(int(unsigned[field], 16) == 0 for field in ("gasToken", "refundReceiver"))
        mined = self.execute(label, unsigned["to"], unsigned["data"], int(unsigned["operation"]))
        item = n.receipts[label]
        assert self.envelopes[label] == reference_signature and item["rawSigned"] == reference["rawSigned"]
        fields = ("hash", "parentHash", "timestamp", "gasUsed")
        # Anvil may give sibling blocks different hashes despite identical user-signed bytes.
        assert all(item[field] == reference[field] for field in fields)
        self.hand_controls[label] = {field: reference[field] for field in (*fields, "blockHash")}
        if label == "safe.twin.split":
            assert self.wallet(self.address) == self.split_control["legs"][-1]["after"]
        return mined


def verify(sample):
    assert sample["kind"] == "safe-prepared-routes" and set(sample["prepared"]) == set(ROUTES)
    safe_batch.verify(fork, sample)
    for label in ROUTES:
        plan = sample["prepared"][label]
        item = sample["receipts"][label]
        tx = plan["safeTransaction"]
        signature = sample["safeSignatures"][label]
        assert int(tx["nonce"]) == signature["nonce"] and plan["safeTransactionHash"] == signature["innerHash"]
        result = sample["outcomes"][label]
        assert int(plan["netQuoteRaw"]) == result["netUSDC"]
        assert int(plan["innerCalls"][1]["maximumQuoteRaw"]) == result["officialQuoteUSDC"]
        assert int(plan["innerCalls"][1]["exactBaseRaw"]) == result["baseFromSpot"]
        packed = bytearray()
        for call in plan["innerCalls"]:
            assert int(call["operation"]) == int(call["value"]) == 0
            data = bytes.fromhex(call["data"][2:])
            packed.extend(bytes(1) + bytes.fromhex(call["to"][2:]) + bytes(32) + len(data).to_bytes(32, "big") + data)
        assert fork.demo.calldata("multiSend(bytes)", "0x" + packed.hex()) == tx["data"]
        signed_data = fork.demo.calldata(safe_batch.SAFE_TX, tx["to"], tx["value"], tx["data"],
                                        tx["operation"], tx["safeTxGas"], tx["baseGas"], tx["gasPrice"],
                                        tx["gasToken"], tx["refundReceiver"], signature["signature"])
        assert fork.verify_envelope(item)["input"] == signed_data
        assert all(item[key] == sample["handControls"][label][key]
                   for key in ("hash", "parentHash", "timestamp", "gasUsed"))

    separate = sample["twoSeparateSafeTransactions"]
    exercise, spot = separate["legs"]
    plan = sample["prepared"]["safe.twin.split"]
    baseline = sample["receipts"]["safe.twin.split"]
    assert exercise["signed"]["parentHash"] == baseline["parentHash"]
    assert exercise["signed"]["timestamp"] == baseline["timestamp"]
    assert spot["signed"]["parentHash"] == exercise["signed"]["blockHash"]
    assert spot["signed"]["timestamp"] == exercise["signed"]["timestamp"] + 1
    assert exercise["before"] == sample["initial"]["wallet"] and exercise["after"] == spot["before"]
    assert spot["after"] == sample["outcomes"]["safe.twin.split"]["after"]["wallet"]
    assert separate["gasUsed"] == sum(leg["signed"]["gasUsed"] for leg in separate["legs"])
    transfer = fork.demo.cast("keccak", "Transfer(address,address,uint256)")
    success = fork.demo.cast("keccak", "ExecutionSuccess(bytes32,uint256)")
    for index, leg in enumerate(separate["legs"]):
        item, signature = leg["signed"], leg["safeSignature"]
        receipt = item["receipt"]
        order = plan["innerCalls"][index]
        assert receipt["status"] == "0x1" and int(receipt["gasUsed"], 16) == item["gasUsed"]
        assert leg["ownerWeiBefore"] - leg["ownerWeiAfter"] == item["gasUsed"] * sample["gasPriceWei"]
        assert signature["nonce"] == int(plan["safeTransaction"]["nonce"]) + index
        encoded = fork.demo.calldata(safe_batch.SAFE_TX, order["to"], 0, order["data"], 0, 0, 0, 0,
                                    fork.demo.ZERO, fork.demo.ZERO, signature["signature"])
        decoded = fork.verify_envelope(item)
        assert decoded["input"] == encoded and decoded["to"].lower() == sample["safe"].lower()
        assert decoded["signer"].lower() == sample["owner"].lower()
        assert receipt["blockHash"] == item["blockHash"] and receipt["transactionHash"] == item["hash"]
        assert any(log["address"].lower() == sample["safe"].lower() and
                   log["topics"][:2] == [success, signature["innerHash"]] for log in receipt["logs"])
        for token, start, end in zip((fork.WETH, fork.USDC), leg["before"], leg["after"]):
            delta = 0
            for log in receipt["logs"]:
                topics = log["topics"]
                if log["address"].lower() == token.lower() and len(topics) == 3 and topics[0] == transfer:
                    sender, recipient = (int(topic, 16) == int(sample["safe"], 16) for topic in topics[1:])
                    delta += (int(recipient) - int(sender)) * int(log["data"], 16)
            assert delta == end - start
    print(f"Separate Safe exercise and spot: {separate['gasUsed']:,} gas. "
          f"Atomic batch: {baseline['gasUsed']:,}. Difference: {separate['gasUsed'] - baseline['gasUsed']:,} gas.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    opts = parser.add_mutually_exclusive_group(required=True)
    opts.add_argument("--evidence", type=Path, help="mine both prepared routes and write to a new JSON file")
    opts.add_argument("--verify", type=Path, help="verify a saved sample offline")
    args = parser.parse_args()
    if args.verify:
        verify(json.loads(args.verify.read_text()))
        return
    if args.evidence.exists():
        parser.error("choose a new evidence path")
    data = json.loads((fork.ROOT / "research/v4-holdout/results.json").read_text())
    row = next(day["call"]["119"] for day in data["daily"] if day["call"]["119"]["exactOutcome"] == "exercise")
    assert row["date"] == "2026-11-15" and row["closeBlock"] == 26_423_850
    subprocess.run(["forge", "build", "--quiet"], cwd=fork.ROOT,
                   env={**os.environ, "FOUNDRY_PROFILE": "default"}, check=True)
    with fork.fork(row["closeBlock"]) as node, patch.object(safe_batch, "SafeHolder", PreparedHolder):
        sample = fork.run(node, row, safe_batch=True)
    verify(sample)
    with args.evidence.open("x") as output:
        json.dump(sample, output, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
