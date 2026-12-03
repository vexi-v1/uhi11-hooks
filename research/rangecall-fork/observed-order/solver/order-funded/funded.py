"""Settle just one freshly signed test order using its own inbound USDC on chain 31337."""

import argparse
import gzip
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "operator"))
import direct

g, f, d, sample = direct.g, direct.f, direct.d, direct.sample
PREMIUM = 3_760_085
DUST = g.FULL - g.BUDGET
assert DUST == 3


def solution(holder, gp, base, legs):
    tokens, prices, trades, _ = json.loads(d.cast("decode-calldata", "--json", g.SETTLE, base))
    paid = d.calldata("transfer(address,uint256)", holder, g.BUDGET)
    provided = d.calldata("provide" + direct.CALLS, direct.pack(legs))
    return d.calldata(
        g.SETTLE, tokens, prices, trades, f"[[],[({f.USDC},0,{paid}),({holder},0,{provided})],[]]"
    )


class Account(direct.Account):
    def batch(self, label, legs):
        if label not in ("right", "spot"):
            return super().batch(label, legs)
        n = self.n
        gp, base = legs[-1]
        cust = n.actors[-1]
        relayer = f"0x{self.read(gp, 'vaultRelayer()')[0]:040x}"
        pool = f"0x{self.read(sample.v3.FACTORY, 'getPool(address,address,uint24)', f.USDC, f.WETH, 100)[0]:040x}"
        typed = g.order(gp, cust, self.epoch + 39911 + 1772)
        expiry = typed["message"]["validTo"]
        digest = g.h(
            "0x1901"
            + g.struct_hash("EIP712Domain", g.DOMAIN, typed["domain"].values())[2:]
            + g.struct_hash("Order", g.FIELDS, typed["message"].values())[2:]
        )
        uid = digest + cust[2:].lower() + f"{expiry:08x}"

        def state():
            return self._state(gp, cust, uid, relayer, self.hook, pool)

        initial = state()
        assert (
            initial["balances"][gp] == [0, 0]
            and initial["balances"][cust] == [0, g.BUDGET]
            and initial["fill"] == 0
        )
        assert (
            initial["balances"][self.address] == [0, DUST if label == "spot" else 0]
            and initial["allowance"] == g.BUDGET
        )
        actual = solution(self.address, gp, base, legs[:-1])
        snap, stamp = n.rpc("evm_snapshot"), n.timestamp
        bad = actual
        if label == "spot":
            # Return the three externally owned USDC atoms to their source for the zero-capital control.
            super().batch(
                "spot.returnThree", [(f.USDC, d.calldata("transfer(address,uint256)", n.actors[0], DUST))]
            )
        else:
            reduced = (
                sample.ROUTER,
                sample.swap(
                    "v3.100",
                    self.address,
                    g.TARGET + g.FEE - int(self.inventory),
                    g.TAIL - 1,
                    self.epoch + 39911 + 120,
                ),
            )
            assert reduced[1] != legs[1][1] and legs[1][0].lower() == sample.ROUTER.lower()
            bad = solution(self.address, gp, base, [legs[0], reduced, *legs[2:-1]])
        pre = state()
        data = d.calldata("solve(address,bytes)", gp, bad)
        n.timestamp += 1
        n.rpc("evm_setNextBlockTimestamp", n.timestamp)
        txhash = n.rpc(
            "eth_sendTransaction",
            {
                "from": self.owner,
                "to": self.address,
                "data": data,
                "gas": hex(15000000),
                "gasPrice": hex(f.GAS_PRICE),
            },
        )
        for _ in range(300):
            rc = n.rpc("eth_getTransactionReceipt", txhash)
            if rc:
                break
            time.sleep(0.1)
        assert rc["status"] == "0x0" and not rc["logs"] and pre == state()
        raw = {
            "rawSigned": n.rpc("eth_getRawTransactionByHash", txhash),
            "chainId": 31337,
            "signer": self.owner,
            "hash": txhash,
        }
        f.verify_envelope(raw)

        def frames(t):
            yield t
            for child in t.get("calls", []):
                yield from frames(child)

        trace = list(frames(n.rpc("debug_traceTransaction", txhash, {"tracer": "callTracer"})))
        paid = d.calldata("transfer(address,uint256)", self.address, g.BUDGET)
        incoming = d.calldata("transferFrom(address,address,uint256)", cust, gp, g.BUDGET)

        def ok(addr, call):
            return any(
                t.get("to", "").lower() == addr.lower() and t.get("input") == call and not t.get("error")
                for t in trace
            )

        assert ok(f.USDC, incoming) and ok(f.USDC, paid)
        if label == "right":
            assert ok(self.hook, legs[0][1])
        errors = [{"to": r.get("to"), "output": r.get("output")} for r in trace if r.get("error")]
        self.failures[label] = {
            "tx": {**raw, "receipt": rc},
            "before": pre,
            "after": state(),
            "inbound": incoming,
            "reimbursed": paid,
            "completedExercise": legs[0][1] if label == "right" else None,
            "errors": errors,
            "uid": uid,
        }
        assert n.rpc("evm_revert", snap)
        n.timestamp = stamp
        assert state() == initial
        n.mine(label, self.owner, self.address, d.calldata("solve(address,bytes)", gp, actual))
        direct.complete(n, label)
        self.plan[label] = actual
        self.envelopes[label] = None


class Study(direct.Study):
    account_type = Account
    initial_funding = PREMIUM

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
        proxy = self.proxy
        proxy.epoch, proxy.hook, proxy.failures = epoch, hook, {}

        def close(label):
            if label == "spot":
                proxy.batch(
                    "spot.returnUnusedPremium",
                    [(f.USDC, d.calldata("transfer(address,uint256)", safe.n.actors[0], PREMIUM - DUST))],
                )
                self.spot_refund = safe.n.receipts["spot.returnUnusedPremium"]
            close_twins(label)
            if label == "right":
                proxy.inventory = proxy.read(hook, "quote(uint256)", 1)[2]

        rows = g.GPv2.compare(
            self,
            proxy,
            hook,
            lens,
            plain,
            wallet,
            quote,
            close,
            withdraw_plain,
            writer,
            plain_lp,
            anchors,
            epoch,
            include_standalone=False,
        )
        return {
            "setup": self.setup,
            "solves": rows,
            "plans": proxy.plan,
            "failures": proxy.failures,
            "spotRefund": self.spot_refund,
            "anchors": anchors,
        }


def movements(tx, token):
    topic = d.cast("keccak", "Transfer(address,address,uint256)")
    return [
        (int(l["logIndex"], 16), "0x" + l["topics"][1][-40:], "0x" + l["topics"][2][-40:], int(l["data"], 16))
        for l in tx["receipt"]["logs"]
        if l["address"].lower() == token.lower() and l["topics"][0] == topic
    ]


def verify(s):
    assert set(s["solves"]) == {"right", "spot"} and set(s["failures"]) == set(s["solves"])
    assert s["anchors"]["close"]["hash"] == sample.BLOCK_HASH
    assert s["solves"]["right"]["uid"] == s["solves"]["spot"]["uid"] != g.M["uid"]
    bidder = s["solves"]["right"]["solver"].lower()
    funding = s["setup"]["operator.funding"]
    f.verify_envelope(funding)
    assert sample.moves(funding, f.USDC, bidder) == PREMIUM
    refund = s["spotRefund"]
    f.verify_envelope(refund)
    assert sample.moves(refund, f.USDC, bidder) == DUST - PREMIUM
    bid = s["solves"]["right"]["signedBid"]
    f.verify_envelope(bid)
    assert sample.moves(bid, f.USDC, bidder) == -PREMIUM and bid["status"] == 1
    gas = {}
    for label, row in s["solves"].items():
        right = label == "right"
        holder, owner, c, gp = (row[k].lower() for k in ("solver", "owner", "customer", "testSettlement"))
        assert len({holder, owner, c, gp}) == 4 and all(
            a[2:] != g.M["uid"][66:106] for a in (holder, owner, c, gp)
        )
        before, after = row["initial"], row["final"]
        assert before["settlement"] == [0, 0] and after["settlement"] == [g.FEE, 0]
        assert before["buyer"] == [0, g.BUDGET] and after["buyer"] == [g.TARGET, 0]
        assert before["allowance"] == g.BUDGET and after["allowance"] == 0
        assert before["right"] == int(right) and after["right"] == 0
        solver_delta = g.BUDGET - (
            g.C["priceTest"]["feeInclusiveStrikeNetPlusTailUsdc6"] if right else g.FULL
        )
        assert before["solver"] == [0, 0 if right else DUST]
        assert after["solver"] == [0, before["solver"][1] + solver_delta]
        tx = row["solverReceipt"]
        raw = f.verify_envelope(tx)
        assert raw["signer"].lower() == owner and raw["to"].lower() == holder
        assert (
            tx["status"] == 1
            and tx["receipt"]["status"] == "0x1"
            and int(tx["receipt"]["gasUsed"], 16) == tx["gasUsed"]
        )
        typed = row["customerOrder"]
        msg = typed["message"]
        uid = row["uid"]
        assert (
            typed == g.order(row["testSettlement"], row["customer"], msg["validTo"])
            and msg["validTo"] - tx["timestamp"] == 1772
        )
        domain = g.struct_hash("EIP712Domain", g.DOMAIN, typed["domain"].values())
        digest = g.h("0x1901" + domain[2:] + g.struct_hash("Order", g.FIELDS, msg.values())[2:])
        assert uid == digest + c[2:] + f"{msg['validTo']:08x}"
        sig = row["customerSignature"]
        recovery = digest + f"{int(sig[-2:], 16):064x}" + sig[2:130]
        with d.fresh_node() as evm:
            assert int(
                evm.rpc("eth_call", {"to": "0x" + "00" * 19 + "01", "data": recovery}, "latest"), 16
            ) == int(c, 16)
        assert sig[2:] in row["legs"][-1][1] and s["plans"][label] == solution(
            holder, gp, row["legs"][-1][1], row["legs"][:-1]
        )
        assert raw["input"] == d.calldata("solve(address,bytes)", gp, s["plans"][label])
        for role, address in (("solver", holder), ("buyer", c), ("settlement", gp)):
            assert [b - a for a, b in zip(before[role], after[role])] == [
                sample.moves(tx, t, address) for t in (f.WETH, f.USDC)
            ]

        def events(sig, tx=tx, gp=gp):
            event = d.cast("keccak", sig)
            return [
                l for l in tx["receipt"]["logs"] if l["address"].lower() == gp and l["topics"][0] == event
            ]

        (trade,) = events("Trade(address,address,address,uint256,uint256,uint256,bytes)")
        assert trade["topics"][1][-40:] == c[2:] and uid[2:] in trade["data"]
        assert d.words(trade["data"])[:5] == [int(f.USDC, 16), int(f.WETH, 16), g.BUDGET, g.TARGET, 0]
        assert [l["topics"][1][-40:] for l in events("Interaction(address,uint256,bytes4)")] == [
            f.USDC[2:].lower(),
            holder[2:],
        ]
        usdc = movements(tx, f.USDC)
        weth = movements(tx, f.WETH)
        gp_usdc = [r for r in usdc if gp in r[1:3]]
        gp_weth = [r for r in weth if gp in r[1:3]]
        assert [r[1:] for r in gp_usdc] == [(c, gp, g.BUDGET), (gp, holder, g.BUDGET)]
        assert [r[1:] for r in gp_weth] == [(holder, gp, g.TARGET + g.FEE), (gp, c, g.TARGET)]
        assert int(trade["logIndex"], 16) < gp_usdc[0][0] < gp_usdc[1][0] < gp_weth[0][0] < gp_weth[1][0]
        total, low = 0, 0
        for _, source, destination, amount in usdc:
            total += amount * ((destination == holder) - (source == holder))
            low = min(low, total)
        assert -low == (0 if right else DUST) and total == solver_delta
        failure = s["failures"][label]
        tx = failure["tx"]
        raw = f.verify_envelope(tx)
        assert raw["signer"].lower() == owner and raw["to"].lower() == holder
        assert tx["receipt"]["status"] == "0x0" and not tx["receipt"]["logs"]
        assert failure["before"] == failure["after"] and failure["uid"] == uid
        st = failure["before"]
        assert st["fill"] == 0 and st["right"] == int(right) and st["allowance"] == g.BUDGET
        assert st["balances"][row["solver"]] == st["balances"][row["testSettlement"]] == [0, 0]
        assert failure["inbound"] == d.calldata("transferFrom(address,address,uint256)", c, gp, g.BUDGET)
        assert failure["reimbursed"] == d.calldata("transfer(address,uint256)", holder, g.BUDGET)
        error = (
            (sample.ROUTER, d.calldata("V3TooMuchRequested()"))
            if right
            else (f.USDC, d.calldata("Error(string)", "ERC20: transfer amount exceeds balance"))
        )
        assert any(t["to"].lower() == error[0].lower() and t["output"] == error[1] for t in failure["errors"])
        if right:
            assert failure["completedExercise"] == row["legs"][0][1]
            inv = g.TARGET + g.FEE - g.M["quoteSizeWei"]["buyTailWithFee"]
            tight = (
                sample.ROUTER,
                sample.swap(
                    "v3.100",
                    holder,
                    g.TARGET + g.FEE - inv,
                    g.TAIL - 1,
                    row["solverReceipt"]["timestamp"] + 120,
                ),
            )
            inner = solution(holder, gp, row["legs"][-1][1], [row["legs"][0], tight, *row["legs"][2:-1]])
        else:
            inner = s["plans"][label]
        assert raw["input"] == d.calldata("solve(address,bytes)", gp, inner)
        gas[label] = row["solverReceipt"]["gasUsed"]
    return gas


def economics(s):
    prior = json.loads(gzip.decompress((HERE.parent / "operator/receipts.json.gz").read_bytes()))
    safe = json.loads(gzip.decompress((HERE.parent / "settlement.json.gz").read_bytes()))
    # Only the landed-order branches change. The old separately funded liquidation stays a conditional control.
    paths = {**s["solves"], "noOrder": prior["paths"]["noOrder"]}
    return direct.economics({"paths": paths}, safe)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    grp = parser.add_mutually_exclusive_group(required=True)
    grp.add_argument("--out", type=Path)
    grp.add_argument("--verify", type=Path)
    a = parser.parse_args()
    s = direct.mine(Study) if a.out else json.loads(gzip.decompress(a.verify.read_bytes()))
    verify(s)
    if a.out:
        a.out.write_bytes(gzip.compress(json.dumps(s, separators=(",", ":")).encode(), mtime=0))
    print(json.dumps(economics(s), indent=2))
