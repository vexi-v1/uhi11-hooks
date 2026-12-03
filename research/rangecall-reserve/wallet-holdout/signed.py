"""Rehearse only the registered screen's selected active exercise on two private historical forks."""

import argparse
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys
from fractions import Fraction

from terms import HERE, R, TARGET, days, marked_base, read

FORK = R / "rangecall-fork"
sys.path.insert(0, str(FORK / "v3"))
import replay as v3
from safe_batch import MULTI, PERMIT2, ROUTER
from safe_order_proof import recover_signed_call, topic
from safe_prepare import multisend, router_call

f, d = v3.f, v3.f.demo
WALLET, LATE_CASH = 25_000_000, 1_975_000_000
EX = "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)"
LENS = "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)"
BID = "bid(uint256,uint256,address)"
OCT = R / "v4-october/call/physical/receipts.json.gz"


def selected():
    from screen import analyze

    result = analyze(read(HERE / "quotes.json.gz"))
    choice = result["selected"]
    if not choice:
        raise ValueError("No date qualifies for the registered rehearsal")
    day = next(o for o in days() if o["date"] == choice["date"])
    if day["outcome"] != "exercise":
        raise ValueError("The existing signed exercise harness cannot reproduce the selected outcome")
    record = next(x for x in result["days"] if x["date"] == day["date"])
    assert record["allFit"] and record["funded"]
    return day, choice, record["routes"]


def swap(who, name, size, quote, deadline, exact_input=False):
    protocol, tier = name.split("-")
    if protocol == "v4":
        assert tier == "500"
        return router_call(
            f.key(10, d.ZERO), True, f.WETH, f.USDC, size, quote, deadline, exact_input=exact_input
        )
    assert protocol == "v3"
    token_in, token_out = (f.USDC, f.WETH) if exact_input else (f.WETH, f.USDC)
    path = token_in.lower() + f"{int(tier):06x}" + token_out[2:].lower()
    a, b = (quote, size) if exact_input else (size, quote)
    params = d.cast("abi-encode", "f(address,uint256,uint256,bytes,bool)", who, a, b, path, "true")
    return d.calldata(
        "execute(bytes,bytes[],uint256)", "0x00" if exact_input else "0x01", f"[{params}]", deadline
    )


def bundle(calls):
    if len(calls) == 1:
        return (*calls[0], 0)
    return MULTI, multisend([dict(to=target, data=code) for target, code in calls]), 1


def tx(node, label):
    result = node.receipts[label].copy()
    if "rawSigned" not in result:
        result["rawSigned"] = node.rpc("eth_getRawTransactionByHash", result["hash"])
        result["receipt"] = node.rpc("eth_getTransactionReceipt", result["hash"])
    return result


class SelectedStudy(v3.VenueStudy):
    def __init__(self, phase, day, pick, routes, morning=None):
        super().__init__(None, "original")
        self.phase, self.day, self.pick, self.routes, self.morning = phase, day, pick, routes, morning

    def compare(
        self, safe, hook, lens, plain, wallet, quote, close_twins, withdraw, writer, lp, anchors, epoch
    ):
        n, who = safe.n, safe.address
        day, pick = self.day, self.pick

        def state():
            return dict(
                tokens=wallet(who),
                right=safe.read(hook, "balanceOf(address,uint256)", who, 1)[0],
                nonce=safe.nonce(),
            )

        def grants():
            return [
                safe.read(f.USDC, "allowance(address,address)", who, spender)[0]
                for spender in (hook, PERMIT2)
            ] + [safe.read(PERMIT2, "allowance(address,address,address)", who, f.USDC, ROUTER)[0]]

        def signed(label, calls):
            before = state()
            target, code, op = bundle(calls)
            safe.execute(label, target, code, op)
            return dict(tx=tx(n, label), auth=safe.envelopes[label], before=before, after=state())

        def sibling(fn):
            snap, time = n.rpc("evm_snapshot"), n.timestamp
            root = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
            result = fn()
            assert n.rpc("evm_revert", snap)
            n.timestamp = time
            assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == root
            return result

        assert state() == dict(tokens=[0, WALLET], right=0, nonce=1)
        observed = safe.read(hook, "quote(uint256)", 1)[0]
        assert observed == day["ask"] and n.timestamp - epoch == day["bid"]["timestamp"] % 86400 - 1
        info = dict(
            address=who,
            owner=safe.owner,
            hook=hook,
            writer=writer,
            ordinaryLP=lp,
            anchors=anchors,
            epoch=epoch,
            ask=observed,
        )

        def bid():
            b = signed("bid", [(hook, d.calldata(BID, 1, observed, who))])
            assert b["after"]["tokens"] == [0, WALLET - day["premium"]] and b["after"]["right"] == 1
            return b

        def early(label):
            route = self.routes[label]
            records = {"bid": bid()} if label == pick else {}
            if route["earlySpot"]:
                deadline = n.timestamp + 120
                data = swap(who, route["earlyVenue"], route["earlyWETH"], route["earlySpot"], deadline, True)
                records["spot"] = signed("early", [(ROUTER, data)]) | {"deadline": deadline}
            assert state()["tokens"] == [route["earlyWETH"], route["retained"]]
            return records | {"end": state(), "grants": grants()}

        if self.phase == "bid":
            return info | {"routes": {k: sibling(lambda: early(k)) for k in (pick, "ordinary25")}}

        def late(label):
            route = self.routes[label]
            is_holder = label == pick
            entry = bid() if is_holder else None
            if route["earlySpot"]:
                # Reconstruct the first fork's exact balance and spent allowances without moving a closing venue.
                n.invoke(
                    "bridge.base", n.actors[0], f.WETH, "transfer(address,uint256)", who, route["earlyWETH"]
                )
                remaining = WALLET + LATE_CASH - route["earlySpot"]
                expiry = safe.read(PERMIT2, "allowance(address,address,address)", who, f.USDC, ROUTER)[1]
                safe.batch(
                    "bridge.spent",
                    [
                        (f.USDC, d.calldata("transfer(address,uint256)", n.actors[0], route["earlySpot"])),
                        (f.USDC, d.calldata("approve(address,uint256)", PERMIT2, remaining)),
                        (
                            PERMIT2,
                            d.calldata(
                                "approve(address,address,uint160,uint48)", f.USDC, ROUTER, remaining, expiry
                            ),
                        ),
                    ],
                )
            restored = state()
            if label in self.morning["routes"]:
                assert restored == self.morning["routes"][label]["end"]
                assert grants() == self.morning["routes"][label]["grants"]
            fund = "release." + label
            n.invoke(fund, n.actors[0], f.USDC, "transfer(address,uint256)", who, LATE_CASH)
            release = tx(n, fund)
            close_twins("mark")
            deadline = n.timestamp + 120
            q = route["base"]
            calls = []
            if is_holder:
                preview = d.words(n.call(who, lens, LENS, hook, 1, q, q, 0, "0x"))[:3]
                assert preview == [q, route["claim"], route["strike"]]
                calls.append((hook, d.calldata(EX, 1, q, q, route["claim"], route["strike"], "0x")))
            if route["closeSpotWETH"]:
                calls.append(
                    (
                        ROUTER,
                        swap(
                            who, route["closeVenue"], route["closeSpotWETH"], route["closeSpotUSDC"], deadline
                        ),
                    )
                )
            fill = signed("close", calls)
            assert fill["after"]["tokens"] == [TARGET, WALLET + LATE_CASH - route["tokenCost"]]
            assert not fill["after"]["right"]
            result = dict(entry=entry, restored=restored, release=release, close=fill, deadline=deadline)
            if is_holder:
                before = wallet(writer)
                n.invoke("writer", writer, hook, "redeem(uint256)", 1)
                result["writer"] = {"tx": tx(n, "writer"), "before": before, "after": wallet(writer)}
            return result

        # On October 13 the original captured ordinary wait fill and matched LP withdrawal already exist.
        reuse = day["date"] == "2026-10-13"
        labels = [pick, "ordinary25"] if reuse else [pick, "ordinary25", "wait"]
        branches = {k: sibling(lambda: late(k)) for k in labels}
        if reuse:
            control = {"source": "v4-october/call/physical/receipts.json.gz"}
        else:
            close_twins("plain.mark")
            before = wallet(lp)
            withdraw("plain.exit")
            control = {"before": before, "after": wallet(lp), "tx": tx(n, "plain.exit")}
        setups = {key: tx(n, key) for key in ("writer.deposit", "plain.deposit", "series.open")}
        return info | {"routes": branches, "ordinaryExit": control, "setups": setups}


def mine(day, choice, routes):
    lo, hi = day["ticks"]
    raw = dict(
        openingBlock=day["opening"]["block"],
        bidBlock=day["bid"]["block"],
        bidTimeUTC=day["bid"]["timestamp"] % 86400,
        far=lo,
        near=hi,
    )
    ticks = [lo, hi, *(day[k]["tick"] for k in ("opening", "bid", "late"))]
    tick_span = (min(ticks) // 1000 * 1000, (max(ticks) // 1000 + 1) * 1000)
    if day["date"] == "2026-10-13":
        tick_span = (197000, 199000)  # Preserve the existing wait and ordinary LP control's background.
    result = {"selected": choice}
    start = day["bid"]
    with f.fork(start["block"]) as n:
        for phase in ("bid", "late"):
            anchor = day[phase]
            if phase == "late":
                n.rpc(
                    "anvil_reset",
                    {"forking": {"jsonRpcUrl": f.HISTORICAL_RPC, "blockNumber": anchor["block"]}},
                )
                n = f.LocalFork(n.path)
            study = SelectedStudy(phase, day, choice["policy"], routes, result.get("bid"))
            result[phase] = f.run(
                n,
                raw | {"closeBlock": anchor["block"]},
                True,
                study=study,
                fund_setup=study.seed,
                safe_funding=WALLET,
                expected_fork_hash=anchor["hash"],
                background_ticks=tick_span,
            )
    marks = {}
    fee_rpc = runpy.run_path(str(FORK / "fees/fees.py"))["rpc"]
    for label, height in (
        ("open", raw["openingBlock"]),
        ("bid", raw["bidBlock"]),
        ("late", day["late"]["block"]),
        ("child", day["late"]["block"] + 1),
    ):
        header = f.archive("eth_getBlockByNumber", hex(height), False)
        rates = fee_rpc(f.HISTORICAL_RPC, "eth_feeHistory", "0x1", hex(height), [50])
        base = int(header["baseFeePerGas"], 16)
        assert int(rates["oldestBlock"], 16) == height and int(rates["baseFeePerGas"][0], 16) == base
        value = f.archive(
            "eth_call",
            {"to": f.STATE, "data": "0xc815641c" + f.HISTORICAL_POOL_ID[2:]},
            {"blockHash": header["hash"], "requireCanonical": True},
        )
        assert f.archive("eth_getBlockByNumber", hex(height), False)["hash"] == header["hash"]
        marks[label] = dict(
            block=height,
            hash=header["hash"],
            parentHash=header["parentHash"],
            sqrt=d.words(value)[0],
            base=base,
            p50Tip=int(rates["reward"][0][0], 16),
        )
    return result | {"gasMarks": marks}


def verify(sample, day, pick, routes):
    obs = runpy.run_path(str(FORK / "observed-order/signed.py"))
    moves = obs["moves"]
    m, e = sample["bid"], sample["late"]
    who, owner, hook = (m[k] for k in ("address", "owner", "hook"))
    assert all(m[k] == e[k] for k in ("address", "owner", "hook", "writer", "ordinaryLP"))
    for phase, part in (("bid", m), ("late", e)):
        for tag, pin in (("open", day["opening"]), ("bid", day["bid"]), ("close", day[phase])):
            anchor = part["anchors"][tag]
            assert all(anchor[k] == pin[k] for k in ("block", "hash", "timestamp"))
            assert anchor["slot0"][0] == pin["sqrt"]
        assert part["ask"] == day["ask"]

    def receipt(item):
        out = f.verify_envelope(item)
        r = item["receipt"]
        assert (
            r["status"] == "0x1"
            and r["transactionHash"] == item["hash"]
            and r["blockHash"] == item["blockHash"]
        )
        assert item["gasUsed"] == int(r["gasUsed"], 16) and r["from"].lower() == out["signer"].lower()
        return out

    def flow(item, account):
        return [moves(item, token, account) for token in (f.WETH, f.USDC)]

    gross = {}
    with d.fresh_node() as local:

        def signed(row, calls):
            tx = row["tx"]
            raw = receipt(tx)
            assert raw["signer"].lower() == owner.lower() and raw["to"].lower() == who.lower()
            to, data, op = bundle(calls)
            recover_signed_call(local, who, owner, row["auth"], to, data, op, raw["input"])
            assert row["auth"]["nonce"] == row["before"]["nonce"] == row["after"]["nonce"] - 1
            assert flow(tx, who) == [b - a for a, b in zip(row["before"]["tokens"], row["after"]["tokens"])]

        def check_bid(row, epoch):
            signed(row, [(hook, d.calldata(BID, 1, day["ask"], who))])
            assert row["tx"]["timestamp"] == epoch + day["bid"]["timestamp"] % 86400
            assert row["before"] == {"tokens": [0, WALLET], "nonce": 1, "right": 0}
            assert row["after"] == {"tokens": [0, WALLET - day["premium"]], "nonce": 2, "right": 1}

        for label, row in m["routes"].items():
            route = routes[label]
            if label == pick:
                check_bid(row["bid"], m["epoch"])
            if route["earlySpot"]:
                spot = row["spot"]
                code = swap(
                    who, route["earlyVenue"], route["earlyWETH"], route["earlySpot"], spot["deadline"], True
                )
                signed(spot, [(ROUTER, code)])
                assert spot["after"] == row["end"] and flow(spot["tx"], who) == [
                    route["earlyWETH"],
                    -route["earlySpot"],
                ]
            assert row["end"]["tokens"] == [route["earlyWETH"], route["retained"]]
            assert row["grants"] == [
                WALLET + LATE_CASH - (day["premium"] if label == pick else 0),
                *([WALLET + LATE_CASH - route["earlySpot"]] * 2),
            ]

        for label, row in e["routes"].items():
            route = routes[label]
            is_holder = label == pick
            if is_holder:
                check_bid(row["entry"], e["epoch"])
            if label in m["routes"]:
                assert row["restored"] == m["routes"][label]["end"]
            release = row["release"]
            raw = receipt(release)
            assert raw["to"].lower() == f.USDC.lower() and flow(release, who) == [0, LATE_CASH]
            assert raw["input"] == d.calldata("transfer(address,uint256)", who, LATE_CASH)
            close = row["close"]
            assert close["tx"]["timestamp"] == e["epoch"] + day["late"]["timestamp"] % 86400
            assert close["before"] == {
                **row["restored"],
                "tokens": [route["earlyWETH"], route["retained"] + LATE_CASH],
            }
            assert close["before"]["right"] == int(is_holder) and close["after"]["right"] == 0
            qty = route["base"]
            calls = []
            if is_holder:
                calls.append((hook, d.calldata(EX, 1, qty, qty, route["claim"], route["strike"], "0x")))
                (log,) = [
                    log
                    for log in close["tx"]["receipt"]["logs"]
                    if log["address"].lower() == hook.lower()
                    and log["topics"]
                    == [
                        d.cast("keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)"),
                        topic(1),
                        topic(who),
                    ]
                ]
                assert d.words(log["data"]) == [qty, route["strike"], route["claim"], day["close"]["sqrt"]]
            if route["closeSpotWETH"]:
                calls.append(
                    (
                        ROUTER,
                        swap(
                            who,
                            route["closeVenue"],
                            route["closeSpotWETH"],
                            route["closeSpotUSDC"],
                            row["deadline"],
                        ),
                    )
                )
            signed(close, calls)
            assert close["after"]["tokens"] == [TARGET, WALLET + LATE_CASH - route["tokenCost"]]
            gross[label] = WALLET + LATE_CASH - close["after"]["tokens"][1]

    if "source" in e["ordinaryExit"]:
        assert day["date"] == "2026-10-13" and e["ordinaryExit"]["source"] == str(OCT.relative_to(R))
        previous = read(OCT)
        subprocess.run(
            [sys.executable, "-B", str(OCT.with_name("replay.py")), "--verify", str(OCT)],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        assert previous["historical"]["close"]["hash"] == day["late"]["hash"]
        assert previous["spot"]["after"]["wallet"] == [
            TARGET,
            WALLET + LATE_CASH - routes["wait"]["tokenCost"],
        ]
        gross["wait"] = routes["wait"]["tokenCost"]
        wait_gas = previous["spot"]["signed"]["gasUsed"]
        ordinary = previous["ordinaryExit"]
        host, item = previous["ordinary"], ordinary["signed"]
    else:
        ordinary, host = e["ordinaryExit"], e["ordinaryLP"]
        item = ordinary["tx"]
        wait_gas = e["routes"]["wait"]["close"]["tx"]["gasUsed"]
    assert receipt(item)["signer"].lower() == host.lower()
    plain = [b - a for a, b in zip(ordinary["before"], ordinary["after"])]
    assert flow(item, host) == plain
    writer = e["routes"][pick]["writer"]
    raw = receipt(writer["tx"])
    assert raw["signer"].lower() == e["writer"].lower() and raw["to"].lower() == hook.lower()
    assert raw["input"] == d.calldata("redeem(uint256)", 1)
    earned = [b - a for a, b in zip(writer["before"], writer["after"])]
    assert flow(writer["tx"], e["writer"]) == earned
    difference = [b - a for a, b in zip(plain, earned)]
    h = routes[pick]
    assert difference == [-h["base"], day["premium"] + h["strike"] - day["claim"]]
    assert h["writer"] == difference[1] - marked_base(day, -difference[0])
    marks = sample["gasMarks"]
    for which, anchor in (("open", day["opening"]), ("bid", day["bid"]), ("late", day["late"])):
        assert all(marks[which][k] == anchor[k] for k in ("block", "hash", "sqrt"))
    assert (
        marks["child"]["parentHash"] == day["late"]["hash"]
        and marks["child"]["block"] == day["late"]["block"] + 1
    )

    def gas_cost(units, phase):
        g = marks[phase]
        return Fraction(units * (g["base"] + g["p50Tip"]) * 2**192, g["sqrt"] ** 2)

    gas = {"wait": gas_cost(wait_gas, "late")}
    for policy in (pick, "ordinary25"):
        first = sum(x["tx"]["gasUsed"] for key, x in m["routes"][policy].items() if key in ("bid", "spot"))
        gas[policy] = gas_cost(first, "bid") + gas_cost(e["routes"][policy]["close"]["tx"]["gasUsed"], "late")
    setups = e["setups"]
    for label, host in (("writer.deposit", e["writer"]), ("plain.deposit", e["ordinaryLP"])):
        assert receipt(setups[label])["signer"].lower() == host.lower()
    receipt(setups["series.open"])
    gas["incrementalWriter"] = gas_cost(
        setups["writer.deposit"]["gasUsed"] - setups["plain.deposit"]["gasUsed"], "open"
    ) + gas_cost(writer["tx"]["gasUsed"] - item["gasUsed"], "child")
    gas["curator"] = gas_cost(setups["series.open"]["gasUsed"], "open")
    return {
        "date": day["date"],
        "policy": pick,
        "walletCostUSDC6": gross,
        "writerMinusPlainTokens": difference,
        "datedGasUSDC": {k: f"{float(v / 10**6):.9f}" for k, v in gas.items()},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mine", type=Path)
    parser.add_argument("--verify", type=Path, default=HERE / "signed.json.gz")
    args = parser.parse_args()
    day, choice, routes = selected()
    if args.mine and args.mine.exists():
        parser.error("Choose a fresh receipt path")
    sample = mine(day, choice, routes) if args.mine else read(args.verify)
    assert sample["selected"] == choice
    print(json.dumps(verify(sample, day, choice["policy"], routes), indent=2))
    if args.mine:
        with args.mine.open("xb") as output:
            output.write(gzip.compress(json.dumps(sample, separators=(",", ":")).encode(), mtime=0))
