"""Measure a first-use EOA and Safe holder claiming the November 12 cash right on private forks.

The official PoolManager hosts equally funded pools. Both unwind the writer lot at the first cap
observation; the market then returns to its published order-parent price. No CoW order is modified.
"""

import argparse
import gzip
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v3"))
import replay as v3
from safe_order_proof import recover_signed_call, topic

f, d = v3.f, v3.f.demo
PARENT = 26_399_411
PARENT_HASH = "0x2a73d87e22f31ec8b4b865c00b8acaab1e9aa55ab4b59ec8f382f3f1ab6ece68"
BID_LIMIT = 10 * 10**6
SWAP = "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)"
CAP = "KnockedOut(uint256,uint256,uint160)"
BID = "bid(uint256,uint256,address)"
TRANSFER = "Transfer(address,address,uint256)"
SOURCE = f.ROOT / "research/call-demand/cow-buyers/bid-window/results.json.gz"


def read_reference():
    census = json.loads(gzip.decompress(SOURCE.read_bytes()))
    (r,) = [x for x in census["candidates"] if x["date"] == "2026-11-12" and x["registrationBeforeOrAtBid"]]
    assert r["block"] == PARENT + 1 and r["bought"] == 750_355_990_181_121_759
    old = json.loads((HERE.parent / "cap-order/historical.json").read_text())
    cap = old["source"]["cap"]
    term = next(
        i["call"]["119"]
        for i in json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())["daily"]
        if i["call"]["119"]["date"] == r["date"]
    )
    assert term["far"] == 199350 and term["near"] == 199840 and term["closeBlock"] == cap["block"] < PARENT
    return r, cap, term


def record(n, label):
    item = n.receipts[label]
    tx = item["hash"]
    if "receipt" not in item:
        item["receipt"] = n.rpc("eth_getTransactionReceipt", tx)
        item["rawSigned"] = n.rpc("eth_getRawTransactionByHash", tx)
    f.verify_envelope(item)
    return item


def event(item, address, sig, *indexed):
    (entry,) = [
        log
        for log in item["receipt"]["logs"]
        if log["address"].lower() == address.lower()
        and log["topics"] == [d.cast("keccak", sig), *map(topic, indexed)]
    ]
    return d.words(entry["data"])


def delta(after, before):
    return [a - b for a, b in zip(after, before)]


class Study(v3.VenueStudy):
    def __init__(self, cap, reference):
        super().__init__(None, "original")
        self.cap = cap
        self.reference = reference

    def measure_spot_approval(self, safe, _expiry):
        # The hook already initialized its pool on the canonical manager in the deployment receipt.
        n = safe.n
        dep = n.rpc("eth_getTransactionReceipt", n.receipts["deploy.RangeCallHook"]["hash"])
        (init,) = [
            l
            for l in dep["logs"]
            if l["address"].lower() == f.MANAGER
            and l["topics"][0]
            == d.cast("keccak", "Initialize(bytes32,address,address,uint24,int24,address,uint160,int24)")
        ]
        self.hook = f"0x{d.words(init['data'])[2]:040x}"
        who = safe.owner
        admin = n.actors[0]
        n.invoke("fund.native", admin, f.USDC, "transfer(address,uint256)", who, BID_LIMIT)
        assert safe.read(f.USDC, "allowance(address,address)", who, self.hook) == [0]
        n.invoke("native.approve", who, f.USDC, "approve(address,uint256)", self.hook, BID_LIMIT)
        self.approval = record(n, "native.approve")

    def remember(self, safe, hook, managed, plain, swaps, *unused):
        assert hook.lower() == self.hook
        self.keys = [managed, plain]
        self.swaps = swaps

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
        ordinary,
        anchors,
        epoch,
    ):
        n = safe.n
        admin = n.actors[0]
        lo, hi = 199350, 199840
        head = lambda: n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
        read = safe.read

        def slot(index):
            return read(f.STATE, "getSlot0(bytes32)", f.pool_id(self.keys[index]))

        def right(who):
            return read(hook, "balanceOf(address,uint256)", who, 1)[0]

        def receipt():
            return read(hook, "receipt(uint256)", 1)

        def core_liquidity():
            return read(
                f.STATE,
                "getPositionInfo(bytes32,address,int24,int24,bytes32)",
                f.pool_id(self.keys[0]),
                hook,
                lo,
                hi,
                topic(1),
            )[0]

        def backing():
            return [wallet(hook)[1], read(f.MANAGER, "balanceOf(address,uint256)", hook, int(f.USDC, 16))[0]]

        def move(label, start, end, utc_second):
            n.timestamp = epoch + utc_second - 1
            down = end < start
            maximum = 100_000 * 10**6 if down else 100 * 10**18
            results = []
            for name, key in zip(("range", "plain"), self.keys):
                tag = label + "." + name
                n.invoke(
                    tag,
                    admin,
                    self.swaps,
                    d.SWAP,
                    key,
                    f"({str(down).lower()},{-maximum},{end})",
                    "(false,false)",
                    "0x",
                )
                item = record(n, tag)
                changes = event(item, f.MANAGER, SWAP, f.pool_id(key), self.swaps)
                assert changes[2] == end
                results.append((item, changes))
            assert results[0][1] == results[1][1] and slot(0)[:2] == slot(1)[:2]
            return [r[0] for r in results]

        deposits = {k: record(n, k) for k in ("series.open", "writer.deposit", "plain.deposit")}
        fork_root = head()
        stamp = n.timestamp
        routes = {}
        order_time = self.reference["timestamp"]

        def send(route, who, label, sig, *args):
            label = route + "." + label
            data = d.calldata(sig, *args)
            if route == "eoa":
                n.mine(label, who, hook, data)
            else:
                safe.execute(label, hook, data)
            item = record(n, label)
            return {"signed": item, **({"auth": safe.envelopes[label]} if route == "safe" else {})}

        for route in ("eoa", "safe"):
            snap = n.rpc("evm_snapshot")
            who = safe.owner if route == "eoa" else safe.address
            assert (
                who.lower() != self.reference["owner"] and right(who) == 0 and wallet(who) == [0, BID_LIMIT]
            )

            before = wallet(who)
            bid = send(route, who, "bid", BID, 1, BID_LIMIT, who)
            post_bid = wallet(who)
            premium = before[1] - post_bid[1]
            assert premium == 4_364_196 and right(who) == 1
            cap_path = move(
                route + ".cap", anchors["bid"]["slot0"][0], self.cap["sqrt"], self.cap["timestamp"] % 86400
            )
            hit = receipt()
            cash = event(cap_path[0], hook, CAP, 1)
            assert (
                cash == [51_995_775, self.cap["sqrt"]]
                and core_liquidity() == 0
                and hit[9:11] == [cash[0], 0]
                and read(hook, "phase(uint256)", 1) == [7]
            )
            assert hit[13] == 0 and hit[17] == self.cap["sqrt"]
            wr_before = wallet(writer)
            n.invoke(route + ".redeem", writer, hook, "redeem(uint256)", 1)
            wr_after = wallet(writer)
            lp_before = wallet(ordinary)
            withdraw_plain(route + ".ordinary")
            lp_after = wallet(ordinary)
            writer_out = delta(wr_after, wr_before)
            lp_out = delta(lp_after, lp_before)
            assert writer_out[0] == lp_out[0] == 0 and writer_out[1] - lp_out[1] == premium - cash[0]
            assert slot(0)[0] == slot(1)[0] == self.cap["sqrt"]
            rebound = move(
                route + ".rebound",
                self.cap["sqrt"],
                anchors["close"]["slot0"][0],
                anchors["close"]["timestamp"] % 86400,
            )
            at_order = receipt()
            assert slot(0)[1] == slot(1)[1] == anchors["close"]["slot0"][1] > hi
            assert (
                core_liquidity() == at_order[13] == 0
                and right(who) == 1
                and at_order[9:11] == [cash[0], 0]
                and read(hook, "quote(uint256)", 1)[:4] == [0, 0, 0, 0]
            )
            order_core = core_liquidity()
            before_backing = backing()
            n.timestamp = epoch + order_time % 86400 - 1
            claim = send(route, who, "claim", "claim(uint256)", 1)
            after = wallet(who)
            claimed = receipt()
            assert delta(after, post_bid) == [0, cash[0]] and right(who) == 0 and claimed[10] == 1
            after_backing = backing()
            assert sum(before_backing) - sum(after_backing) == cash[0]
            routes[route] = {
                "orderCoreLiquidity": order_core,
                "beforeClaimBacking": before_backing,
                "afterClaimBacking": after_backing,
                "holder": who,
                "before": before,
                "afterBid": post_bid,
                "afterClaim": after,
                "bid": bid,
                "claim": claim,
                "atCap": hit,
                "atOrder": at_order,
                "afterClaimReceipt": claimed,
                "premium": premium,
                "cash": cash[0],
                "writer": {
                    "owner": writer,
                    "before": wr_before,
                    "after": wr_after,
                    "proceeds": writer_out,
                    "signed": record(n, route + ".redeem"),
                },
                "ordinary": {
                    "owner": ordinary,
                    "before": lp_before,
                    "after": lp_after,
                    "proceeds": lp_out,
                    "signed": record(n, route + ".ordinary"),
                },
                "capPath": cap_path,
                "rebound": rebound,
            }
            assert n.rpc("evm_revert", snap)
            n.timestamp = stamp
            assert head() == fork_root
        return {
            "historical": anchors,
            "capObservation": self.cap,
            "fill": {
                k: self.reference[k]
                for k in ("uid", "owner", "tx", "block", "blockHash", "timestamp", "sold", "bought")
            },
            "localEpoch": epoch,
            "preBid": fork_root,
            "hook": hook,
            "poolKeys": self.keys,
            "swaps": self.swaps,
            "safe": safe.address,
            "owner": safe.owner,
            "nativeApproval": self.approval,
            "deposits": deposits,
            "routes": routes,
        }


def live():
    r, cap, term = read_reference()
    h = f.archive("eth_getBlockByNumber", hex(PARENT + 1), False)
    assert (
        h["parentHash"] == PARENT_HASH
        and h["hash"] == r["blockHash"]
        and int(h["timestamp"], 16) == r["timestamp"]
    )
    with f.fork(PARENT) as n:
        assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == PARENT_HASH
        observed = n.rpc("eth_getTransactionReceipt", cap["swap"])
        (cross,) = [log for log in observed["logs"] if int(log["logIndex"], 16) == cap["logIndex"]]
        assert (
            cross["topics"][:2] == [d.cast("keccak", SWAP), f.HISTORICAL_POOL_ID]
            and cross["address"].lower() == f.MANAGER
            and cross["blockHash"] == cap["hash"]
        )
        assert (
            d.words(cross["data"])[2] == cap["sqrt"]
            and d.words(cross["data"])[4] == cap["tick"] < term["far"]
        )
        study = Study(cap, r)
        return f.run(
            n,
            {**term, "closeBlock": PARENT},
            True,
            study=study,
            before_safe_bid=study.remember,
            fund_setup=study.seed,
            safe_funding=BID_LIMIT,
            expected_fork_hash=PARENT_HASH,
        )


def gas_summary(s):
    eoa = s["routes"]["eoa"]
    safe = s["routes"]["safe"]
    return {
        "eoaApprove": s["nativeApproval"]["gasUsed"],
        "eoaBid": eoa["bid"]["signed"]["gasUsed"],
        "eoaClaim": eoa["claim"]["signed"]["gasUsed"],
        "eoaFirstUseTotal": sum(
            x["gasUsed"] for x in (s["nativeApproval"], eoa["bid"]["signed"], eoa["claim"]["signed"])
        ),
        "safeStandingBid": safe["bid"]["signed"]["gasUsed"],
        "safeStandingClaim": safe["claim"]["signed"]["gasUsed"],
        "writerUSDC6": eoa["writer"]["proceeds"][1],
        "ordinaryUSDC6": eoa["ordinary"]["proceeds"][1],
        "feesUSDC6": eoa["atCap"][16],
    }


def verify(s):
    observed, cap, term = read_reference()
    assert (
        s["gasAndWriter"] == gas_summary(s)
        and s["capObservation"] == cap
        and s["fill"] == {k: observed[k] for k in s["fill"]}
    )
    anchors = s["historical"]
    assert anchors["close"]["block"] == PARENT and anchors["close"]["hash"] == PARENT_HASH
    assert anchors["bid"]["block"] == term["bidBlock"] and anchors["open"]["block"] == term["openingBlock"]
    assert (
        cap["timestamp"] < anchors["close"]["timestamp"] < s["fill"]["timestamp"] and s["fill"]["bought"] > 0
    )
    owner = s["owner"].lower()
    safe = s["safe"].lower()
    hook = s["hook"].lower()
    ids = [f.pool_id(key) for key in s["poolKeys"]]

    def authenticated(item):
        tx = f.verify_envelope(item)
        r = item["receipt"]
        assert (
            r["transactionHash"] == item["hash"]
            and r["blockHash"] == item["blockHash"]
            and item["status"] == int(r["status"], 16) == 1
        )
        assert (
            int(r["gasUsed"], 16) == item["gasUsed"]
            and item["gasUsed"] > 0
            and int(tx["gasPrice"], 16) == int(r["effectiveGasPrice"], 16) == f.GAS_PRICE
        )
        assert (
            r["to"].lower() == tx["to"].lower()
            and r["from"].lower() == tx["signer"].lower()
            and int(tx["value"], 16) == 0
        )
        return tx

    def net(item, addr, token):
        return sum(
            int(l["data"], 16) * ((l["topics"][2] == topic(addr)) - (l["topics"][1] == topic(addr)))
            for l in item["receipt"]["logs"]
            if l["address"].lower() == token.lower()
            and len(l["topics"]) == 3
            and l["topics"][0] == d.cast("keccak", TRANSFER)
        )

    ap = s["nativeApproval"]
    tx = authenticated(ap)
    assert tx["to"].lower() == f.USDC.lower() and tx["signer"].lower() == owner
    assert tx["input"] == d.calldata("approve(address,uint256)", hook, BID_LIMIT)
    assert event(ap, f.USDC, "Approval(address,address,uint256)", owner, hook) == [BID_LIMIT]
    deposits = s["deposits"]
    issued = deposits["series.open"]
    authenticated(issued)
    vals = event(
        issued,
        hook,
        "SeriesOpened(uint256,address,int24,int24,uint40,uint40,uint40,uint16,uint128)",
        1,
        issued["signer"],
    )
    lo, hi = term["far"], term["near"]
    assert (
        vals[:2] == [lo, hi]
        and vals[2:5] == [s["localEpoch"] + t for t in (3600, 7200, 86400)]
        and vals[-2:] == [20, 2 * 10**18]
    )
    sl, su = f.sqrt_even_tick(lo), f.sqrt_even_tick(hi)
    units = 10**18 * d.Q96 // (su - sl)
    need = (units * (su - sl) + d.Q96 - 1) // d.Q96
    pure_quote = ((units << 96) * (su - sl) // su) // sl
    modify_type = "ModifyLiquidity(bytes32,address,int24,int24,int256,bytes32)"
    for label, address_ in (
        ("writer.deposit", s["routes"]["eoa"]["writer"]["owner"]),
        ("plain.deposit", s["routes"]["eoa"]["ordinary"]["owner"]),
    ):
        item = deposits[label]
        tx = authenticated(item)
        assert (
            tx["signer"].lower() == address_.lower()
            and net(item, address_, f.WETH) == -need
            and net(item, address_, f.USDC) == 0
        )
    assert event(
        deposits["writer.deposit"],
        hook,
        "Deposited(uint256,address,uint128,uint256)",
        1,
        s["routes"]["eoa"]["writer"]["owner"],
    ) == [units, need]
    assert set(s["routes"]) == {"safe", "eoa"}
    mover = s["swaps"]
    with d.fresh_node() as evm:
        for name, case in s["routes"].items():
            who = case["holder"].lower()
            assert who == (owner if name == "eoa" else safe) and observed["owner"] not in (who, safe, owner)
            assert case["before"] == [0, BID_LIMIT] and case["orderCoreLiquidity"] == 0
            for label, method, args in [("bid", BID, (1, BID_LIMIT, who)), ("claim", "claim(uint256)", (1,))]:
                item = case[label]["signed"]
                tx = authenticated(item)
                data = d.calldata(method, *args)
                assert tx["signer"].lower() == owner
                if name == "safe":
                    assert tx["to"].lower() == safe
                    recover_signed_call(evm, safe, owner, case[label]["auth"], hook, data, 0, tx["input"])
                else:
                    assert tx["to"].lower() == hook and tx["input"] == data
            bid = case["bid"]["signed"]
            claim = case["claim"]["signed"]
            premium = case["premium"]
            cash = case["cash"]
            assert (
                bid["parentHash"] == s["preBid"] and bid["timestamp"] == s["localEpoch"] + term["bidTimeUTC"]
            )
            assert claim["timestamp"] == s["localEpoch"] + observed["timestamp"] % 86400
            assert premium == 4_364_196 and cash == 51_995_775
            assert event(bid, hook, "Sold(uint256,address,address,uint256,uint256,uint256)", 1, who, who) == [
                premium,
                case["atCap"][6],
                case["atCap"][7],
            ]
            right = "Transfer(address,address,address,uint256,uint256)"
            assert event(bid, hook, right, 0, who, 1) == [int(who, 16), 1] and event(
                claim, hook, right, who, 0, 1
            ) == [int(who, 16), 1]
            assert event(claim, hook, "ClaimPaid(uint256,address,uint256)", 1, who) == [cash]
            for item, previous, after, amount in (
                (bid, case["before"], case["afterBid"], -premium),
                (claim, case["afterBid"], case["afterClaim"], cash),
            ):
                assert [net(item, who, t) for t in (f.WETH, f.USDC)] == delta(after, previous) == [0, amount]
            assert case["beforeClaimBacking"] == [0, cash] and case["afterClaimBacking"] == [0, 0]
            for key, mark in [("capPath", cap["sqrt"]), ("rebound", anchors["close"]["slot0"][0])]:
                pair = case[key]
                assert pair[1]["parentHash"] == pair[0]["blockHash"]
                changes = []
                for item, pid in zip(pair, ids):
                    tx = authenticated(item)
                    assert tx["to"].lower() == mover.lower()
                    changes.append(event(item, f.MANAGER, SWAP, pid, mover))
                assert changes[0] == changes[1] and changes[0][2] == mark
            cap_tx, plain_mark = case["capPath"]
            assert cap_tx["timestamp"] == s["localEpoch"] + cap["timestamp"] % 86400 and event(
                cap_tx, hook, CAP, 1
            ) == [cash, cap["sqrt"]]
            assert event(cap_tx, f.MANAGER, modify_type, ids[0], hook) == [lo, hi, 2**256 - units, 1]
            at = case["atCap"]
            order = case["atOrder"]
            done = case["afterClaimReceipt"]
            assert (
                at[5] == units
                and at[8:11] == [premium, cash, 0]
                and at[13] == 0
                and at[17] == cap["sqrt"]
                and at[18] == cap_tx["timestamp"]
            )
            assert order[5:18] == at[5:18] and done[9:11] == [cash, 1]
            assert cap["tick"] < lo < hi < anchors["close"]["slot0"][1]
            writer = case["writer"]
            ordinary = case["ordinary"]
            assert (
                writer["signed"]["parentHash"] == plain_mark["blockHash"]
                and ordinary["signed"]["parentHash"] == writer["signed"]["blockHash"]
            )
            for actor in (writer, ordinary):
                item = actor["signed"]
                tx = authenticated(item)
                addr = actor["owner"]
                assert addr.lower() == tx["signer"].lower() and observed["owner"] != addr.lower()
                assert (
                    delta(actor["after"], actor["before"])
                    == actor["proceeds"]
                    == [net(item, addr, t) for t in (f.WETH, f.USDC)]
                )
            assert writer["proceeds"] == event(
                writer["signed"], hook, "Redeemed(uint256,address,uint256,uint256)", 1, writer["owner"]
            )
            assert ordinary["proceeds"] == [0, pure_quote + at[16]] and writer["proceeds"] == [
                0,
                ordinary["proceeds"][1] + premium - cash,
            ]
    assert s["routes"]["eoa"]["writer"]["proceeds"] == s["routes"]["safe"]["writer"]["proceeds"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path, help="Replay on a private fork and save the receipts")
    group.add_argument("--verify", type=Path, help="Recheck the saved receipts offline")
    opts = parser.parse_args()
    if opts.out:
        s = live()
        s["gasAndWriter"] = gas_summary(s)
    else:
        s = json.loads(gzip.decompress(opts.verify.read_bytes()))
    verify(s)
    if opts.out:
        opts.out.write_bytes(gzip.compress(json.dumps(s, separators=(",", ":")).encode(), mtime=0))
    print(json.dumps(s["gasAndWriter"], indent=2))
