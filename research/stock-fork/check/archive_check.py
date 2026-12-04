#!/usr/bin/env python3
"""Real-chain (read-only archive) checks for research/stock-fork, independent of forklib.

  UHI_4663_RPC_ENV=/path/to/env python3 research/stock-fork/check/archive_check.py research/stock-fork/check/archive-check.json

* PoolManager 0x8366...0951 on 4663 at the pin block: code size, and byte comparison against the canonical Uniswap v4
  PoolManager on Ethereum mainnet (0x000000000004444c5dc75cB358380D2e3dE08A90), reporting which bytes differ.
* Stock tokens and USDG at the pin block: name, symbol, decimals, totalSupply, code size.
* Six price marks (first/last of each selected path + two random) re-read from the archive and compared with the cache.
* Secret leak scan: files under research/ containing the RPC URL, its host, its path, 'chainstack' or 'alchemy'
  (file names only).
Only eth_call / eth_getCode / eth_getBlockByNumber are sent. The URL is never printed.
"""
import json
import os
from pathlib import Path
import random
import re
import sys
import urllib.request

HERE = Path(__file__).resolve().parent
SF = HERE.parent
ROOT = SF.parents[1]
PIN = 129185073
PM = "0x8366a39cc670b4001a1121b8f6a443a643e40951"
PM_MAINNET = "0x000000000004444c5dc75cb358380d2e3de08a90"
TOKENS = dict(NVDA="0xd0601ce157db5bdc3162bbac2a2c8af5320d9eec", SPCX="0x4a0e65a3eccec6dbe60ae065f2e7bb85fae35eea",
              USDG="0x5fc5360d0400a0fd4f2af552add042d716f1d168")
POOLS = dict(NVDA="0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3", SPCX="0xc61284332117c3fb23a2a56cceffd07f7af60029")


def env():
    vals = {}
    for line in Path(os.environ["UHI_4663_RPC_ENV"]).read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals


V = env()


def rpc(var, method, *params):
    body = json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=list(params))).encode()
    req = urllib.request.Request(V[var], data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            reply = json.load(r)
    except Exception as exc:
        raise RuntimeError(f"{method} failed: {type(exc).__name__}") from None
    if "error" in reply:
        raise RuntimeError(f"{method}: error code {reply['error'].get('code')}")
    return reply["result"]


def call(to, data, block=PIN):
    return rpc("CHAINSTACK_RPC_4663", "eth_call", {"to": to, "data": data}, hex(block))


def abi_string(raw):
    b = bytes.fromhex(raw[2:])
    off = int.from_bytes(b[:32], "big")
    ln = int.from_bytes(b[off:off + 32], "big")
    return b[off + 32:off + 32 + ln].decode(errors="replace")


out = {}
# ---- PoolManager
code4663 = rpc("CHAINSTACK_RPC_4663", "eth_getCode", PM, hex(PIN))
code1 = rpc("CHAINSTACK_RPC_1", "eth_getCode", PM_MAINNET, "latest")
a, b = bytes.fromhex(code4663[2:]), bytes.fromhex(code1[2:])
diff = [i for i in range(min(len(a), len(b))) if a[i] != b[i]]
runs = []
for i in diff:
    if runs and i == runs[-1][1] + 1:
        runs[-1][1] = i
    else:
        runs.append([i, i])
pm_addr_bytes, main_addr_bytes = bytes.fromhex(PM[2:]), bytes.fromhex(PM_MAINNET[2:])
explained = []
for s, e in runs:
    # does the 20-byte window containing this run hold each deployment's own address?
    w4663 = any(a[k:k + 20] == pm_addr_bytes for k in range(max(0, e - 19), s + 1))
    w1 = any(b[k:k + 20] == main_addr_bytes for k in range(max(0, e - 19), s + 1))
    explained.append(dict(start=s, end=e, ownAddressImmutableBoth=w4663 and w1))
out["poolManager"] = dict(address=PM, bytes4663=len(a), bytesEthMainnetCanonical=len(b), sameLength=len(a) == len(b),
                          differingBytes=len(diff), differingRuns=explained,
                          owner4663="0x" + call(PM, "0x8da5cb5b")[-40:])
# ---- tokens
toks = {}
for sym, addr in TOKENS.items():
    toks[sym] = dict(address=addr, name=abi_string(call(addr, "0x06fdde03")), symbol=abi_string(call(addr, "0x95d89b41")),
                     decimals=int(call(addr, "0x313ce567"), 16), totalSupply=int(call(addr, "0x18160ddd"), 16),
                     codeBytes=len(rpc("CHAINSTACK_RPC_4663", "eth_getCode", addr, hex(PIN))) // 2 - 1)
cands = json.loads(Path("prior-evidence/uhi11-liquidity-20261118/"
                        "corrpairs/out/02-candidates.json").read_text())
blob = json.dumps(cands).lower()
for sym in ("NVDA", "SPCX"):
    toks[sym]["inEarlier203CandidateList"] = TOKENS[sym] in blob
out["tokens"] = toks
# ---- price marks spot check
random.seed(4663)
marks = {}
for sym, pool in POOLS.items():
    cache = json.loads(next((SF / "cache").glob(f"marks-{pool[:12]}-*.json")).read_text())
    rec = json.loads((SF / "check/run3" / f"{sym}.json").read_text())["pricePath"]
    picks = {rec["startHour"], rec["peakHour"], *random.sample(range(169), 2)}
    res = []
    for hr in sorted(picks):
        m = cache[hr]
        s0 = call(pool, "0x3850c7bd", m["block"])
        liq = int(call(pool, "0x1a686502", m["block"]), 16)
        hdr = rpc("CHAINSTACK_RPC_4663", "eth_getBlockByNumber", hex(m["block"]), False)
        sq = int(s0[2:66], 16)
        tick = int(s0[66:130], 16)
        tick = tick - 2**256 if tick >= 2**255 else tick
        res.append(dict(hour=hr, block=m["block"], match=(sq, tick, liq, int(hdr["timestamp"], 16)) ==
                        (m["sqrtPriceX96"], m["tick"], m["liquidity"], m["timestamp"])))
    marks[sym] = res
out["priceMarksSpotCheck"] = marks
# ---- leak scan (file names only)
secrets = [V["CHAINSTACK_RPC_4663"]]
m = re.match(r"https?://([^/]+)(/.*)?", secrets[0])
if m:
    secrets.append(m.group(1))
    if m.group(2) and len(m.group(2).strip("/")) > 4:
        secrets.append(m.group(2).strip("/"))
hits = {}
for f in (ROOT / "research").rglob("*"):
    if not f.is_file():
        continue
    data = f.read_bytes()
    low = data.lower()
    found = [k for k, s in (("url", secrets[0]),) if s.encode() in data]
    found += ["host"] if len(secrets) > 1 and secrets[1].encode() in data else []
    found += ["path"] if len(secrets) > 2 and secrets[2].encode() in data else []
    found += [w for w in ("chainstack", "alchemy") if w.encode() in low]
    if found:
        hits[str(f.relative_to(ROOT))] = found
out["leakScan"] = dict(scope="all files under research/", hits=hits)
Path(sys.argv[1]).write_text(json.dumps(out, indent=2) + "\n")
print(json.dumps({k: v for k, v in out.items() if k != "poolManager"} | {"pm": {k: v for k, v in out["poolManager"].items()
                                                                                 if k != "differingRuns"},
                                                                          "pmRuns": out["poolManager"]["differingRuns"][:12]},
                 indent=1))
