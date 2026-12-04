"""Sign an inventory conversion from a premium-only Safe on the finalist Ethereum fork."""

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from order.replay import OrderStudy, PREMIUM, sell_calls
from safe_batch import MULTI, ROUTER
from safe_order_proof import d, fork as f, multisend
from order.replay import EXERCISE

EXIT = "exit(uint256,uint128,uint256,uint256,uint256)"
BID = "bid(uint256,uint256,address)"


def capture(node, receipt, item):
    return dict(
        item, rawSigned=node.rpc("eth_getRawTransactionByHash", receipt["transactionHash"]), receipt=receipt
    )


class Study(OrderStudy):
    def measure_spot_approval(self, safe, expiry):
        # Deploy in setup, before the series' clock is fixed. The hook is the sole newly initialized hook.
        n = safe.n
        tx = n.receipts["deploy.RangeCallHook"]
        logs = n.rpc("eth_getTransactionReceipt", tx["hash"])["logs"]
        topic = d.cast("keccak", "Initialize(bytes32,address,address,uint24,int24,address,uint160,int24)")
        (log,) = [l for l in logs if l["address"].lower() == f.MANAGER and l["topics"][0] == topic]
        hook = f"0x{d.words(log['data'])[2]:040x}"
        creation = d.initcode("ForkCashlessHolder", "address,address", safe.address, hook)
        receipt = n.mine("holder.deploy", safe.owner, None, creation)
        self.actor = receipt["contractAddress"]
        self.deploy = capture(n, receipt, n.receipts["holder.deploy"])
        assert safe.read(self.actor, "owner()") == [int(safe.address, 16)]
        assert safe.read(self.actor, "hook()") == [int(hook, 16)]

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
        n, actor = safe.n, self.actor
        rows = {}

        def observe():
            market_ids = [f.pool_id(k) for k in (plain, self.managed)]
            return dict(
                safe=wallet(safe.address),
                actor=wallet(actor),
                ownerTokens=wallet(safe.owner),
                safeNonce=safe.nonce(),
                ownerWei=int(n.rpc("eth_getBalance", safe.owner, "latest"), 16),
                ownerNonce=int(n.rpc("eth_getTransactionCount", safe.owner, "latest"), 16),
                right=safe.read(hook, "balanceOf(address,uint256)", actor, 1)[0],
                safeRight=safe.read(hook, "balanceOf(address,uint256)", safe.address, 1)[0],
                authorization=safe.read(f.USDC, "allowance(address,address)", actor, hook)[0],
                pools=[
                    safe.read(f.STATE, "getSlot0(bytes32)", pid)
                    + safe.read(f.STATE, "getLiquidity(bytes32)", pid)
                    for pid in market_ids
                ],
            )

        @contextmanager
        def branch():
            snapshot, time, state = n.rpc("evm_snapshot"), n.timestamp, observe()
            try:
                yield
            finally:
                assert n.rpc("evm_revert", snapshot)
                n.timestamp = time
                assert observe() == state

        def signed(label, to, data, op=0, failure=False):
            before = observe()
            if failure:
                item, trace = safe.execute(label, to, data, op, reject=True)
                sig = item["safeSignature"]
                if label == "actor.tight":
                    err = d.calldata("MinimumNetQuote(uint256,uint256)", net + 1, net)
                    assert any(
                        t.get("to", "").lower() == actor.lower() and t.get("output") == err for t in trace
                    )
                else:
                    debit = d.calldata(
                        "transferFrom(address,address,uint256)", safe.address, f.MANAGER, strike - claim
                    )
                    (failed_debit,) = [
                        t
                        for t in trace
                        if t.get("to", "").lower() == f.USDC.lower()
                        and t.get("input") == debit
                        and t.get("error")
                    ]
                    err = failed_debit["output"]
            else:
                safe.execute(label, to, data, op)
                item, sig, err = n.receipts[label], safe.envelopes[label], None
            after = observe()
            assert before["ownerWei"] - after["ownerWei"] == item["gasUsed"] * f.GAS_PRICE
            rows[label] = dict(before=before, after=after, signed=item, safeSignature=sig, revert=err)

        def sale_quote(amount):
            return safe.read(
                f.QUOTER,
                f"quoteExactInputSingle(({d.KEY},bool,uint128,bytes))",
                f"({plain},false,{amount},0x)",
            )[0]

        def claim_lp(label, who, action):
            before = wallet(who)
            receipt = action()
            proceeds = [b - a for a, b in zip(before, wallet(who))]
            return dict(signed=capture(n, receipt, n.receipts[label]), proceeds=proceeds)

        initial = observe()
        assert initial["safe"] == [0, PREMIUM] and initial["actor"] == initial["ownerTokens"] == [0, 0]
        small = safe.read(
            f.QUOTER, f"quoteExactInputSingle(({d.KEY},bool,uint128,bytes))", f"({plain},true,{PREMIUM},0x)"
        )[0]
        assert quote(plain, small)[0] == PREMIUM
        entry_time = n.timestamp
        with branch():
            signed("spot.buy", ROUTER, safe.router(plain, small, PREMIUM, entry_time + 120))
            assert observe()["safe"] == [small, 0]
            n.timestamp = self.close_time - 3
            for name, key in (("hook", self.managed), ("plain", plain)):
                n.invoke(
                    "move." + name,
                    n.actors[0],
                    self.swaps,
                    d.SWAP,
                    key,
                    f"(true,{-100_000 * 10**6},{self.close_sqrt})",
                    "(false,false)",
                    "0x",
                )
            small_sale = sale_quote(small)
            legs = sell_calls(plain, small, small_sale, n.timestamp + 120)
            signed("spot.sell", MULTI, multisend([dict(to=a, data=b) for a, b in legs]), 1)
            assert observe()["safe"] == [0, small_sale]

        with branch():
            signed("safe.bid", hook, d.calldata(BID, 1, PREMIUM, safe.address))
            close_twins("close")
            original = observe()
            assert original["safe"] == [0, 0] and original["safeRight"] == 1 and original["right"] == 0
            _, claim, base, strike, _ = safe.read(hook, "quote(uint256)", 1)
            proceeds = sale_quote(base)
            full = d.calldata(EXERCISE, 1, base, base, claim, strike, "0x")
            legs = [(hook, full)] + sell_calls(plain, base, proceeds, n.timestamp + 120)
            batch = multisend([dict(to=a, data=b) for a, b in legs])
            with branch():
                signed("safe.unfunded", MULTI, batch, 1, failure=True)
                after = observe()
                assert all(
                    after[k] == original[k] for k in ("pools", "safe", "safeNonce", "safeRight", "right")
                )
            signed("safe.cash", hook, d.calldata(EXERCISE, 1, 0, 0, claim, 0, "0x"))
            assert observe()["safe"] == [0, claim]
        signed("actor.bid", hook, d.calldata(BID, 1, PREMIUM, actor))
        assert observe()["safe"] == [0, 0] and observe()["right"] == 1
        close_twins("close")
        decision = observe()
        assert decision["actor"] == decision["safe"] == decision["ownerTokens"] == [0, 0]
        assert decision["pools"][0] == decision["pools"][1] == rows["spot.sell"]["before"]["pools"][0]
        _, claim, base, strike, _ = safe.read(hook, "quote(uint256)", 1)
        proceeds = sale_quote(base)
        net = proceeds + claim - strike
        assert net > claim > 0 and strike > claim

        with branch():
            signed("actor.cash", actor, d.calldata(EXIT, 1, 0, claim, 0, claim))
            assert observe()["safe"] == [0, claim]
        with branch():
            signed("actor.tight", actor, d.calldata(EXIT, 1, base, claim, strike, net + 1), failure=True)
            state = observe()
            assert all(
                state[k] == decision[k]
                for k in ("pools", "actor", "safe", "safeNonce", "right", "authorization")
            )
        with branch():
            ordinary = claim_lp("plain.exit", plain_lp, lambda: withdraw_plain("plain.exit"))
        signed("actor.sell", actor, d.calldata(EXIT, 1, base, claim, strike, net))
        assert observe()["actor"] == [0, 0] and observe()["safe"] == [0, net] and observe()["right"] == 0
        covered = claim_lp(
            "writer.exit", writer, lambda: n.invoke("writer.exit", writer, hook, "redeem(uint256)", 1)
        )
        traded = claim_lp("plain.after", plain_lp, lambda: withdraw_plain("plain.after"))
        return dict(
            chainId=31337,
            reference=anchors,
            hook=hook,
            safe=safe.address,
            owner=safe.owner,
            actor=actor,
            ordinaryKey=plain,
            managedKey=self.managed,
            actorDeploy=self.deploy,
            initial=initial,
            decision=decision,
            base=base,
            claim=claim,
            strike=strike,
            sale=proceeds,
            net=net,
            small=small,
            smallSale=small_sale,
            entryTime=entry_time,
            closeTime=n.receipts["path.close.plain"]["timestamp"],
            rows=rows,
            coveredWriter=covered,
            plainAtMark=ordinary,
            plainAfterSale=traded,
            setup={k: n.receipts[k] for k in ("safe.create", "safe.funding", "safe.approvals")},
        )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sample", type=Path)
    ap.add_argument("--verify", action="store_true")
    a = ap.parse_args()
    if a.verify:
        sample = json.loads(a.sample.read_text())
    else:
        if a.sample.exists():
            ap.error("Supply a new receipt path.")
        import subprocess

        subprocess.run(["forge", "build", "--offline", "--quiet"], cwd=f.ROOT, check=True)
        history = json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())["daily"]
        row = next(r["call"]["119"] for r in history if r["call"]["119"]["date"] == "2026-11-15")
        study = Study()
        with f.fork(26_423_850) as n:
            sample = f.run(
                n, row, safe_batch=True, before_safe_bid=study.before_bid, study=study, safe_funding=PREMIUM
            )
        with a.sample.open("x") as fp:
            json.dump(sample, fp, indent=2)
            fp.write("\n")
    from proof import verify

    verify(sample)


if __name__ == "__main__":
    main()
