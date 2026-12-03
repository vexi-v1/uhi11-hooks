"""Direct canonical-v3 outside option on the finalist's pinned Ethereum close."""

import argparse
from decimal import Decimal as D
import importlib.util
import json
from pathlib import Path
import sys

FORK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FORK))
spec = importlib.util.spec_from_file_location("fork_source", FORK / "run.py")
f = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = f
spec.loader.exec_module(f)
from safe_batch import ROUTER, MULTI, SAFE_FIELDS, SAFE_TX
import mixed

FACTORY = "0x1F98431c8aD98523631AE4a59f267346ea31F984"
QUOTER = "0x61fFE014bA17989E743c5F6cB21bF9697530B21e"
V2 = "0x7a250d5630B4cF539739dF2C5dAcb4c659F2488D"
V2_FACTORY = "0x5C69bEe701ef814a2B6a3EDD4B1652CB9cc5aA6f"
FULL = 750_000_000_000_000_000
TAIL = 66_365_203_809_953_541
TIERS = (100, 500, 3000, 10000)
OUTS = {"full": FULL, "tail": TAIL}


def read(n, to, signature, *args):
    return f.demo.words(n.call(n.actors[0], to, signature, *args))


def census(n, outputs=OUTS):
    assert int(n.rpc("eth_chainId"), 16) == 31337
    assert read(n, QUOTER, "factory()") == [int(FACTORY, 16)]
    assert read(n, QUOTER, "WETH9()") == [int(f.WETH, 16)]
    tiers = {}
    for fee in TIERS:
        pool = read(n, FACTORY, "getPool(address,address,uint24)", f.USDC, f.WETH, fee)[0]
        if not pool:
            tiers[str(fee)] = None
            continue
        address = f"0x{pool:040x}"
        assert n.rpc("eth_getCode", address, "latest") != "0x"
        assert read(n, address, "token0()") == [int(f.USDC, 16)] and read(n, address, "token1()") == [
            int(f.WETH, 16)
        ]
        assert read(n, address, "factory()") == [int(FACTORY, 16)] and read(n, address, "fee()") == [fee]
        slot = read(n, address, "slot0()")
        liquidity = read(n, address, "liquidity()")[0]
        quotes = {}
        for name, q in outputs.items():
            # QuoterV2 may revert for an impossible fill. Keep that in the census.
            try:
                amount, end, crossed, gas = read(
                    n,
                    QUOTER,
                    "quoteExactOutputSingle((address,address,uint256,uint24,uint160))",
                    f"({f.USDC},{f.WETH},{q},{fee},0)",
                )
            except RuntimeError as e:
                if "revert" not in str(e).lower():
                    raise
                quotes[name] = {"unavailable": str(e).split("data")[0][:160]}
            else:
                quotes[name] = dict(usdc=amount, endSqrtX96=end, ticksCrossed=crossed, quoterInternalGas=gas)
        tiers[str(fee)] = dict(
            address=address,
            slot0=slot,
            liquidity=liquidity,
            quotes=quotes,
            markUSDCperWETH=str(D(10) ** 12 * (D(f.demo.Q96) / slot[0]) ** 2),
        )
    winner = {}
    for name in outputs:
        candidates = [
            (r["quotes"][name]["usdc"], int(fee))
            for fee, r in tiers.items()
            if r and "usdc" in r["quotes"][name]
        ]
        if candidates:
            winner[name] = min(candidates)[1]
    return dict(tiers=tiers, winner=winner)


def stable(census_result):
    rows = {}
    for fee, r in census_result["tiers"].items():
        if r:
            rows[fee] = [
                r["address"],
                r["slot0"],
                r["liquidity"],
                {
                    k: [v.get("usdc"), v.get("endSqrtX96"), v.get("ticksCrossed")]
                    for k, v in r["quotes"].items()
                },
            ]
    return rows


class VenueStudy:
    def __init__(self, pristine, terms, hybrid=False):
        self.pristine = pristine
        self.hybrid = hybrid
        self.reserve_bps, self.limit = (20, 10_000_000) if terms == "original" else (134, 24_484_533)
        self.funding = {}

    def seed(self, n, admin, approve):
        assert read(n, V2, "factory()") == [int(V2_FACTORY, 16)] and read(n, V2, "WETH()") == [
            int(f.WETH, 16)
        ]
        pair = read(n, V2_FACTORY, "getPair(address,address)", f.WETH, f.USDC)[0]
        assert pair and n.rpc("eth_getCode", f"0x{pair:040x}", "latest") != "0x"
        approve("v2Funding", admin, f.WETH, V2)
        before = read(n, f.USDC, "balanceOf(address)", admin)[0]
        receipt = n.invoke(
            "fund.v2SetupOnly",
            admin,
            V2,
            "swapExactTokensForTokens(uint256,uint256,address[],address,uint256)",
            100 * 10**18,
            100_000 * 10**6,
            f"[{f.WETH},{f.USDC}]",
            admin,
            n.timestamp + 120,
        )
        proceeds = read(n, f.USDC, "balanceOf(address)", admin)[0] - before
        self.funding = dict(
            pair=f"0x{pair:040x}",
            WETHsold=100 * 10**18,
            USDCreceived=proceeds,
            hash=receipt["transactionHash"],
        )

    def measure_spot_approval(self, safe, expiry):
        # No separate first-use approval measurement; use the already approved fully funded Safe on each path.
        pass

    def router(self, name, safe, deadline, outputs=OUTS):
        # V3_SWAP_EXACT_OUT takes its path in reverse order (WETH output to USDC input).
        fee = self.pristine["winner"][name]
        amount = self.pristine["tiers"][str(fee)]["quotes"][name]["usdc"]
        path = f.WETH.lower() + f"{fee:06x}" + f.USDC[2:].lower()
        payload = f.demo.cast(
            "abi-encode", "x(address,uint256,uint256,bytes,bool)", safe, outputs[name], amount, path, "true"
        )
        return f.demo.calldata("execute(bytes,bytes[],uint256)", "0x01", f"[{payload}]", deadline)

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
        n, d = safe.n, f.demo

        def unchanged():
            assert stable(census(n)) == stable(self.pristine)

        unchanged()
        before_bid_time = n.timestamp
        initial = wallet(safe.address)
        start_state = mixed.state(f, safe, wallet, hook) if self.hybrid else None
        prebid = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
        routes = None
        assert initial == [0, 2000 * 10**6] and safe.read(
            hook, "balanceOf(address,uint256)", safe.address, 1
        ) == [0]

        def capture(label, receipt=None):
            item = n.receipts[label]
            item["receipt"] = receipt or n.rpc("eth_getTransactionReceipt", item["hash"])
            item["rawSigned"] = n.rpc("eth_getRawTransactionByHash", item["hash"])
            f.verify_envelope(item)
            return item

        seller_proof = {k: capture(k) for k in ("writer.deposit", "plain.deposit")}
        opening = capture("series.open") if self.hybrid and self.reserve_bps == 134 else None

        def observed(label, receipt, name, prev, expected_weth, expected_usdc, right):
            addr = safe.address
            after = wallet(addr)
            assert [after[0] - prev[0], prev[1] - after[1]] == [expected_weth, expected_usdc]
            assert safe.read(hook, "balanceOf(address,uint256)", addr, 1) == [right]
            chosen = routes["winner"][name] if routes else "v3." + str(self.pristine["winner"][name])
            if chosen.startswith("v4."):
                mixed.check_v4_fill(f, routes, name, receipt, OUTS[name])
                tier, address, amount = None, routes["poolIds"][chosen], routes["inputs"][name][chosen]
            else:
                tier = self.pristine["winner"][name]
                pool = self.pristine["tiers"][str(tier)]
                amount = pool["quotes"][name]["usdc"]
                swap = d.cast("keccak", "Swap(address,address,int256,int256,uint160,uint128,int24)")
                (record,) = [
                    l
                    for l in receipt["logs"]
                    if l["address"].lower() == pool["address"].lower() and l["topics"][0] == swap
                ]
                amt0, amt1, end, liq, tick = d.words(record["data"])
                assert (
                    amt0 == amount
                    and amt1 - 2**256 == -OUTS[name]
                    and end == pool["quotes"][name]["endSqrtX96"]
                )
                address = pool["address"]
            event = d.cast("keccak", "Transfer(address,address,uint256)")

            def net(token):
                returns = 0
                for l in receipt["logs"]:
                    t = l["topics"]
                    if l["address"].lower() == token.lower() and len(t) == 3 and t[0] == event:
                        returns += (
                            int(int(t[2], 16) == int(addr, 16)) - int(int(t[1], 16) == int(addr, 16))
                        ) * int(l["data"], 16)
                return returns

            assert [net(f.WETH), net(f.USDC)] == [expected_weth, -expected_usdc]
            return dict(
                before=prev,
                after=after,
                endRight=right,
                inputUSDC=amount,
                spotWETH=OUTS[name],
                netUSDC=expected_usdc,
                selectedTier=tier,
                pool=address,
                signed=n.receipts[label],
                authorization=safe.envelopes[label],
            )

        snapshot = n.rpc("evm_snapshot")
        close_twins("v3NoBidClose")
        unchanged()
        routes = mixed.quotes(f, plain, quote, self.pristine, OUTS) if self.hybrid else None

        def price_for(name):
            if routes:
                return routes["inputs"][name][routes["winner"][name]]
            return self.pristine["tiers"][str(self.pristine["winner"][name])]["quotes"][name]["usdc"]

        def buyer_call(name, deadline):
            if routes:
                return mixed.winning_swap(f, routes, name, safe.address, deadline, OUTS[name], self.router)
            return self.router(name, safe.address, deadline)

        full = price_for("full")
        label = "v3.full"
        owner_eth = lambda: int(n.rpc("eth_getBalance", safe.owner, "latest"), 16)
        eth = owner_eth()
        receipt = safe.execute(label, ROUTER, buyer_call("full", n.timestamp + 120))
        control = observed(label, receipt, "full", initial, FULL, full, 0)
        assert eth - owner_eth() == control["signed"]["gasUsed"] * f.GAS_PRICE
        lp_before = wallet(plain_lp)
        seller_proof["v3.ordinaryWithdraw"] = capture(
            "v3.ordinaryWithdraw", withdraw_plain("v3.ordinaryWithdraw")
        )
        lp_control = [a - b for a, b in zip(wallet(plain_lp), lp_before)]
        assert n.rpc("evm_revert", snapshot)
        n.timestamp = before_bid_time
        assert (
            n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == prebid
            and wallet(safe.address) == initial
        )
        unchanged()
        if self.hybrid:
            assert mixed.state(f, safe, wallet, hook) == start_state
        eth = owner_eth()
        safe.execute(
            "safe.bid", hook, d.calldata("bid(uint256,uint256,address)", 1, self.limit, safe.address)
        )
        premium = initial[1] - wallet(safe.address)[1]
        assert eth - owner_eth() == n.receipts["safe.bid"]["gasUsed"] * f.GAS_PRICE
        assert premium == (3_760_085 if self.reserve_bps == 20 else 24_484_533)
        assert safe.read(hook, "balanceOf(address,uint256)", safe.address, 1) == [1]
        close_twins("v3OptionClose")
        unchanged()
        if routes:
            assert mixed.quotes(f, plain, quote, self.pristine, OUTS) == routes
        data = n.call(
            safe.address,
            lens,
            "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)",
            hook,
            1,
            FULL - TAIL,
            FULL - TAIL,
            0,
            "0x",
        )
        bought, claim, strike = d.words(data)[:3]
        assert bought == FULL - TAIL
        hook_leg = d.calldata(
            "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)",
            1,
            bought,
            bought,
            claim,
            strike,
            "0x",
        )
        tail = price_for("tail")
        prev = wallet(safe.address)
        eth = owner_eth()
        label = "v3.split"
        receipt = safe.batch(label, [(hook, hook_leg), (ROUTER, buyer_call("tail", n.timestamp + 120))])
        option = observed(label, receipt, "tail", prev, FULL, strike - claim + tail, 0)
        assert eth - owner_eth() == option["signed"]["gasUsed"] * f.GAS_PRICE
        assert option["signed"]["timestamp"] == control["signed"]["timestamp"]
        writer_before = wallet(writer)
        seller_proof["writer.redeem.v3"] = capture(
            "writer.redeem.v3", n.invoke("writer.redeem.v3", writer, hook, "redeem(uint256)", 1)
        )
        redemption = [a - b for a, b in zip(wallet(writer), writer_before)]
        assert redemption == [lp_control[0] - bought, lp_control[1] + premium + strike - claim]
        fee_data = json.loads((FORK / "fees/results.json").read_text())["blocks"]
        mark = D(10) ** 12 * (D(d.Q96) / anchors["close"]["slot0"][0]) ** 2
        token_saving = full - (option["netUSDC"] + premium)
        premium_ceiling = full - option["netUSDC"]
        bid_gas = n.receipts["safe.bid"]["gasUsed"]
        spot_gas = control["signed"]["gasUsed"]
        split_gas = option["signed"]["gasUsed"]
        fixed = D(bid_gas + split_gas - spot_gas) * mark / 10**9

        def p50(leg, gas):
            row = fee_data[leg]
            return (
                D(gas)
                * (row["baseFeeWei"] + row["effectivePriorityWei"][1])
                * D(row["priceUSDCperWETH"])
                / 10**18
            )

        median = p50("bid", bid_gas) + p50("close", split_gas - spot_gas)
        writer_min = (
            D(lp_control[0] - redemption[0]) * mark / 10**18
            + D(lp_control[1] - redemption[1] + premium) / 10**6
        )
        gas_delta_open = seller_proof["writer.deposit"]["gasUsed"] - seller_proof["plain.deposit"]["gasUsed"]
        gas_delta_exit = (
            seller_proof["writer.redeem.v3"]["gasUsed"] - seller_proof["v3.ordinaryWithdraw"]["gasUsed"]
        )
        return dict(
            **({"mixedRoutes": routes, "preBidState": start_state} if routes else {}),
            **({"seriesOpen": opening} if opening else {}),
            chainId=31337,
            anchor=anchors["close"],
            sellerProof=seller_proof,
            writerMinZeroGas=str(writer_min),
            writerMin1Gwei=str(writer_min + D(gas_delta_open + gas_delta_exit) * mark / 10**9),
            writerMinP50=str(writer_min + p50("open", gas_delta_open) + p50("child", gas_delta_exit)),
            venueCode={
                a: len(bytes.fromhex(n.rpc("eth_getCode", a, hex(26_423_850))[2:]))
                for a in (FACTORY, QUOTER, ROUTER, V2)
            },
            census=self.pristine,
            funding=self.funding,
            preBidParent=prebid,
            initial=initial,
            safe=safe.address,
            owner=safe.owner,
            v4Mark=str(mark),
            hook=hook,
            premium=premium,
            bid=n.receipts["safe.bid"],
            bidAuthorization=safe.envelopes["safe.bid"],
            fullSpot=control,
            hookPlusSpot=option,
            claim=claim,
            strike=strike,
            preGasSavings=token_saving,
            gasPremiumFixed1=str(fixed),
            gasPremiumP50=str(median),
            netFixed1=str(D(token_saving) / 10**6 - fixed),
            netP50=str(D(token_saving) / 10**6 - median),
            buyerMaxPremiumZeroGas=premium_ceiling,
            buyerMaxPremium1Gwei=str(D(premium_ceiling) / 10**6 - fixed),
            buyerMaxPremiumP50=str(D(premium_ceiling) / 10**6 - median),
            ordinaryLP=lp_control,
            writer=redemption,
        )


def verify(sample):
    """Verify signed gas, Safe authorizations, same-output fills and the fee-adjusted buyer comparison offline."""
    d = f.demo
    safe, owner, hook = sample["safe"], sample["owner"], sample["hook"]
    assert sample["chainId"] == 31337 and sample["anchor"]["hash"] == f.CLOSE_HASH
    census_data = sample["census"]
    for name in OUTS:
        prices = sorted(
            (r["quotes"][name]["usdc"], int(tier))
            for tier, r in census_data["tiers"].items()
            if r and "usdc" in r["quotes"][name]
        )
        assert census_data["winner"][name] == prices[0][1]
    code = VenueStudy(census_data, "original" if sample["premium"] == 3_760_085 else "repriced")

    def envelope(item):
        tx = f.verify_envelope(item)
        rec = item["receipt"]
        assert (
            rec["transactionHash"] == item["hash"]
            and rec["status"] == "0x1"
            and rec["blockHash"] == item["blockHash"]
        )
        assert tx["to"].lower() == rec["to"].lower() and tx["signer"].lower() == rec["from"].lower()
        assert int(tx["gasPrice"], 16) == int(rec["effectiveGasPrice"], 16) == f.GAS_PRICE
        assert (
            int(tx["gas"], 16)
            >= item["gasUsed"]
            == int(rec["gasUsed"], 16)
            == int(rec["cumulativeGasUsed"], 16)
        )
        return tx

    def net(receipt, token, party):
        topic = d.cast("keccak", "Transfer(address,address,uint256)")
        total = 0
        for log in receipt["logs"]:
            t = log["topics"]
            if log["address"].lower() == token.lower() and len(t) == 3 and t[0] == topic:
                total += (int(int(t[2], 16) == int(party, 16)) - int(int(t[1], 16) == int(party, 16))) * int(
                    log["data"], 16
                )
        return total

    for item in sample["sellerProof"].values():
        envelope(item)
    domain_type = d.cast("keccak", "EIP712Domain(uint256 chainId,address verifyingContract)")
    domain = d.cast("keccak", d.cast("abi-encode", "d(bytes32,uint256,address)", domain_type, 31337, safe))
    safe_type = d.cast("keccak", "SafeTx(" + ",".join(f"{typ} {key}" for key, typ in SAFE_FIELDS) + ")")
    success = d.cast("keccak", "ExecutionSuccess(bytes32,uint256)")
    range_amount = FULL - TAIL
    strike, claim = sample["strike"], sample["claim"]
    exercise = d.calldata(
        "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)",
        1,
        range_amount,
        range_amount,
        claim,
        strike,
        "0x",
    )
    full = sample["fullSpot"]
    split = sample["hookPlusSpot"]
    assert full["signed"]["timestamp"] == split["signed"]["timestamp"]
    signed_bid = sample["bid"]
    checks = [
        (
            signed_bid,
            sample["bidAuthorization"],
            hook,
            0,
            1,
            d.calldata("bid(uint256,uint256,address)", 1, code.limit, safe),
        )
    ]
    for name, row in [("full", full), ("tail", split)]:
        routes = sample.get("mixedRoutes")
        if routes:
            offers = routes["inputs"][name]
            assert set(offers) == {"v3." + str(t) for t in TIERS} | {"v4.twin", "v4.historical"}
            assert all(
                offers["v3." + str(t)] == census_data["tiers"][str(t)]["quotes"][name]["usdc"] for t in TIERS
            )
            winner = min(offers, key=lambda venue: (offers[venue], venue))
            assert routes["winner"][name] == winner and row["inputUSDC"] == offers[winner]
            for venue, key in routes["poolKeys"].items():
                assert f.pool_id(key) == routes["poolIds"][venue]
        else:
            winner = "v3." + str(census_data["winner"][name])
        if winner.startswith("v4."):
            assert row["selectedTier"] is None and row["pool"] == routes["poolIds"][winner]
            mixed.check_v4_fill(f, routes, name, row["signed"]["receipt"], OUTS[name])
        else:
            tier = census_data["winner"][name]
            pool = census_data["tiers"][str(tier)]
            assert row["selectedTier"] == tier and row["pool"] == pool["address"]
            assert row["inputUSDC"] == pool["quotes"][name]["usdc"]
        assert row["spotWETH"] == OUTS[name]
        assert row["endRight"] == 0 and row["after"][0] - row["before"][0] == FULL
        receipt = row["signed"]["receipt"]
        assert [net(receipt, t, safe) for t in (f.WETH, f.USDC)] == [FULL, -row["netUSDC"]]
        assert row["before"][1] - row["after"][1] == row["netUSDC"]
        deadline = row["signed"]["timestamp"] + 119
        cmd = (
            mixed.winning_swap(f, routes, name, safe, deadline, OUTS[name], code.router)
            if routes
            else code.router(name, safe, deadline)
        )
        if name == "full":
            checks.append((row["signed"], row["authorization"], ROUTER, 0, 1, cmd))
        else:
            calls = ""
            for to, data in [(hook, exercise), (ROUTER, cmd)]:
                calls += "00" + to[2:].lower() + "00" * 32 + f"{(len(data) - 2) // 2:064x}" + data[2:]
            checks.append(
                (
                    row["signed"],
                    row["authorization"],
                    MULTI,
                    1,
                    2,
                    d.calldata("multiSend(bytes)", "0x" + calls),
                )
            )
    with d.fresh_node() as evm:
        for item, signed, to, op, nonce, data in checks:
            tx = envelope(item)
            assert (
                tx["signer"].lower() == owner.lower()
                and tx["to"].lower() == safe.lower()
                and signed["nonce"] == nonce
            )
            fixed = (to, 0, data, op, 0, 0, 0, d.ZERO, d.ZERO)
            sig = signed["signature"]
            assert d.calldata(SAFE_TX, *fixed, sig) == tx["input"]
            struct = d.cast(
                "abi-encode",
                "x(bytes32,address,uint256,bytes32,uint8,uint256,uint256,uint256,address,address,uint256)",
                safe_type,
                to,
                0,
                d.cast("keccak", data),
                op,
                0,
                0,
                0,
                d.ZERO,
                d.ZERO,
                nonce,
            )
            digest = d.cast("keccak", "0x1901" + domain[2:] + d.cast("keccak", struct)[2:])
            assert signed["innerHash"] == digest and any(
                log["address"].lower() == safe.lower() and log["topics"] == [success, digest]
                for log in item["receipt"]["logs"]
            )
            recovered = evm.rpc(
                "eth_call",
                {"to": "0x" + "00" * 19 + "01", "data": digest + f"{int(sig[-2:], 16):064x}" + sig[2:130]},
                "latest",
            )
            assert int(recovered, 16) == int(owner, 16)
    assert net(signed_bid["receipt"], f.USDC, safe) == -sample["premium"]
    assert sample["initial"] == full["before"] == [0, 2_000_000_000] and split["before"] == [
        0,
        2_000_000_000 - sample["premium"],
    ]
    assert full["netUSDC"] == full["inputUSDC"] and split["netUSDC"] == strike - claim + split["inputUSDC"]
    tokens = full["netUSDC"] - split["netUSDC"] - sample["premium"]
    mark = D(sample["v4Mark"])
    floating = split["signed"]["gasUsed"] - full["signed"]["gasUsed"]
    gas1 = D(floating + signed_bid["gasUsed"]) * mark / 10**9
    fee_data = json.loads((FORK / "fees/results.json").read_text())["blocks"]

    def median(leg, gas):
        row = fee_data[leg]
        return (
            D(gas)
            * (row["baseFeeWei"] + row["effectivePriorityWei"][1])
            * D(row["priceUSDCperWETH"])
            / 10**18
        )

    gas50 = median("bid", signed_bid["gasUsed"]) + median("close", floating)
    assert tokens == sample["preGasSavings"] and D(sample["netFixed1"]) == D(tokens) / 10**6 - gas1
    assert D(sample["netP50"]) == D(tokens) / 10**6 - gas50
    for label, key in [("v3.ordinaryWithdraw", "ordinaryLP"), ("writer.redeem.v3", "writer")]:
        item = sample["sellerProof"][label]
        assert [net(item["receipt"], t, item["signer"]) for t in (f.WETH, f.USDC)] == sample[key]
    if sample.get("mixedRoutes"):
        from joint.assess import curve

        initial = sample["preBidState"]
        assert initial["parent"] == sample["preBidParent"] == signed_bid["parentHash"]
        assert full["before"] == initial["wallet"] and initial["right"] == 0 and initial["safeNonce"] == 1
        assert initial["safeNonce"] == sample["bidAuthorization"]["nonce"] == full["authorization"]["nonce"]
        assert (
            int(initial["ownerNonce"], 16)
            == int(envelope(signed_bid)["nonce"], 16)
            == int(envelope(full["signed"])["nonce"], 16)
        )
        assert split["authorization"]["nonce"] == initial["safeNonce"] + 1
        sold = d.cast("keccak", "Sold(uint256,address,address,uint256,uint256,uint256)")
        (sale,) = [
            l
            for l in signed_bid["receipt"]["logs"]
            if l["address"].lower() == hook.lower() and l["topics"][0] == sold
        ]
        assert d.words(sale["data"]) == [sample["premium"], 999999999999999643, 1806285308]
        assert curve(20 if sample["premium"] == 3760085 else 134, 3551) == sample["premium"]
        seller = sample["sellerProof"]
        open_delta = seller["writer.deposit"]["gasUsed"] - seller["plain.deposit"]["gasUsed"]
        exit_delta = seller["writer.redeem.v3"]["gasUsed"] - seller["v3.ordinaryWithdraw"]["gasUsed"]
        floor0 = (
            D(sample["ordinaryLP"][0] - sample["writer"][0]) * mark / 10**18
            + D(sample["ordinaryLP"][1] - sample["writer"][1] + sample["premium"]) / 10**6
        )
        floor1 = floor0 + D(open_delta + exit_delta) * mark / 10**9
        floor50 = floor0 + median("open", open_delta) + median("child", exit_delta)
        ceiling0 = D(full["netUSDC"] - split["netUSDC"]) / 10**6
        ceiling1, ceiling50 = ceiling0 - gas1, ceiling0 - gas50
        assert [floor0, floor1, floor50] == [
            D(sample[k]) for k in ("writerMinZeroGas", "writerMin1Gwei", "writerMinP50")
        ]
        assert [ceiling1, ceiling50] == [D(sample[k]) for k in ("buyerMaxPremium1Gwei", "buyerMaxPremiumP50")]
        grid = [b for b in range(10, 201) if floor1 <= D(curve(b, 3551)) / 10**6 <= ceiling1]
        print(
            f"1-gwei interval {floor1:.6f} to {ceiling1:.6f} USDC; executable reserve-bps choices at the fixed second {grid}"
        )
        if sample["premium"] == 24_484_533:
            opening = sample["seriesOpen"]
            mixed.verify_open(d, sample, envelope(opening))
            units = opening["gasUsed"]
            for regime, low, high, bill in (
                ("1 gwei", floor1, ceiling1, D(units) * mark / 10**9),
                ("Opening P50", floor50, ceiling50, median("open", units)),
            ):
                print(
                    f"{regime}: buyer ceiling {high:.6f}, writer floor {low:.6f}, "
                    f"two-party surplus {high - low:.6f}, opening bill {bill:.6f}, "
                    f"remaining {high - low - bill:.6f} USDC"
                )
    print(
        "Verified signed Safe bid, ordinary full spot and RangeCall plus top-up, both seller exits, and buyer gas costs."
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--terms", choices=["quote", "original", "repriced"], default="quote")
    ap.add_argument("--verify", type=Path, help="verify a funded sample offline")
    ap.add_argument(
        "--hybrid",
        action="store_true",
        help="choose full and top-up across all four v3 tiers and both ordinary v4 pools",
    )
    args = ap.parse_args()
    if args.verify:
        verify(json.loads(args.verify.read_text()))
        return
    if args.hybrid and args.terms == "quote":
        ap.error("--hybrid requires --terms original or repriced to initialize the matched twin")
    data = json.loads((f.ROOT / "research/v4-holdout/results.json").read_text())
    row = next(d["call"]["119"] for d in data["daily"] if d["call"]["119"]["exactOutcome"] == "exercise")
    assert row["closeBlock"] == 26_423_850
    with f.fork(row["closeBlock"]) as n:
        block = n.rpc("eth_getBlockByNumber", "latest", False)
        assert block["hash"] == f.CLOSE_HASH
        pristine = census(n)
        if args.terms == "quote":
            print(json.dumps(pristine, indent=2))
            return
        study = VenueStudy(pristine, args.terms, args.hybrid)
        result = f.run(n, row, safe_batch=True, study=study, fund_setup=study.seed)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
