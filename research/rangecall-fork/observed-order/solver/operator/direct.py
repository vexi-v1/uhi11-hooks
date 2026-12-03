"""Run the prespecified operator-cost comparison on a disposable chain-31337 fork."""

import argparse
import gzip
import json
import subprocess
import sys
import time
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import settle as g
from safe_batch import PERMIT2, ROUTER

sample, f, d = g.sample, g.f, g.d
CALLS = "((address,bytes)[])"


def pack(calls):
    return "[" + ",".join(f"({to},{data})" for to, data in calls) + "]"


def compile_code():
    # Forge obtains the compiler through its normal version manager.
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "src").mkdir()
        (root / "src/Operator.sol").write_bytes((HERE / "Operator.sol").read_bytes())
        (root / "foundry.toml").write_text(
            '[profile.default]\nsolc_version="0.8.26"\nevm_version="cancun"\noptimizer=true\noptimizer_runs=800\nbytecode_hash="none"\n'
        )
        subprocess.run(["forge", "build", "--quiet"], cwd=root, check=True)
        obj = json.loads((root / "out/Operator.sol/Operator.json").read_text())
        return obj["bytecode"]["object"], obj["deployedBytecode"]["object"]


def complete(n, name):
    tx = n.receipts[name]
    tx["rawSigned"] = n.rpc("eth_getRawTransactionByHash", tx["hash"])
    tx["receipt"] = n.rpc("eth_getTransactionReceipt", tx["hash"])
    f.verify_envelope(tx)
    return tx


class Account:
    def __init__(self, safe, address):
        self.n, self.address, self.read, self.owner = safe.n, address, safe.read, safe.owner
        self.envelopes = {}  # The inherited fixture records this field for each successful branch.
        self.failure = None
        self.plan = {}
        self.uids = {}

    def expect_rejection(self, sender, target, data, error):
        selector = d.calldata(error)
        try:
            self.n.rpc("eth_call", {"from": sender, "to": target, "data": data}, "latest")
        except RuntimeError as exc:
            if selector not in str(exc):
                raise
            return selector
        raise AssertionError(f"expected {error}")

    def execute(self, label, to, data):
        self.batch(label, [(to, data)])

    def _state(self, gp, customer, uid, relayer, hook, pool):
        return {
            "balances": {
                a: [self.read(t, "balanceOf(address)", a)[0] for t in (f.WETH, f.USDC)]
                for a in (self.address, customer, gp, hook, pool)
            },
            "right": self.read(hook, "balanceOf(address,uint256)", self.address, 1)[0],
            "hookReceipt": self.read(hook, "receipt(uint256)", 1),
            "slot": self.read(pool, "slot0()"),
            "fill": self.read(gp, "filledAmount(bytes)", uid)[0],
            "allowance": self.read(f.USDC, "allowance(address,address)", customer, relayer)[0],
        }

    def batch(self, label, legs):
        n = self.n
        if label in ("right", "spot"):
            gp, baseline = legs[-1]
            tokens, prices, trade, _ = json.loads(d.cast("decode-calldata", "--json", g.SETTLE, baseline))
            pre = d.calldata("provide" + CALLS, pack(legs[:-1]))
            pay = d.calldata("transfer(address,uint256)", self.address, g.BUDGET)
            inner = d.calldata(
                g.SETTLE, tokens, prices, trade, f"[[({self.address},0,{pre})],[({f.USDC},0,{pay})],[]]"
            )
            data = d.calldata("solve(address,bytes)", gp, inner)
            self.plan[label] = dict(gp=gp, inner=inner, pre=pre)
            if label == "right":
                self.plan[label]["guards"] = {
                    "unrelatedSolver": self.expect_rejection(
                        n.actors[0], self.address, data, "Unauthorized()"
                    ),
                    "idleSettlement": self.expect_rejection(gp, self.address, pre, "Unauthorized()"),
                    "settlementIsNotHolder": self.expect_rejection(gp, legs[0][0], legs[0][1], "NotHolder()"),
                }
                self.reject_after_sourcing(gp, inner, legs)
        else:
            data = d.calldata("execute" + CALLS, pack(legs))
        n.mine(label, self.owner, self.address, data)
        mined = complete(n, label)
        if label in ("right", "spot"):
            topic = d.cast("keccak", "Trade(address,address,address,uint256,uint256,uint256,bytes)")
            (log,) = [
                e
                for e in mined["receipt"]["logs"]
                if e["address"].lower() == gp.lower() and e["topics"][0] == topic
            ]
            self.uids[label] = "0x" + log["data"][2 + 32 * 7 * 2 : 2 + (32 * 7 + 56) * 2]
        if label == "right":
            self.plan[label]["guards"]["spentRight"] = self.expect_rejection(
                self.owner, self.address, data, "NotHolder()"
            )
        self.envelopes[label] = None

    def reject_after_sourcing(self, gp, inner, legs):
        # Use the same signed customer order and clearing prices with a one-atom allowance shortfall.
        n = self.n
        c = n.actors[-1]
        relayer = f"0x{self.read(gp, 'vaultRelayer()')[0]:040x}"
        hook = legs[0][0]
        pool = f"0x{self.read(sample.v3.FACTORY, 'getPool(address,address,uint24)', f.USDC, f.WETH, 100)[0]:040x}"
        # Both branches use the same reconstructed UID; approval is setup from the disposable customer.
        uid = self.uids["spot"]
        snap, stamp = n.rpc("evm_snapshot"), n.timestamp
        n.invoke("limit.approval", c, f.USDC, "approve(address,uint256)", relayer, g.BUDGET - 1)
        before = self._state(gp, c, uid, relayer, hook, pool)
        n.timestamp += 1
        n.rpc("evm_setNextBlockTimestamp", n.timestamp)
        encoded = d.calldata("solve(address,bytes)", gp, inner)
        txhash = n.rpc(
            "eth_sendTransaction",
            {
                "from": self.owner,
                "to": self.address,
                "data": encoded,
                "gas": hex(15000000),
                "gasPrice": hex(f.GAS_PRICE),
            },
        )
        for _ in range(300):
            receipt = n.rpc("eth_getTransactionReceipt", txhash)
            if receipt:
                break
            time.sleep(0.1)
        assert receipt["status"] == "0x0" and not receipt["logs"]
        tx = dict(
            hash=txhash,
            chainId=31337,
            signer=self.owner,
            gasUsed=int(receipt["gasUsed"], 16),
            receipt=receipt,
            rawSigned=n.rpc("eth_getRawTransactionByHash", txhash),
        )
        f.verify_envelope(tx)
        after = self._state(gp, c, uid, relayer, hook, pool)
        assert after == before and before["right"] == 1 and before["fill"] == 0

        def frames(t):
            yield t
            for sub in t.get("calls", []):
                yield from frames(sub)

        trace = list(frames(n.rpc("debug_traceTransaction", txhash, {"tracer": "callTracer"})))
        completed = [
            t
            for t in trace
            if t.get("to", "").lower() == self.address.lower()
            and t.get("input") == self.plan["right"]["pre"]
            and not t.get("error")
        ]
        assert len(completed) == 1
        failure = [dict(to=t.get("to"), output=t.get("output")) for t in trace if t.get("error")]
        assert any(t["to"].lower() == f.USDC.lower() for t in failure)
        self.failure = dict(
            before=before, after=after, tx=tx, uid=uid, completed=completed[0]["input"], errors=failure
        )
        assert n.rpc("evm_revert", snap)
        n.timestamp = stamp


class Study(g.GPv2):
    account_type = Account
    initial_funding = g.FULL

    def measure_spot_approval(self, safe, expiry):
        n, owner, admin = safe.n, safe.owner, safe.n.actors[0]
        code, runtime = compile_code()
        deployment = n.mine("operator.deploy", owner, None, code)
        addr = deployment["contractAddress"]
        self.proxy = self.account_type(safe, addr)
        assert self.proxy.read(addr, "operator()")[0] == int(owner, 16)
        self.runtimeBytes = (len(runtime) - 2) // 2
        n.invoke("operator.funding", admin, f.USDC, "transfer(address,uint256)", addr, self.initial_funding)
        erc20 = n.rpc("eth_getTransactionByHash", n.receipts["approval.writer"]["hash"])["input"]
        assert erc20[:10] == d.calldata("approve(address,uint256)", d.ZERO, 0)[:10]
        hook = "0x" + erc20[34:74]
        assert safe.read(hook, "poolManager()") == [int(f.MANAGER, 16)]
        cap = 2000 * 10**6
        legs = [
            (f.USDC, d.calldata("approve(address,uint256)", hook, cap)),
            (f.USDC, d.calldata("approve(address,uint256)", PERMIT2, cap)),
            (PERMIT2, d.calldata("approve(address,address,uint160,uint48)", f.USDC, ROUTER, cap, expiry)),
        ]
        self.proxy.batch("operator.approvals", legs)
        self.setup = {
            k: complete(n, k) for k in ("operator.deploy", "operator.funding", "operator.approvals")
        }
        assert safe.read(f.USDC, "balanceOf(address)", addr) == [self.initial_funding]

    def compare(self, safe, *args):
        baseline = super().compare(self.proxy, *args)
        return dict(
            paths=baseline,
            setup=self.setup,
            runtimeBytes=self.runtimeBytes,
            plan=self.proxy.plan,
            failure=self.proxy.failure,
        )


def mine(study_type=Study):
    terms = json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())
    row = next(x["call"]["119"] for x in terms["daily"] if x["call"]["119"]["date"] == "2026-11-15")
    row = {**row, "closeBlock": sample.BLOCK}
    with f.fork(sample.BLOCK) as n:
        s = study_type(n, row)
        return f.run(
            n, row, True, study=s, fund_setup=s.seed, safe_funding=0, expected_fork_hash=sample.BLOCK_HASH
        )


def verify(s):
    paths = s["paths"]
    assert set(paths) == {"spot", "right", "noOrder"} and paths["spot"]["uid"] == paths["right"]["uid"]
    for name, a in paths.items():
        tx = a["solverReceipt"]
        raw = f.verify_envelope(tx)
        operator, holder, customer, gp = a["owner"], a["solver"], a["customer"], a["testSettlement"]
        assert all(addr.lower() != g.M["uid"][66:106] for addr in (holder, operator, customer))
        assert tx["gasUsed"] == int(tx["receipt"]["gasUsed"], 16) and tx["receipt"]["status"] == "0x1"
        assert raw["signer"].lower() == operator.lower() and raw["to"].lower() == holder.lower()
        for role, addr in (("solver", holder), ("buyer", customer), ("settlement", gp)):
            delta = [b - c for b, c in zip(a["final"][role], a["initial"][role])]
            assert delta == [sample.moves(tx, t, addr) for t in (f.WETH, f.USDC)]
        logs = tx["receipt"]["logs"]

        def events(signature):
            topic = d.cast("keccak", signature)
            return [l for l in logs if l["address"].lower() == gp.lower() and l["topics"][0] == topic]

        trades = events("Trade(address,address,address,uint256,uint256,uint256,bytes)")
        before, after = a["initial"], a["final"]
        assert before["right"] == (name != "spot") and after["right"] == 0
        if name == "noOrder":
            assert raw["input"] == d.calldata("execute" + CALLS, pack(a["legs"]))
            assert not trades and before["buyer"] == after["buyer"] == [0, g.BUDGET]
            assert before["settlement"] == after["settlement"] == [0, 0]
            assert after["solver"][1] - before["solver"][1] == int(
                D(g.C["priceTest"]["currentStandaloneLiquidationBeforePremiumUSDC"]) * 10**6
            )
            continue
        p = s["plan"][name]
        assert p["gp"].lower() == gp.lower() and raw["input"] == d.calldata(
            "solve(address,bytes)", gp, p["inner"]
        )
        args = json.loads(d.cast("decode-calldata", "--json", g.SETTLE, p["inner"]))
        old = json.loads(d.cast("decode-calldata", "--json", g.SETTLE, a["legs"][-1][1]))
        assert args[:3] == old[:3] and p["pre"] == d.calldata("provide" + CALLS, pack(a["legs"][:-1]))
        pay = d.calldata("transfer(address,uint256)", holder, g.BUDGET)
        assert p["inner"] == d.calldata(
            g.SETTLE, *old[:3], f"[[({holder},0,{p['pre']})],[({f.USDC},0,{pay})],[]]"
        )
        evs = events("Interaction(address,uint256,bytes4)")
        assert [v["topics"][1][-40:] for v in evs] == [holder[2:].lower(), f.USDC[2:].lower()]
        (trade,) = trades
        uid = a["uid"]
        assert int(evs[0]["logIndex"], 16) < int(trade["logIndex"], 16) < int(evs[1]["logIndex"], 16)
        assert d.words(trade["data"])[:5] == [int(f.USDC, 16), int(f.WETH, 16), g.BUDGET, g.TARGET, 0]
        assert trade["topics"][1][-40:] == customer[2:].lower() and uid[2:] in trade["data"]
        assert events("Settlement(address)")[0]["topics"][1][-40:] == holder[2:].lower()
        typed = a["customerOrder"]
        sig = a["customerSignature"]
        assert typed == g.order(gp, customer, typed["message"]["validTo"]) and sig[2:] in args[2]
        assert uid[66:106] == customer[2:].lower() and uid != g.M["uid"]
        recovery = uid[:66] + f"{int(sig[-2:], 16):064x}" + sig[2:130]
        with d.fresh_node() as evm:
            assert int(
                evm.rpc("eth_call", {"to": "0x" + "00" * 19 + "01", "data": recovery}, "latest"), 16
            ) == int(customer, 16)
        assert before["buyer"] == [0, g.BUDGET] and after["buyer"] == [g.TARGET, 0]
        assert before["settlement"] == [0, 0] and after["settlement"] == [g.FEE, 0]
        cost = g.FULL if name == "spot" else g.C["priceTest"]["feeInclusiveStrikeNetPlusTailUsdc6"]
        assert after["solver"] == [0, before["solver"][1] + g.BUDGET - cost]
        assert before["allowance"] == g.BUDGET and after["allowance"] == 0
    assert s["plan"]["right"]["guards"] == {
        "unrelatedSolver": d.calldata("Unauthorized()"),
        "idleSettlement": d.calldata("Unauthorized()"),
        "settlementIsNotHolder": d.calldata("NotHolder()"),
        "spentRight": d.calldata("NotHolder()"),
    }
    right = paths["right"]
    bid = right["signedBid"]
    bidder = right["solver"]
    assert bid["status"] == 1 and sample.moves(bid, f.USDC, bidder) == -3_760_085
    assert f.verify_envelope(bid)["signer"].lower() == right["owner"].lower()
    assert paths["right"]["solverReceipt"]["parentHash"] == paths["noOrder"]["solverReceipt"]["parentHash"]
    for tx in s["setup"].values():
        f.verify_envelope(tx)
    assert s["setup"]["operator.deploy"]["receipt"]["contractAddress"].lower() == bidder.lower()
    assert sample.moves(s["setup"]["operator.funding"], f.USDC, bidder) == g.FULL
    failure = s["failure"]
    tx = failure["tx"]
    assert f.verify_envelope(tx)["input"] == f.verify_envelope(right["solverReceipt"])["input"]
    assert tx["receipt"]["status"] == "0x0" and not tx["receipt"]["logs"]
    assert failure["before"] == failure["after"] and failure["uid"] == right["uid"]
    assert (
        failure["before"]["fill"] == 0
        and failure["before"]["right"] == 1
        and failure["before"]["allowance"] == g.BUDGET - 1
    )
    assert failure["completed"] == s["plan"]["right"]["pre"]
    assert any(t["to"].lower() == f.USDC.lower() for t in failure["errors"])


def economics(s, safe):
    study, anchors = g.C["priceTest"], g.M["gasMarketAtAnchors"]
    reference = {k: v["solverReceipt"]["gasUsed"] for k, v in safe.items()}
    reference["bid"] = safe["right"]["signedBid"]["gasUsed"]
    gas = {k: v["solverReceipt"]["gasUsed"] for k, v in s["paths"].items()}
    gas["bid"] = s["paths"]["right"]["signedBid"]["gasUsed"]
    saved = {k: reference[k] - v for k, v in gas.items()}
    mark = D(study["markUSDCPerETH"])
    settle_cost = D(g.M["gasPriceWei"]) * D(anchors["settle"]["v4MarkUSDCPerETH"]) / 10**18
    bid_cost = (
        (anchors["bid"]["baseFee"] + anchors["bid"]["medianTip"])
        * D(anchors["bid"]["v4MarkUSDCPerETH"])
        / 10**18
    )
    rows = {}
    for name, per_bid, per_close in (
        ("zero", D(0), D(0)),
        ("historicalByStage", bid_cost, settle_cost),
        (
            "actualSettlementRateEveryStage",
            D(g.M["gasPriceWei"]) * mark / 10**18,
            D(g.M["gasPriceWei"]) * mark / 10**18,
        ),
        ("oneGwei", mark / 10**9, mark / 10**9),
    ):
        ref = study["sensitivity"][name]
        absolute = saved["bid"] * per_bid + saved["right"] * per_close
        rows[name] = dict(
            writerAndCuratorMinimum=ref["lpPlusCuratorMinimum"],
            solverMaximumVsGross=str(D(ref["solverMaximumVsGross1400"]) + absolute),
            netAbsolute=str(D(ref["jointVsGross1400"]) + absolute),
            netIncremental=str(D(ref["jointVsFullSpotWithFee"]) + absolute - saved["spot"] * per_close),
            winningOrderOverStandalone=str(
                D(ref["winningFillVsImmediateStandaloneUSDC"])
                + (saved["right"] - saved["noOrder"]) * per_close
            ),
        )
    return dict(SafeGas=reference, operatorGas=gas, savings=saved, sensitivity=rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    files = p.add_mutually_exclusive_group(required=True)
    files.add_argument("--out", type=Path)
    files.add_argument("--verify", type=Path)
    args = p.parse_args()
    s = mine() if args.out else json.loads(gzip.decompress(args.verify.read_bytes()))
    verify(s)
    if args.out:
        args.out.write_bytes(gzip.compress(json.dumps(s, separators=(",", ":")).encode(), mtime=0))
    safe = json.loads(gzip.decompress((HERE.parent / "settlement.json.gz").read_bytes()))
    print(json.dumps(economics(s, safe), indent=2))
