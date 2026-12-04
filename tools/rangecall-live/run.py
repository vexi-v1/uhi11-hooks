#!/usr/bin/env python3
"""RangeCall live run: the whole life of one series on Robinhood Chain (4663), in small size, with the real
stock token, real USDG and the official v4 PoolManager.

  rehearse   a local Anvil fork at the latest block. Nothing leaves this machine.
  live       the same transactions on the real network. Spends real funds; needs --yes-spend-real-funds.

Steps: deploy the swapper, the lens and the hook (CREATE2, flags 0x2040); open a series; the writer deposits;
the buyer wins the auction; one swap runs through the whole range and knocks it out; the buyer exercises the
escrowed floor at the strike and is paid the cash claim; the writer redeems.

The RPC URL is read from the environment variable named by RL_RPC_VAR (default CHAINSTACK_RPC_4663). It is
passed to `cast` through the environment and is never printed or written. Keys never pass through this
script: `live` takes `cast` wallet options (a keystore account, a hardware wallet) and `cast` signs.

Usage, from the repository root:
  FOUNDRY_OUT=<scratch>/out FOUNDRY_CACHE_PATH=<scratch>/cache forge build tools/rangecall-live/sol/LiveSwapper.sol \
      src/rangecall/RangeCallHook.sol src/rangecall/RangeCallExerciseLens.sol
  python3 tools/rangecall-live/run.py rehearse --build <scratch>/out --out <file.json>
  python3 tools/rangecall-live/run.py live --build <scratch>/out --out <file.json> \
      --writer-signer "--account <keystore name>" --buyer-signer "--account <other name>" --yes-spend-real-funds
"""
import argparse, datetime, json, math, os, re, shlex, subprocess, sys, time, urllib.request
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
POOLS = json.load(open(os.path.join(ROOT, "research", "stock-floor-second-driver", "PREREG.json")))["pools"]
PM = POOLS["poolManager"]
USDG = POOLS["quote"].split()[1]
CREATE2 = "0x4e59b44847b379578588920ca78fbf26c0b4956c"
CHAIN_ID = 4663
URL_VAR = os.environ.get("RL_RPC_VAR", "CHAINSTACK_RPC_4663")
MAXU = (1 << 256) - 1
MAX128 = (1 << 128) - 1
PHASES = ["None", "Open", "Auction", "Void", "Live", "Lapsed", "Exercised", "KnockedOut", "Expired", "Unsold"]
FEE, SPACING, FLOOR_BPS, RESERVE_BPS, MIN_LOT_QUOTE = 500, 10, 2500, 20, 10**6
AUCTION, AFTER_AUCTION = 600, 600  # seconds: the auction (the hook's minimum) and the time from its end to expiry

_SIG = {}


def sel(sig):
    if sig not in _SIG:
        _SIG[sig] = subprocess.check_output(["cast", "sig", sig], text=True).strip()[2:]
    return _SIG[sig]


def keccak(x):
    return subprocess.check_output(["cast", "keccak", x], text=True).strip()


def transfer_topic():
    return keccak("Transfer(address,address,uint256)")


def w(v):
    if isinstance(v, bool):
        v = int(v)
    if isinstance(v, str):
        v = int(v, 16)
    return format(v & MAXU, "064x")


def enc(*args):
    """Static words; a list is a static tuple; ('bytes', hex) is a dynamic tail item."""
    head, tail = [], []
    off = 32 * sum(len(a) if isinstance(a, list) else 1 for a in args)
    for a in args:
        if isinstance(a, list):
            head += [w(x) for x in a]
        elif isinstance(a, tuple) and a[0] == "bytes":
            b = a[1][2:] if a[1].startswith("0x") else a[1]
            pad = b + "0" * ((64 - len(b) % 64) % 64)
            head.append(w(off))
            tail.append(w(len(b) // 2) + pad)
            off += 32 + len(pad) // 2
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


def utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Net:
    def __init__(self, url, rehearse, signers, addrs):
        self.url, self.rehearse, self.signers, self.addr = url, rehearse, signers, addrs
        self.txs = []
        self.on_send = None  # called after every transaction, to save the evidence so far
        self.transfers = []  # every ERC-20 Transfer in our own receipts: (token, from, to, value)

    def scrub(self, s):
        s = (s or "").replace(self.url, "<rpc>").replace(self.url.rstrip("/"), "<rpc>")
        return re.sub(r"(https?|wss?)://\S+", "<url>", s)

    def rpc(self, m, p):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": m, "params": p}).encode()
        req = urllib.request.Request(self.url, body, {"Content-Type": "application/json"})
        for attempt in range(5):  # reads only: a transient failure must not end a run that holds a deposit
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    out = json.loads(r.read())
                break
            except Exception as e:  # never let the URL reach a traceback
                if attempt == 4:
                    raise RuntimeError(f"{m}: {type(e).__name__}") from None
                time.sleep(2 + 2 * attempt)
        if "error" in out:
            raise RuntimeError(f"{m}: {self.scrub(json.dumps(out['error']))}")
        return out["result"]

    def call(self, to, data, frm=None):
        tx = {"to": to, "data": data}
        if frm:
            tx["from"] = frm
        return self.rpc("eth_call", [tx, "latest"])

    def now(self):
        return int(self.rpc("eth_getBlockByNumber", ["latest", False])["timestamp"], 16)

    def send(self, role, to, data, label):
        """Signs with `cast` and waits for the receipt. `to` None deploys `data`."""
        cmd = ["cast", "send", "--json"] + self.signers[role] + (["--create", data] if to is None else [to, data])
        env = dict(os.environ, ETH_RPC_URL=self.url)
        p = subprocess.run(cmd, env=env, capture_output=True, text=True)
        if p.returncode != 0:
            raise RuntimeError(f"{label}: cast send failed: {self.scrub(p.stderr.strip())[:600]}")
        r = json.loads(p.stdout)
        ok = int(r["status"], 16) == 1 if isinstance(r["status"], str) else bool(r["status"])
        t = {"label": label, "role": role, "from": self.addr[role], "tx": r["transactionHash"], "ok": ok,
             "block": int(r["blockNumber"], 16), "timestamp": None,
             "gasUsed": int(r["gasUsed"], 16), "effectiveGasPrice": int(r.get("effectiveGasPrice", "0x0"), 16)}
        self.txs.append(t)  # recorded before any further read
        for lg in r.get("logs", []):
            if len(lg["topics"]) == 3 and lg["topics"][0] == transfer_topic():
                self.transfers.append((lg["address"].lower(), "0x" + lg["topics"][1][-40:], "0x" + lg["topics"][2][-40:],
                                       int(lg["data"], 16) if len(lg["data"]) > 2 else 0))
        for _ in range(10):  # a lagging node may not have the block yet
            blk = self.rpc("eth_getBlockByNumber", [r["blockNumber"], False])
            if blk:
                t["timestamp"] = int(blk["timestamp"], 16)
                break
            time.sleep(1)
        if self.on_send:
            self.on_send()
        print(f"  {label:<22} {role:<6} gas {t['gasUsed']:>9,}  {r['transactionHash']}", flush=True)
        if not ok:
            raise RuntimeError(f"{label}: transaction reverted")
        return r

    def wait_until(self, ts, what):
        if self.rehearse:
            if self.now() < ts:
                self.rpc("evm_setNextBlockTimestamp", [ts])
                self.rpc("evm_mine", [])
            return
        while True:
            left = ts - self.now()
            if left <= 0:
                return
            print(f"  waiting {left} s for {what}", flush=True)
            time.sleep(min(left, 20) + 1)


def bal(net, token, who):
    return int(net.call(token, cd("balanceOf(address)", who)), 16)


def deal(net, token, who, amount):
    """Rehearsal only: write the balance slot found by tracing balanceOf, then verify by balanceOf."""
    tr = net.rpc("debug_traceCall", [{"to": token, "data": cd("balanceOf(address)", who)}, "latest", {"enableMemory": False}])
    slot = [o["stack"][-1] for o in tr["structLogs"] if o["op"] == "SLOAD"][-1]
    net.rpc("anvil_setStorageAt", [token, "0x" + format(int(slot, 16), "064x"), "0x" + format(amount, "064x")])
    if bal(net, token, who) != amount:
        raise RuntimeError("balance write failed")


def price_q_per_s(sqrtp, stock0):
    s2 = Fraction(sqrtp * sqrtp, 1 << 192)
    return s2 if stock0 else 1 / s2


def event_table(abi):
    out = {}
    for e in abi:
        if e["type"] == "event":
            sig = e["name"] + "(" + ",".join(i["type"] for i in e["inputs"]) + ")"
            out[keccak(sig)] = e
    return out


def decode_logs(receipt, hook, table):
    evs = []
    for lg in receipt["logs"]:
        if lg["address"].lower() != hook.lower() or lg["topics"][0] not in table:
            continue
        e = table[lg["topics"][0]]
        data, ti, di, args = words(lg["data"]), 1, 0, {}
        for i in e["inputs"]:
            if i["indexed"]:
                v = int(lg["topics"][ti], 16)
                ti += 1
            else:
                v = data[di]
                di += 1
            if i["type"] == "address":
                v = "0x" + format(v, "040x")
            elif i["type"].startswith("int"):
                v = str(s256(v))
            else:
                v = str(v)
            args[i["name"]] = v
        evs.append({"event": e["name"], **args})
    return evs


def lifecycle(net, a, rec, art, abi):
    W, B = net.addr["writer"], net.addr["buyer"]
    cfg = POOLS[a.token]
    stock = cfg["stock"]
    stock0 = int(net.call(cfg["pool"], cd("token0()")), 16) == int(stock, 16)
    assert stock0 == cfg["stockIsCurrency0"], "token order differs from the pre-registered pools file"
    c0, c1 = (stock, USDG) if stock0 else (USDG, stock)
    assert int(c0, 16) < int(c1, 16)
    decS = int(net.call(stock, cd("decimals()")), 16)
    decQ = int(net.call(USDG, cd("decimals()")), 16)
    s0 = words(net.call(cfg["pool"], cd("slot0()")))
    sp_now, tick_now = s0[0], s256(s0[1])
    unit = Fraction(10**decS, 10**decQ)
    px = lambda sp: float(price_q_per_s(sp, stock0) * unit)
    lot = int(Fraction(a.lot) * 10**decS)

    # the same range rule as the fork drivers: strike 200 ticks out of the money, 490 ticks wide
    u = tick_now if stock0 else -tick_now
    center = -((-u) // 10) * 10
    strike_u, cap_u = center + 200, center + 690
    lo, hi = (strike_u, cap_u) if stock0 else (-cap_u, -strike_u)
    past_cap = (cap_u + 20) if stock0 else -(cap_u + 20)
    rec["market"] = {"referencePool": cfg["pool"], "sqrtPriceX96": str(sp_now), "tick": tick_now,
                     "priceUSDG": round(px(sp_now), 6), "stockIsCurrency0": stock0, "decimals": {"stock": decS, "usdg": decQ}}
    rec["range"] = {"tickLower": lo, "tickUpper": hi, "lotStockWei": str(lot)}

    tracked = {"writer": W, "buyer": B, "PoolManager": PM}
    snaps = []

    def snap(label):
        s = {n: {"stock": bal(net, stock, x), "usdg": bal(net, USDG, x), "eth": int(net.rpc("eth_getBalance", [x, "latest"]), 16)}
             for n, x in tracked.items()}
        snaps.append((label, s))
        return s

    start = snap("start")
    hook_code = art("RangeCallHook.sol", "RangeCallHook")

    # 1. deployments
    swapper = net.send("writer", None, art("LiveSwapper.sol", "LiveSwapper") + enc(PM), "deploy swapper")["contractAddress"]
    lens = net.send("writer", None, art("RangeCallExerciseLens.sol", "RangeCallExerciseLens"), "deploy lens")["contractAddress"]
    init = hook_code + enc(PM, c0, c1, FEE, SPACING, sp_now, stock0, W, MIN_LOT_QUOTE, FLOOR_BPS)
    mined = subprocess.check_output(["cast", "create2", "--ends-with", "2040", "--deployer", CREATE2,
                                     "--init-code-hash", keccak(init)], text=True)
    hook = re.search(r"Address:\s*(0x[0-9a-fA-F]{40})", mined).group(1)
    salt = re.search(r"Salt:\s*(0x[0-9a-fA-F]+)", mined).group(1)
    salt = "0x" + format(int(salt, 16), "064x")
    assert int(hook, 16) & 0x3FFF == 0x2040
    net.send("writer", CREATE2, salt + init[2:], "deploy hook (CREATE2)")
    runtime = net.rpc("eth_getCode", [hook, "latest"])
    assert len(runtime) > 1000, "hook not deployed"
    tracked.update({"hook": hook, "swapper": swapper, "lens": lens})
    key = [c0, c1, FEE, SPACING, hook]
    rec["addresses"] = {"writer": W, "buyer": B, "hook": hook, "lens": lens, "swapper": swapper, "poolManager": PM,
                        "stock": stock, "usdg": USDG}
    rec["hook"] = {"runtimeBytes": len(runtime) // 2 - 1, "eip170Limit": 24576, "salt": salt, "floorBps": FLOOR_BPS,
                   "fee": FEE, "tickSpacing": SPACING, "minLotQuote": str(MIN_LOT_QUOTE), "curator": W}
    assert rec["hook"]["runtimeBytes"] <= 24576

    def phase():
        return PHASES[int(net.call(hook, cd("phase(uint256)", sid)), 16)]

    def slot0_local():
        slot = keccak("0x" + enc(keccak("0x" + enc(*key)), 6))
        v = int(net.call(PM, cd("extsload(bytes32)", slot)), 16)
        t = (v >> 160) & 0xFFFFFF
        return v & ((1 << 160) - 1), t - (1 << 24) if t >> 23 else t

    # 1b. optional: the writer buys the stock it will deposit from the real stock pool, paying USDG
    if a.buy_stock:
        want = lot * 126 // 100  # the lot, its 25% floor and a little dust
        cap_in = math.ceil(want * price_q_per_s(sp_now, stock0) * Fraction(103, 100))
        if a.max_price:  # an absolute ceiling, so a pool price that is already off cannot raise the cost
            cap_in = min(cap_in, math.ceil(want * Fraction(a.max_price) / unit))
        net.send("writer", USDG, cd("approve(address,uint256)", swapper, cap_in), "approve USDG -> swapper")
        s_before, q_before = bal(net, stock, W), bal(net, USDG, W)
        r = net.send("writer", swapper, cd("buyV3(address,address,uint256,uint256)", cfg["pool"], stock, want, cap_in),
                     "buy stock from the real pool")
        got, paid = bal(net, stock, W) - s_before, q_before - bal(net, USDG, W)
        rec["buyStock"] = {"tx": r["transactionHash"], "pool": cfg["pool"], "stockBoughtWei": str(got), "usdgPaid": str(paid),
                           "maxUsdg": str(cap_in), "averagePriceUSDG": round(float(Fraction(paid, got) * unit), 6) if got else None}
        assert got == want and 0 < paid <= cap_in, "the stock purchase did not deliver the exact amount"
        snap("after buying stock")

    # 2. series and deposit
    L = int(net.call(swapper, cd("liquidityFor(int24,int24,uint256,bool)", lo, hi, lot, stock0)), 16)
    base_max = lot * 13 // 10  # the lot plus its 25% floor, with a margin
    net.send("writer", stock, cd("approve(address,uint256)", hook, base_max), "approve stock -> hook")
    # the schedule clock starts here: openSeries and deposit must both land before the auction starts
    t_open = net.now()
    t_start, t_end = t_open + a.lead, t_open + a.lead + AUCTION
    t_exp = t_end + AFTER_AUCTION
    sig_open = "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)"
    open_args = (lo, hi, t_start, t_end, t_exp, RESERVE_BPS, 2 * lot)
    sid = int(net.call(hook, cd(sig_open, *open_args), W), 16)
    r = net.send("writer", hook, cd(sig_open, *open_args), "openSeries")
    ev = {"openSeries": decode_logs(r, hook, abi)}
    rec["series"] = {"id": str(sid), "auctionStart": t_start, "auctionEnd": t_end, "expiry": t_exp}  # for a recovery by hand
    r = net.send("writer", hook, cd("deposit(uint256,uint128,uint256)", sid, L, base_max), "deposit")
    ev["deposit"] = decode_logs(r, hook, abi)
    escrow0 = words(net.call(hook, cd("seriesSlots(uint256)", sid)))[13] & MAX128
    rec["series"] = {"id": str(sid), "auctionStart": t_start, "auctionEnd": t_end, "expiry": t_exp, "reserveBps": RESERVE_BPS,
                     "liquidity": str(L), "floorEscrowStockWei": str(escrow0),
                     "strikeUSDG": round(px(int(net.call(swapper, cd("sqrtAt(int24)", lo if stock0 else hi)), 16)), 6),
                     "capUSDG": round(px(int(net.call(swapper, cd("sqrtAt(int24)", hi if stock0 else lo)), 16)), 6)}
    snap("after deposit")

    # 3. auction
    net.wait_until(t_start, "the auction to start")
    price = words(net.call(hook, cd("quote(uint256)", sid)))[0]
    assert price > 0, f"no auction price (phase {phase()})"
    net.send("buyer", USDG, cd("approve(address,uint256)", hook, price), "approve USDG -> hook")
    r = net.send("buyer", hook, cd("bid(uint256,uint256,address)", sid, price, B), "bid")
    ev["bid"] = decode_logs(r, hook, abi)
    rec["phaseAfterBid"] = phase()
    snap("after bid")

    # 4. one swap through the whole range
    sp_cap = int(net.call(swapper, cd("sqrtAt(int24)", hi if stock0 else lo)), 16)
    sp_target = int(net.call(swapper, cd("sqrtAt(int24)", past_cap)), 16)
    budget = math.ceil(lot * price_q_per_s(sp_cap, stock0) * Fraction(101, 100))
    net.send("buyer", USDG, cd("approve(address,uint256)", swapper, budget), "approve USDG -> swapper")
    before = snap("before swap")
    sig_swap = "swapTo((address,address,uint24,int24,address),uint160,uint256)"
    r = net.send("buyer", swapper, cd(sig_swap, key, sp_target, budget), "swap through the range")
    ev["swap"] = decode_logs(r, hook, abi)
    after = snap("after swap")
    sp_after, tick_after = slot0_local()
    rec["knockOut"] = {"tx": r["transactionHash"], "phaseAfter": phase(), "poolTickAfter": tick_after,
                       "priceAfterUSDG": round(px(sp_after), 6),
                       "swapperStockBought": str(after["buyer"]["stock"] - before["buyer"]["stock"]),
                       "swapperUsdgPaid": str(before["buyer"]["usdg"] - after["buyer"]["usdg"]),
                       "events": ev["swap"]}

    # 5. the holder exercises the escrowed floor and is paid the claim
    escrow = words(net.call(hook, cd("seriesSlots(uint256)", sid)))[13] & MAX128
    sig_prep = "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)"
    ret = net.call(lens, cd(sig_prep, hook, sid, MAX128, escrow, 0, ("bytes", "0x")), B)
    ws = words(ret)
    q = dict(zip(["baseBought", "claimAmount", "strikePaid", "quoteDue", "quoteReceived", "minClaim", "maxStrike"], ws[:7]))
    off = ws[7] // 32
    calldata = "0x" + ret[2:][(off + 1) * 64:(off + 1) * 64 + ws[off] * 2]
    if q["quoteDue"] > 0:
        net.send("buyer", USDG, cd("approve(address,uint256)", hook, q["quoteDue"]), "approve USDG -> hook")
    before = snap("before exercise")
    r = net.send("buyer", hook, calldata, "exercise the floor")
    ev["exercise"] = decode_logs(r, hook, abi)
    after = snap("after exercise")
    d_stock = after["buyer"]["stock"] - before["buyer"]["stock"]
    d_usdg = after["buyer"]["usdg"] - before["buyer"]["usdg"]
    rec["exercise"] = {"tx": r["transactionHash"], "lensQuote": {k: str(v) for k, v in q.items()},
                       "buyerStockDelta": str(d_stock), "buyerUsdgDelta": str(d_usdg), "phaseAfter": phase(),
                       "events": ev["exercise"]}

    # 6. the writer redeems (after expiry if the hook asks for it)
    waited = False
    try:
        net.call(hook, cd("redeem(uint256)", sid), W)
    except RuntimeError:
        waited = True
        net.wait_until(t_exp + 1, "expiry")
        if phase() in ("Void", "Lapsed"):
            net.send("writer", hook, cd("close(uint256)", sid), "close")
    r = net.send("writer", hook, cd("redeem(uint256)", sid), "redeem")
    ev["redeem"] = decode_logs(r, hook, abi)
    rec["redeem"] = {"tx": r["transactionHash"], "waitedForExpiry": waited, "events": ev["redeem"], "phaseAfter": phase()}

    # leave no allowance behind
    for role, token, spender in (("buyer", USDG, swapper), ("buyer", USDG, hook), ("writer", stock, hook),
                                 ("writer", USDG, swapper)):
        left = int(net.call(token, cd("allowance(address,address)", net.addr[role], spender)), 16)
        if left:
            net.send(role, token, cd("approve(address,uint256)", spender, 0), "reset allowance")
    end = snap("end")

    # --- results and checks ---
    rec["events"] = ev
    names, seen = [], set()
    for n in ("writer", "buyer", "hook", "swapper", "lens"):  # one account may play both roles: count each address once
        if tracked[n].lower() not in seen:
            seen.add(tracked[n].lower())
            names.append(n)
    # What left or entered our accounts, read from the Transfer logs of our own transactions. Balances of shared
    # contracts (the PoolManager, the stock pool) move with other people's trades, so they are not compared.
    label, ext = {PM.lower(): "PoolManager", cfg["pool"].lower(): "stockPool"}, {}
    for tok, f, t_, v in net.transfers:
        k = "stock" if tok == stock.lower() else "usdg" if tok == USDG.lower() else None
        if k and f in seen and t_ not in seen:
            ext.setdefault(label.get(t_, t_), {"stock": 0, "usdg": 0})[k] += v
        elif k and t_ in seen and f not in seen:
            ext.setdefault(label.get(f, f), {"stock": 0, "usdg": 0})[k] -= v
    rec["externalFlows"] = {n: {k: str(v) for k, v in d.items()} for n, d in ext.items()}
    rec["balances"] = {"start": {n: {k: str(v) for k, v in start[n].items()} for n in start},
                       "end": {n: {k: str(v) for k, v in end[n].items()} for n in end}}
    delta = {n: {k: end[n][k] - start.get(n, {"stock": 0, "usdg": 0, "eth": 0})[k] for k in ("stock", "usdg")} for n in names}
    rec["tokenDeltas"] = {n: {k: str(v) for k, v in d.items()} for n, d in delta.items()}
    if W.lower() == B.lower():
        rec["oneAccount"] = "the writer and the buyer are the same address; its figures appear under writer"
    gas = {}
    for t in net.txs:
        g = gas.setdefault(t["role"], {"transactions": 0, "gasUsed": 0, "wei": 0})
        g["transactions"] += 1
        g["gasUsed"] += t["gasUsed"]
        g["wei"] += t["gasUsed"] * t["effectiveGasPrice"]
    rec["gas"] = {r_: {"transactions": g["transactions"], "gasUsed": g["gasUsed"], "eth": g["wei"] / 1e18} for r_, g in gas.items()}
    need = {}
    for role in [n for n in names if n in ("writer", "buyer")]:
        need[role] = {k: str(max(0, start[role][k] - min(s[role][k] for _, s in snaps))) for k in ("stock", "usdg")}
    rec["peakTokenNeed"] = need
    ko = [e for e in ev["swap"] if e["event"] == "KnockedOut"]
    ex = [e for e in ev["exercise"] if e["event"] == "Exercised"]
    resid = {("stock" if c == stock else "usdg"): str(int(net.call(PM, cd("balanceOf(address,uint256)", hook, int(c, 16))), 16)) for c in (c0, c1)}
    rec["hookResidualClaims"] = resid
    rec["checks"] = {
        "hookFlags0x2040": int(hook, 16) & 0x3FFF == 0x2040,
        "hookFitsEip170": rec["hook"]["runtimeBytes"] <= 24576,
        "soldInAuction": rec["phaseAfterBid"] == "Live",
        "knockedOutInsideTheSwap": len(ko) == 1 and rec["knockOut"]["phaseAfter"] == "KnockedOut",
        "claimFundedInThatSwap": len(ko) == 1 and int(ko[0]["claimFunded"]) > 0,
        "floorDeliveredAfterKnockOut": len(ex) == 1 and int(ex[0]["baseBought"]) == escrow and escrow > 0 and d_stock == escrow,
        "claimPaidEqualsFunded": len(ex) == 1 and len(ko) == 1 and int(ex[0]["claimAmount"]) == int(ko[0]["claimFunded"]),
        "lensQuoteEqualsExecution": d_stock == q["baseBought"] and d_usdg == q["claimAmount"] - q["strikePaid"],
        "tokensConserved": all(sum(delta[n][k] for n in names) + sum(d[k] for d in ext.values()) == 0 for k in ("stock", "usdg")),
        "swapperAndLensHoldNothing": all(end[n][k] == 0 for n in ("swapper", "lens") for k in ("stock", "usdg")),
        "allTransactionsSucceeded": all(t["ok"] for t in net.txs),
    }
    if a.buy_stock:
        rec["checks"]["stockBoughtFromTheRealPool"] = int(rec["buyStock"]["stockBoughtWei"]) == lot * 126 // 100
    rec["transactions"] = net.txs
    return all(rec["checks"].values())


def check_max_price(net, a, cfg, sp, decS, real):
    """The stock purchase needs an absolute price ceiling on the real network: the pool's own price is not a reference."""
    decQ = int(net.call(USDG, cd("decimals()")), 16)
    pool_px = float(price_q_per_s(sp, cfg["stockIsCurrency0"]) * Fraction(10**decS, 10**decQ))
    if real and not a.max_price:
        raise SystemExit("--buy-stock on the real network needs --max-price (USDG per stock token)")
    if a.max_price and pool_px > float(a.max_price):
        raise SystemExit(f"the pool price {pool_px:.4f} is above --max-price {a.max_price}: nothing was sent")
    return {"poolPriceUSDG": round(pool_px, 6), "maxPriceUSDG": a.max_price}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["rehearse", "live"])
    ap.add_argument("--build", required=True, help="forge output directory holding the three artifacts")
    ap.add_argument("--out", required=True, help="evidence file to write (JSON)")
    ap.add_argument("--token", default="NVDA", choices=[k for k in POOLS if isinstance(POOLS[k], dict)])
    ap.add_argument("--lot", default="0.05", help="stock tokens in the range (the floor adds a quarter)")
    ap.add_argument("--max-price", help="with --buy-stock: the most USDG per stock token the purchase may pay (required in live)")
    ap.add_argument("--lead", type=int, default=300, help="seconds from openSeries to the auction start (120 to 3600)")
    ap.add_argument("--port", type=int, default=18996)
    ap.add_argument("--one-account", action="store_true", help="the writer also buys (one signer)")
    ap.add_argument("--buy-stock", action="store_true",
                    help="the writer first buys the stock it deposits from the real stock pool, so it needs only USDG and ETH")
    ap.add_argument("--writer-signer", help='live: cast wallet options, e.g. "--account writer"')
    ap.add_argument("--buyer-signer", help="live: cast wallet options for the buyer; omit to use the writer")
    ap.add_argument("--yes-spend-real-funds", action="store_true")
    ap.add_argument("--check-address", help="live: run the checks for this address without any signer. Sends nothing")
    a = ap.parse_args()
    if not 120 <= a.lead <= 3600:
        raise SystemExit("--lead must be between 120 and 3600 seconds")
    if a.mode == "live" and os.path.exists(a.out):
        raise SystemExit(f"{a.out} exists: a live run never overwrites an evidence file")
    url = os.environ.get(URL_VAR)
    if not url:
        raise SystemExit(f"set {URL_VAR} to a chain {CHAIN_ID} endpoint")
    art_json = lambda f, c: json.load(open(os.path.join(a.build, f, c + ".json")))
    art = lambda f, c: art_json(f, c)["bytecode"]["object"]
    abi = event_table(art_json("RangeCallHook.sol", "RangeCallHook")["abi"])
    rec = {"tool": "tools/rangecall-live/run.py", "mode": a.mode, "token": a.token, "startedUtc": utc()}
    anvil = None
    try:
        if a.mode == "rehearse":
            log = open(os.devnull, "w")
            anvil = subprocess.Popen(["anvil", "--fork-url", url, "--port", str(a.port), "--silent",
                                      "--fork-retry-backoff", "2000", "--retries", "10"], stdout=log, stderr=log)
            local = f"http://127.0.0.1:{a.port}"
            net = Net(local, True, {}, {})
            for _ in range(240):
                try:
                    net.rpc("eth_chainId", [])
                    break
                except Exception:
                    time.sleep(0.5)
            accts = net.rpc("eth_accounts", [])
            net.addr = {"writer": accts[0], "buyer": accts[0] if a.one_account else accts[1]}
            net.signers = {r: ["--unlocked", "--from", x] for r, x in net.addr.items()}
            rec["fork"] = {"chainId": int(net.rpc("eth_chainId", []), 16), "block": int(net.rpc("eth_blockNumber", []), 16),
                           "note": "local Anvil fork at the latest block; contract size limit and block gas limit left on"}
            cfg = POOLS[a.token]
            decS = int(net.call(cfg["stock"], cd("decimals()")), 16)
            decQ = int(net.call(USDG, cd("decimals()")), 16)
            lot = int(Fraction(a.lot) * 10**decS)
            sp = words(net.call(cfg["pool"], cd("slot0()")))[0]
            usd = lot * price_q_per_s(sp, cfg["stockIsCurrency0"])
            fund = {net.addr["buyer"]: int(usd * 2)}
            if a.buy_stock:
                fund[net.addr["writer"]] = fund.get(net.addr["writer"], 0) + int(usd * Fraction(126, 100) * Fraction(105, 100))
                rec["funding"] = ("rehearsal only: USDG balance slots written on the fork (writer 1.05 x the cost of 1.26 lots, "
                                  "buyer 2 lots' worth); the stock is bought from the forked real pool")
            else:
                deal(net, cfg["stock"], net.addr["writer"], lot * 13 // 10)
                rec["funding"] = "rehearsal only: balance slots written on the fork (writer 1.3 lots of stock, buyer 2 lots' worth of USDG)"
            for who, amount in fund.items():
                deal(net, USDG, who, amount)
        else:
            if a.check_address:
                if a.yes_spend_real_funds or a.writer_signer or a.buyer_signer:
                    raise SystemExit("--check-address only checks: give it without a signer and without --yes-spend-real-funds")
                if not re.fullmatch(r"0x[0-9a-fA-F]{40}", a.check_address):
                    raise SystemExit("--check-address needs a 20-byte address")
            elif not a.writer_signer:
                raise SystemExit("live needs --writer-signer (or --check-address to only check)")
            sg = {"writer": shlex.split(a.writer_signer or "")}
            sg["buyer"] = shlex.split(a.buyer_signer) if a.buyer_signer else sg["writer"]
            net = Net(url, False, sg, {})
            if int(net.rpc("eth_chainId", []), 16) != CHAIN_ID:
                raise SystemExit(f"endpoint is not chain {CHAIN_ID}")
            local_fork = net.rpc("web3_clientVersion", []).lower().startswith("anvil")
            if not local_fork and any(x.startswith(("--private-key", "--mnemonic")) for s_ in sg.values() for x in s_):
                raise SystemExit("on the real network use a keystore account or a hardware wallet, not a key or a mnemonic "
                                 "on the command line")
            try:
                addr = ({"writer": a.check_address, "buyer": a.check_address} if a.check_address else
                        {r: subprocess.check_output(["cast", "wallet", "address"] + s_, text=True,
                                                    stderr=subprocess.DEVNULL).strip() for r, s_ in sg.items()})
            except subprocess.CalledProcessError:
                raise SystemExit("cast could not open a signer: check the wallet options") from None
            net.addr = addr
            if local_fork:
                rec["mode"] = "live code path on a local Anvil fork (not the real network)"
                print("NOTE: this endpoint is a local Anvil fork. Nothing here reaches the real network.")
            cfg = POOLS[a.token]
            decS = int(net.call(cfg["stock"], cd("decimals()")), 16)
            lot = int(Fraction(a.lot) * 10**decS)
            sp = words(net.call(cfg["pool"], cd("slot0()")))[0]
            usd = lot * price_q_per_s(sp, cfg["stockIsCurrency0"])
            gp = int(net.rpc("eth_gasPrice", []), 16)
            need = {"writer": {"stock": 0 if a.buy_stock else lot * 13 // 10,
                               "usdg": int(usd * Fraction(126, 100) * Fraction(105, 100)) if a.buy_stock else 0,
                               "eth": 9_500_000 * gp * 2},
                    "buyer": {"stock": 0, "usdg": int(usd * Fraction(14, 10)), "eth": 1_500_000 * gp * 2}}
            if addr["buyer"] == addr["writer"]:
                need["writer"] = {k: need["writer"][k] + need["buyer"][k] for k in need["writer"]}
            print(f"LIVE on chain {CHAIN_ID}: {a.token}, lot {a.lot}, writer {addr['writer']}, buyer {addr['buyer']}")
            short = []
            for r_ in (["writer"] if addr["buyer"] == addr["writer"] else ["writer", "buyer"]):
                have = {"stock": bal(net, cfg["stock"], addr[r_]), "usdg": bal(net, USDG, addr[r_]),
                        "eth": int(net.rpc("eth_getBalance", [addr[r_], "latest"]), 16)}
                for k, v in need[r_].items():
                    print(f"  {r_:<6} {k:<5} needs {v:>24,}  has {have[k]:>24,}")
                    if have[k] < v:
                        short.append(f"{r_} {k}")
            for name, x in (("PoolManager", PM), ("CREATE2 deployer", CREATE2)):
                if len(net.rpc("eth_getCode", [x, "latest"])) <= 2:
                    raise SystemExit(f"{name} has no code on this chain")
            for name, tok in ((a.token, cfg["stock"]), ("USDG", USDG)):
                try:
                    paused = int(net.call(tok, cd("paused()")), 16) != 0
                except (SystemExit, Exception):
                    paused = False  # a token without paused() cannot be asked
                if paused:
                    raise SystemExit(f"{name} is paused by its issuer: nothing was sent")
            if a.buy_stock:
                check_max_price(net, a, cfg, sp, decS, not local_fork)
            if short:
                raise SystemExit("not enough funds: " + ", ".join(short))
            if a.check_address:
                if len(net.rpc("eth_getCode", [a.check_address, "latest"])) > 2:
                    print("  NOTE: this address has code on this chain (a contract, or an account that delegated to one).")
                raise SystemExit(f"checks passed for {a.check_address} at block {int(net.rpc('eth_blockNumber', []), 16)}. "
                                 "Nothing was sent, and nothing can be: no signer was given.")
            if not a.yes_spend_real_funds:
                raise SystemExit("checks passed. Nothing was sent. Add --yes-spend-real-funds to run it for real.")
            rec["live"] = {"chainId": CHAIN_ID, "block": int(net.rpc("eth_blockNumber", []), 16), "localAnvilFork": local_fork}
        rec["baseFeeWeiAtStart"] = str(int(net.rpc("eth_getBlockByNumber", ["latest", False])["baseFeePerGas"], 16))
        if a.buy_stock:
            rec["buyStockPriceCheck"] = check_max_price(net, a, cfg, sp, decS, a.mode == "live" and not rec["live"]["localAnvilFork"])
        if lot * price_q_per_s(sp, cfg["stockIsCurrency0"]) < MIN_LOT_QUOTE * 3 // 2:
            raise SystemExit("--lot is too small: the hook's minimum lot is 1 USDG of notional")
        rec["leadSeconds"] = a.lead
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)

        def save():
            rec["transactions"] = net.txs
            tmp = a.out + ".tmp"
            json.dump(rec, open(tmp, "w"), indent=1)
            os.replace(tmp, a.out)

        net.on_send = save  # the file on disk always holds every transaction sent so far
        ok = False
        try:
            ok = lifecycle(net, a, rec, art, abi)
        finally:
            rec["finishedUtc"] = utc()
            save()
        print(json.dumps(rec["checks"], indent=1))
        print("ALL CHECKS PASSED" if ok else "A CHECK FAILED")
        sys.exit(0 if ok else 1)
    finally:
        if anvil:
            anvil.terminate()


if __name__ == "__main__":
    main()
