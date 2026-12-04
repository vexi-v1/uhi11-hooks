#!/usr/bin/env python3
"""Every NVDA, SPCX and QQQ day before 2026-11-04 on 4663 forks, with the unchanged research/stock-floor-everyday runner.

  # 1. archive reads (boundaries, marks, swap paths), cached in ./cache (gitignored)
  python3 research/stock-floor-everyday-full/run_full.py paths
  # 2. forks, one process per port (18750-18769); --shard k/n takes every n-th day of the token, newest first
  UHI_FULL_ANVIL_PORT=18750 python3 research/stock-floor-everyday-full/run_full.py fork --token SPCX \
      --out research/stock-floor-everyday-full/evidence/run1 --shard 0/2

Imported unchanged from research/stock-floor-everyday: run.py term() (the whole day: deploy, deposits, path replay,
bid, outcome, holder rule, floor proof, exits, conservation), path.py day_path() (sampled path and swap marks),
forklib.py (archive client, Anvil node) and stats.py. This file only supplies what PREREG.json lists under
`runner`: the day list, the QQQ pool, the port range 18750-18769, this folder's cache, day boundaries bracketed by
already-cached block timestamps, the research/stock-replay swap cache for every block up to its head, and one
evidence file per day. Nothing is written to research/stock-floor-everyday.
The archive endpoint is read from CHAINSTACK_RPC_4663 (or the variable named by UHI_4663_RPC_VAR) and is never
printed or written. Every write goes to a local Anvil fork (chain id 31337).
"""
import argparse
from bisect import bisect_left, bisect_right
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EVERYDAY = ROOT / "research/stock-floor-everyday"
sys.path.insert(0, str(EVERYDAY))
import forklib as F  # noqa: E402
import path as P  # noqa: E402

PREREG = json.loads((HERE / "PREREG.json").read_text())
TOKENS = ("SPCX", "NVDA", "QQQ")  # PREREG timeBudget order
DAYS = PREREG["days"]["list"]
REPLAY = ROOT / "research/stock-replay"
PORTS = (18750, 18769)

# ---- Configuration of the imported modules (no file of research/stock-floor-everyday is changed) ------------------
F.CACHE = HERE / "cache"
F.ANVIL_PORT = int(os.environ.get("UHI_FULL_ANVIL_PORT", "18750"))
P.TOKENS["QQQ"] = dict(pool=PREREG["pools"]["QQQ"]["pool"], stock=PREREG["pools"]["QQQ"]["stock"], b0=False,
                       created=47501593)
for _t in TOKENS:
    F.demo.check(P.TOKENS[_t]["pool"] == PREREG["pools"][_t]["pool"] and P.TOKENS[_t]["stock"] == PREREG["pools"][_t]["stock"]
                 and P.TOKENS[_t]["b0"] == PREREG["pools"][_t]["stockIsCurrency0"], f"{_t} pool differs from PREREG")

_lock = threading.Lock()
_rows, _blocks = {}, {}


def replay_rows(sym):
    """research/stock-replay/cache/swaps-<SYMBOL>.json.gz, every row (the everyday runner keeps blocks >= 1e8 only)."""
    with _lock:
        if sym not in _rows:
            f = REPLAY / "cache" / f"swaps-{sym}.json.gz"
            rows = json.load(gzip.open(f, "rt")) if f.exists() else None
            if rows is not None:
                rows.sort(key=lambda r: (r[0], r[1]))
                _blocks[sym] = [r[0] for r in rows]
            _rows[sym] = rows
        return _rows[sym]


def swaps(archive, sym, lo, hi):
    """Same rows and source labels as path.swaps(), with a bisect instead of a scan over millions of rows."""
    rows = replay_rows(sym)
    if rows is None or hi > P.REPLAY_HEAD:
        return _orig_swaps(archive, sym, lo, hi)
    i, j = bisect_left(_blocks[sym], lo), bisect_right(_blocks[sym], hi)
    out = [[r[0], r[1], int(r[3]), r[2], None] for r in rows[i:j]]
    return dict(rows=out, sources=[dict(blocks=[lo, hi], source="research/stock-replay/cache/swaps-%s.json.gz" % sym)])


_orig_swaps = P.swaps
P.replay_rows = replay_rows
P.swaps = swaps

_known = None


def known_timestamps():
    """(block, timestamp) pairs already on disk: research/stock-replay/cache/timestamps.json and the swap caches.
    Used only to bracket the header search; every boundary is then checked against fetched headers."""
    global _known
    with _lock:
        if _known is None:
            pairs = {int(k): v for k, v in json.loads((REPLAY / "cache/timestamps.json").read_text()).items()}
            hdr = F.CACHE / "headers.json"
            if hdr.exists():
                pairs.update({int(k): v[0] for k, v in json.loads(hdr.read_text()).items()})
            for sym in TOKENS:
                f = REPLAY / "cache" / f"swaps-{sym}.json.gz"
                for r in json.load(gzip.open(f, "rt")):
                    pairs[r[0]] = r[4]
            items = sorted(pairs.items())
            _known = ([b for b, _ in items], [t for _, t in items])
        return _known


def first_at_or_after(heads, t):
    blocks, ts = known_timestamps()
    i = bisect_left(ts, t)
    F.demo.check(0 < i < len(ts), "No cached bracket for the target time")
    return heads.first_at_or_after(t, blocks[i - 1], blocks[i])


def boundaries(archive, heads, day, head):
    """path.boundaries() with the same definitions; brackets come from cached timestamps instead of a wide search."""
    def find():
        mid = P._midnight(day)
        F.demo.check(heads.get(head) > mid + 86400, "The archive head is not past the end of the day")
        opening = first_at_or_after(heads, mid) - 1
        hours = {f"hour{h:02d}": first_at_or_after(heads, mid + h * 3600) for h in range(1, 24)}
        bid = first_at_or_after(heads, mid + 7140)
        decision = first_at_or_after(heads, mid + 86340) - 1
        return dict(day=day, midnightTs=mid, opening=opening, bid=bid, bidTargetTs=mid + 7140,
                    decision=decision, decisionTargetTs=mid + 86340, hours=hours,
                    source="found here from headers (brackets from cached block timestamps)")

    b = P._cached(archive, f"boundaries-{day}", find)
    mid = b["midnightTs"]
    checks = dict(
        opening=heads.get(b["opening"]) < mid <= heads.get(b["opening"] + 1),
        bid=heads.get(b["bid"] - 1) < mid + 7140 <= heads.get(b["bid"]),
        decision=heads.get(b["decision"]) < mid + 86340 <= heads.get(b["decision"] + 1),
        hours=all(heads.get(v - 1) < mid + int(k[4:]) * 3600 <= heads.get(v) for k, v in b["hours"].items()))
    F.demo.check(all(checks.values()), f"Boundary check failed on {day}")
    ref = json.loads(P.REPLAY_DAYS.read_text()).get(day) if P.REPLAY_DAYS.exists() else None
    cross = None
    if ref:
        cross = {k: dict(here=b[k], stockReplay=ref.get(k), equal=b[k] == ref.get(k))
                 for k in ("opening", "bid", "decision") if k in ref}
    return dict(b, headerChecks=checks, stockReplayCrossCheck=cross)


P.boundaries = boundaries


@contextmanager
def fork(block, seed):
    """forklib.fork() with this folder's port range (18750-18769)."""
    url = F._env()
    F.demo.check(PORTS[0] <= F.ANVIL_PORT <= PORTS[1], "UHI_FULL_ANVIL_PORT must be in 18750-18769")
    F.demo.check(F._port_free(F.ANVIL_PORT), f"Port {F.ANVIL_PORT} is in use")
    anvil = shutil.which("anvil")
    with tempfile.TemporaryDirectory(prefix="uhi-floor-full-fork-") as work:
        ipc = Path(work) / "node.ipc"
        (Path(work) / "foundry.toml").write_text('[rpc_endpoints]\nuhi_4663 = "${UHI_4663_ARCHIVE}"\n')
        args = [anvil, "--fork-url", "uhi_4663", "--fork-block-number", str(block), "--chain-id", str(F.LOCAL_CHAIN_ID),
                "--host", "127.0.0.1", "--port", str(F.ANVIL_PORT), "--ipc", str(ipc), "--mnemonic-seed-unsafe", str(seed),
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
                else:
                    raise RuntimeError("Timed out waiting for the Anvil IPC socket")
                yield F.Fork(ipc)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()


def paths(args):
    archive = F.Archive()
    heads = P.Headers(archive)
    head = int(archive.rpc("eth_blockNumber"), 16)
    known_timestamps()
    every = sorted({x for t in TOKENS for x in DAYS[t]})
    t0 = time.time()
    with ThreadPoolExecutor(args.threads) as ex:
        list(ex.map(lambda x: boundaries(archive, heads, x, head), every))
    heads.save()
    print(f"boundaries: {len(every)} days, {time.time() - t0:.0f} s, requests {archive.requests}", flush=True)
    for sym in TOKENS:
        t0 = time.time()
        with ThreadPoolExecutor(args.threads) as ex:
            res = list(ex.map(lambda x: P.day_path(archive, heads, sym, x, head), DAYS[sym]))
        heads.save()
        bad = [p["day"] for p in res if not p["realSwapPath"]["swapSourceCheck"]["allEqual"]]
        print(f"{sym}: {len(res)} paths, {time.time() - t0:.0f} s, swap-source check fails on {bad or 'no day'}, "
              f"requests {archive.requests}", flush=True)
        _rows.pop(sym, None)


def fork_days(args):
    import run as R  # the unchanged everyday runner
    F.demo.check(os.environ.get("FOUNDRY_OUT") and Path(os.environ["FOUNDRY_OUT"]).exists(),
                 "Set FOUNDRY_OUT to the build output of `forge build` (see README)")
    R.configure(args.token)
    if not args.no_build:
        R.build()
    archive = F.Archive()
    heads = P.Headers(archive)
    head = int(archive.rpc("eth_blockNumber"), 16)
    wanted = [x for x in args.days.split(",") if x]
    F.demo.check(all(x in DAYS[args.token] for x in wanted), "--days names a day outside the PREREG list")
    out = args.out / args.token
    out.mkdir(parents=True, exist_ok=True)
    # Newest first (PREREG timeBudget). Days that already have an evidence file are kept and skipped (resume);
    # a recorded failure is run again and its file replaced.
    def done(x):  # an evidence file that is not a recorded failure
        f = out / f"{x}.json"
        return f.exists() and json.loads(f.read_text()).get("outcome") != "failed"

    def failed(x):
        f = out / f"{x}.json"
        return f.exists() and json.loads(f.read_text()).get("outcome") == "failed"

    order = [x for x in reversed(DAYS[args.token]) if (not wanted or x in wanted) and not done(x)
             and (failed(x) or not args.failed_only)]
    k, n = map(int, args.shard.split("/"))
    order = order[k::n]
    for day in order:
        f = out / f"{day}.json"
        t0 = time.time()
        try:
            p = P.day_path(archive, heads, args.token, day, head)
            with fork(p["boundaries"]["opening"], seed=R.SEED) as n_:
                hb = n_.rpc("eth_getBlockByNumber", "latest", False)
                F.demo.check(int(hb["number"], 16) == p["boundaries"]["opening"], "Fork not at the pin")
                n_.timestamp = int(hb["timestamp"], 16)
                n_.gas_price = max(R.MIN_GAS_PRICE, 2 * int(hb.get("baseFeePerGas", "0x0"), 16))
                actors = [a.lower() for a in n_.rpc("eth_accounts")[:6]]
                official = {kk: dict(address=a, runtimeBytes=len(n_.rpc("eth_getCode", a, "latest")) // 2 - 1,
                                     codeKeccak=F.demo.cast("keccak", n_.rpc("eth_getCode", a, "latest")))
                            for kk, a in R.OFFICIAL.items()}
                F.demo.check(all(v["runtimeBytes"] > 0 for v in official.values()), "Missing official contract on the fork")
                F.demo.check(n_.read(R.STATE, "poolManager()")[0] == int(R.PM, 16), "StateView is not wired to the PoolManager")
                fk = dict(sourceChainId=4663, forkBlock=p["boundaries"]["opening"], forkBlockHash=hb["hash"],
                          forkTimestamp=int(hb["timestamp"], 16), forkUtc=R._utc(int(hb["timestamp"], 16)),
                          localChainId=F.LOCAL_CHAIN_ID, accountsMnemonicSeed=R.SEED, gasPriceWei=n_.gas_price,
                          officialContracts=official,
                          actors=dict(zip(("admin", "writerA", "writerB", "plainLP", "trader", "safeOwner"), actors)))
                n_.receipts = {}
                res = R.term(n_, p, actors)
                res["receipts"] = n_.receipts
                res["fork"] = fk
        except Exception as exc:  # recorded and listed, never dropped (PREREG days.notForkedOnlyIf)
            res = dict(day=day, symbol=args.token, outcome="failed", error=F.redact(repr(exc))[:600],
                       trace=F.redact(traceback.format_exc())[-1500:].replace(str(ROOT), "<repo>"))
        res["runSeconds"] = round(time.time() - t0, 1)
        f.write_text(json.dumps(res, separators=(",", ":")) + "\n")
        r = res.get("summaryRow")
        print(f"{args.token} {day} {res['outcome']:>12} {res['runSeconds']:6.1f}s"
              + (f" holder A {r['holderA_USDG']} B {r['holderB_USDG']}" if r else f" {res.get('error', '')[:200]}"),
              flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("paths")
    a.add_argument("--threads", type=int, default=12)
    b = sub.add_parser("fork")
    b.add_argument("--token", required=True, choices=TOKENS)
    b.add_argument("--out", type=Path, required=True)
    b.add_argument("--days", default="")
    b.add_argument("--shard", default="0/1")
    b.add_argument("--no-build", action="store_true")
    b.add_argument("--failed-only", action="store_true", help="run only days whose evidence file records a failure")
    args = ap.parse_args()
    (paths if args.cmd == "paths" else fork_days)(args)


if __name__ == "__main__":
    main()
