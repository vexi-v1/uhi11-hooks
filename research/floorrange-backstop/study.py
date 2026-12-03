"""Read-only audit of the UHI9 BackStop team's published Sepolia deployments."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import cache
import gzip
import json
from pathlib import Path
import subprocess
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
REV = "77c0120047a08790def43d31ec8c6c9da56b62cb"
DEPLOY = f"https://raw.githubusercontent.com/youssef-jeddi/backStop/{REV}/contracts/broadcast/DeployBackstop.s.sol/11155111/"
RUNS = ("1779097737605", "1779098144964", "1780672142525", "1780672825811", "latest")
CUTOFF = 12_263_933
CUTOFF_HASH = "0x2bef046f6ac34a92070653689b91f8190cf629f40c9b9d571e1fc350ff54bcc5"
MANAGER = "0xe03a1074c86cfedd5c142c4f04f1a1536e203543"
README_HOOK = "0xec052f9f87e8974c1fe6e590922ac3f5603905c4"
INITIALIZE = "Initialize(bytes32,address,address,uint24,int24,address,uint160,int24)"
EVENTS = {
    "UnderwriterDeposited": "address,address,uint256,uint256",
    "UnderwriterWithdrew": "address,address,uint256,uint256",
    "PremiumAccrued": "address,uint256,uint256",
    "SweptToVaults": "uint256,uint256,uint256,uint256",
    "ILClaimPaid": "address,uint256,uint256,uint256",
}


@cache
def keccak(value):
    return subprocess.check_output(["cast", "keccak", value], text=True).strip()


def request(url, body=None):
    raw = None if body is None else json.dumps(body).encode()
    req = Request(url, data=raw, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=70) as res:
        return json.load(res)


def rpc(endpoint, method, *params):
    response = request(endpoint, dict(jsonrpc="2.0", id=1, method=method, params=params))
    if "error" in response:
        raise RuntimeError(response["error"])
    return response["result"]


def addr(word):
    return "0x" + word[-40:].lower()


def words(data):
    assert data[:2] == "0x" and len(data[2:]) % 64 == 0
    return [int(data[i:i + 64], 16) for i in range(2, len(data), 64)]


def compact(log):
    return dict(index=int(log["logIndex"], 16), address=log["address"].lower(), topics=log["topics"], data=log["data"])


def capture(index_rpc, receipt_rpc):
    for endpoint in (index_rpc, receipt_rpc):
        assert rpc(endpoint, "eth_chainId") == hex(11155111)
        assert rpc(endpoint, "eth_getBlockByNumber", hex(CUTOFF), False)["hash"] == CUTOFF_HASH
    runs = {}
    for name in RUNS:
        manifest = request(DEPLOY + f"run-{name}.json")
        hook = next(t for t in manifest["transactions"] if t["contractName"] == "BackstopHook")
        pool = next(t for t in manifest["transactions"] if t.get("function") == "initialize((address,address,uint24,int24,address),uint160)")
        assert pool["contractAddress"].lower() == MANAGER
        initialize = pool["hash"]
        assert not hook["hash"] or initialize
        manager, usdc, weth = [a.lower() for a in hook["arguments"][:3]]
        assert manager == MANAGER
        tokens = [t for t in manifest["transactions"] if t["contractName"] == "MockERC20"]
        assert [(t["contractAddress"].lower(), t["arguments"][1:]) for t in tokens] == [
            (usdc, ["mUSDC", "18"]), (weth, ["mWETH", "18"])]
        recorded_blocks = [int(r["blockNumber"], 16) for r in manifest["receipts"]]
        runs[name] = dict(hook=hook["contractAddress"].lower(), usdc=usdc, weth=weth, deployment=hook["hash"],
                          initialize=initialize, firstBlock=min(recorded_blocks) if recorded_blocks else None)
    assert runs["latest"] == runs[RUNS[-2]] and runs[RUNS[-3]]["hook"] == README_HOOK
    unique = {r["hook"]: r for r in runs.values()}
    start = min(r["firstBlock"] for r in unique.values() if r["firstBlock"] is not None)
    spans = [(a, min(a + 44999, CUTOFF)) for a in range(start, CUTOFF + 1, 45000)]

    def indexed(limits):
        first, last = limits
        return rpc(index_rpc, "eth_getLogs", dict(address=sorted(unique), fromBlock=hex(first), toBlock=hex(last)))

    with ThreadPoolExecutor(4) as pool:
        logs = [log for group in pool.map(indexed, spans) for log in group]
    by_tx = {}
    for l in logs:
        assert l["address"].lower() in unique and not l["removed"]
        by_tx.setdefault(l["transactionHash"], []).append(l)
    txs = set(by_tx) | {r[k] for r in unique.values() for k in ("deployment", "initialize") if r[k]}
    transfer = keccak("Transfer(address,address,uint256)")

    def receipt(tx):
        r = rpc(receipt_rpc, "eth_getTransactionReceipt", tx)
        assert r["status"] == "0x1" and r["transactionHash"] == tx
        targets = [l for l in r["logs"] if l["address"].lower() in unique]
        expected = by_tx.get(tx, [])
        assert [compact(l) for l in targets] == [compact(l) for l in expected]
        assert all((l["blockHash"], l["blockNumber"]) == (r["blockHash"], r["blockNumber"]) for l in expected)
        relevant = [l for l in r["logs"] if l["address"].lower() in unique or
                    (l["topics"] and l["topics"][0] in (transfer, keccak(INITIALIZE)))]
        return tx, dict(block=int(r["blockNumber"], 16), hash=r["blockHash"], logs=[compact(l) for l in relevant])

    with ThreadPoolExecutor(4) as pool:
        receipts = dict(pool.map(receipt, sorted(txs)))
    code = {a: keccak(rpc(receipt_rpc, "eth_getCode", a, hex(CUTOFF))) for a in sorted(unique)}
    return dict(source=REV, start=start, end=CUTOFF, hash=CUTOFF_HASH, ranges=len(spans), runs=runs,
                codeHashes=code, receipts=receipts)


def summarize(data):
    assert data["source"] == REV and data["end"] == CUTOFF and data["hash"] == CUTOFF_HASH
    hooks = {r["hook"]: r for r in data["runs"].values()}
    reports = {}
    signatures = {keccak(f"{k}({v})"): k for k, v in EVENTS.items()}
    transfer = keccak("Transfer(address,address,uint256)")
    for hook, r in hooks.items():
        if r["initialize"]:
            rec = data["receipts"][r["initialize"]]
            init = [l for l in rec["logs"] if l["address"] == MANAGER and l["topics"][0] == keccak(INITIALIZE)]
            assert len(init) == 1 and words(init[0]["data"])[2] == int(hook, 16)
            assert {addr(s) for s in init[0]["topics"][2:]} == {r["usdc"], r["weth"]}
            assert data["codeHashes"][hook] != keccak("0x")
        counts, premiums = Counter(), Counter()
        matches = Counter()
        underwriting_wallets = set()
        first_event = {}
        for tx, receipt in data["receipts"].items():
            events = [l for l in receipt["logs"] if l["address"] == hook]
            if not events:
                continue
            assert data["start"] <= receipt["block"] <= CUTOFF
            flows = Counter()
            for l in receipt["logs"]:
                t = l["topics"]
                if len(t) == 3 and t[0] == transfer:
                    flows[l["address"], addr(t[1]), addr(t[2])] += words(l["data"])[0]
            for l in events:
                t = l["topics"]
                name = signatures[t[0]]
                counts[name] += 1
                first_event[name] = min(first_event.get(name, (receipt["block"], tx)), (receipt["block"], tx))
                amounts = words(l["data"])
                if name in ("UnderwriterDeposited", "UnderwriterWithdrew"):
                    actor, token = addr(t[1]), addr(t[2])
                    assert token in (r["usdc"], r["weth"])
                    underwriting_wallets.add(actor)
                    sender, to, value = (actor, hook, amounts[0]) if name == "UnderwriterDeposited" else (hook, actor, amounts[1])
                    assert flows[token, sender, to] >= value > 0
                    flows[token, sender, to] -= value
                    matches[name] += 1
                elif name == "PremiumAccrued":
                    token = addr(t[1])
                    assert token in (r["usdc"], r["weth"]) and amounts[0] > 0
                    premiums[token] += amounts[0]
                    if flows[token, MANAGER, hook] >= amounts[0]:
                        flows[token, MANAGER, hook] -= amounts[0]
                        matches[name] += 1
                elif name == "ILClaimPaid":
                    actor = addr(t[1])
                    for token, value in zip((r["usdc"], r["weth"]), amounts[1:], strict=True):
                        assert flows[token, hook, actor] >= value
                        flows[token, hook, actor] -= value
                    matches[name] += 1
        reports[hook] = dict(counts={k: counts[k] for k in EVENTS}, matchedTransfers=dict(matches),
                            premiumTokenAtoms=dict(premiums), underwriterWallets=sorted(underwriting_wallets),
                            firstEvent=first_event)
    return reports


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, help="Write a new compressed witness")
    parser.add_argument("--index-rpc", default="https://ethereum-sepolia-rpc.publicnode.com")
    parser.add_argument("--receipt-rpc", default="https://gateway.tenderly.co/public/sepolia")
    args = parser.parse_args()
    path = args.capture or HERE / "observations.json.gz"
    if args.capture:
        witness = capture(args.index_rpc, args.receipt_rpc)
        summary = summarize(witness)
        with gzip.open(path, "xt") as dst:
            json.dump(witness, dst, sort_keys=True, separators=(",", ":"))
    else:
        with gzip.open(path, "rt") as src:
            summary = summarize(json.load(src))
    print(json.dumps(summary, indent=2, sort_keys=True))
