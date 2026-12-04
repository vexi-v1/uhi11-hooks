"""Settle the first prespecified affordable cap case on a disposable, two-clock Ethereum fork."""

import argparse
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
SEP, R = HERE.parent, HERE.parents[1]
HOLD = R / "rangecall-reserve/wallet-holdout"
sys.path.insert(0, str(HOLD))
old = runpy.run_path(str(HOLD / "signed.py"))
cap = runpy.run_path(str(R / "rangecall-fork/observed-order/standing_cap.py"))
f, d, T = old["f"], old["d"], old["TARGET"]
router, permit, swap, bundle = (old[k] for k in ("ROUTER", "PERMIT2", "swap", "bundle"))
record, event, topic = cap["record"], cap["event"], cap["topic"]
from terms import pin
from safe_plans import CLI, execute_plan, read_endpoint

read = old["read"]
MORNING, RELEASE = 25_000_000, 1_975_000_000


def selection(date=None):
    result = read(SEP / "results.json.gz")
    matrix = result["fundingGapUSDC6"]
    scheduled = result["reserves"]["10"]["days"]
    assert len(matrix) == len(scheduled) == 28 and sorted(matrix) == [r["date"] for r in scheduled]
    dates = [
        r["date"]
        for r in scheduled
        if r["eligible"]
        and not matrix[r["date"]]["10"]
        and all(matrix[r["date"]][k] > 0 for k in ("ordinary25", "wait"))
    ]
    date = dates[0] if date is None else date
    assert date in dates
    row = next(r for r in scheduled if r["date"] == date)
    hist = next(x for x in read(SEP / "market.json.gz")["days"] if x["date"] == date)
    wr = next(x for x in read(SEP / "writer.json.gz")["days"] if x["date"] == date)
    root = hist["anchors"]
    day = dict(
        date=date,
        **{k: pin(root[k]) for k in ("opening", "bid", "late")},
        ask=row["contracts"]["ask"],
        premium=row["contracts"]["fill"],
        claim=row["claimUSDC6"],
        cap=wr["matched"],
        ticks=wr["ticks"],
        liquidity=wr["liquidity"],
        fees=wr["feeBounds"],
    )
    assert row["outcome"] == "latch" and row["baseWei"] == 0 and day["ask"] <= 10_000_000
    assert root["cap"]["hash"] == day["cap"]["hash"] and row["writerExitBlock"] == day["cap"]["block"]
    routes = {
        "bidOnly": dict(
            earlySpot=0,
            earlyWETH=0,
            retained=MORNING - day["premium"],
            qty=T,
            cost=row["costsUSDC6"]["wait"],
            venue=row["holderCloseVenue"],
        ),
        "ordinary25": dict(
            earlySpot=MORNING,
            earlyWETH=row["earlyWETHWei"],
            retained=0,
            earlyVenue=row["earlyVenue"],
            qty=T - row["earlyWETHWei"],
            cost=row["costsUSDC6"]["ordinary25"] - MORNING,
            venue=row["ordinaryResidualVenue"],
        ),
        "wait": dict(
            earlySpot=0,
            earlyWETH=0,
            retained=MORNING,
            qty=T,
            cost=row["costsUSDC6"]["wait"],
            venue=row["waitVenue"],
        ),
    }
    assert routes["bidOnly"]["cost"] + day["premium"] - day["claim"] == row["costsUSDC6"]["bidOnly"]
    return dates, hist["callTerm"], day, routes


def purchase(who, hook, label, route, maximum, deadline):
    spot = (router, swap(who, route["venue"], route["qty"], maximum, deadline))
    if label in ("wait", "ordinary25"):
        return [spot]
    claim = (hook, d.calldata("claim(uint256)", 1))
    if label == "standing":
        return [claim, spot]
    raise ValueError(label)


def holder_plan(node, holder, hook, lens, scoped):
    head = node.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    args = [
        sys.executable,
        str(CLI),
        "--chain-id",
        "31337",
        "--block",
        head,
        "--hook",
        hook,
        "--lens",
        lens,
        "--holder",
        holder,
        "--series",
        "1",
        "--base-raw",
        str(T),
        "--quoter",
        f.QUOTER,
        "--spot-pool-id",
        f.HISTORICAL_POOL_ID,
        "--spot-spacing",
        "10",
        "--spot-fee",
        "500",
        "--spot-venues",
        "v3-and-v4",
        "--safe-route",
        "cashPlusSpot",
    ]
    if scoped:
        args.append("--scoped-spot-approval")
    with read_endpoint(node) as url:
        decision = json.loads(subprocess.check_output([*args, "--rpc", url], text=True))
    assert decision["block"]["hash"] == head and decision["phase"] == "KnockedOut"
    return decision["safeBatch"]


class Study(old["SelectedStudy"]):
    def remember(self, safe, hook, managed, plain, swaps, *args):
        self.keys, self.swapper = [managed, plain], swaps

    def compare(
        self, safe, hook, lens, plain, wallet, quote, close_twins, withdraw, writer, lp, anchors, epoch
    ):
        if self.phase == "bid":
            return super().compare(
                safe, hook, lens, plain, wallet, quote, close_twins, withdraw, writer, lp, anchors, epoch
            )
        n, who, admin = safe.n, safe.address, safe.n.actors[0]
        day = self.day
        cap_point = day["cap"]
        public_receipt = n.rpc("eth_getTransactionReceipt", cap_point["transactionHash"])
        (source,) = [r for r in public_receipt["logs"] if int(r["logIndex"], 16) == cap_point["logIndex"]]
        assert source["address"].lower() == f.MANAGER and source["topics"][:2] == [
            d.cast("keccak", cap["SWAP"]),
            f.HISTORICAL_POOL_ID,
        ]
        assert source["blockHash"] == cap_point["hash"] and d.words(source["data"])[2:5:2] == [
            cap_point["sqrt"],
            cap_point["tick"],
        ]

        def obs():
            return dict(
                tokens=wallet(who),
                right=safe.read(hook, "balanceOf(address,uint256)", who, 1)[0],
                nonce=safe.nonce(),
                hookWallet=wallet(hook),
                backing=safe.read(f.MANAGER, "balanceOf(address,uint256)", hook, int(f.USDC, 16))[0],
                erc20=safe.read(f.USDC, "allowance(address,address)", who, permit)[0],
                routerGrant=safe.read(permit, "allowance(address,address,address)", who, f.USDC, router),
                native=int(n.rpc("eth_getBalance", safe.owner, "latest"), 16),
            )

        def auth(label, calls, reject=False, plan=None):
            before = obs()
            to, data, operation = bundle(calls)
            if reject:
                item, frames = safe.execute(label, to, data, operation, reject=True)
                signature = item["safeSignature"]
                touched = [
                    {"to": v["to"], "input": v.get("input"), "error": v.get("error"), "output": v.get("output")}
                    for v in frames
                    if v.get("to", "").lower() in (hook.lower(), router.lower())
                    and any(v.get("input") == code for _, code in calls)
                ]
            else:
                if plan is None:
                    safe.execute(label, to, data, operation)
                else:
                    assert [to.lower(), data.lower(), operation] == [
                        plan["safeTransaction"]["to"].lower(),
                        plan["safeTransaction"]["data"].lower(),
                        plan["safeTransaction"]["operation"],
                    ]
                    execute_plan(safe, label, plan)
                item, signature, touched = record(n, label), safe.envelopes[label], []
            after = obs()
            assert before["native"] - after["native"] == item["gasUsed"] * f.GAS_PRICE
            if reject:
                assert {k: v for k, v in before.items() if k != "native"} == {
                    k: v for k, v in after.items() if k != "native"
                }
            return dict(tx=item, auth=signature, before=before, after=after, called=touched)

        def sibling(fn):
            snap, time = n.rpc("evm_snapshot"), n.timestamp
            parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
            value = fn()
            assert n.rpc("evm_revert", snap)
            n.timestamp = time
            assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent
            return value

        def release(label):
            name = "release." + label
            n.invoke(name, admin, f.USDC, "transfer(address,uint256)", who, RELEASE)
            return record(n, name)

        def carry_early():
            p = self.routes["ordinary25"]
            n.invoke("carry.weth", admin, f.WETH, "transfer(address,uint256)", who, p["earlyWETH"])
            expiry = obs()["routerGrant"][1]
            safe.batch(
                "carry.spent",
                [
                    (f.USDC, d.calldata("transfer(address,uint256)", admin, MORNING)),
                    (f.USDC, d.calldata("approve(address,uint256)", permit, RELEASE)),
                    (
                        permit,
                        d.calldata("approve(address,address,uint160,uint48)", f.USDC, router, RELEASE, expiry),
                    ),
                ],
            )
            now = obs()
            early = self.morning["routes"]["ordinary25"]["end"]
            assert [now[k] for k in ("tokens", "right", "nonce")] == [
                early[k] for k in ("tokens", "right", "nonce")
            ]

        def ordinary(label):
            if label == "ordinary25":
                carry_early()
            n.timestamp = epoch + day["late"]["timestamp"] % 86400 - 2
            released = release(label)
            r = self.routes[label]
            maximum = wallet(who)[1]
            deadline = n.timestamp + 120
            assert maximum == r["retained"] + RELEASE and r["cost"] > maximum
            trade = auth(label, purchase(who, hook, label, r, maximum, deadline), True)
            return dict(release=released, trade=trade, maximum=maximum, deadline=deadline)

        controls = {k: sibling(lambda: ordinary(k)) for k in ("wait", "ordinary25")}
        assert safe.read(hook, "quote(uint256)", 1)[0] == day["ask"]
        bid = auth("bid", [(hook, d.calldata(old["BID"], 1, day["ask"], who))])
        assert bid["after"]["tokens"] == [0, MORNING - day["premium"]] and bid["after"]["right"] == 1
        # Only the two private, synthetic pools are moved. The closing spot venue stays at its historical state.
        n.timestamp = epoch + cap_point["timestamp"] % 86400 - 1
        cap_swaps = []
        for i, key in enumerate(self.keys):
            name = "cap." + str(i)
            n.invoke(
                name,
                admin,
                self.swapper,
                d.SWAP,
                key,
                f"(true,-100000000000,{cap_point['sqrt']})",
                "(false,false)",
                "0x",
            )
            item = record(n, name)
            assert event(item, f.MANAGER, cap["SWAP"], f.pool_id(key), self.swapper)[2] == cap_point["sqrt"]
            cap_swaps.append(item)
        rc = safe.read(hook, "receipt(uint256)", 1)
        assert event(cap_swaps[0], hook, cap["CAP"], 1) == [day["claim"], cap_point["sqrt"]]
        assert rc[9:11] == [day["claim"], 0] and rc[13] == 0 and rc[17] == cap_point["sqrt"]
        core = safe.read(
            f.STATE,
            "getPositionInfo(bytes32,address,int24,int24,bytes32)",
            f.pool_id(self.keys[0]),
            hook,
            *day["ticks"],
            topic(1),
        )[0]
        assert core == 0 and safe.read(hook, "phase(uint256)", 1) == [7]
        before = wallet(writer)
        n.invoke("redeem", writer, hook, "redeem(uint256)", 1)
        red = dict(owner=writer, before=before, after=wallet(writer), tx=record(n, "redeem"))
        before = wallet(lp)
        withdraw("withdraw")
        plain_exit = dict(owner=lp, before=before, after=wallet(lp), tx=record(n, "withdraw"))
        assert [
            a - b
            for a, b in zip(
                cap["delta"](red["after"], red["before"]),
                cap["delta"](plain_exit["after"], plain_exit["before"]),
            )
        ] == [0, day["premium"] - day["claim"]]
        n.timestamp = epoch + day["late"]["timestamp"] % 86400 - 2
        released = release("holder")
        route = self.routes["bidOnly"]
        deadline = n.timestamp + 120
        maximum = route["cost"]
        assert wallet(who)[1] < maximum <= wallet(who)[1] + day["claim"]
        assert obs()["erc20"] == obs()["routerGrant"][0] == MORNING + RELEASE < maximum
        def holder(label):
            plan = holder_plan(n, who, hook, lens, True)
            assert plan["status"] == "prepared" and plan["simulation"]["status"] == "succeeded", plan
            assert plan["ordinaryPool"]["protocol"] == "v3" and plan["ordinaryPool"]["fee"] == 100
            assert int(plan["authorizations"]["routerMaximumQuoteRaw"]) == maximum
            value = auth(label, [(x["to"], x["data"]) for x in plan["innerCalls"]], plan=plan)
            return dict(**value, plan=plan)

        def mixed(layer):
            # A funded pre-existing grant on just one leg gets consumed normally.
            cap = maximum + 123_456
            expiry = obs()["routerGrant"][1]
            dest, data = (
                (f.USDC, d.calldata("approve(address,uint256)", permit, cap))
                if layer == "erc20"
                else (
                    permit,
                    d.calldata("approve(address,address,uint160,uint48)", f.USDC, router, cap, expiry),
                )
            )
            safe.execute("setup." + layer, dest, data, 0)
            trial = holder("mixed." + layer)
            assert trial["after"]["erc20" if layer == "erc20" else "routerGrant"] == (
                123_456 if layer == "erc20" else [123_456, expiry, trial["before"]["routerGrant"][2]]
            )
            return trial

        def one_atom_too_tight():
            plan = holder_plan(n, who, hook, lens, True)
            legs = [(c["to"], c["data"]) for c in plan["innerCalls"]]
            index = next(i for i, (dest, _) in enumerate(legs) if dest.lower() == router.lower())
            assert legs[index][1] == swap(who, route["venue"], T, maximum, plan["deadline"])
            legs[index] = (router, swap(who, route["venue"], T, maximum - 1, plan["deadline"]))
            failure = auth("tight", legs, True)
            assert failure["called"][0]["error"] is None and failure["called"][-1]["error"]
            return failure

        approval_controls = {}
        if self.approval_controls:
            standing = sibling(
                lambda: auth("standing", purchase(who, hook, "standing", route, maximum, deadline), True)
            )
            refused = holder_plan(n, who, hook, lens, False)
            assert refused["status"] == "unavailable" and "allowance" in refused["reason"]

            approval_controls = dict(
                defaultPlan=refused, standing=standing, tight=sibling(one_atom_too_tight),
                mixed={layer: sibling(lambda: mixed(layer)) for layer in ("erc20", "permit2")},
            )
        fill = holder("holder")
        assert fill["after"]["tokens"] == [T, MORNING + RELEASE - day["premium"] + day["claim"] - maximum]
        assert not fill["after"]["right"] and fill["after"]["erc20"] == fill["after"]["routerGrant"][0] == 0
        assert fill["before"]["backing"] - fill["after"]["backing"] == day["claim"]
        return dict(
            address=who,
            owner=safe.owner,
            hook=hook,
            anchors=anchors,
            epoch=epoch,
            controls=controls,
            source=source,
            capSwaps=cap_swaps,
            poolKeys=self.keys,
            swapper=self.swapper,
            receipt=rc,
            core=core,
            writer=red,
            plain=plain_exit,
            bid=bid,
            release=released,
            deadline=deadline,
            fill=fill,
            **approval_controls,
            setups={k: record(n, k) for k in ("series.open", "writer.deposit", "plain.deposit")},
        )


def mine(case=None, *, writer_liquidity=None, approval_controls=True):
    qualified, raw, day, routes = selection() if case is None else case
    result = {"qualified": qualified, "date": day["date"]}
    with f.fork(day["bid"]["block"]) as n:
        for phase in ("bid", "late"):
            anchor = day[phase]
            if phase == "late":
                n.rpc(
                    "anvil_reset", {"forking": {"jsonRpcUrl": f.HISTORICAL_RPC, "blockNumber": anchor["block"]}}
                )
                n = f.LocalFork(n.path)
            study = Study(phase, day, "bidOnly", routes, result.get("bid"))
            study.reserve_bps = 10
            study.approval_controls = approval_controls
            result[phase] = f.run(
                n,
                dict(raw, closeBlock=anchor["block"]),
                True,
                study=study,
                fund_setup=study.seed,
                before_safe_bid=study.remember,
                safe_funding=MORNING,
                expected_fork_hash=anchor["hash"],
                background_ticks=(196000, 198000),
                writer_liquidity=writer_liquidity,
            )
            print("Captured", phase, flush=True)
    fee_rpc = runpy.run_path(str(R / "rangecall-fork/fees/fees.py"))["rpc"]
    marks = {}
    for label in ("bid", "late"):
        pin = day[label]
        header = f.archive("eth_getBlockByNumber", hex(pin["block"]), False)
        rates = fee_rpc(f.HISTORICAL_RPC, "eth_feeHistory", "0x1", hex(pin["block"]), [50])
        assert header["hash"] == pin["hash"] and int(rates["oldestBlock"], 16) == pin["block"]
        base = int(header["baseFeePerGas"], 16)
        assert base == int(rates["baseFeePerGas"][0], 16)
        marks[label] = dict(
            hash=header["hash"], block=pin["block"], base=base, p50Tip=int(rates["reward"][0][0], 16)
        )
    return dict(result, gasMarks=marks)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mine", type=Path, required=True)
    a = p.parse_args()
    if a.mine.exists():
        p.error("Choose a fresh output path")
    result = mine()
    with a.mine.open("xb") as out:
        out.write(gzip.compress(json.dumps(result, separators=(",", ":")).encode(), mtime=0))
