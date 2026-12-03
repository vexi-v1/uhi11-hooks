"""Sign three covered and plain Safe exits on sibling branches of one private mainnet fork."""

import argparse
import gzip
import json
import runpy
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE.parent / "replay.py"))
f, d = BASE["f"], BASE["d"]
CLOSE, REDEEM = BASE["CLOSE"], BASE["REDEEM"]
MULTI = BASE["MULTI"]
TARGET = 750_000_000_000_000_000
SWAP = "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)"
MODIFY = "ModifyLiquidity(bytes32,address,int24,int24,int256,bytes32)"
EXERCISE = "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)"
CLAIM = "claim(uint256)"
BID = "bid(uint256,uint256,address)"


def delta(after, before):
    return [v - u for v, u in zip(after, before, strict=True)]


def events(tx, addr, name):
    code = d.cast("keccak", name)
    return [
        log
        for log in tx["receipt"]["logs"]
        if log["address"].lower() == addr.lower() and log["topics"][0] == code
    ]


def one(tx, addr, name):
    (log,) = events(tx, addr, name)
    return d.words(log["data"])


def token_net(tx, who):
    result = []
    who = BASE["topic"](who)
    for addr in (f.WETH, f.USDC):
        logs = events(tx, addr, "Transfer(address,address,uint256)")
        result.append(
            sum(
                ((l["topics"][2] == who) - (l["topics"][1] == who)) * int(l["data"], 16)
                for l in logs
            )
        )
    return result


class Sold(BASE["WriterStudy"]):
    def deposit(self, *args):
        super().deposit(*args)
        n = self.node
        self.holder = n.actors[1]
        self.swapper = n.actors[3]
        assert n.actors[0] != self.holder != self.safe.owner
        receipt = n.rpc(
            "eth_getTransactionReceipt", n.receipts["deploy.PoolSwapTest"]["hash"]
        )
        self.swaps = receipt["contractAddress"]
        self.managed = f.key(int(self.plain.split(",")[3]), self.hook)
        n.invoke(
            "holder.cash",
            n.actors[0],
            f.USDC,
            "transfer(address,uint256)",
            self.holder,
            2000 * 10**6,
        )
        for name, to in (("hook", self.hook), ("spot", self.swaps)):
            n.invoke(
                "holder.approve." + name,
                self.holder,
                f.USDC,
                "approve(address,uint256)",
                to,
                2000 * 10**6,
            )
        n.invoke(
            "swapper.cash",
            n.actors[0],
            f.USDC,
            "transfer(address,uint256)",
            self.swapper,
            100_000 * 10**6,
        )
        n.invoke(
            "swapper.approve",
            self.swapper,
            f.USDC,
            "approve(address,uint256)",
            self.swaps,
            100_000 * 10**6,
        )
        self.txs = {}

    def seal(self, label):
        n = self.node
        item = n.receipts[label]
        if "rawSigned" not in item:
            item["rawSigned"] = n.rpc("eth_getRawTransactionByHash", item["hash"])
            item["receipt"] = n.rpc("eth_getTransactionReceipt", item["hash"])
        self.txs[label] = item | (
            {"authorization": self.safe.envelopes[label]}
            if label in self.safe.envelopes
            else {}
        )
        return self.txs[label]

    def head(self):
        return self.node.rpc("eth_getBlockByNumber", "latest", False)["hash"]

    @contextmanager
    def branch(self):
        n = self.node
        parent = self.head()
        clock = n.timestamp
        state = self.state()
        snap = n.rpc("evm_snapshot")
        try:
            yield
        finally:
            assert n.rpc("evm_revert", snap)
            n.timestamp = clock
            assert self.head() == parent and self.state() == state

    def slot(self, key):
        return self.safe.read(f.STATE, "getSlot0(bytes32)", f.pool_id(key))

    def move(self, path, target):
        txs = []
        for suffix, key in (("hook", self.managed), ("plain", self.plain)):
            label = path + ".move." + suffix
            self.node.invoke(
                label,
                self.swapper,
                self.swaps,
                d.SWAP,
                key,
                f"(true,{-100000 * 10**6},{target})",
                "(false,false)",
                "0x",
            )
            txs.append(self.seal(label))
        a, b = (one(tx, f.MANAGER, SWAP) for tx in txs)
        assert (
            a == b
            and a[2] == target
            and self.slot(self.managed) == self.slot(self.plain)
        )
        return target

    def exercise(self):
        n = self.node
        available, strike, cash = d.words(
            n.call(self.holder, self.hook, EXERCISE, 1, TARGET, 1, 0, d.MAX, "0x")
        )
        assert 0 < available <= TARGET and strike > 0
        # Independent ordinary spot purchase matches the actual physical quantity delivered.
        with self.branch():
            offer = self.safe.read(
                f.QUOTER,
                f"quoteExactOutputSingle(({d.KEY},bool,uint128,bytes))",
                f"({f.key(10, d.ZERO)},true,{available},0x)",
            )[0]
            n.invoke(
                "exercise.spot",
                self.holder,
                self.swaps,
                d.SWAP,
                f.key(10, d.ZERO),
                f"(true,{available},4295128740)",
                "(false,false)",
                "0x",
            )
            tx = self.seal("exercise.spot")
            assert token_net(tx, self.holder) == [available, -offer]
        n.invoke(
            "exercise.holder",
            self.holder,
            self.hook,
            EXERCISE,
            1,
            TARGET,
            available,
            cash,
            strike,
            "0x",
        )
        self.seal("exercise.holder")

    def scenario(self, path, anchors):
        n, s = self.node, self.safe
        if path == "lapse":
            n.timestamp = self.epoch + 86400
            n.rpc("evm_setNextBlockTimestamp", n.timestamp)
            n.rpc("evm_mine")
        else:
            n.timestamp = self.epoch + anchors["close"]["timestamp"] % 86400 - 4
            target = (
                int(anchors["close"]["slot0"][0])
                if path == "exercise"
                else f.sqrt_even_tick(self.lo - 10)
            )
            self.move(path, target)
            if path == "exercise":
                self.exercise()
        parent = self.head()
        before = self.state()
        mark = self.slot(self.plain)
        assert (
            self.slot(self.managed) == mark
            and before["phase"] == {"lapse": 5, "exercise": 6, "latch": 7}[path]
        )
        right = lambda: self.safe.read(
            self.hook, "balanceOf(address,uint256)", self.holder, 1
        )[0]
        assert right() == (0 if path == "exercise" else 1)
        exits = {}
        for name in ("covered", "ordinary"):
            label = path + "." + name
            with self.branch():
                if name == "ordinary":
                    s.execute(label, self.router, self.modify(-self.units))
                elif path == "lapse":
                    s.batch(label, [(self.hook, CLOSE), (self.hook, REDEEM)])
                else:
                    s.execute(label, self.hook, REDEEM)
                ex = self.seal(label)
                after = self.state()
                assert after["nonce"] == 1 + before["nonce"] and after["shares"] == (
                    self.units if name == "ordinary" else 0
                )
                payout = delta(after["wallet"], before["wallet"])
                assert payout == token_net(ex, s.address) and self.slot(
                    self.plain
                ) == mark == self.slot(self.managed)
                exits[name] = {"after": after, "payout": payout, "holderRight": right()}
        if path == "latch":
            n.invoke("latch.holder", self.holder, self.hook, CLAIM, 1)
            self.seal("latch.holder")
            assert right() == 0
        return {"commonParent": parent, "before": before, "mark": mark, "exits": exits}

    def finish(self, anchors):
        n, s = self.node, self.safe
        n.invoke("sold.bid", self.holder, self.hook, BID, 1, 10 * 10**6, self.holder)
        self.seal("sold.bid")
        assert self.state()["phase"] == 4 and self.safe.read(
            self.hook, "balanceOf(address,uint256)", self.holder, 1
        ) == [1]
        failed = {}
        with self.branch():
            before = self.state()
            reject, trace = s.execute("early.redeem", self.hook, REDEEM, reject=True)
            reason = d.calldata("WrongPhase(uint8)", 4)
            assert self.state() == before and any(
                it.get("to", "").lower() == self.hook.lower()
                and it.get("output") == reason
                for it in trace
            )
            assert self.safe.read(
                self.hook, "balanceOf(address,uint256)", self.holder, 1
            ) == [1]
            failed = {
                "before": before,
                "after": self.state(),
                "tx": reject,
                "error": reason,
            }
        cases = {}
        for path in ("lapse", "latch", "exercise"):
            with self.branch():
                cases[path] = self.scenario(path, anchors)
        for label in ("series.open", "deposit.covered", "deposit.ordinary"):
            self.seal(label)
        return {
            "chainId": 31337,
            "sourceBlock": 26423850,
            "anchors": anchors,
            "epoch": self.epoch,
            "bidParent": self.head(),
            "safe": s.address,
            "owner": s.owner,
            "holder": self.holder,
            "curator": n.actors[0],
            "swapper": self.swapper,
            "hook": self.hook,
            "manager": f.MANAGER,
            "router": self.router,
            "swaps": self.swaps,
            "pools": [self.managed, self.plain],
            "ticks": [self.lo, self.hi],
            "liquidity": self.units,
            "principal": self.principal,
            "cases": cases,
            "earlyRedeem": failed,
            "signed": self.txs,
        }


def mine():
    row = next(
        x["call"]["119"]
        for x in json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())[
            "daily"
        ]
        if x["call"]["119"]["date"] == "2026-11-15"
    )
    with f.fork(row["closeBlock"]) as n:
        return f.run(n, row, safe_batch=True, safe_funding=0, writer_study=Sold())


def verify(s):
    assert (
        s["chainId"] == 31337
        and s["sourceBlock"] == 26_423_850
        and s["anchors"]["close"]["hash"] == f.CLOSE_HASH
    )
    who, owner, h, holder, curator = (
        s[k] for k in ("safe", "owner", "hook", "holder", "curator")
    )
    assert (
        len({v.lower() for v in (who, owner, holder, curator, s["swapper"])}) == 5
        and s["manager"] == f.MANAGER
    )
    t = s["signed"]
    hooked, plain = s["pools"]
    low, high = s["ticks"]
    units = s["liquidity"]
    assert plain == f.key(int(plain.split(",")[3]), d.ZERO) and hooked == f.key(
        int(plain.split(",")[3]), h
    )

    def modify(q):
        return d.calldata(d.MODIFY, plain, f"({low},{high},{q},{d.ZERO_WORD})", "0x")

    position = d.calldata("deposit(uint256,uint128,uint256)", 1, units, s["principal"])
    packed = BASE["multisend"]([{"to": h, "data": c} for c in (CLOSE, REDEEM)])
    safe_calls = {
        "deposit.covered": (h, position, 0),
        "deposit.ordinary": (s["router"], modify(units), 0),
    }
    opened = d.calldata(
        "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)",
        low,
        high,
        s["epoch"] + 3600,
        s["epoch"] + 7200,
        s["epoch"] + 86400,
        20,
        2 * 10**18,
    )
    native = {
        "series.open": (curator, h, opened),
        "sold.bid": (holder, h, d.calldata(BID, 1, 10 * 10**6, holder)),
        "latch.holder": (holder, h, d.calldata(CLAIM, 1)),
    }
    bid = t["sold.bid"]
    premium, _, _ = one(bid, h, "Sold(uint256,address,address,uint256,uint256,uint256)")
    assert premium == 3_760_085 and token_net(bid, holder) == [0, -premium]
    assert s["bidParent"] == bid["blockHash"]
    for label in ("deposit.ordinary", "deposit.covered"):
        assert token_net(t[label], who) == [-s["principal"], 0]
    b, c, claim, exercise_mark = one(
        t["exercise.holder"],
        h,
        "Exercised(uint256,address,uint256,uint256,uint256,uint160)",
    )
    assert 0 < b <= TARGET and token_net(t["exercise.holder"], holder) == [b, claim - c]
    native["exercise.holder"] = (
        holder,
        h,
        d.calldata(EXERCISE, 1, TARGET, b, claim, c, "0x"),
    )
    native["exercise.spot"] = (
        holder,
        s["swaps"],
        d.calldata(
            d.SWAP, f.key(10, d.ZERO), f"(true,{b},4295128740)", "(false,false)", "0x"
        ),
    )
    assert (
        token_net(t["exercise.spot"], holder)[0] == b
        and token_net(t["exercise.spot"], holder)[1] < 0
    )
    assert one(t["exercise.spot"], f.MANAGER, SWAP)[1] == b
    cash, cap_mark = one(t["latch.move.hook"], h, "KnockedOut(uint256,uint256,uint160)")
    assert token_net(t["latch.holder"], holder) == [0, cash] and cash > 0
    assert one(t["latch.holder"], h, "ClaimPaid(uint256,address,uint256)") == [cash]
    for path, mark in (("exercise", exercise_mark), ("latch", cap_mark)):
        assert mark == (
            s["anchors"]["close"]["slot0"][0]
            if path == "exercise"
            else f.sqrt_even_tick(low - 10)
        )
        for k, pool in (("hook", hooked), ("plain", plain)):
            name = path + ".move." + k
            native[name] = (
                s["swapper"],
                s["swaps"],
                d.calldata(
                    d.SWAP,
                    pool,
                    f"(true,{-100000 * 10**6},{mark})",
                    "(false,false)",
                    "0x",
                ),
            )
            assert events(t[name], f.MANAGER, SWAP)[0]["topics"][1] == f.pool_id(pool)
        assert one(t[path + ".move.hook"], f.MANAGER, SWAP) == one(
            t[path + ".move.plain"], f.MANAGER, SWAP
        )
        assert s["cases"][path]["mark"][0] == mark
    assert s["cases"]["lapse"]["mark"][:2] == s["anchors"]["bid"]["slot0"][:2]
    assert all(c["mark"][2:] == [0, 500] for c in s["cases"].values())
    result = {}
    for path, cases in s["cases"].items():
        expected = {
            "lapse": [0, premium],
            "latch": [0, premium - cash],
            "exercise": [-b, premium + c - claim],
        }[path]
        before = cases["before"]
        assert (
            before["phase"] == {"lapse": 5, "exercise": 6, "latch": 7}[path]
            and before["shares"] == units
        )
        assert before["series"][8] == premium
        for strategy, state in cases["exits"].items():
            label = path + "." + strategy
            tx = t[label]
            covered = strategy == "covered"
            safe_calls[label] = (
                (s["router"], modify(-units), 0)
                if not covered
                else ((MULTI, packed, 1) if path == "lapse" else (h, REDEEM, 0))
            )
            assert (
                tx["parentHash"] == cases["commonParent"]
                and tx["authorization"]["nonce"] == before["nonce"]
            )
            after = state["after"]
            assert after["nonce"] == before["nonce"] + 1 and after["shares"] == (
                0 if covered else units
            )
            assert (
                state["payout"]
                == delta(after["wallet"], before["wallet"])
                == token_net(tx, who)
            )
            if covered:
                assert (
                    one(tx, h, "Redeemed(uint256,address,uint256,uint256)")
                    == state["payout"]
                )
            assert state["holderRight"] == (
                0 if path == "exercise" or (path == "lapse" and covered) else 1
            )
        cret = t[path + ".covered"]
        oret = t[path + ".ordinary"]
        assert cret["timestamp"] == oret["timestamp"] and cret["block"] == oret["block"]
        assert (
            delta(
                cases["exits"]["covered"]["payout"],
                cases["exits"]["ordinary"]["payout"],
            )
            == expected
        )
        # A single negative core liquidity modification identifies the actor actually
        # triggering the covered burn. Safe redemption itself only transfers accrued proceeds on two paths.
        burn_label = {
            "exercise": "exercise.holder",
            "latch": "latch.move.hook",
            "lapse": "lapse.covered",
        }[path]
        for tx, pool in ((t[burn_label], hooked), (oret, plain)):
            log = events(tx, f.MANAGER, MODIFY)
            assert (
                len(log) == 1
                and log[0]["topics"][1] == f.pool_id(pool)
                and d.words(log[0]["data"])[2] == 2**256 - units
            )
        if path != "lapse":
            assert not events(cret, f.MANAGER, MODIFY)
        writer = cret["gasUsed"] - oret["gasUsed"]
        swap = (
            0
            if path == "lapse"
            else t[path + ".move.hook"]["gasUsed"] - t[path + ".move.plain"]["gasUsed"]
        )
        holder_gas = 0 if path == "lapse" else t[path + ".holder"]["gasUsed"]
        gross = writer + swap + holder_gas
        result[path] = {
            "writerCovered": cret["gasUsed"],
            "writerOrdinary": oret["gasUsed"],
            "writerIncremental": writer,
            "additionalCurator": 0,
            "swapperIncremental": swap,
            "holderAction": holder_gas,
            "netGasIncludingHolderAction": gross,
            "ordinarySamePhysicalGas": t["exercise.spot"]["gasUsed"]
            if path == "exercise"
            else 0,
            "netGasVersusSamePhysical": gross
            - (t["exercise.spot"]["gasUsed"] if path == "exercise" else 0),
        }
    assert set(t) == safe_calls.keys() | native.keys()
    with d.fresh_node() as evm:
        for label, tx in t.items():
            outer = f.verify_envelope(tx)
            receipt = tx["receipt"]
            assert (
                receipt["transactionHash"],
                receipt["blockHash"],
                int(receipt["gasUsed"], 16),
                receipt["status"],
            ) == (tx["hash"], tx["blockHash"], tx["gasUsed"], "0x1")
            if label in native:
                signer, to, calldata = native[label]
                assert (
                    outer["signer"].lower(),
                    outer["to"].lower(),
                    outer["input"],
                ) == (signer.lower(), to.lower(), calldata)
            else:
                assert (
                    outer["to"].lower() == who.lower()
                    and outer["signer"].lower() == owner.lower()
                )
                digest = BASE["recover_signed_call"](
                    evm,
                    who,
                    owner,
                    tx["authorization"],
                    *safe_calls[label],
                    outer["input"],
                )
                assert any(
                    log["topics"][1] == digest
                    for log in events(tx, who, "ExecutionSuccess(bytes32,uint256)")
                )
        early = s["earlyRedeem"]
        assert (
            early["before"] == early["after"]
            and early["before"]["phase"] == 4
            and early["before"]["shares"] == units
        )
        reject = early["tx"]
        failed_outer = f.verify_envelope(reject)
        assert (
            reject["status"] == 0
            and reject["receipt"]["status"] == "0x0"
            and not reject["receipt"]["logs"]
        )
        assert (
            early["error"] == d.calldata("WrongPhase(uint8)", 4)
            and reject["safeSignature"]["nonce"] == early["before"]["nonce"]
        )
        BASE["recover_signed_call"](
            evm,
            who,
            owner,
            reject["safeSignature"],
            h,
            REDEEM,
            0,
            failed_outer["input"],
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mine", type=Path)
    parser.add_argument("--verify", type=Path, default=HERE / "receipts.json.gz")
    args = parser.parse_args()
    if args.mine:
        if args.mine.exists():
            parser.error("Choose an unused output path")
        sample = mine()
        summary = verify(sample)
        with args.mine.open("xb") as stream:
            stream.write(
                gzip.compress(
                    json.dumps(sample, separators=(",", ":")).encode(), mtime=0
                )
            )
    else:
        sample = json.loads(gzip.decompress(args.verify.read_bytes()))
        summary = verify(sample)
    print(json.dumps(summary, indent=2))
