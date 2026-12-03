"""Read both holder CLI plans at one local fork block, then execute a selected plan through its Safe."""
import ast
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import subprocess
import sys
import threading

CLI = Path(__file__).resolve().parents[2] / "tools/rangecall-holder/compare.py"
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


def holder_plans(safe, hook, lens, quantity, ordinary_id, parent):
    plans = {}
    nonce = safe.nonce()
    with read_endpoint(safe.n) as url:
        for label, route in ROUTES.items():
            args = [sys.executable, str(CLI), "--rpc", url, "--chain-id", "31337", "--holder", safe.address,
                    "--hook", hook, "--lens", lens, "--series", "1", "--base-raw", str(quantity),
                    "--quoter", safe.f.QUOTER, "--block", parent, "--spot-pool-id", ordinary_id,
                    "--safe-route", route, "--deadline-seconds", "120"]
            decision = json.loads(subprocess.check_output(args, text=True))
            plan = decision["safeBatch"]
            assert plan["status"] == "prepared" and plan["simulation"]["status"] == "succeeded", plan
            assert plan["block"]["hash"] == parent and plan["ordinaryPool"]["poolId"] == ordinary_id
            assert plan["safe"].lower() == safe.address.lower() and int(plan["safeNonce"]) == nonce
            assert plan["chainId"] == 31337 and int(plan["exactRequestedBaseRaw"]) == quantity
            plans[label] = plan
    return plans


def execute_plan(safe, label, plan):
    tx = plan["safeTransaction"]
    assert int(tx["nonce"]) == safe.nonce() and tx["operation"] == 1
    assert tx["to"].lower() == plan["multiSendCallOnly"].lower()
    assert all(int(tx[field]) == 0 for field in ("value", "safeTxGas", "baseGas", "gasPrice"))
    assert all(int(tx[field], 16) == 0 for field in ("gasToken", "refundReceiver"))
    receipt = safe.execute(label, tx["to"], tx["data"], tx["operation"])
    assert safe.envelopes[label]["innerHash"] == plan["safeTransactionHash"]
    return receipt
