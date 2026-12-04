"""Signed no-bid buyer and ordinary LP, paired in either executable order on the same twin."""

from safe_batch import ROUTER, PERMIT2


def spot_authorization(safe, cap):
    n, f = safe.n, safe.f
    d = f.demo
    before = n.timestamp
    snap = n.rpc("evm_snapshot")
    amount = 2000 * 10**6
    safe.batch(
        "joint.approveSpot",
        [
            (f.USDC, d.calldata("approve(address,uint256)", PERMIT2, amount)),
            (PERMIT2, d.calldata("approve(address,address,uint160,uint48)", f.USDC, ROUTER, amount, cap)),
        ],
    )
    assert n.rpc("evm_revert", snap)
    n.timestamp = before


def control(safe, hook, key, close, wallet, quote, ordinary_exit, quantity):
    f, n = safe.f, safe.n
    d = f.demo
    before = n.timestamp
    pre_bid = n.rpc("evm_snapshot")
    before_bid = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    before_wallet = wallet(safe.address)
    right = lambda: safe.read(hook, "balanceOf(address,uint256)", safe.address, 1)[0]
    assert before_wallet == [0, 2000 * 10**6] and right() == 0
    close()
    time = n.timestamp
    parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
    pool_id = f.pool_id(key)
    state = lambda: safe.read(f.STATE, "getSlot0(bytes32)", pool_id)
    depth = lambda: safe.read(f.STATE, "getLiquidity(bytes32)", pool_id)[0]
    orig_state = state()
    orig_depth = depth()
    rows = {}
    for order in ("buyerFirst", "writerFirst"):
        snapshot = n.rpc("evm_snapshot")
        label = "joint." + order
        if order == "writerFirst":
            plain = ordinary_exit(label + ".withdraw")
        quoted = quote(key, quantity)[0]
        pool_before = state()
        depth_before = depth()
        receipt = safe.execute(label + ".spot", ROUTER, safe.router(key, quantity, quoted, n.timestamp + 120))
        balance = wallet(safe.address)
        assert (
            before_wallet[1] - balance[1] == quoted
            and balance[0] - before_wallet[0] == quantity
            and right() == 0
        )
        swap = d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
        (trade,) = [
            l
            for l in receipt["logs"]
            if l["address"].lower() == f.MANAGER.lower() and l["topics"][:2] == [swap, pool_id]
        ]
        delta0, delta1 = d.words(trade["data"])[:2]
        assert delta0 - 2**256 == -quoted and delta1 == quantity
        if order == "buyerFirst":
            plain = ordinary_exit(label + ".withdraw")
        spot = n.receipts[label + ".spot"]
        withdraw = n.receipts[label + ".withdraw"]
        first, second = (spot, withdraw) if order == "buyerFirst" else (withdraw, spot)
        assert first["parentHash"] == parent and second["parentHash"] == first["blockHash"]
        rows[order] = dict(
            quoted=quoted,
            safeBefore=before_wallet,
            safeAfter=balance,
            ordinary=plain,
            ordinaryDepthAtSpot=depth_before,
            ordinarySlot0AtSpot=pool_before,
            spot=spot["hash"],
            withdraw=withdraw["hash"],
            right=right(),
        )
        assert n.rpc("evm_revert", snapshot)
        n.timestamp = time
        assert (
            state() == orig_state
            and depth() == orig_depth
            and n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent
        )
    assert n.rpc("evm_revert", pre_bid)
    n.timestamp = before
    assert (
        n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == before_bid
        and wallet(safe.address) == before_wallet
        and right() == 0
    )
    return dict(beforeBidParent=before_bid, decisionParent=parent, decisionTime=time + 1, rows=rows)


def topup_background_only(safe, hook, key, primary, wallet, quote, ordinary_exit):
    """Remove the independent twin position before the option buyer's small residual purchase."""
    from decimal import Decimal as D

    f, n = safe.f, safe.n
    d = f.demo
    t = n.timestamp
    snapshot = n.rpc("evm_snapshot")
    before = wallet(safe.address)
    third = ordinary_exit("joint.independentBeforeTopup.withdraw")
    rem = primary["baseFromSpot"]
    buy = primary["baseFromRange"]
    ask = quote(key, rem)[0]
    claim = primary["claim"]
    strike = primary["strike"]
    hook_leg = d.calldata(
        "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)", 1, buy, buy, claim, strike, "0x"
    )
    safe.batch(
        "joint.splitOnBackground", [(hook, hook_leg), (ROUTER, safe.router(key, rem, ask, n.timestamp + 120))]
    )
    after = wallet(safe.address)
    assert after[0] - before[0] == buy + rem and before[1] - after[1] == strike - claim + ask
    assert safe.read(hook, "balanceOf(address,uint256)", safe.address, 1)[0] == 0
    assert n.rpc("evm_revert", snapshot)
    n.timestamp = t
    assert wallet(safe.address) == before
    return dict(
        thirdPartyExit=third,
        spot=ask,
        total=before[1] - after[1],
        after=after,
        addedUSDCAtoms=ask - primary["officialQuoteUSDC"],
    )


def signed(f, n, label, receipt):
    item = n.receipts[label]
    if "rawSigned" not in item:
        item["receipt"] = receipt
        item["rawSigned"] = n.rpc("eth_getRawTransactionByHash", item["hash"])
    parsed = f.verify_envelope(item)
    assert parsed["to"].lower() == receipt["to"].lower()
    return item


class JointStudy:
    def __init__(self, reserve_bps, max_bid):
        self.reserve_bps = reserve_bps
        self.max_bid = max_bid

    measure_spot_approval = staticmethod(spot_authorization)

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
        from decimal import Decimal as D

        f, n = safe.f, safe.n
        d = f.demo
        quantity = 750_000_000_000_000_000

        def ordinary_exit(label):
            before = wallet(plain_lp)
            receipt = withdraw_plain(label)
            signed(f, n, label, receipt)
            after = wallet(plain_lp)
            return dict(before=before, after=after, proceeds=[a - b for a, b in zip(after, before)])

        ctl = control(
            safe, hook, plain, lambda: close_twins("jointNoBid"), wallet, quote, ordinary_exit, quantity
        )
        initial = wallet(safe.address)
        assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == ctl["beforeBidParent"]
        bid_receipt = safe.execute(
            "safe.bid", hook, d.calldata("bid(uint256,uint256,address)", 1, self.max_bid, safe.address)
        )
        premium = initial[1] - wallet(safe.address)[1]
        assert 0 < premium <= self.max_bid and safe.read(
            hook, "balanceOf(address,uint256)", safe.address, 1
        ) == [1]
        sold_topic = d.cast("keccak", "Sold(uint256,address,address,uint256,uint256,uint256)")
        (sold,) = [
            l
            for l in bid_receipt["logs"]
            if l["address"].lower() == hook.lower() and l["topics"][0] == sold_topic
        ]
        received, base, notional = d.words(sold["data"])
        assert received == premium and n.receipts["safe.bid"]["timestamp"] == epoch + 7151
        assert base == 999999999999999643 and notional == 1_806_285_308
        close_twins("jointOption")
        decision_time = n.timestamp
        parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
        assert decision_time + 1 == ctl["decisionTime"]
        orig_slot = safe.read(f.STATE, "getSlot0(bytes32)", f.pool_id(plain))
        assert orig_slot == ctl["rows"]["buyerFirst"]["ordinarySlot0AtSpot"]
        buy = safe.read(hook, "quote(uint256)", 1)[2]
        data = n.call(
            safe.address,
            lens,
            "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)",
            hook,
            1,
            buy,
            buy,
            0,
            "0x",
        )
        bought, claim, strike = d.words(data)[:3]
        assert buy == bought and 0 < buy < quantity
        tail = quantity - buy
        primary = dict(
            baseFromRange=buy,
            baseFromSpot=tail,
            claim=claim,
            strike=strike,
            officialQuoteUSDC=quote(plain, tail)[0],
        )
        mark = D(10) ** 12 * (D(d.Q96) / orig_slot[0]) ** 2
        alt = topup_background_only(safe, hook, plain, primary, wallet, quote, ordinary_exit)
        before = wallet(safe.address)
        writer_before = wallet(writer)
        call = d.calldata(
            "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)",
            1,
            buy,
            buy,
            claim,
            strike,
            "0x",
        )
        raw = bytes.fromhex(data[2:])
        off = d.words(data)[7]
        ln = int.from_bytes(raw[off : off + 32], "big")
        assert call == "0x" + raw[off + 32 : off + 32 + ln].hex()
        safe.batch(
            "safe.twin.split",
            [
                (hook, call),
                (ROUTER, safe.router(plain, tail, primary["officialQuoteUSDC"], decision_time + 120)),
            ],
        )
        assert n.receipts["safe.twin.split"]["parentHash"] == parent
        right = safe.read(hook, "balanceOf(address,uint256)", safe.address, 1)[0]
        after = wallet(safe.address)
        assert right == 0 and wallet(writer) == writer_before and after[0] - before[0] == quantity
        assert before[1] - after[1] == strike - claim + primary["officialQuoteUSDC"]
        primary.update(netUSDC=before[1] - after[1], safeBefore=before, safeAfter=after, right=right)
        amt = d.words(n.call(writer, hook, "redeem(uint256)", 1))
        signed(f, n, "writer.redeem.twin", n.invoke("writer.redeem.twin", writer, hook, "redeem(uint256)", 1))
        wa = wallet(writer)
        assert wa == [x + y for x, y in zip(writer_before, amt)]
        pre = ctl["rows"]["writerFirst"]["ordinary"]
        assert amt == [pre["proceeds"][0] - buy, pre["proceeds"][1] + premium + strike - claim]
        extra = ordinary_exit("joint.afterTopup.withdraw")
        primary.update(
            writer=dict(
                beforeExercise=writer_before, afterExercise=writer_before, redeemable=amt, afterRedemption=wa
            ),
            independentOrdinaryLP=extra,
        )
        ctl.update(
            reserveBps=self.reserve_bps,
            bidMaxUSDC=self.max_bid,
            outsideLPExitsFirst=alt,
            soldBase=base,
            soldNotional=notional,
            elapsedAuctionSeconds=3551,
            optionParent=parent,
        )
        # Roles' signed submissions and order receipts; retain gas of shared/deposit setup for separate attribution.
        selected = (
            "joint.",
            "safe.approvals",
            "safe.bid",
            "safe.twin.split",
            "safe.funding",
            "safe.create",
            "approval.writer",
            "approval.plainLP",
            "writer.deposit",
            "plain.deposit",
            "writer.redeem.twin",
        )
        receipts = {k: v for k, v in n.receipts.items() if k.startswith(selected)}
        for label, item in receipts.items():
            if "rawSigned" not in item:
                receipt = n.rpc("eth_getTransactionReceipt", item["hash"])
                signed(f, n, label, receipt)
            decoded = f.verify_envelope(item)
            item["gasLimit"] = int(decoded["gas"], 16)
            item["gasPriceWei"] = int(decoded["gasPrice"], 16)
        return dict(
            safeSignatures=safe.envelopes,
            chainId=31337,
            anchor=anchors["close"],
            safe=safe.address,
            owner=safe.owner,
            hook=hook,
            target=quantity,
            closingUSDCperWETH=str(mark),
            premiumUSDC=premium,
            plainWriterControl=pre,
            outcomes={"safe.twin.split": primary},
            joint=ctl,
            receipts=receipts,
        )
