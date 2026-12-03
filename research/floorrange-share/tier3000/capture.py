"""Read the fixed Ethereum pool and terms; all network calls are read-only and serial."""

import argparse
import json
import runpy
import subprocess
import tempfile
import time
from collections import defaultdict
from datetime import date
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parents[1]
OLD = runpy.run_path(str(RESEARCH / "v4-term-replay/replay.py"))
POOL = "0xb9fd8b8b6580b80432037a379071b6fb22bbceff6bafbd57390889c01d8757b9"
SLOT = "0xc815641c"
SWAP, MODIFY, DONATE = [OLD[k] for k in ("SWAP", "MODIFY", "DONATE")]
DAY = 86400


class Chain(OLD["Chain"]):
    def __init__(self, url, cache, read_caches):
        super().__init__(url, cache)
        self.look_in = [cache, *read_caches]

    def rpc(self, method, params):
        key = sha256(json.dumps([method, params], sort_keys=True).encode()).hexdigest() + ".json"
        for directory in self.look_in:
            path = directory / key
            if path.exists():
                return json.loads(path.read_text())
        req = Request(
            self.url,
            data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
            headers={"Content-Type": "application/json"},
        )
        for i in range(4):
            try:
                with urlopen(req, timeout=40) as response:
                    obj = json.load(response)
                break
            except HTTPError as e:
                if e.code != 429 or i == 3:
                    raise
                retry = e.headers.get("Retry-After", "")
                time.sleep(float(retry) if retry.isdigit() else 2 ** (i + 1))
        if obj.get("result") is None:
            raise ValueError(f"{method}: {obj.get('error')}")
        value = obj["result"]
        if method == "eth_getBlockByNumber":
            value = {k: value[k] for k in ("number", "hash", "timestamp")}
        with tempfile.NamedTemporaryFile("w", dir=self.cache, delete=False) as tmp:
            json.dump(value, tmp, separators=(",", ":"))
        Path(tmp.name).replace(self.cache / key)
        return value

    def view(self, selector, height, *unused):
        pin = {"blockHash": self.block(height)[1], "requireCanonical": True}
        return OLD["WORDS"](
            self.rpc("eth_call", [{"to": OLD["STATE"], "data": selector + POOL[2:]}, pin])
        )

    def rates(self, height):
        rates = self.rpc("eth_feeHistory", ["0x1", hex(height), [50]])
        assert int(rates["oldestBlock"], 16) == height and len(rates["baseFeePerGas"]) == 2
        return [
            height,
            self.block(height)[1],
            int(rates["baseFeePerGas"][0], 16),
            int(rates["reward"][0][0], 16),
            str(self.view(SLOT, height)[0]),
        ]


def capture(chain):
    key = "(0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48,0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2,3000,60,0x0000000000000000000000000000000000000000)"

    def cast(*args):
        return subprocess.check_output(["cast", *args], text=True).strip()

    assert cast("keccak", cast("abi-encode", "p((address,address,uint24,int24,address))", key)) == POOL
    assert chain.rpc("eth_chainId", []) == "0x1"
    early = json.loads((RESEARCH / "v4-holdout/results.json").read_text())
    late = json.loads((RESEARCH / "v4-term-replay/results.json").read_text())
    old = [r["floor"] for r in early["daily"]] + late["daily"]
    assert len(old) == 28
    logs = []
    receipt_samples = {}
    groups = defaultdict(list)
    seen = set()
    first, last = old[0]["opening"], old[-1]["terminal"]
    for lo in range(first + 1, last + 1, 1000):
        hi = min(lo + 999, last)
        chunk = chain.rpc(
            "eth_getLogs",
            [
                {
                    "address": OLD["MANAGER"],
                    "topics": [[SWAP, MODIFY, DONATE], POOL],
                    "fromBlock": hex(lo),
                    "toBlock": hex(hi),
                }
            ],
        )
        for log in sorted(chunk, key=lambda x: (int(x["blockNumber"], 16), int(x["logIndex"], 16))):
            h, idx = int(log["blockNumber"], 16), int(log["logIndex"], 16)
            block_hash = log["blockHash"]
            assert (
                (h, idx) not in seen
                and not log["removed"]
                and lo <= h <= hi
                and chain.block(h)[1] == block_hash
            )
            assert log["address"].lower() == OLD["MANAGER"] and log["topics"][1] == POOL
            seen.add((h, idx))
            kind = log["topics"][0]
            words = OLD["WORDS"](log["data"])
            window = "early" if h <= old[13]["terminal"] else "late"
            if kind == SWAP and window not in receipt_samples:
                receipt = chain.rpc("eth_getTransactionReceipt", [log["transactionHash"]])
                assert (
                    receipt["status"] == "0x1"
                    and receipt["blockHash"] == block_hash
                    and log in receipt["logs"]
                )
                receipt_samples[window] = [h, log["transactionHash"], idx]
            groups[h].append((kind, words))
            logs.append([h, block_hash, idx, kind, log["data"]])
    daily = []
    for i, row in enumerate(old):
        day = row["day"]
        midnight = (date.fromisoformat(day) - date(1970, 1, 1)).days * DAY
        o, f, t = [row[k] for k in ("opening", "funded", "terminal")]
        for h, target in [(o, midnight), (f, midnight + 93 * 60), (t, midnight + DAY)]:
            assert chain.block(h)[0] < target <= chain.block(h + 1)[0]
        start = chain.view(SLOT, o)
        assert start[0] > 0 and start[3] == 3000
        center = start[1] // 60 * 60
        trigger = OLD["exit_block"](
            chain, groups, f, t, midnight, OLD["Q96"] * OLD["TICK"] ** (D(center + 840) / 2)
        )
        exit_at = trigger or t
        close_slot = chain.view(SLOT, exit_at)
        assert close_slot[3] == 3000
        post = [(h, idx, kind, data) for h, bh, idx, kind, data in logs if o < h <= t and kind == SWAP]
        if post:
            last_sqrt = OLD["WORDS"](post[-1][3])[2]
        else:
            last_sqrt = start[0]
        assert last_sqrt == chain.view(SLOT, t)[0]
        daily.append(
            {
                "day": day,
                "opening": o,
                "openingHash": chain.block(o)[1],
                "funded": f,
                "terminal": t,
                "exit": exit_at,
                "exitHash": chain.block(exit_at)[1],
                "exercised": bool(trigger),
                "exitTime": chain.block(exit_at)[0] if trigger else midnight + DAY,
                "openSqrt": str(start[0]),
                "openingTick": start[1],
                "exitSqrt": str(close_slot[0]),
                "depth": chain.view("0xfa6793d5", f)[0],
                "fundRate": chain.rates(f + 1),
                "closeRate": chain.rates(exit_at + 1),
                "approvalRate": chain.rates(f) if i in (0, 14) else None,
            }
        )
    return {
        "pool": POOL,
        "first": first,
        "last": last,
        "daily": daily,
        "logs": logs,
        "receiptSamples": receipt_samples,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument("--read-cache", type=Path, action="append", default=[])
    p.add_argument("--rpc", default=OLD["fee"]["RPC"])
    a = p.parse_args()
    if a.output.exists():
        p.error("Choose a new output file")
    x = capture(Chain(a.rpc, a.cache, a.read_cache))
    with a.output.open("x") as out:
        out.write(
            '{"pool":'
            + json.dumps(x["pool"])
            + ',"first":'
            + str(x["first"])
            + ',"last":'
            + str(x["last"])
            + ',"receiptSamples":'
            + json.dumps(x["receiptSamples"])
            + ',"daily":[\n'
        )
        out.write(",\n".join(json.dumps(r, separators=(",", ":")) for r in x["daily"]))
        out.write(
            '\n],"logs":[\n'
            + ",\n".join(json.dumps(r, separators=(",", ":")) for r in x["logs"])
            + "\n]}\n"
        )
