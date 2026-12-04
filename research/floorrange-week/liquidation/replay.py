"""Price and privately execute the weekly FloorRange writer's received WETH."""

import argparse
import gzip
import json
import runpy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import NamedTemporaryFile

HERE = Path(__file__).resolve().parent
WEEK, R = HERE.parent, HERE.parents[1]
weekly = runpy.run_path(str(WEEK / "compare.py"))
quotes = runpy.run_path(str(R / "rangecall-procurement-risk/capture.py"))
f = quotes["F"]
d = f.demo
U = 10**6
VENUES = ("v4-500", "v3-100", "v3-500", "v3-3000", "v3-10000")
V2 = "0x7a250d5630B4cF539739dF2C5dAcb4c659F2488D"
XIN = "exactInputSingle((address,address,uint24,address,uint256,uint256,uint160))"
OUT = HERE / "sales.json.gz"


def load(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def save(path, obj):
    data = gzip.compress(json.dumps(obj, separators=(",", ":")).encode(), mtime=0)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    Path(tmp.name).replace(path)


def offers(w, results):
    offers = {}
    for style in ("fixedDepth", "marginal"):
        for side, name in enumerate(("low", "high")):
            limits = results["acceptance"]["commonDate_" + style]["last4"][name]["lpMax"]
            cap = min(limits.values())
            active, lot = int(w["activationLiquidity"]), int(w["lot"])
            fees = [
                g * lot * active // (2**128 * (active + lot)) if style == "fixedDepth" else g * lot // 2**128
                for g in w["post"][side]
            ]
            for label, share in (("dutch", w["share"]), ("ceiling", cap)):
                key = f"{style}.{name}.{label}"
                offers[key] = {
                    "share": share,
                    "feeUSDC": fees[0] * share // U,
                    "amount": w["exit"]["principal"][1] + fees[1] * share // U,
                }
    return offers


def capture(weeks, results):
    tiers = json.loads((R / "rangecall-fork/v3/quotes.json").read_text())["tiers"]
    addresses = {tier: item["address"] for tier, item in tiers.items()}

    def one(item):
        w, phase = item
        rate = w["closeGas" if phase == "exercise" else "nextGas"]
        labels = offers(w, results)
        amounts = sorted({row["amount"] for row in labels.values()})
        requests = [(str(q), "quoteExactInputSingle", q) for q in amounts]
        data = quotes["capture"](f.HISTORICAL_RPC, w["date"], rate, requests, addresses, sell_weth=True)
        header = f.archive("eth_getBlockByNumber", hex(rate["block"]), False)
        assert header["hash"] == rate["hash"]
        assert int(header["baseFeePerGas"], 16) == rate["base"]
        if phase == "next":
            assert header["parentHash"] == w["exit"]["hash"]
        print(w["date"], phase, len(amounts), "sale quantities", flush=True)
        return {
            "date": w["date"],
            "phase": phase,
            "gas": rate,
            "labels": labels,
            "orders": data["orders"],
            "principal": w["exit"]["principal"][1],
        }

    tasks = [(w, p) for w in weeks if w["signal"] for p in ("exercise", "next")]
    with ThreadPoolExecutor(3) as pool:
        return list(pool.map(one, tasks))


def best(order):
    return max((v for v in VENUES if isinstance(order["venues"][v], int)), key=order["venues"].get)


def verify_tx(tx):
    envelope = f.verify_envelope(tx)
    receipt = tx["receipt"]
    assert (receipt["transactionHash"], receipt["blockHash"], int(receipt["status"], 16)) == (
        tx["hash"],
        tx["blockHash"],
        1,
    )
    assert envelope["input"] == tx["data"] and envelope["to"].lower() == receipt["to"].lower()
    return envelope


def transfer_logs(tx, token, owner):
    sig = d.cast("keccak", "Transfer(address,address,uint256)")
    movements = []
    for e in tx["receipt"]["logs"]:
        if e["address"].lower() != token.lower() or e["topics"][0] != sig:
            continue
        sender, recipient = ("0x" + t[-40:] for t in e["topics"][1:])
        amount = int(e["data"], 16)
        if owner.lower() in (sender, recipient):
            movements.append(amount if recipient == owner.lower() else -amount)
    return movements


def mine(case, week):
    rate, orders = case["gas"], case["orders"]
    price = rate["base"] + rate["tip"]
    f.GAS_PRICE = price
    with f.fork(rate["block"]) as n:
        src = n.rpc("eth_getBlockByNumber", "latest", False)
        assert n.rpc("eth_chainId") == "0x7a69" and src["hash"] == rate["hash"]
        n.timestamp = int(src["timestamp"], 16)
        who = n.actors[0]

        def read(to, sig, *args):
            return d.words(n.call(who, to, sig, *args))

        def wallet():
            return [read(t, "balanceOf(address)", who)[0] for t in (f.WETH, f.USDC)]

        def send(label, to, data, value=0, actor=who):
            # The measured effective rate belongs to the source block, even if its real successor was dearer.
            n.rpc("anvil_setNextBlockBaseFeePerGas", hex(rate["base"]))
            r = n.mine(label, actor, to, data, value)
            tx = dict(
                n.receipts[label],
                data=data,
                rawSigned=n.rpc("eth_getRawTransactionByHash", r["transactionHash"]),
                receipt=r,
            )
            assert int(r["effectiveGasPrice"], 16) == price
            verify_tx(tx)
            return tx

        assert wallet() == [0, 0]
        state = read(f.STATE, "getSlot0(bytes32)", f.HISTORICAL_POOL_ID)
        assert state[0] == int(rate["sqrt"])
        pools = {
            tier: "0x"
            + f"{read(quotes['V3']['FACTORY'], 'getPool(address,address,uint24)', f.WETH, f.USDC, tier)[0]:040x}"
            for tier in (100, 500, 3000, 10000)
        }

        def source_prices():
            return [
                read(f.STATE, "getSlot0(bytes32)", f.HISTORICAL_POOL_ID)[0],
                *(read(a, "slot0()")[0] for a in pools.values()),
            ]

        original_prices = source_prices()
        # All sizes are siblings; the seed trade uses the separate v2 market.
        capture = {}
        for raw, order in orders.items():
            snap = n.rpc("evm_snapshot")
            qty = int(raw)
            venue = best(order)
            minimum = order["venues"][venue]
            # All six frozen states select SwapRouter02 and a canonical v3 pool.
            assert venue.startswith("v3-")
            fee = int(venue[3:])
            router = f.V3_ROUTER
            pool = pools[fee]

            start_price = read(pool, "slot0()")
            wrap = send("endowment.wrap", f.WETH, d.calldata("deposit()"), qty)
            approve = [send("approve", f.WETH, d.calldata("approve(address,uint256)", router, 2**256 - 1))]
            swap_data = d.calldata(XIN, f"({f.WETH},{f.USDC},{fee},{who},{qty},{minimum},0)")
            if case["date"] == "2026-11-05" and qty == case["labels"]["fixedDepth.low.dutch"]["amount"]:
                tighter = d.calldata(XIN, f"({f.WETH},{f.USDC},{fee},{who},{qty},{minimum + 1},0)")
                try:
                    n.rpc("eth_call", {"from": who, "to": router, "data": tighter}, "latest")
                except RuntimeError as exc:
                    assert "Too little received" in str(exc), str(exc)
                else:
                    raise AssertionError("One additional USDC atom should be unavailable")
            before = wallet()
            assert (
                before == [qty, 0]
                and read(pool, "slot0()") == start_price
                and read(f.STATE, "getSlot0(bytes32)", f.HISTORICAL_POOL_ID) == state
            )
            ready = n.rpc("evm_snapshot")
            ready_time = n.timestamp
            eth0 = int(n.rpc("eth_getBalance", who, "latest"), 16)
            sale = send("sell", router, swap_data)
            after = wallet()
            assert (
                after == [0, minimum]
                and eth0 - int(n.rpc("eth_getBalance", who, "latest"), 16) == price * sale["gasUsed"]
            )
            assert transfer_logs(sale, f.WETH, who) == [-qty] and transfer_logs(sale, f.USDC, who) == [minimum]
            capture[raw] = {
                "owner": who,
                "venue": venue,
                "pool": pool,
                "before": before,
                "after": after,
                "minimumUSDC": minimum,
                "sqrtBefore": start_price[0],
                "sqrtAfter": read(pool, "slot0()")[0],
                "wrap": wrap,
                "approvals": approve,
                "sale": sale,
            }
            assert n.rpc("evm_revert", ready)
            n.timestamp = ready_time
            (fee_usdc,) = {x["feeUSDC"] for x in case["labels"].values() if x["amount"] == qty}
            escrow_return = week["escrow"] - case["principal"] * int(week["floorX96"]) // 2**96
            seed = fee_usdc + escrow_return
            assert seed > 0 and wallet() == before
            funding = send(
                "separate.v2.seed",
                V2,
                d.calldata(
                    "swapETHForExactTokens(uint256,address[],address,uint256)",
                    seed,
                    f"[{f.WETH},{f.USDC}]",
                    who,
                    n.timestamp + 120,
                ),
                10**16,
                n.actors[1],
            )
            assert wallet() == [qty, seed] and source_prices() == original_prices
            eth0 = int(n.rpc("eth_getBalance", who, "latest"), 16)
            funded = send("holder.withUSDC", router, swap_data)
            assert (
                wallet() == [0, minimum + seed]
                and eth0 - int(n.rpc("eth_getBalance", who, "latest"), 16) == price * funded["gasUsed"]
            )
            assert transfer_logs(funded, f.WETH, who) == [-qty] and transfer_logs(funded, f.USDC, who) == [
                minimum
            ]
            capture[raw].update(seedUSDC=seed, sponsor=funding, fundedSale=funded, fundedAfter=wallet())
            assert n.rpc("evm_revert", snap)
            n.timestamp = int(src["timestamp"], 16)
        return capture


def verify(cases, weeks, results):
    """Rebuild amounts, selected venues, the signed router call, gas and transfers without an RPC."""
    expected = [(w, phase) for w in weeks if w["signal"] for phase in ("exercise", "next")]
    assert len(cases) == len(expected) == 6
    swap_topic = d.cast("keccak", "Swap(address,address,int256,int256,uint160,uint128,int24)")
    pools = json.loads((R / "rangecall-fork/v3/quotes.json").read_text())["tiers"]
    for case, (week, phase) in zip(cases, expected):
        assert (case["date"], case["phase"]) == (week["date"], phase)
        assert case["gas"] == week["closeGas" if phase == "exercise" else "nextGas"]
        assert case["labels"] == offers(week, results)
        assert case["principal"] == week["exit"]["principal"][1]
        amounts = {str(row["amount"]) for row in case["labels"].values()}
        assert set(case["orders"]) == set(case["sales"]) == amounts
        for key in amounts:
            qty = int(key)
            s, order = case["sales"][key], case["orders"][key]
            assert set(order["venues"]) == set(VENUES) and order["amount"] == qty
            venue = best(order)
            expected_out = order["venues"][venue]
            assert s["venue"] == venue and s["minimumUSDC"] == expected_out
            seller = s["owner"].lower()
            fee = int(venue[3:])
            assert s["pool"].lower() == pools[str(fee)]["address"].lower()
            expected_data = d.calldata(XIN, f"({f.WETH},{f.USDC},{fee},{seller},{qty},{expected_out},0)")
            wrapped, approval, trade, sponsor, other = (
                s["wrap"],
                *s["approvals"],
                s["sale"],
                s["sponsor"],
                s["fundedSale"],
            )
            for tx in (wrapped, approval, trade, sponsor, other):
                decoded = verify_tx(tx)
                assert tx["signer"].lower() == tx["receipt"]["from"].lower()
                assert int(tx["receipt"]["gasUsed"], 16) == tx["gasUsed"]
                assert int(tx["receipt"]["effectiveGasPrice"], 16) == case["gas"]["base"] + case["gas"]["tip"]
                if tx is sponsor:
                    assert tx["signer"].lower() != seller and decoded["to"].lower() == V2.lower()
                else:
                    assert tx["signer"].lower() == seller
            assert (
                wrapped["parentHash"] == case["gas"]["hash"] and approval["parentHash"] == wrapped["blockHash"]
            )
            assert trade["parentHash"] == sponsor["parentHash"] == approval["blockHash"]
            assert other["parentHash"] == sponsor["blockHash"]
            assert trade["hash"] == other["hash"] and trade["rawSigned"] == other["rawSigned"]
            assert (
                wrapped["data"] == d.calldata("deposit()")
                and int(f.verify_envelope(wrapped)["value"], 16) == qty
            )
            assert approval["data"] == d.calldata("approve(address,uint256)", f.V3_ROUTER, 2**256 - 1)
            assert trade["data"] == other["data"] == expected_data
            seed = s["seedUSDC"]
            (fee_usdc,) = {r["feeUSDC"] for r in case["labels"].values() if r["amount"] == qty}
            assert seed == fee_usdc + week["escrow"] - case["principal"] * int(week["floorX96"]) // 2**96 > 0
            assert transfer_logs(sponsor, f.USDC, seller) == [seed]
            assert (
                s["before"] == [qty, 0]
                and s["after"] == [0, expected_out]
                and s["fundedAfter"] == [0, seed + expected_out]
            )
            for t in (trade, other):
                assert transfer_logs(t, f.WETH, seller) == [-qty] and transfer_logs(t, f.USDC, seller) == [
                    expected_out
                ]
                (ev,) = [
                    e
                    for e in t["receipt"]["logs"]
                    if e["address"].lower() == s["pool"].lower() and e["topics"][0] == swap_topic
                ]
                assert ev["topics"][1][-40:] == f.V3_ROUTER[2:].lower() and ev["topics"][2][-40:] == seller[2:]
                assert d.words(ev["data"])[:3] == [2**256 - expected_out, qty, s["sqrtAfter"]]
                assert s["sqrtAfter"] > s["sqrtBefore"]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--verify", type=Path, help="Verify saved envelopes and wallet flows offline")
    group.add_argument("--quotes", type=Path)
    group.add_argument("--mine", type=Path, help="Quote snapshot to execute")
    ap.add_argument("--output", type=Path, default=OUT)
    args = ap.parse_args()
    weeks = load(WEEK / "observations.json.gz")["weeks"]
    results = load(WEEK / "results.json.gz")
    if args.verify:
        verify(load(args.verify), weeks, results)
        print("Verified both wallet states at all six pinned markets.")
    elif args.quotes:
        save(args.quotes, capture(weeks, results))
    else:
        cases = load(args.mine)
        for case in cases:
            if "sales" in case and all("fundedSale" in s for s in case["sales"].values()):
                continue
            case["sales"] = mine(case, next(w for w in weeks if w["date"] == case["date"]))
            save(args.output, cases)
            print(case["date"], case["phase"], len(case["sales"]), "signed sales", flush=True)
