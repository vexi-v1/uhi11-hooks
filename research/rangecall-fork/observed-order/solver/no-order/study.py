"""Exercise the losing solver's existing right without closing token capital, on private chain 31337."""

import argparse
from contextlib import contextmanager
import gzip
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "order-funded"))
import funded

direct = funded.direct
g, f, d, sample = direct.g, direct.f, direct.d, direct.sample
EXIT = "exit(uint256,uint128,uint256,uint256,uint256)"
TRANSFER = "transfer(address,uint256,uint256)"
ACTORS = {"twin": "ForkCashlessHolder", "v3": "ForkCashlessV3Holder"}


@contextmanager
def sibling(n):
    now = n.timestamp
    parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    snap = n.rpc("evm_snapshot")
    try:
        yield
    finally:
        assert n.rpc("evm_revert", snap)
        n.timestamp = now
        assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent


def failed(n, label, sender, to, data):
    n.timestamp += 1
    n.rpc("evm_setNextBlockTimestamp", n.timestamp)
    h = n.rpc(
        "eth_sendTransaction",
        dict(to=to, data=data, gas=hex(15_000_000), gasPrice=hex(f.GAS_PRICE), **{"from": sender}),
    )
    for _ in range(300):
        r = n.rpc("eth_getTransactionReceipt", h)
        if r:
            break
        time.sleep(0.05)
    assert r["status"] == "0x0" and not r["logs"]
    b = n.rpc("eth_getBlockByHash", r["blockHash"], False)
    tx = dict(
        hash=h,
        rawSigned=n.rpc("eth_getRawTransactionByHash", h),
        receipt=r,
        gasUsed=int(r["gasUsed"], 16),
        chainId=31337,
        signer=sender,
        blockHash=b["hash"],
        parentHash=b["parentHash"],
        timestamp=n.timestamp,
        status=0,
    )
    assert f.verify_envelope(tx)["input"] == data

    def frames(t):
        yield t
        for child in t.get("calls", []):
            yield from frames(child)

    trace = frames(n.rpc("debug_traceTransaction", h, {"tracer": "callTracer"}))
    return dict(
        tx=tx, errors=[dict(to=x.get("to"), output=x.get("output")) for x in trace if x.get("error")]
    )


class Account(funded.Account):
    def batch(self, label, legs):
        if label == "right":
            self.study.no_order(self, legs)
        return super().batch(label, legs)


class Study(funded.Study):
    account_type = Account

    def measure_spot_approval(self, safe, expiry):
        super().measure_spot_approval(safe, expiry)
        a = self.proxy
        a.study = self
        approval = a.n.rpc("eth_getTransactionByHash", a.n.receipts["approval.writer"]["hash"])["input"]
        hook = "0x" + approval[34:74]
        assert a.read(hook, "poolManager()") == [int(f.MANAGER, 16)]
        self.handlers = {}
        self.deployed = {}
        for name, cls in ACTORS.items():
            code = d.initcode(cls, "address,address", a.address, hook)
            label = "callback.deploy." + name
            actor = a.n.mine(label, a.owner, None, code)["contractAddress"]
            assert a.read(actor, "owner()") == [int(a.address, 16)] and a.read(actor, "hook()") == [
                int(hook, 16)
            ]
            self.handlers[name] = actor
            self.deployed[name] = direct.complete(a.n, label)

    def compare(
        self,
        safe,
        hook,
        lens,
        plain,
        wallet,
        quote,
        close_twins,
        withdraw_plain,
        writer,
        plain_lp,
        anchors,
        epoch,
    ):
        self.plain, self.wallet, self.withdraw, self.writer, self.plain_lp = (
            plain,
            wallet,
            withdraw_plain,
            writer,
            plain_lp,
        )
        winning = super().compare(
            safe,
            hook,
            lens,
            plain,
            wallet,
            quote,
            close_twins,
            withdraw_plain,
            writer,
            plain_lp,
            anchors,
            epoch,
        )
        return dict(winning=winning, noOrder=self.result, deployments=self.deployed)

    def no_order(self, a, legs):
        n, who, hook = a.n, a.address, a.hook
        gp = legs[-1][0]
        customer = n.actors[-1]
        parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
        inv = json.loads(d.cast("decode-calldata", "--json", sample.EXERCISE, legs[0][1]))[1]
        _, claim, amount, strike, _ = a.read(hook, "quote(uint256)", 1)
        assert int(inv) == amount and amount == a.inventory
        debt = strike - claim
        read = a.read

        def q4(key):
            return read(
                f.QUOTER,
                f"quoteExactInputSingle(({d.KEY},bool,uint128,bytes))",
                f"({key},false,{amount},0x)",
            )[0]

        computed = {"v4-500": q4(f.key(10, d.ZERO))}
        for fee in sample.v3.TIERS:
            computed[f"v3-{fee}"] = read(
                sample.v3.QUOTER,
                "quoteExactInputSingle((address,address,uint256,uint24,uint160))",
                f"({f.WETH},{f.USDC},{amount},{fee},0)",
            )[0]
        assert computed == g.M["quoteUsdc6"]["sellInventory"]
        quotes = {"twin": q4(self.plain), "v3": computed["v3-100"]}
        pool = f"0x{read(sample.v3.FACTORY, 'getPool(address,address,uint24)', f.USDC, f.WETH, 100)[0]:040x}"

        typed = g.order(gp, customer, a.epoch + 39911 + 1772)
        digest = g.h(
            "0x1901"
            + g.struct_hash("EIP712Domain", g.DOMAIN, typed["domain"].values())[2:]
            + g.struct_hash("Order", g.FIELDS, typed["message"].values())[2:]
        )
        uid = digest + customer[2:].lower() + f"{typed['message']['validTo']:08x}"
        relayer = f"0x{read(gp, 'vaultRelayer()')[0]:040x}"
        raw_key = read(hook, "poolKey()")
        assert int(raw_key[-1]) == int(hook, 16) and f.key(raw_key[3], d.ZERO) == self.plain
        managed_id = f.pool_id(f.key(raw_key[3], hook))

        def state():
            addrs = {
                "solver": who,
                "operator": a.owner,
                "customer": customer,
                "settlement": gp,
                **self.handlers,
            }
            return dict(
                tokens={r: self.wallet(x) for r, x in addrs.items()},
                rights={
                    r: read(hook, "balanceOf(address,uint256)", addrs[r], 1)[0]
                    for r in ("solver", "twin", "v3")
                },
                filled=read(gp, "filledAmount(bytes)", uid)[0],
                customerGrant=read(f.USDC, "allowance(address,address)", customer, relayer)[0],
                claim=read(hook, "receipt(uint256)", 1),
                poolV3=read(pool, "slot0()"),
                poolTwin=read(f.STATE, "getSlot0(bytes32)", f.pool_id(self.plain)),
                poolHook=read(f.STATE, "getSlot0(bytes32)", managed_id),
                allowances={
                    r: [
                        read(f.USDC, "allowance(address,address)", h, hook)[0],
                        read(f.WETH, "allowance(address,address)", h, f.V3_ROUTER)[0],
                    ]
                    for r, h in self.handlers.items()
                },
            )

        start = state()
        assert start["tokens"]["solver"] == start["tokens"]["v3"] == start["tokens"]["twin"] == [0, 0]
        assert start["rights"] == dict(solver=1, twin=0, v3=0)
        branches = {}

        def runoff(label, holder):
            before = self.wallet(holder)
            if holder == self.writer:
                n.invoke(label, holder, hook, "redeem(uint256)", 1)
            else:
                self.withdraw(label)
            return dict(
                tx=direct.complete(n, label),
                proceeds=[b - a0 for a0, b in zip(before, self.wallet(holder))],
            )

        with sibling(n):
            ordinary = runoff("plain.beforeNoOrder", self.plain_lp)
        direct_legs = [
            legs[0],
            (f.WETH, d.calldata("approve(address,uint256)", f.V3_ROUTER, amount)),
            (
                f.V3_ROUTER,
                d.calldata(
                    "exactInputSingle((address,address,uint24,address,uint256,uint256,uint160))",
                    f"({f.WETH},{f.USDC},100,{who},{amount},{computed['v3-100']},0)",
                ),
            ),
        ]
        with sibling(n):
            direct_failed = failed(
                n,
                "withoutStrike",
                a.owner,
                who,
                d.calldata("execute" + direct.CALLS, direct.pack(direct_legs)),
            )
            direct_failed["restored"] = state()
            assert direct_failed["restored"] == start
        for name in ("cash", "twin", "v3"):
            native = name == "cash"
            actor = who if native else self.handlers[name]
            net = claim if native else quotes[name] - debt

            def plan(minimum):
                if native:
                    return [(hook, d.calldata(sample.EXERCISE, 1, 0, 0, claim, 0, "0x"))]
                return [
                    (hook, d.calldata(TRANSFER, actor, 1, 1)),
                    (actor, d.calldata(EXIT, 1, amount, claim, strike, minimum)),
                ]

            def encoded(minimum):
                return d.calldata("execute" + direct.CALLS, direct.pack(plan(minimum)))

            record = dict(netQuote=net)
            if not native:
                with sibling(n):
                    record["tight"] = failed(n, name + ".tight", a.owner, who, encoded(max(net + 1, 0)))
                    assert state() == start
                    record["restored"] = state()
            if net < 0:
                branches[name] = record
                continue
            with sibling(n):
                assert state() == start
                a.batch("noOrder." + name, plan(net))
                record.update(tx=direct.complete(n, "noOrder." + name), end=state())
                assert record["end"]["tokens"]["solver"] == [0, net]
                assert record["end"]["tokens"]["customer"] == start["tokens"]["customer"] and record[
                    "end"
                ]["tokens"]["settlement"] == [0, 0]
                record["writer"] = runoff("noOrder.writer." + name, self.writer)
                record["ordinaryAfterSale"] = runoff("noOrder.plain." + name, self.plain_lp)
            branches[name] = record
        self.result = dict(
            parent=parent,
            solver=who,
            operator=a.owner,
            customer=customer,
            settlement=gp,
            hook=hook,
            holders=self.handlers,
            writer=self.writer,
            plainLP=self.plain_lp,
            poolV3=pool,
            twin=f.pool_id(self.plain),
            inventory=amount,
            claim=claim,
            strike=strike,
            netDebt=debt,
            canonicalQuotes=computed,
            callbackQuotes=quotes,
            ordinary=ordinary,
            unfundedDirect=direct_failed,
            signedOrderUid=uid,
            initial=start,
            branches=branches,
        )
        assert state() == start


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    grp = p.add_mutually_exclusive_group(required=True)
    grp.add_argument("--out", type=Path)
    grp.add_argument("--verify", type=Path)
    args = p.parse_args()
    s = direct.mine(Study) if args.out else json.loads(gzip.decompress(args.verify.read_bytes()))
    if args.out:
        with args.out.open("xb") as dest:
            dest.write(gzip.compress(json.dumps(s, separators=(",", ":")).encode(), mtime=0))
    from verify import verify

    print(json.dumps(verify(s), default=str, indent=2))
