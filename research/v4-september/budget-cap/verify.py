"""Verify the September cap purchase, ordinary funding controls and Safe signatures offline."""

import argparse
from pathlib import Path
import runpy

from settle import (
    MORNING,
    RELEASE,
    R,
    SEP,
    T,
    bundle,
    cap,
    d,
    event,
    f,
    old,
    permit,
    purchase,
    read,
    router,
    selection,
    swap,
    topic,
)

moves = runpy.run_path(str(R / "rangecall-fork/observed-order/signed.py"))["moves"]


def delta(after, before):
    return [a - b for a, b in zip(after, before)]


def envelope(tx, ok=True):
    raw = f.verify_envelope(tx)
    receipt = tx["receipt"]
    assert tx["hash"] == receipt["transactionHash"] and receipt["blockHash"] == tx["blockHash"]
    assert int(receipt["blockNumber"], 16) == tx["block"] and int(receipt["gasUsed"], 16) == tx["gasUsed"]
    assert int(receipt["status"], 16) == tx["status"] == ok
    assert int(raw["gasPrice"], 16) == int(receipt["effectiveGasPrice"], 16) == f.GAS_PRICE
    assert raw["to"].lower() == receipt["to"].lower() and raw["signer"].lower() == receipt["from"].lower()
    if not ok:
        assert receipt["logs"] == []
    return raw


def verify(sample, study_inputs=None, *, approval_controls=True):
    qualified, _, day, routes = selection() if study_inputs is None else study_inputs
    assert sample["qualified"] == qualified and sample["date"] == day["date"] and day["date"] in qualified
    if study_inputs is None:
        assert day["date"] == qualified[0]
    morning, end = sample["bid"], sample["late"]
    who, owner, hook = (morning[k] for k in ("address", "owner", "hook"))
    assert all(morning[k] == end[k] for k in ("address", "owner", "hook"))
    for phase, part in (("bid", morning), ("late", end)):
        for k, pin in (("open", day["opening"]), ("bid", day["bid"]), ("close", day[phase])):
            point = part["anchors"][k]
            assert all(pin[field] == point[field] for field in ("hash", "block", "timestamp"))
            assert pin["sqrt"] == point["slot0"][0]
        assert sample["gasMarks"][phase]["hash"] == day[phase]["hash"]

    quotes = [row for row in read(SEP / "quotes.json.gz") if row["date"] == day["date"]]
    assert [row["hash"] for row in quotes] == [day[phase]["hash"] for phase in ("bid", "late")]
    morning_market = quotes[0]["orders"][str(MORNING)]["venues"]
    ordinary = routes["ordinary25"]
    assert max(morning_market.values()) == morning_market[ordinary["earlyVenue"]] == ordinary["earlyWETH"]
    for route in routes.values():
        close_market = quotes[1]["orders"][str(route["qty"])]["venues"]
        assert min(close_market.values()) == close_market[route["venue"]] == route["cost"]
    full_market = quotes[1]["orders"][str(T)]["venues"]
    assert {
        f"{v['protocol']}-{v['fee']}": int(v["inputRaw"]) for v in end["fill"]["plan"]["spotCandidates"]
    } == full_market

    def flows(item, holder):
        return [moves(item, token, holder) for token in (f.WETH, f.USDC)]

    def funding(item):
        raw = envelope(item)
        assert raw["to"].lower() == f.USDC.lower() and raw["input"] == d.calldata(
            "transfer(address,uint256)", who, RELEASE
        )
        assert flows(item, who) == [0, RELEASE] and flows(item, raw["signer"]) == [0, -RELEASE]

    with d.fresh_node() as evm:

        def sign(row, calls, ok=True):
            tx, prior, post = row["tx"], row["before"], row["after"]
            raw = envelope(tx, ok)
            assert raw["to"].lower() == who.lower() and raw["signer"].lower() == owner.lower()
            dest, code, op = bundle(calls)
            old["recover_signed_call"](evm, who, owner, row["auth"], dest, code, op, raw["input"])
            assert row["auth"]["nonce"] == prior["nonce"] == post["nonce"] - int(ok)
            assert flows(tx, who) == delta(post["tokens"], prior["tokens"])
            if "native" in prior:
                assert prior["native"] - post["native"] == tx["gasUsed"] * f.GAS_PRICE
            if not ok:
                assert all(prior[k] == post[k] for k in prior if k != "native")

        def bid(row, epoch):
            sign(row, [(hook, d.calldata(old["BID"], 1, day["ask"], who))])
            assert row["before"]["tokens"] == [0, MORNING] and row["after"]["tokens"] == [
                0,
                MORNING - day["premium"],
            ]
            assert [row["before"]["right"], row["after"]["right"]] == [0, 1]
            assert row["tx"]["timestamp"] == epoch + day["bid"]["timestamp"] % 86400

        bid(morning["routes"]["bidOnly"]["bid"], morning["epoch"])
        bid(end["bid"], end["epoch"])
        early = morning["routes"]["ordinary25"]["spot"]
        route = routes["ordinary25"]
        sign(
            early,
            [(router, swap(who, route["earlyVenue"], route["earlyWETH"], MORNING, early["deadline"], True))],
        )
        assert early["before"]["tokens"] == [0, MORNING] and early["after"]["tokens"] == [route["earlyWETH"], 0]
        assert early["after"]["right"] == 0

        for label, case in end["controls"].items():
            funding(case["release"])
            route = routes[label]
            maximum = case["maximum"]
            failed = case["trade"]
            assert maximum == RELEASE + route["retained"] < route["cost"] and failed["before"]["tokens"] == [
                route["earlyWETH"],
                maximum,
            ]
            assert failed["before"]["right"] == 0 and failed["called"][-1]["error"]
            assert failed["called"][-1]["output"] == d.calldata("V3TooMuchRequested()")
            sign(failed, purchase(who, hook, label, route, maximum, case["deadline"]), False)

        funding(end["release"])
        route = routes["bidOnly"]
        maximum = route["cost"]
        cash = day["claim"]
        if approval_controls:
            standing = end["standing"]
            assert "allowance" in end["defaultPlan"]["reason"] and end["defaultPlan"]["status"] == "unavailable"
            sign(standing, purchase(who, hook, "standing", route, maximum, end["deadline"]), False)
            assert standing["called"][0]["output"] == "0x" + f"{cash:064x}" and standing["called"][-1]["error"]

            assert standing["called"][-1]["output"] == d.calldata(
                "InsufficientAllowance(uint256)", MORNING + RELEASE
            )

        mixed = end["mixed"] if approval_controls else {}
        if approval_controls:
            assert set(mixed) == {"erc20","permit2"}
        for layer, row in [("both", end["fill"]), *mixed.items()]:
            plan = row["plan"]
            assert (
                plan["status"] == "prepared"
                and plan["simulation"]["status"] == "succeeded"
                and plan["route"] == "cashPlusSpot"
            )
            assert (
                plan["safeTransactionHash"] == row["auth"]["innerHash"]
                and plan["block"]["hash"] == row["tx"]["parentHash"]
            )
            assert plan["chainId"] == 31337 and int(plan["safeNonce"]) == row["before"]["nonce"]
            deadline = plan["deadline"]
            expected = [(hook, d.calldata("claim(uint256)", 1))]
            cleanup = []
            if layer != "erc20":
                clear = (f.USDC, d.calldata("approve(address,uint256)", permit, 0))
                expected.extend([clear, (f.USDC, d.calldata("approve(address,uint256)", permit, maximum))])
                cleanup.append(clear)
            if layer != "permit2":
                approve = "approve(address,address,uint160,uint48)"
                expected.append((permit, d.calldata(approve, f.USDC, router, maximum, deadline)))
                cleanup.append((permit, d.calldata(approve, f.USDC, router, 0, deadline)))
            spot = (router, swap(who, route["venue"], T, maximum, deadline))
            expected.append(spot)
            expected.extend(cleanup)
            assert [(x["to"].lower(), x["data"]) for x in plan["innerCalls"]] == [
                (to.lower(), code) for to, code in expected
            ]
            sign(row, expected)
            auth = plan["authorizations"]["scopedSpotApproval"]
            implementation = "0x43506849d7c04f9138d1a2050bbf3a0c054402dd" if layer != "erc20" else None
            assert auth.get("erc20ApprovalImplementation") == implementation
            assert (auth["erc20Replaced"], auth["permit2Replaced"]) == (layer != "erc20", layer != "permit2")
            before, after = row["before"], row["after"]
            assert before["erc20"] == (maximum + 123456 if layer == "erc20" else MORNING + RELEASE)
            assert before["routerGrant"][0] == (maximum + 123456 if layer == "permit2" else MORNING + RELEASE)
            assert after["erc20"] == (123456 if layer == "erc20" else 0)
            assert after["routerGrant"] == [
                123456 if layer == "permit2" else 0,
                before["routerGrant"][1] if layer == "permit2" else deadline,
                before["routerGrant"][2],
            ]
            assert before["tokens"] == [0, MORNING + RELEASE - day["premium"]] and after["tokens"] == [
                T,
                before["tokens"][1] + cash - maximum,
            ]
            assert before["tokens"][1] < maximum and before["backing"] == cash and after["backing"] == 0
            assert before["right"] == 1 and after["right"] == 0
            assert event(row["tx"], hook, "ClaimPaid(uint256,address,uint256)", 1, who) == [cash]
            pool = plan["ordinaryPool"]["pool"]
            assert flows(row["tx"], pool) == [-T, maximum] and flows(row["tx"], f.MANAGER) == [0, -cash]
            if layer == "both" and approval_controls:
                assert row["before"] == standing["before"] == end["tight"]["before"]
                assert (
                    row["tx"]["parentHash"] == end["tight"]["tx"]["parentHash"] == standing["tx"]["parentHash"]
                )
                expected[expected.index(spot)] = (router, swap(who, route["venue"], T, maximum - 1, deadline))
                sign(end["tight"], expected, False)
                assert end["tight"]["called"][-1]["output"] == d.calldata("V3TooMuchRequested()")
                assert (
                    end["tight"]["called"][0]["output"] == "0x" + f"{cash:064x}"
                    and end["tight"]["called"][-1]["error"]
                )
            if layer == "both":
                assert row["tx"]["timestamp"] == end["epoch"] + day["late"]["timestamp"] % 86400

    hit = day["cap"]
    public = end["source"]
    assert (
        public["blockHash"] == hit["hash"]
        and int(public["logIndex"], 16) == hit["logIndex"]
        and public["transactionHash"] == hit["transactionHash"]
    )
    assert public["address"].lower() == f.MANAGER and public["topics"][:2] == [
        d.cast("keccak", cap["SWAP"]),
        f.HISTORICAL_POOL_ID,
    ]
    assert d.words(public["data"])[2:5:2] == [hit["sqrt"], hit["tick"]]
    deposits = end["setups"]
    issued = deposits["series.open"]
    envelope(issued)
    info = event(
        issued,
        hook,
        "SeriesOpened(uint256,address,int24,int24,uint40,uint40,uint40,uint16,uint128)",
        1,
        issued["signer"],
    )
    assert (
        info[:2] == day["ticks"]
        and info[5] == 10
        and info[2:5] == [end["epoch"] + t for t in (3600, 7200, 86400)]
    )
    rc = end["receipt"]
    lo, hi = map(f.sqrt_even_tick, day["ticks"])
    deposit = (day["liquidity"] * (hi - lo) + d.Q96 - 1) // d.Q96
    assert rc[6] == day["liquidity"] * (hi - lo) // d.Q96
    for key in ("writer.deposit", "plain.deposit"):
        tx = deposits[key]
        envelope(tx)
        assert flows(tx, tx["signer"]) == [-deposit, 0]
    assert event(
        deposits["writer.deposit"],
        hook,
        "Deposited(uint256,address,uint128,uint256)",
        1,
        end["writer"]["owner"],
    ) == [day["liquidity"], deposit]
    private = []
    for tx, key in zip(end["capSwaps"], end["poolKeys"]):
        raw = envelope(tx)
        assert raw["to"].lower() == end["swapper"].lower()
        private.append(event(tx, f.MANAGER, cap["SWAP"], f.pool_id(key), end["swapper"]))
    assert private[0] == private[1] and private[0][2] == hit["sqrt"]
    assert end["capSwaps"][0]["timestamp"] == end["epoch"] + hit["timestamp"] % 86400
    assert event(end["capSwaps"][0], hook, cap["CAP"], 1) == [cash, hit["sqrt"]] and end["core"] == 0
    assert rc[5] == day["liquidity"] and rc[9:11] == [cash, 0] and rc[13] == 0 and rc[17] == hit["sqrt"]
    payouts = []
    for name in ("writer", "plain"):
        result = end[name]
        raw = envelope(result["tx"])
        assert raw["signer"].lower() == result["owner"].lower()
        payout = delta(result["after"], result["before"])
        assert payout == flows(result["tx"], result["owner"])
        payouts.append(payout)
    assert delta(*payouts) == [0, day["premium"] - cash]
    if study_inputs is None:
        print(f"{sample['date']} first of {len(qualified)}/28. Verified private receipts, approvals, rollback, matching writer and ordinary positions.")
    else:
        print(f"{sample['date']} verified signed holder, ordinary funding controls and matched LP receipts.")



if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("capture", type=Path, nargs="?", default=Path(__file__).with_name("receipts.json.gz"))
    verify(read(ap.parse_args().capture))
