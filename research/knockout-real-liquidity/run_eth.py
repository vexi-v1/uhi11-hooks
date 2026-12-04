#!/usr/bin/env python3
"""Every-day ETH replay of the RangeCall escrowed floor on Ethereum mainnet forks (see PREREG.json).

Adapted from research/stock-floor-second-driver/run.py (that file is not edited). One Anvil fork of Ethereum
mainnet per day, pinned at the day's opening block. Deploys hook A (floorBps 2500), twin B (floorBps 0) and a
hookless plain pool on the official v4 PoolManager with real USDC (currency0) and real WETH (currency1, the base),
opens one series per hook, replays EVERY real swap of the day of the v3 USDC/WETH 0.05% pool (archive.py) as a
price target on all three pools in batches, bids at the real 01:59 block time, lets the holder act at the 23:59
decision block by the rule, records the failed-path state, expires, closes and redeems, and records every token
amount.

usage: python3 run.py YYYY-MM-DD [...] --port 18890 --out evidence/run1 [--build DIR]
The fork URL comes from CHAINSTACK_RPC_1 (or the variable named in EF_RPC_VAR) and is never printed.
"""
import realmethod
import argparse, json, os, subprocess, sys, time, urllib.request, calendar, datetime, signal
from fractions import Fraction
from decimal import Decimal, getcontext

getcontext().prec = 80
HERE = os.path.dirname(os.path.abspath(__file__))
METHOD = "committed"  # set by --method
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
PREREG = json.load(open(os.path.join(HERE, "..", "eth-floor-everyday", "PREREG.json")))  # pool, tokens, PoolManager of the original driver
PM = PREREG["pool"]["poolManager"].split()[0]
USDC = PREREG["pool"]["quote"].split()[1]
WETH = PREREG["pool"]["base"].split()[1]
LOT_BASE = 10  # WETH of range base (PREREG adaptations.lot)
MAX_BASE = 100  # WETH, openSeries maxBase
CREATE2 = "0x4e59b44847b379578588920ca78fbf26c0b4956c"
URL_VAR = os.environ.get("EF_RPC_VAR", "CHAINSTACK_RPC_1")
MAXU = (1 << 256) - 1
MAX128 = (1 << 128) - 1
BATCH = 250

ERRORS = {}  # selector -> name, every error declared in src/rangecall/IRangeCall.sol (filled by load_errors)


def load_errors():
    import re
    src = open(os.path.join(ROOT, "src", "rangecall", "IRangeCall.sol")).read()
    for m in re.finditer(r"error (\w+)\(([^)]*)\);", src):
        name, args = m.group(1), m.group(2)
        types = ",".join(a.split()[0].replace("Phase", "uint8") for a in args.split(",") if a.strip())
        ERRORS[sel(f"{name}({types})")] = name
PHASES = ["None", "Open", "Auction", "Void", "Live", "Lapsed", "Exercised", "KnockedOut", "Expired", "Unsold"]

_SIG = {}


def sel(sig):
    if sig not in _SIG:
        _SIG[sig] = subprocess.check_output(["cast", "sig", sig], text=True).strip()[2:]
    return _SIG[sig]


def keccak(hexdata):
    return subprocess.check_output(["cast", "keccak", hexdata], text=True).strip()


# --- minimal ABI encoding -------------------------------------------------------------------------------
def w(v):
    if isinstance(v, bool):
        v = int(v)
    if isinstance(v, str):
        v = int(v, 16)
    return format(v & MAXU, "064x")


def enc(*args):
    """Static words, a ('bytes', hex) or ('arr', [ints]) tail item each."""
    head, tail = [], []
    nhead = 0
    for a in args:
        nhead += len(a) if isinstance(a, list) else 1
    off = nhead * 32
    for a in args:
        if isinstance(a, list):
            head += [w(x) for x in a]
        elif isinstance(a, tuple) and a[0] == "bytes":
            b = a[1][2:] if a[1].startswith("0x") else a[1]
            head.append(w(off))
            n = len(b) // 2
            pad = b + "0" * ((64 - len(b) % 64) % 64)
            tail.append(w(n) + pad)
            off += 32 + len(pad) // 2
        elif isinstance(a, tuple) and a[0] == "arr":
            head.append(w(off))
            body = w(len(a[1])) + "".join(w(x) for x in a[1])
            tail.append(body)
            off += len(body) // 2
        else:
            head.append(w(a))
    return "".join(head) + "".join(tail)


def cd(sig, *args):
    return "0x" + sel(sig) + enc(*args)


def words(h):
    h = h[2:] if h.startswith("0x") else h
    return [int(h[i:i + 64], 16) for i in range(0, len(h), 64)]


def s256(v):
    return v - (1 << 256) if v >> 255 else v


# --- Anvil ----------------------------------------------------------------------------------------------
class Chain:
    def __init__(self, port):
        self.url = f"http://127.0.0.1:{port}"
        self.ts = None

    def rpc(self, m, p):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": m, "params": p}).encode()
        req = urllib.request.Request(self.url, body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=1800) as r:
            out = json.loads(r.read())
        if "error" in out:
            raise RuntimeError(f"{m}: {out['error']}")
        return out["result"]

    def call(self, to, data, frm=None):
        tx = {"to": to, "data": data}
        if frm:
            tx["from"] = frm
        return self.rpc("eth_call", [tx, "latest"])

    def send(self, frm, to, data, gas=30_000_000):
        tx = {"from": frm, "data": data, "gas": hex(gas)}
        if to:
            tx["to"] = to
        return self.rpc("eth_sendTransaction", [tx])

    def mine(self, ts):
        if self.ts is not None and ts <= self.ts:
            ts = self.ts + 1
        self.rpc("evm_setNextBlockTimestamp", [ts])
        self.rpc("evm_mine", [])
        self.ts = ts
        return ts

    def receipt(self, h):
        return self.rpc("eth_getTransactionReceipt", [h])

    def revert_of(self, h):
        tr = self.rpc("debug_traceTransaction", [h, {"tracer": "callTracer"}])
        return decode_revert(tr.get("output", "0x") or "0x")

    def try_call(self, frm, to, data):
        """eth_call; returns ("ok", returndata) or ("revert", decoded reason)."""
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_call",
                           "params": [{"from": frm, "to": to, "data": data, "gas": hex(10_000_000)}, "latest"]}).encode()
        req = urllib.request.Request(self.url, body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as r:
            out = json.loads(r.read())
        if "error" in out:
            d = out["error"].get("data", "0x")
            if isinstance(d, dict):
                d = d.get("data", "0x")
            return "revert", decode_revert(d or "0x")
        return "ok", out["result"]


def decode_revert(out):
    name = ERRORS.get(out[2:10], out[:10])
    if name == "WrongPhase" and len(out) >= 74:
        name += f"({PHASES[int(out[10:74], 16)]})"
    return name


def bal(ch, token, who):
    return int(ch.call(token, cd("balanceOf(address)", who)), 16)


def price_q_per_s(sqrtp, stock0):
    """Quote wei per stock wei, exact."""
    s2 = Fraction(sqrtp * sqrtp, 1 << 192)
    return s2 if stock0 else 1 / s2


def sqrt_at_tick(t):
    return Decimal("1.0001") ** (Decimal(t) / 2) * (Decimal(2) ** 96)


def run_day(day, port, outdir, build):
    token = "ETH"
    path = json.load(open(os.path.join(HERE, "cache", f"path-ETH-{day}.json")))
    stock = WETH  # the base; "stock" in this code is the base token of the rule
    stock0 = path["baseIsCurrency0"]
    assert stock0 is False  # USDC < WETH by address: WETH is currency1
    b = path["bounds"]
    d0 = b["dayStart"]
    sp_open = int(path["opening"]["sqrtPriceX96"])
    tick_open = path["opening"]["tick"]
    L_bg = int(path["opening"]["liquidity"])
    decS, decQ = path["decimalsBase"], path["decimalsQuote"]
    assert (decS, decQ) == (18, 6)
    c0, c1 = (stock, USDC) if stock0 else (USDC, stock)
    assert int(c0, 16) < int(c1, 16)
    rec = {"token": token, "day": day, "method": METHOD, "driver": "research/knockout-real-liquidity/" + os.path.basename(__file__), "copiedFrom": "research/eth-floor-everyday/run.py",
           "startedUtc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "bounds": {k: b[k] for k in ("opening", "openingTs", "bid", "bidTs", "decision", "decisionTs", "expiry")},
           "archiveChecks": path["checks"], "realSwaps": len(path["swaps"]),
           "replayBatchSize": BATCH}

    # range from the rule
    u_open = tick_open if stock0 else -tick_open
    center = -((-u_open) // 10) * 10
    strike_u, cap_u = center + 200, center + 690
    lo, hi = (strike_u, cap_u) if stock0 else (-cap_u, -strike_u)
    strike_tick = lo if stock0 else hi
    rec["range"] = {"uOpen": u_open, "center": center, "tickLower": lo, "tickUpper": hi, "strikeTick": strike_tick}

    # path targets
    targets_pre, targets_post = [], []
    last = sp_open
    ticks = [tick_open]
    for s in path["swaps"]:
        p = int(s["sqrtPriceX96"])
        ticks.append(s["tick"])
        if p == last:
            continue
        last = p
        (targets_pre if s["block"] <= b["bid"] else targets_post).append((p, s["block"]))
    if METHOD != "committed":
        packed, skipped = realmethod.packed_swaps(path)
        if METHOD == "realLp":
            tm0 = realmethod.load_tickmap(token, day)
            _, span0 = realmethod.segments(tm0, ticks, [lo, hi], 1)
            lpev0 = json.load(open(os.path.join(HERE, "cache", f"lp-{token}-{day}.json")))
            grid0, _ = realmethod.lp_grid(tm0, lpev0, span0, 1)
            packed, lpinfo = realmethod.merged_ops(path, lpev0, grid0)
            rec["lpEvents"] = {"mints": lpev0["mints"], "burns": lpev0["burns"], **lpinfo}
        targets_pre = [(v, bk) for v, bk in packed if bk <= b["bid"]]
        targets_post = [(v, bk) for v, bk in packed if bk > b["bid"]]
        rec["skippedNoInput"] = skipped
    rec["replayedMoves"] = {"preBid": len(targets_pre), "postBid": len(targets_post)}
    sp_dec = int(path["decisionSlot0"]["sqrtPriceX96"])
    assert last == sp_dec

    url = os.environ.get(URL_VAR)
    if not url:
        raise SystemExit("fork URL variable not set")
    log = open(os.devnull, "w")
    anvil = subprocess.Popen(["anvil", "--fork-url", url, "--fork-block-number", str(b["opening"]), "--port", str(port),
                              "--chain-id", "31337", "--no-mining", "--disable-block-gas-limit",
                              "--disable-code-size-limit", "--mnemonic-seed-unsafe", "5402346", "--accounts", "8",
                              "--silent", "--fork-retry-backoff", "2000", "--retries", "10"],
                             stdout=log, stderr=log)
    rec["anvilPid"] = anvil.pid
    try:
        ch = Chain(port)
        for _ in range(120):
            try:
                ch.rpc("eth_chainId", [])
                break
            except Exception:
                time.sleep(0.5)
        accts = ch.rpc("eth_accounts", [])
        dep, wA, wB, hA, hB = accts[:5]
        ch.ts = int(ch.rpc("eth_getBlockByNumber", ["latest", False])["timestamp"], 16)
        assert ch.ts == b["openingTs"]
        t_setup = b["openingTs"]

        def tx_ok(h, what):
            r = ch.receipt(h)
            if r is None or int(r["status"], 16) != 1:
                raise RuntimeError(f"{what} failed: {ch.revert_of(h) if r else 'no receipt'}")
            return r

        def mine_all(hs, ts):
            ch.mine(ts)
            return [tx_ok(h, n) for n, h in hs]

        art = lambda f, c: json.load(open(os.path.join(build, f, c + ".json")))["bytecode"]["object"]
        # 1. deployments: three actors and the lens
        hs = []
        for name in ("trader", "bg", "plain"):
            hs.append((name, ch.send(dep, None, art("KRActor.sol", "KRActor") + enc(PM), 6_000_000)))
        hs.append(("lens", ch.send(dep, None, art("RangeCallExerciseLens.sol", "RangeCallExerciseLens"), 8_000_000)))
        rs = mine_all(hs, t_setup + 1)
        trader, bg, plain, lens = [r["contractAddress"] for r in rs]

        # 2. tick spacing: first of 10, 5, 2, 1 whose hookless pool is not initialized on 4663
        spacing = None
        for sp in (10, 5, 2, 1):
            pid = keccak("0x" + enc(c0, c1, 500, sp, 0))
            slot = keccak("0x" + enc(pid, 6))
            v = int(ch.call(PM, cd("extsload(bytes32)", slot)), 16)
            if v == 0:
                spacing = sp
                break
        rec["tickSpacing"] = spacing
        assert lo % spacing == 0 and hi % spacing == 0

        # 3. hooks by CREATE2 with flags 0x2040
        hook_code = art("RangeCallHook.sol", "RangeCallHook")
        hooks = {}
        hs = []
        for name, curator, floor in (("A", wA, 2500), ("B", wB, 0)):
            init = hook_code + enc(PM, c0, c1, 500, spacing, sp_open, stock0, curator, 10**6, floor)
            h = keccak(init)
            out = subprocess.check_output(["cast", "create2", "--ends-with", "2040", "--deployer", CREATE2,
                                           "--init-code-hash", h], text=True)
            addr = salt = None
            for line in out.splitlines():
                if line.startswith("Address:"):
                    addr = line.split()[1]
                if line.startswith("Salt:"):
                    salt = [x for x in line.split() if x.startswith("0x")][0] if "0x" in line else hex(int(line.split()[1]))
            salt = "0x" + format(int(salt, 16), "064x")
            assert int(addr, 16) & 0x3FFF == 0x2040
            hooks[name] = addr
            hs.append((f"hook{name}", ch.send(dep, CREATE2, salt + init[2:], 12_000_000)))
        # plain pool initialize
        keyP = [c0, c1, 500, spacing, 0]
        hs.append(("initPlain", ch.send(dep, PM, cd("initialize((address,address,uint24,int24,address),uint160)", keyP, sp_open), 1_000_000)))
        mine_all(hs, t_setup + 2)
        for n, a in hooks.items():
            assert len(ch.rpc("eth_getCode", [a, "latest"])) > 1000, f"hook {n} not deployed"
        keyA = [c0, c1, 500, spacing, hooks["A"]]
        keyB = [c0, c1, 500, spacing, hooks["B"]]
        rec["addresses"] = {"hookA": hooks["A"], "hookB": hooks["B"], "lens": lens, "trader": trader, "bgLP": bg,
                            "plainLP": plain, "writerA": wA, "writerB": wB, "holderA": hA, "holderB": hB}

        # 4. funding by anvil_dealERC20 (balances set before any transfer)
        big_s = 10**9 * 10**decS  # 1e9 WETH
        big_q = 10**12 * 10**decQ  # 1e12 USDC (USDC v2.2 keeps a blacklist flag in the top bit; far below it)
        fund = {trader: (big_s, big_q), bg: (big_s, big_q), plain: (100 * 10**decS, 0),
                wA: (100 * 10**decS, 0), wB: (100 * 10**decS, 0), hA: (0, 10**9 * 10**decQ), hB: (0, 10**9 * 10**decQ)}
        # The balance slot is found by tracing balanceOf (the last SLOAD it executes; for the USDC proxy that is
        # the implementation's balance mapping in the proxy's storage) and written directly; verified by balanceOf.
        def deal(tok, who, amt):
            tr = ch.rpc("debug_traceCall", [{"to": tok, "data": cd("balanceOf(address)", who)}, "latest", {"enableMemory": False}])
            slots = [o["stack"][-1] for o in tr["structLogs"] if o["op"] == "SLOAD"]
            slot = slots[-1]
            ch.rpc("anvil_setStorageAt", [tok, "0x" + format(int(slot, 16), "064x"), "0x" + format(amt, "064x")])
            got = bal(ch, tok, who)
            if got != amt:
                raise RuntimeError(f"balance write failed for {tok}: {got} != {amt}")
        rec["funding"] = "storage write of the balance slot found by tracing balanceOf, verified by balanceOf"
        for who, (s_amt, q_amt) in fund.items():
            deal(stock, who, s_amt)
            deal(USDC, who, q_amt)
        tracked = {"PoolManager": PM, "hookA": hooks["A"], "hookB": hooks["B"], "lens": lens, "trader": trader,
                   "bgLP": bg, "plainLP": plain, "writerA": wA, "writerB": wB, "holderA": hA, "holderB": hB,
                   "deployer": dep}

        def snap():
            return {n: {"weth": bal(ch, stock, a), "usdc": bal(ch, USDC, a)} for n, a in tracked.items()}
        start = snap()
        for n, (s_amt, q_amt) in [("trader", fund[trader]), ("writerA", fund[wA]), ("holderA", fund[hA])]:
            assert start[n]["weth"] == s_amt and start[n]["usdc"] == q_amt, f"dealERC20 did not set {n}"

        # 5. background, series, deposits, approvals
        tmin = min(ticks) - 2000
        tmax = max(ticks) + 2000
        blo = (tmin // spacing) * spacing
        bhi = -((-tmax) // spacing) * spacing
        L = int(ch.call(trader, cd("liquidityFor(int24,int24,uint256,bool)", lo, hi, LOT_BASE * 10**decS, stock0)), 16)
        rec["background"] = {"liquidity": str(L_bg), "tickLower": blo, "tickUpper": bhi}
        rec["lotLiquidity"] = str(L)
        hs = []
        if METHOD == "committed":
            for key in (keyA, keyB, keyP):
                hs.append(("bg", ch.send(dep, bg, cd("modify((address,address,uint24,int24,address),int24,int24,int256)", key, blo, bhi, L_bg), 3_000_000)))
        else:
            tm = realmethod.load_tickmap(token, day)
            assert tm["check"]["equalsLiquidity"] and int(tm["liquidity"]) == L_bg and tm["sqrtPriceX96"] == str(sp_open)
            segs, span = realmethod.segments(tm, ticks, [lo, hi], spacing)
            seeder = bg
            fresh = segs
            if METHOD == "realLp":
                lpev = json.load(open(os.path.join(HERE, "cache", f"lp-{token}-{day}.json")))
                grid, _ = realmethod.lp_grid(tm, lpev, span, spacing)
                assert realmethod.profile_at(grid, tick_open) == L_bg
                fresh = grid
                segs = [tuple(x) for x in grid if x[2] > 0]
                seeder = trader  # Mint/Burn ops run inside the trader's replay, so the trader must own the background
            rec["background"] = {"kind": "real tick map", "positions": len(segs), **span,
                                 "realInitializedTicks": tm["initializedTicks"], "tickMapCheck": tm["check"],
                                 "profileAtOpeningTick": str(realmethod.profile_at(segs, tick_open)),
                                 "logLiquidityCheck": realmethod.log_liquidity_check(path, segs)}
            assert realmethod.profile_at(segs, tick_open) == L_bg
            # speed only: pre-write the zero value of every PoolManager slot the background will touch in these
            # FRESH pools, so the fork does not fetch thousands of empty slots from the rate-limited archive
            nz = 0
            for key in (keyA, keyB, keyP):
                ret = words(ch.call(trader, cd("freshSlots((address,address,uint24,int24,address),int24[],int24[],address)", key,
                                               ("arr", [a for a, _, _ in fresh]), ("arr", [b2 for _, b2, _ in fresh]), seeder)))
                for x in set(ret[2:2 + ret[1]]):
                    ch.rpc("anvil_setStorageAt", [PM, "0x" + format(x, "064x"), "0x" + "0" * 64])
                    nz += 1
            rec["background"]["zeroSlotsPrewritten"] = nz
            CH = 120
            for key in (keyA, keyB, keyP):
                for i in range(0, len(segs), CH):
                    part = segs[i:i + CH]
                    hs.append(("bgMany", ch.send(dep, seeder, cd("modifyMany((address,address,uint24,int24,address),int24[],int24[],int256[])", key,
                                                            ("arr", [a for a, _, _ in part]), ("arr", [b2 for _, b2, _ in part]),
                                                            ("arr", [x for _, _, x in part])), 400_000 * len(part) + 2_000_000)))
        open_args = (lo, hi, d0 + 3600, d0 + 7200, d0 + 86400, 20, MAX_BASE * 10**decS)
        sig_open = "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)"
        ids = {}
        for n, wr in (("A", wA), ("B", wB)):
            ids[n] = int(ch.call(hooks[n], cd(sig_open, *open_args), wr), 16)
            hs.append((f"open{n}", ch.send(wr, hooks[n], cd(sig_open, *open_args), 1_000_000)))
            hs.append((f"approveS{n}", ch.send(wr, stock, cd("approve(address,uint256)", hooks[n], MAXU), 200_000)))
        for n, ho in (("A", hA), ("B", hB)):
            hs.append((f"approveQ{n}", ch.send(ho, USDC, cd("approve(address,uint256)", hooks[n], MAXU), 200_000)))
        mine_all(hs, t_setup + 3)
        hs = []
        for n, wr in (("A", wA), ("B", wB)):
            hs.append((f"deposit{n}", ch.send(wr, hooks[n], cd("deposit(uint256,uint128,uint256)", ids[n], L, MAXU), 2_000_000)))
        hs.append(("plainAdd", ch.send(dep, plain, cd("modify((address,address,uint24,int24,address),int24,int24,int256)", keyP, lo, hi, L), 2_000_000)))
        mine_all(hs, t_setup + 4)
        after_dep = snap()
        rec["localLiquidityAtOpening"] = {n: str(int(ch.call(trader, cd("poolLiquidity((address,address,uint24,int24,address))", k)), 16))
                                          for n, k in (("A", keyA), ("B", keyB), ("plain", keyP))}
        mine_all([("watch", ch.send(dep, trader, cd("setWatch(address,uint256,address,uint256,int24,int24)", hooks["A"], ids["A"], hooks["B"], ids["B"], lo, hi), 500_000))], t_setup + 5)
        sig_g = "growthInside((address,address,uint24,int24,address),int24,int24)"
        def growth(key):
            return words(ch.call(trader, cd(sig_g, key, lo, hi)))[:2]
        g_dep = {n: growth(k) for n, k in (("A", keyA), ("B", keyB), ("plain", keyP))}
        lot = {}
        for n in ("A", "B"):
            paid = start["writer" + n]["weth"] - after_dep["writer" + n]["weth"]
            lot[n] = paid
        plain_paid = start["plainLP"]["weth"] - after_dep["plainLP"]["weth"]
        base0 = plain_paid
        rec["deposit"] = {"writerA_wethPaid": str(lot["A"]), "writerB_wethPaid": str(lot["B"]),
                          "plain_wethPaid": str(plain_paid),
                          "floorA_expected": str(-((-lot["B"] * 2500) // 10000)),
                          "floorA_actual": str(lot["A"] - lot["B"])}

        # 6. replay
        def interp_ts(block):
            pts = [(b["opening"], b["openingTs"]), (b["bid"], b["bidTs"]), (b["decision"], b["decisionTs"])]
            for (b1, t1), (b2, t2) in zip(pts, pts[1:]):
                if block <= b2:
                    return t1 + (t2 - t1) * (block - b1) // max(b2 - b1, 1)
            return pts[-1][1]

        sig_rep = ("replay((address,address,uint24,int24,address)[3],uint160[])" if METHOD == "committed"
                   else "replayAmounts((address,address,uint24,int24,address)[3],uint256[])")
        gas_total = 0

        def replay(targets, cap_ts):
            nonlocal gas_total
            for i in range(0, len(targets), BATCH):
                chunk = targets[i:i + BATCH]
                data = cd(sig_rep, keyA + keyB + keyP, ("arr", [p for p, _ in chunk]))
                h = ch.send(dep, trader, data, (400_000 if METHOD == "committed" else 800_000) * 3 * len(chunk) + 2_000_000)
                ts = min(interp_ts(chunk[-1][1]), cap_ts)
                r = mine_all([("replay", h)], ts)[0]
                gas_total += int(r["gasUsed"], 16)

        t0 = time.time()
        replay(targets_pre, b["bidTs"] - 1)
        rec["replaySecondsPreBid"] = round(time.time() - t0, 1)

        def phase(n):
            return PHASES[int(ch.call(hooks[n], cd("phase(uint256)", ids[n])), 16)]

        def slot0_local(key):
            pid = keccak("0x" + enc(*key))
            slot = keccak("0x" + enc(pid, 6))
            v = int(ch.call(PM, cd("extsload(bytes32)", slot)), 16)
            t = (v >> 160) & 0xFFFFFF
            return v & ((1 << 160) - 1), t - (1 << 24) if t >> 23 else t

        sp_bid_local, tick_bid_local = slot0_local(keyA)
        rec["bidMark"] = {"localSqrtPriceX96": str(sp_bid_local), "realSqrtPriceX96": path["bidSlot0"]["sqrtPriceX96"],
                          "equal": str(sp_bid_local) == path["bidSlot0"]["sqrtPriceX96"], "localTick": tick_bid_local,
                          "realTick": path["bidSlot0"]["tick"]}
        rec["bidMark"]["tickDrift"] = {n: slot0_local(k)[1] - path["bidSlot0"]["tick"] for n, k in (("A", keyA), ("B", keyB), ("plain", keyP))}
        # time-dependent phase is read in the bid block itself through the bid's outcome
        pre = snap()
        hs = [("bid" + n, ch.send(ho, hooks[n], cd("bid(uint256,uint256,address)", ids[n], MAXU, ho), 3_000_000))
              for n, ho in (("A", hA), ("B", hB))]
        ch.mine(b["bidTs"])
        rec["bidLocalTs"] = ch.ts
        sold = {}
        bidres = {}
        for (n, h) in hs:
            r = ch.receipt(h)
            ok = int(r["status"], 16) == 1
            sold[n[-1]] = ok
            bidres[n[-1]] = {"ok": ok, "gas": int(r["gasUsed"], 16), "tx": h}
            if not ok:
                bidres[n[-1]]["revert"] = ch.revert_of(h)
        post = snap()
        prem = {n: pre["holder" + n]["usdc"] - post["holder" + n]["usdc"] for n in ("A", "B")}
        rec["bid"] = bidres
        rec["premium"] = {n: str(prem[n]) for n in prem}
        failed = {}
        sig_ex = "exercise(uint256,uint128,uint256,uint256,bytes)"

        def ex_probe(n, ho):
            st, out = ch.try_call(ho, hooks[n], cd(sig_ex, ids[n], 1, 0, MAXU, ("bytes", "0x")))
            return {"call": "exercise(id, 1 wei, 0, max, '') by the holder (eth_call, not sent)", "result": st,
                    "reason": out if st == "revert" else None, "phase": phase(n)}
        for n, ho in (("A", hA), ("B", hB)):
            if not sold[n]:
                failed.setdefault("bid", {})[n] = {
                    "revert": bidres[n]["revert"], "phaseAfter": None,
                    "holderWethDeltaInBidBlock": str(post["holder" + n]["weth"] - pre["holder" + n]["weth"]),
                    "holderUsdcDeltaInBidBlock": str(post["holder" + n]["usdc"] - pre["holder" + n]["usdc"]),
                    "hookWethDeltaInBidBlock": str(post["hook" + n]["weth"] - pre["hook" + n]["weth"]),
                    "hookUsdcDeltaInBidBlock": str(post["hook" + n]["usdc"] - pre["hook" + n]["usdc"])}

        t0 = time.time()
        replay(targets_post, b["decisionTs"] - 1)
        rec["replaySecondsPostBid"] = round(time.time() - t0, 1)
        rec["replayGas"] = gas_total
        cnt = {k: int(ch.call(trader, cd(k + "()")), 16) for k in
               ("swapsReplayed", "mismatchAB", "mismatchAP", "firstMismatchAP", "offTarget")}
        rec["replayCounters"] = cnt
        rec["drift"] = {"amountSwaps": int(ch.call(trader, cd("amountSwaps()")), 16), "lpOps": int(ch.call(trader, cd("lpOps()")), 16)}
        for i, n in enumerate(("A", "B", "plain")):
            rec["drift"][n] = {"maxAbs": int(ch.call(trader, cd("maxAbsDrift(uint256)", i)), 16),
                               "sumAbs": int(ch.call(trader, cd("sumAbsDrift(uint256)", i)), 16),
                               "last": s256(int(ch.call(trader, cd("lastDrift(uint256)", i)), 16)),
                               "atPriceLimit": int(ch.call(trader, cd("atPriceLimit(uint256)", i)), 16)}
        ko_idx = {n: int(ch.call(trader, cd(f"koIndex{n}()")), 16) for n in ("A", "B")}
        g_ko = {n: words(ch.call(trader, cd("koGrowthOf(uint256)", i)))[:2] for i, n in enumerate(("A", "B", "plain"))}
        g_dec = {n: growth(k) for n, k in (("A", keyA), ("B", keyB), ("plain", keyP))}
        rec["knockOutMove"] = ko_idx
        rec["writerPositionLiquidityAtDecision"] = {n: str(int(ch.call(trader, cd("positionLiquidity((address,address,uint24,int24,address),address,int24,int24,bytes32)", k, hooks[n], lo, hi, ids[n])), 16))
                                                    for n, k in (("A", keyA), ("B", keyB))}
        sp_dec_local, tick_dec_local = slot0_local(keyA)
        rec["decisionMark"] = {"localSqrtPriceX96": str(sp_dec_local), "realSqrtPriceX96": str(sp_dec),
                               "equal": sp_dec_local == sp_dec, "localTick": tick_dec_local,
                               "realTick": path["decisionSlot0"]["tick"],
                               "plainEqual": slot0_local(keyP)[0] == sp_dec, "hookBEqual": slot0_local(keyB)[0] == sp_dec,
                               "tickDrift": {n: slot0_local(k)[1] - path["decisionSlot0"]["tick"] for n, k in (("A", keyA), ("B", keyB), ("plain", keyP))},
                               "localSqrtPriceX96All": {n: str(slot0_local(k)[0]) for n, k in (("A", keyA), ("B", keyB), ("plain", keyP))}}

        # 7. decision: the holder's rule
        ph = {n: phase(n) for n in ("A", "B")}
        s_strike = sqrt_at_tick(strike_tick)
        above = (Decimal(sp_dec) > s_strike) if stock0 else (Decimal(sp_dec) < s_strike)
        rec["phaseAtDecision"] = ph
        rec["decisionAboveStrike"] = bool(above)
        rec["strikeMarginRel"] = float(abs(Decimal(sp_dec) / s_strike - 1))
        if not sold["A"] and not sold["B"]:
            reasons = {bidres[n]["revert"] for n in ("A", "B")}
            outcome = "void" if reasons == {"AuctionVoid"} else "unsold"
        elif ph["A"] == "KnockedOut" and ph["B"] == "KnockedOut":
            outcome = "knockOut"
        elif ph["A"] == "Live" and ph["B"] == "Live":
            outcome = "liveExercise" if above else "lapse"
        else:
            outcome = "mixed:" + ph["A"] + "/" + ph["B"]
        rec["outcome"] = outcome
        for n in failed.get("bid", {}):
            failed["bid"][n]["phaseAfter"] = phase(n)
        if outcome in ("knockOut", "lapse"):
            failed["atDecision"] = {n: ex_probe(n, ho) for n, ho in (("A", hA), ("B", hB))}
        before_h = snap()
        acts = {}
        lensq = {}
        hs = []
        sig_prep = "prepareExercise(address,uint256,uint128,uint16,bytes)"
        sig_prep_min = "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)"
        for n, ho in (("A", hA), ("B", hB)):
            act = "none"
            data = None
            if outcome == "liveExercise":
                act = "exercise"
                ret = ch.call(lens, cd(sig_prep, hooks[n], ids[n], MAX128, 0, ("bytes", "0x")), ho)
            elif outcome == "knockOut":
                slots = words(ch.call(hooks[n], cd("seriesSlots(uint256)", ids[n])))
                escrow = slots[13] & MAX128
                if n == "A" and above and escrow > 0:
                    act = "exerciseFloor"
                    ret = ch.call(lens, cd(sig_prep_min, hooks[n], ids[n], MAX128, escrow, 0, ("bytes", "0x")), ho)
                else:
                    act = "claim"
                    data = cd("claim(uint256)", ids[n])
            if act.startswith("exercise"):
                ws = words(ret)
                q = dict(zip(["baseBought", "claimAmount", "strikePaid", "quoteDue", "quoteReceived", "minClaim", "maxStrike"], ws[:7]))
                off = ws[7] // 32
                ln = ws[off]
                raw = ret[2:][(off + 1) * 64:(off + 1) * 64 + ln * 2]
                data = "0x" + raw
                lensq[n] = {k: str(v) for k, v in q.items()}
            acts[n] = act
            if data:
                hs.append((n, ch.send(ho, hooks[n], data, 3_000_000)))
        ch.mine(b["decisionTs"])  # the holder's block carries the real decision block's timestamp
        rec["holderLocalTs"] = ch.ts
        focal = {}
        for n, h in hs:
            r = ch.receipt(h)
            focal[n] = {"tx": h, "gas": int(r["gasUsed"], 16), "ok": int(r["status"], 16) == 1}
            if not focal[n]["ok"]:
                focal[n]["revert"] = ch.revert_of(h)
        after_h = snap()
        rec["holderActions"] = acts
        rec["holderTx"] = focal
        rec["lensQuote"] = lensq
        lens_check = {}
        for n in lensq:
            ds = after_h["holder" + n]["weth"] - before_h["holder" + n]["weth"]
            dq = after_h["holder" + n]["usdc"] - before_h["holder" + n]["usdc"]
            q = lensq[n]
            lens_check[n] = {"wethDelta": str(ds), "usdcDelta": str(dq),
                             "baseBoughtEqual": ds == int(q["baseBought"]),
                             "netQuoteEqual": dq == int(q["claimAmount"]) - int(q["strikePaid"])}
        rec["lensVsExecution"] = lens_check
        if outcome == "liveExercise":
            failed["afterFullExercise"] = {n: ex_probe(n, ho) for n, ho in (("A", hA), ("B", hB))}

        # 8. expiry, closes, redeems, plain exit
        ch.mine(d0 + 86400)
        if outcome == "lapse":
            failed["atExpiry"] = {n: ex_probe(n, ho) for n, ho in (("A", hA), ("B", hB))}
        rec["failedPath"] = failed
        hs = []
        for n, wr in (("A", wA), ("B", wB)):
            p = phase(n)
            if p in ("Void", "Lapsed"):
                hs.append((f"close{n}", ch.send(wr, hooks[n], cd("close(uint256)", ids[n]), 3_000_000)))
        ch.mine(ch.ts + 1)
        closes = {}
        for n, h in hs:
            r = ch.receipt(h)
            closes[n] = int(r["status"], 16) == 1
        hs = []
        for n, wr in (("A", wA), ("B", wB)):
            if sold[n]:
                hs.append((f"premium{n}", ch.send(wr, hooks[n], cd("claimPremium(uint256)", ids[n]), 1_000_000)))
        ch.mine(ch.ts + 1)
        for n, h in hs:
            tx_ok(h, n)
        hs = []
        for n, wr in (("A", wA), ("B", wB)):
            hs.append((f"redeem{n}", ch.send(wr, hooks[n], cd("redeem(uint256)", ids[n]), 2_000_000)))
        hs.append(("plainExit", ch.send(dep, plain, cd("modify((address,address,uint24,int24,address),int24,int24,int256)", keyP, lo, hi, -L), 2_000_000)))
        mine_all(hs, ch.ts + 1)
        rec["closes"] = closes
        end = snap()
        # residual ERC-6909 claims of the hooks
        resid = {}
        for n in ("A", "B"):
            resid[n] = {c: int(ch.call(PM, cd("balanceOf(address,uint256)", hooks[n], int(c, 16))), 16) for c in (c0, c1)}
        rec["hookResidualClaims"] = {n: {("weth" if c.lower() == stock.lower() else "usdc"): str(v) for c, v in d.items()} for n, d in resid.items()}

        # 9. metrics
        P = price_q_per_s(sp_dec, stock0)
        P_open = price_q_per_s(sp_open, stock0)
        unit = Fraction(10**decQ)
        lot_open = Fraction(LOT_BASE * 10**decS) * P_open / unit

        def delta(n, a, z):
            return z[n]["weth"] - a[n]["weth"], z[n]["usdc"] - a[n]["usdc"]

        def val(ds, dq):
            return (Fraction(ds) * P + dq) / unit

        res = {}
        for n in ("A", "B"):
            ds, dq = delta("holder" + n, start, end)
            res["holder" + n] = {"wethDelta": str(ds), "usdcDelta": str(dq), "net_USDC": float(val(ds, dq)),
                                 "net_bp": float(val(ds, dq) / lot_open * 10000)}
        dsp, dqp = delta("plainLP", start, end)
        plain_v = val(dsp, dqp)
        for n in ("A", "B"):
            ds, dq = delta("writer" + n, start, end)
            v = val(ds, dq)
            res["writer" + n] = {"wethDelta": str(ds), "usdcDelta": str(dq), "value_USDC": float(v),
                                 "vsPlain_USDC": float(v - plain_v), "vsPlain_bp": float((v - plain_v) / lot_open * 10000)}
        res["plainLP"] = {"wethDelta": str(dsp), "usdcDelta": str(dqp), "value_USDC": float(plain_v)}
        res["holderAminusB_USDC"] = res["holderA"]["net_USDC"] - res["holderB"]["net_USDC"]
        res["holderAminusB_bp"] = res["holderA"]["net_bp"] - res["holderB"]["net_bp"]
        res["premiumA_USDC"] = prem["A"] / 10**decQ
        res["premiumB_USDC"] = prem["B"] / 10**decQ
        res["lotValueOpen_USDC"] = float(lot_open)
        res["decisionPrice_USDC"] = float(P * Fraction(10**decS) / unit)
        M = 1 << 256
        def fee_val(g0, g1, Lq):
            f = [(Lq * ((g1[i] - g0[i]) % M)) >> 128 for i in range(2)]
            fs, fq = (f[0], f[1]) if stock0 else (f[1], f[0])
            return {"stock": str(fs), "quote": str(fq), "value": float((Fraction(fs) * P + fq) / unit)}
        fees = {}
        for n in ("A", "B", "plain"):
            koA = ko_idx["B" if n == "B" else "A"] > 0
            if koA:
                fees[n] = {"preKnockOut": fee_val(g_dep[n], g_ko[n], L),
                           "postKnockOut": fee_val(g_ko[n], g_dec[n], L) if n == "plain" else {"stock": "0", "quote": "0", "value": 0.0,
                               "note": "writer position liquidity is 0 after the knock-out (writerPositionLiquidityAtDecision)"}}
            else:
                fees[n] = {"preKnockOut": fee_val(g_dep[n], g_dec[n], L), "postKnockOut": None, "note": "no knock-out on this pool"}
        # The hook removes the writer's range inside the latching swap; when no other position uses the range edges
        # the ticks are cleared and feeGrowthInside read after that is not the writer's. Hook A's pool, twin B's pool
        # and the plain pool are identical through the latching move when the first A-vs-plain BalanceDelta mismatch
        # comes after it and A and B never differ; then the writers' pre-knock-out fee equals the plain LP's.
        same = cnt["mismatchAB"] == 0 and ko_idx["A"] > 0 and ko_idx["A"] == ko_idx["B"] and (cnt["firstMismatchAP"] == 0 or cnt["firstMismatchAP"] > ko_idx["A"])
        for n in ("A", "B"):
            fees[n]["preKnockOut_directRead"] = fees[n]["preKnockOut"]
            if same:
                fees[n]["preKnockOut"] = dict(fees["plain"]["preKnockOut"], source="plain LP's pre-knock-out fee (pools identical through the latching move)")
            else:
                fees[n]["preKnockOut"]["source"] = "direct read (pools not identical through the latching move)"
        res["fees_valuedAtRealDecisionPrice"] = fees
        sp_loc = int(slot0_local(keyP)[0])
        P_loc = price_q_per_s(sp_loc, stock0)
        def val_loc(ds, dq):
            return (Fraction(ds) * P_loc + dq) / unit
        plain_loc = val_loc(dsp, dqp)
        res["atLocalPlainPrice"] = {"decisionPrice": float(P_loc * Fraction(10**decS) / unit)}
        for n in ("A", "B"):
            ds, dq = delta("writer" + n, start, end)
            res["atLocalPlainPrice"]["writer" + n + "_vsPlain"] = float(val_loc(ds, dq) - plain_loc)
            hs_, hq_ = delta("holder" + n, start, end)
            res["atLocalPlainPrice"]["holder" + n] = float(val_loc(hs_, hq_))
        rec["results"] = res
        cons = {}
        for tk in ("weth", "usdc"):
            cons[tk] = str(sum(end[n][tk] - start[n][tk] for n in tracked))
        rec["conservation"] = {"sumOfDeltasOverTrackedAccounts": cons,
                               "zero": all(v == "0" for v in cons.values()),
                               "balancesStart": {n: {k: str(v) for k, v in d.items()} for n, d in start.items()},
                               "balancesEnd": {n: {k: str(v) for k, v in d.items()} for n, d in end.items()}}
        rec["finishedUtc"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    finally:
        anvil.send_signal(signal.SIGTERM)
        try:
            anvil.wait(timeout=20)
        except Exception:
            anvil.kill()
    os.makedirs(outdir, exist_ok=True)
    json.dump(rec, open(os.path.join(outdir, f"{token}-{day}.json"), "w"), indent=1)
    return rec


if __name__ == "__main__":
    load_errors()
    ap = argparse.ArgumentParser()
    ap.add_argument("days", nargs="+")
    ap.add_argument("--port", type=int, default=18890)
    ap.add_argument("--out", default=os.path.join(HERE, "evidence", "run1"))
    ap.add_argument("--build", default=os.environ.get("FOUNDRY_OUT", os.path.join(ROOT, "out", "all")))
    ap.add_argument("--method", choices=["committed", "real", "realLp"], required=True)
    a = ap.parse_args()
    METHOD = a.method
    for day in a.days:
        tok = "ETH"
        t = time.time()
        if os.path.exists(os.path.join(a.out, f"ETH-{day}.json")) and not os.environ.get("EF_FORCE"):
            print(f"ETH {day}: already in {a.out}", flush=True)
            continue
        try:
            r = None
            for attempt in range(3):
                try:
                    r = run_day(day, a.port, a.out, a.build)
                    break
                except Exception as e:
                    if attempt == 2:
                        raise
                    m = str(e)
                    u = os.environ.get(URL_VAR, "")
                    print(f"ETH {day}: attempt {attempt+1} failed, retrying: {(m.replace(u, '<rpc>') if u else m)[:300]}", flush=True)
                    time.sleep(15)
            print(f"{tok} {day}: {r['outcome']} premA {r['results']['premiumA_USDC']:.4f} holderA {r['results']['holderA']['net_USDC']:.4f} "
                  f"holderB {r['results']['holderB']['net_USDC']:.4f} cons {r['conservation']['zero']} {time.time()-t:.0f}s", flush=True)
        except Exception as e:
            msg = str(e)
            u = os.environ.get(URL_VAR, "")
            if u:
                msg = msg.replace(u, "<rpc>")
            print(f"{tok} {day}: FAILED {msg[:600]}", flush=True)
