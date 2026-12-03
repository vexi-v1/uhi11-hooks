"""Measure a Safe writer closing an unsold November 15 listing on private chain 31337."""

import argparse
import gzip
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v3"))
import replay as v3
from safe_batch import MULTI
from safe_order_proof import recover_signed_call, topic
from safe_prepare import multisend
from safe_plans import CLI, read_endpoint, execute_plan

f, d = v3.f, v3.f.demo
ID = 1
CLOSE = d.calldata("close(uint256)", ID)
REDEEM = d.calldata("redeem(uint256)", ID)


class WriterStudy:
    def deposit(
        self,
        node,
        safe,
        wallet,
        hook,
        manager_router,
        plain,
        lo,
        hi,
        units,
        principal,
        epoch,
    ):
        self.node, self.safe, self.wallet, self.hook = node, safe, wallet, hook
        self.units, self.principal, self.epoch = units, principal, epoch
        self.router, self.plain, self.lo, self.hi = manager_router, plain, lo, hi
        admin = node.actors[0]
        node.invoke(
            "writer.fundSafe",
            admin,
            f.WETH,
            "transfer(address,uint256)",
            safe.address,
            2 * principal,
        )
        for name, spender in (("covered", hook), ("ordinary", manager_router)):
            safe.execute(
                "authorize." + name,
                f.WETH,
                d.calldata("approve(address,uint256)", spender, principal),
            )
        open_wallet = wallet(safe.address)
        safe.execute(
            "deposit.covered",
            hook,
            d.calldata("deposit(uint256,uint128,uint256)", ID, units, principal),
        )
        between = wallet(safe.address)
        safe.execute("deposit.ordinary", manager_router, self.modify(units))
        after = wallet(safe.address)
        assert open_wallet[0] - between[0] == between[0] - after[0] == principal
        assert open_wallet[1] == between[1] == after[1]
        assert all(
            safe.read(f.WETH, "allowance(address,address)", safe.address, dest) == [0]
            for dest in (hook, manager_router)
        )

    def modify(self, units):
        return d.calldata(d.MODIFY, self.plain, f"({self.lo},{self.hi},{units},{d.ZERO_WORD})", "0x")

    def state(self):
        s, h = self.safe, self.hook
        return {
            "wallet": self.wallet(s.address),
            "nonce": s.nonce(),
            "phase": s.read(h, "phase(uint256)", ID)[0],
            "shares": s.read(h, "sharesOf(uint256,address)", ID, s.address)[0],
            "series": s.read(h, "receipt(uint256)", ID),
            "right": s.read(h, "balanceOf(address,uint256)", s.address, ID)[0],
        }

    def prepare(self, available):
        head = self.node.rpc("eth_getBlockByNumber", "latest", False)
        with read_endpoint(self.node) as url:
            result = subprocess.run(
                [
                    sys.executable,
                    str(CLI.with_name("recover_unsold.py")),
                    "--rpc",
                    url,
                    "--safe",
                    self.safe.address,
                    "--hook",
                    self.hook,
                    "--series",
                    str(ID),
                    "--block",
                    head["hash"],
                    "--json",
                ],
                text=True,
                capture_output=True,
            )
        if result.returncode != (0 if available else 1):
            raise ValueError(result.stderr or result.stdout)
        plan = json.loads(result.stdout)
        assert plan["block"]["hash"] == head["hash"] and (plan["status"] == "prepared") == available
        return plan

    def finish(self, anchors):
        n, s, h = self.node, self.safe, self.hook
        assert self.state()["phase"] == 2
        early_plan = self.prepare(False)
        assert early_plan["phase"] == "Auction"
        n.timestamp = self.epoch + 7200
        n.rpc("evm_setNextBlockTimestamp", n.timestamp)
        n.rpc("evm_mine")
        parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
        before = self.state()
        assert before["phase"] == 3 and before["shares"] == self.units and before["right"] == 0
        paths = {}
        prepared = self.prepare(True)
        assert prepared["phase"] == "Void" and prepared["simulation"]["status"] == "succeeded"
        assert [c["data"] for c in prepared["innerCalls"]] == [CLOSE, REDEEM]
        for name in ("separate", "batch", "ordinary"):
            snapshot = n.rpc("evm_snapshot")
            try:
                if name == "separate":
                    s.execute("unsold.close", h, CLOSE)
                    middle = self.state()
                    assert (
                        middle["wallet"] == before["wallet"]
                        and middle["shares"] == self.units
                        and middle["phase"] == 9
                    )
                    s.execute("unsold.redeem", h, REDEEM)
                    labels = ["unsold.close", "unsold.redeem"]
                elif name == "batch":
                    execute_plan(s, "unsold.batch", prepared)
                    final_preview = self.prepare(False)
                    assert final_preview["sharesRaw"] == "0"
                    labels = ["unsold.batch"]
                else:
                    s.execute("unsold.ordinary", self.router, self.modify(-self.units))
                    labels = ["unsold.ordinary"]
                paths[name] = {"after": self.state(), "labels": labels}
                if name == "separate":
                    paths[name]["middle"] = middle
            finally:
                assert n.rpc("evm_revert", snapshot)
                n.timestamp = self.epoch + 7200
                assert (
                    n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent
                    and self.state() == before
                )
        # A different sender can settle permissionlessly before the writer submits. The
        # stale signed request fails; a fresh plan contains only the remaining redemption.
        n.invoke("race.close", n.actors[0], h, "close(uint256)", ID)
        keeper_state = self.state()
        assert keeper_state["phase"] == 9 and keeper_state["nonce"] == before["nonce"]
        stale, trace = s.batch("race.stale", [(h, CLOSE), (h, REDEEM)], reject=True)
        assert (
            stale["safeSignature"]["innerHash"] == prepared["safeTransactionHash"]
            and self.state() == keeper_state
        )
        wrong = d.calldata("WrongPhase(uint8)", 9)
        assert any(
            t.get("to", "").lower() == h.lower() and t.get("input") == CLOSE and t.get("output") == wrong
            for t in trace
        )
        new_plan = self.prepare(True)
        assert new_plan["phase"] == "Unsold" and [c["data"] for c in new_plan["innerCalls"]] == [REDEEM]
        execute_plan(s, "race.redeem", new_plan)
        race_final = self.state()
        assert race_final["wallet"] == paths["batch"]["after"]["wallet"] and race_final["shares"] == 0
        labels = [
            "race.close",
            "race.redeem",
            "series.open",
            "deposit.covered",
            "deposit.ordinary",
            "authorize.covered",
            "authorize.ordinary",
        ] + [i for b in paths.values() for i in b["labels"]]
        signed = {}
        for label in labels:
            row = n.receipts[label]
            if label in ("series.open", "race.close"):
                row["receipt"] = n.rpc("eth_getTransactionReceipt", row["hash"])
                row["rawSigned"] = n.rpc("eth_getRawTransactionByHash", row["hash"])
            signed[label] = row
        return {
            "sourceBlock": 26_423_850,
            "historical": anchors,
            "parent": parent,
            "chainId": 31337,
            "hook": h,
            "owner": s.owner,
            "safe": s.address,
            "ordinaryRouter": self.router,
            "ordinaryPool": self.plain,
            "ticks": [self.lo, self.hi],
            "liquidity": self.units,
            "openingPrincipal": self.principal,
            "before": before,
            "paths": paths,
            "plans": {
                "early": early_plan,
                "unfilled": prepared,
                "afterRedeem": final_preview,
                "afterKeeper": new_plan,
            },
            "race": {
                "beforeFailed": keeper_state,
                "reverted": stale,
                "wrongPhase": wrong,
                "after": race_final,
            },
            "signed": signed,
            "authorizations": {k: s.envelopes[k] for k in labels if k in s.envelopes},
        }


def verify(s):
    assert (
        s["sourceBlock"] == 26_423_850
        and s["historical"]["close"]["hash"] == f.CLOSE_HASH
        and s["chainId"] == 31337
    )
    h, who, owner, router = s["hook"], s["safe"], s["owner"], s["ordinaryRouter"]
    b = s["before"]
    paths = s["paths"]
    lo, hi = s["ticks"]
    units = s["liquidity"]
    principal = s["openingPrincipal"]
    assert b["phase"] == 3 and b["shares"] == units and b["right"] == 0 and b["series"][8:10] == [0, 0]

    def modify(q):
        return d.calldata(d.MODIFY, s["ordinaryPool"], f"({lo},{hi},{q},{d.ZERO_WORD})", "0x")

    actions = {
        "race.redeem": (MULTI, multisend([{"to": h, "data": REDEEM}]), 1),
        "unsold.close": (h, CLOSE, 0),
        "unsold.redeem": (h, REDEEM, 0),
        "unsold.batch": (
            MULTI,
            multisend([{"to": h, "data": t} for t in (CLOSE, REDEEM)]),
            1,
        ),
        "unsold.ordinary": (router, modify(-units), 0),
        "deposit.covered": (
            h,
            d.calldata("deposit(uint256,uint128,uint256)", ID, units, principal),
            0,
        ),
        "deposit.ordinary": (router, modify(units), 0),
        "authorize.covered": (
            f.WETH,
            d.calldata("approve(address,uint256)", h, principal),
            0,
        ),
        "authorize.ordinary": (
            f.WETH,
            d.calldata("approve(address,uint256)", router, principal),
            0,
        ),
    }
    txs = s["signed"]
    assert set(txs) == set(actions) | {"series.open", "race.close"}
    with d.fresh_node() as evm:
        for name, tx in txs.items():
            out = f.verify_envelope(tx)
            r = tx["receipt"]
            assert (
                r["status"] == "0x1"
                and r["transactionHash"] == tx["hash"]
                and r["blockHash"] == tx["blockHash"]
                and int(r["gasUsed"], 16) == tx["gasUsed"]
            )
            if name in actions:
                assert out["to"].lower() == who.lower() and out["signer"].lower() == owner.lower()
                digest = recover_signed_call(
                    evm,
                    who,
                    owner,
                    s["authorizations"][name],
                    *actions[name],
                    out["input"],
                )
                assert any(
                    l["address"].lower() == who.lower()
                    and l["topics"][:2] == [d.cast("keccak", "ExecutionSuccess(bytes32,uint256)"), digest]
                    for l in r["logs"]
                )
            else:
                assert out["to"].lower() == h.lower() and int(out["signer"], 16) == b["series"][1]
                epoch = b["series"][4] - 86400
                assert out["input"] == (
                    CLOSE
                    if name == "race.close"
                    else d.calldata(
                        "openSeries(int24,int24,uint40,uint40,uint40,uint16,uint128)",
                        lo,
                        hi,
                        epoch + 3600,
                        epoch + 7200,
                        epoch + 86400,
                        20,
                        2 * 10**18,
                    )
                )
        stale = s["race"]["reverted"]
        outer = f.verify_envelope(stale)
        assert stale["rawSigned"] == txs["unsold.batch"]["rawSigned"]
        assert stale["hash"] == txs["unsold.batch"]["hash"] == stale["receipt"]["transactionHash"]
        assert (
            stale["blockHash"] != txs["unsold.batch"]["blockHash"]
            and stale["blockHash"] == stale["receipt"]["blockHash"]
        )
        assert (
            stale["status"] == 0 and stale["receipt"]["status"] == "0x0" and stale["receipt"]["logs"] == []
        )
        digest = recover_signed_call(
            evm,
            who,
            owner,
            stale["safeSignature"],
            *actions["unsold.batch"],
            outer["input"],
        )
        assert digest == s["plans"]["unfilled"]["safeTransactionHash"] and s["race"][
            "wrongPhase"
        ] == d.calldata("WrongPhase(uint8)", 9)
    assert (
        txs["race.close"]["parentHash"] == s["parent"]
        and stale["parentHash"] == txs["race.close"]["blockHash"]
        and txs["race.redeem"]["parentHash"] == stale["blockHash"]
    )
    for label, phase, tx in (
        ("unfilled", "Void", "unsold.batch"),
        ("afterKeeper", "Unsold", "race.redeem"),
    ):
        plan = s["plans"][label]
        assert plan["simulation"]["status"] == "succeeded" and plan["phase"] == phase
        assert s["authorizations"][tx]["innerHash"] == plan["safeTransactionHash"]
        expected = plan["expectedPayout"]
        assert s["race"]["after"]["wallet"] == paths["batch"]["after"]["wallet"]
        assert [int(expected["baseRaw"]), int(expected["quoteRaw"])] == [
            v - u for u, v in zip(b["wallet"], paths["batch"]["after"]["wallet"])
        ]
    assert s["plans"]["early"]["status"] == "unavailable" and s["plans"]["afterRedeem"]["sharesRaw"] == "0"
    event = d.cast("keccak", "Transfer(address,address,uint256)")

    def flow(labels, token):
        return sum(
            int(l["data"], 16) * ((l["topics"][2] == topic(who)) - (l["topics"][1] == topic(who)))
            for name in labels
            for l in txs[name]["receipt"]["logs"]
            if l["address"].lower() == token.lower() and len(l["topics"]) == 3 and l["topics"][0] == event
        )

    assert all(
        flow([name], f.WETH) == -principal and flow([name], f.USDC) == 0
        for name in ("deposit.covered", "deposit.ordinary")
    )
    for name in ("unsold.close", "unsold.batch", "race.close"):
        matches = [
            l
            for l in txs[name]["receipt"]["logs"]
            if l["address"].lower() == h.lower()
            and l["topics"]
            == [
                d.cast("keccak", "Closed(uint256,uint8,uint256,uint256,uint160)"),
                topic(1),
            ]
        ]
        assert len(matches) == 1 and d.words(matches[0]["data"]) == [
            6,
            *paths["batch"]["after"]["series"][13:15],
            paths["batch"]["after"]["series"][17],
        ]
    for name in ("unsold.redeem", "unsold.batch", "race.redeem"):
        matches = [
            l
            for l in txs[name]["receipt"]["logs"]
            if l["address"].lower() == h.lower()
            and l["topics"]
            == [
                d.cast("keccak", "Redeemed(uint256,address,uint256,uint256)"),
                topic(1),
                topic(who),
            ]
        ]
        assert len(matches) == 1 and d.words(matches[0]["data"]) == [
            flow([name], f.WETH),
            flow([name], f.USDC),
        ]
    ref = paths["batch"]["after"]["wallet"]
    for name, branch in paths.items():
        labels = branch["labels"]
        after = branch["after"]
        assert txs[labels[0]]["parentHash"] == s["parent"] and after["nonce"] == b["nonce"] + len(labels)
        assert after["wallet"] == ref and all(
            after["wallet"][i] - b["wallet"][i] == flow(labels, t) for i, t in enumerate((f.WETH, f.USDC))
        )
        assert ref[0] - b["wallet"][0] in (principal, principal - 1) and ref[1] == b["wallet"][1]
        if name == "ordinary":
            assert after["series"] == b["series"] and after["shares"] == units
        else:
            assert (
                after["phase"] == 9
                and after["shares"] == 0
                and after["series"][0] == 6
                and after["series"][8:10] == [0, 0]
                and after["series"][15:17] == [0, 0]
            )
    assert paths["batch"]["after"]["series"][:18] == paths["separate"]["after"]["series"][:18]
    assert txs["unsold.redeem"]["parentHash"] == txs["unsold.close"]["blockHash"]
    return {name: tx["gasUsed"] for name, tx in txs.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mine", type=Path)
    parser.add_argument("--verify", type=Path, default=HERE / "receipts.json.gz")
    args = parser.parse_args()
    if args.mine:
        if args.mine.exists():
            parser.error("Choose a new evidence path")
        row = next(
            x["call"]["119"]
            for x in json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())["daily"]
            if x["call"]["119"]["date"] == "2026-11-15"
        )
        with f.fork(row["closeBlock"]) as node:
            sample = f.run(node, row, safe_batch=True, safe_funding=0, writer_study=WriterStudy())
        gas = verify(sample)
        with args.mine.open("xb") as out:
            out.write(gzip.compress(json.dumps(sample, separators=(",", ":")).encode(), mtime=0))
    else:
        gas = verify(json.loads(gzip.decompress(args.verify.read_bytes())))
    print(json.dumps(gas, indent=2))
