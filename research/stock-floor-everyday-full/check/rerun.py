#!/usr/bin/env python3
"""Re-run chosen days on the verifier's own Anvil forks (ports 18770-18789) and capture the raw chain.

This is the only file of check/ that uses the builder's code: it drives run_full.py's fork_days() (which runs the
unchanged research/stock-floor-everyday run.py) so that the same transactions are produced. It replaces only
run_full.fork() with a copy that (1) uses this verifier's port and (2) before Anvil stops, reads the final local chain
over plain JSON-RPC: every block with its transactions, every receipt, and the ERC20 balances of every address that
appears in a stock or USDG Transfer log, at every local block. Nothing here computes a result; derive.py does.

  FOUNDRY_OUT=<build> VCHECK_PORT=18770 VCHECK_CACHE=<copy of ../cache> \
      python3 check/rerun.py --token SPCX --days 2026-08-04,2026-08-07
Outputs: out/rerun/evidence/<TOKEN>/<day>.json (the driver's own record) and out/rerun/raw/<TOKEN>/<day>.json.gz.
"""
import argparse
from contextlib import contextmanager
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import run_full as RF  # noqa: E402
F = RF.F

PORT = int(os.environ.get("VCHECK_PORT", "0"))
assert 18770 <= PORT <= 18789, "VCHECK_PORT must be in 18770-18789"
F.ANVIL_PORT = PORT
F.CACHE = Path(os.environ["VCHECK_CACHE"])  # a copy of the builder cache, so nothing is written into the repo cache
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
USDG = "0x5fc5360d0400a0fd4f2af552add042d716f1d168"
TOKEN = {}


def http(method, *params):
    body = json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=list(params))).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        rep = json.load(r)
    if "error" in rep:
        raise RuntimeError(f"{method}: {rep['error']}")
    return rep["result"]


def bal(token, who, block):
    data = "0x70a08231" + who[2:].rjust(64, "0")
    return int(http("eth_call", dict(to=token, data=data), hex(block)), 16)


def capture(fork_block):
    assert http("eth_chainId") == hex(31337)
    head = int(http("eth_blockNumber"), 16)
    blocks, receipts = [], {}
    for b in range(fork_block + 1, head + 1):
        blk = http("eth_getBlockByNumber", hex(b), True)
        blocks.append(blk)
        for tx in blk["transactions"]:
            receipts[tx["hash"]] = http("eth_getTransactionReceipt", tx["hash"])
    stock = TOKEN["stock"]
    addrs = set()
    for rc in receipts.values():
        addrs.add(rc["from"].lower())
        for lg in rc["logs"]:
            if lg["address"].lower() in (stock, USDG) and lg["topics"][0] == TRANSFER and len(lg["topics"]) == 3:
                addrs.add("0x" + lg["topics"][1][-40:])
                addrs.add("0x" + lg["topics"][2][-40:])
    addrs.discard("0x" + "0" * 40)
    balances = {a: {str(b): [bal(stock, a, b), bal(USDG, a, b)] for b in range(fork_block, head + 1)} for a in sorted(addrs)}
    return dict(forkBlock=fork_block, head=head, blocks=blocks, receipts=receipts, balances=balances,
                stock=stock, usdg=USDG)


@contextmanager
def fork(block, seed):
    url = F._env()
    assert F._port_free(PORT), f"port {PORT} in use"
    anvil = shutil.which("anvil")
    with tempfile.TemporaryDirectory(prefix="vcheck-full-fork-") as work:
        ipc = Path(work) / "node.ipc"
        (Path(work) / "foundry.toml").write_text('[rpc_endpoints]\nuhi_4663 = "${UHI_4663_ARCHIVE}"\n')
        args = [anvil, "--fork-url", "uhi_4663", "--fork-block-number", str(block), "--chain-id", "31337",
                "--host", "127.0.0.1", "--port", str(PORT), "--ipc", str(ipc), "--mnemonic-seed-unsafe", str(seed),
                "--no-rate-limit", "--quiet"]
        env = {**os.environ, "UHI_4663_ARCHIVE": url}
        with subprocess.Popen(args, cwd=work, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as proc:
            try:
                for _ in range(600):
                    if proc.poll() is not None:
                        raise RuntimeError(F.redact("Anvil exited: " + proc.stderr.read().decode(errors="replace")[-400:]))
                    if ipc.exists():
                        break
                    time.sleep(0.1)
                yield F.Fork(ipc)
                raw = capture(block)
                out = RAW / TOKEN["sym"] / f"{TOKEN['day']}.json.gz"
                out.parent.mkdir(parents=True, exist_ok=True)
                with gzip.open(out, "wt") as fh:
                    json.dump(raw, fh)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()


RF.fork = fork
RAW = HERE / "out/rerun/raw"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--token", required=True)
    ap.add_argument("--days", required=True)
    a = ap.parse_args()
    TOKEN.update(sym=a.token, stock=RF.PREREG["pools"][a.token]["stock"].lower())
    for day in a.days.split(","):
        TOKEN["day"] = day
        ns = argparse.Namespace(token=a.token, out=HERE / "out/rerun/evidence", days=day, shard="0/1", no_build=True,
                                failed_only=False)
        RF.fork_days(ns)


if __name__ == "__main__":
    main()
