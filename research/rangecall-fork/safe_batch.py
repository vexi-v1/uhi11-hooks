"""Existing Safe v1.4.1 and Uniswap v4 Universal Router, on the private pinned fork only."""

from decimal import Decimal
import json

SAFE = "0x41675C099F32341bf84BFc5382aF534df5C7461a"
FACTORY = "0x4e1DCf7AD4e460CfD30791CCC4F9c8a4f820ec67"
MULTI = "0x9641d764fc13c8B624c04430C7356C1C7C8102e2"
ROUTER = "0x66a9893cc07d91d95644aedd05d03f95e1dba8af"
PERMIT2 = "0x000000000022D473030F116dDEE9F6B43aC78BA3"
EXPECTED = {
    SAFE: "0x1fe2df852ba3299d6534ef416eefa406e56ced995bca886ab7a553e6d0c5e1c4",
    FACTORY: "0x50c3cdc4074750a7a974204a716c999edd37482f907608d960b2b025ee0b3317",
    MULTI: "0xecd5bd14a08c5d2122379900b2f272bdf107a7e92423c10dd5fe3254386c9939",
    ROUTER: "0x6a5f46971b50c6e1b7eef97902311444e479d734e4f80ad88367783cf373fe7f",
    PERMIT2: "0xc67d1657868aa5146eaf24fb879fb1fdec3d2d493b3683a61c9c2f4fb2851131",
}
SAFE_TX = "execTransaction(address,uint256,bytes,uint8,uint256,uint256,uint256,address,address,bytes)"
SAFE_FIELDS = [
    ("to", "address"),
    ("value", "uint256"),
    ("data", "bytes"),
    ("operation", "uint8"),
    ("safeTxGas", "uint256"),
    ("baseGas", "uint256"),
    ("gasPrice", "uint256"),
    ("gasToken", "address"),
    ("refundReceiver", "address"),
    ("nonce", "uint256"),
]


class SafeHolder:
    def __init__(self, context, node, owner, read, *, reference_block=26_423_850):
        self.f, self.n, self.owner, self.read = context, node, owner, read
        d = self.f.demo
        self.code = {}
        for addr, expected in EXPECTED.items():
            code = self.n.rpc("eth_getCode", addr, hex(reference_block))
            assert code != "0x" and d.cast("keccak", code) == expected
            self.code[addr] = dict(codeBytes=(len(code) - 2) // 2, keccak=expected)
        assert self.read(ROUTER, "poolManager()")[0] == int(self.f.MANAGER, 16)
        initializer = d.calldata(
            "setup(address[],uint256,address,bytes,address,address,uint256,address)",
            f"[{owner}]",
            1,
            d.ZERO,
            "0x",
            d.ZERO,
            d.ZERO,
            0,
            d.ZERO,
        )
        receipt = node.invoke(
            "safe.create", owner, FACTORY, "createProxyWithNonce(address,bytes,uint256)", SAFE, initializer, 1
        )
        topic = d.cast("keccak", "ProxyCreation(address,address)")
        (log,) = [
            l for l in receipt["logs"] if l["address"].lower() == FACTORY.lower() and l["topics"][0] == topic
        ]
        addr_word = log["topics"][1] if len(log["topics"]) > 1 else log["data"][0:66]
        self.address = "0x" + addr_word[-40:]
        assert self.read(self.address, "masterCopy()")[0] == int(SAFE, 16)
        assert self.read(self.address, "getOwners()") == [32, 1, int(owner, 16)]
        assert self.read(self.address, "getThreshold()") == [1] and self.nonce() == 0
        self.envelopes = {}

    def nonce(self):
        return self.read(self.address, "nonce()")[0]

    def execute(self, label, to, data, operation=0, reject=False):
        d, n = self.f.demo, self.n
        nonce = self.nonce()
        values = (to, 0, data, operation, 0, 0, 0, d.ZERO, d.ZERO, nonce)
        types = {
            "SafeTx": [dict(name=k, type=t) for k, t in SAFE_FIELDS],
            "EIP712Domain": [
                dict(name="chainId", type="uint256"),
                dict(name="verifyingContract", type="address"),
            ],
        }
        typed = dict(
            types=types,
            primaryType="SafeTx",
            domain=dict(chainId=31337, verifyingContract=self.address),
            message={k: v for (k, _), v in zip(SAFE_FIELDS, values)},
        )
        assert n.rpc("eth_chainId") == "0x7a69" and self.owner in n.actors
        sig = n.rpc("eth_signTypedData_v4", self.owner, json.dumps(typed))
        if int(sig[-2:], 16) < 2:
            sig = sig[:-2] + f"{27 + int(sig[-2:], 16):02x}"
        txhash = n.call(
            self.owner,
            self.address,
            "getTransactionHash(address,uint256,bytes,uint8,uint256,uint256,uint256,address,address,uint256)",
            *values,
        )
        if reject:
            from safe_rollback import rejected_envelope

            return rejected_envelope(self, d.calldata(SAFE_TX, *values[:-1], sig), txhash, sig, nonce)
        receipt = n.invoke(label, self.owner, self.address, SAFE_TX, *values[:-1], sig)
        topic = d.cast("keccak", "ExecutionSuccess(bytes32,uint256)")
        assert any(
            l["address"].lower() == self.address.lower() and l["topics"][:2] == [topic, txhash]
            for l in receipt["logs"]
        )
        assert self.nonce() == nonce + 1
        item = n.receipts[label]
        item["rawSigned"] = n.rpc("eth_getRawTransactionByHash", item["hash"])
        item["receipt"] = receipt
        recovered = self.f.verify_envelope(item)
        assert recovered["to"].lower() == self.address.lower()
        self.envelopes[label] = dict(nonce=nonce, innerHash=txhash, signature=sig)
        return receipt

    def batch(self, label, calls, reject=False):
        # Safe MultiSend packed records are (uint8 call,address,uint256 value,uint256 length,bytes).
        payload = ""
        for to, data in calls:
            body = data[2:]
            payload += "00" + to[2:].lower() + "00" * 32 + f"{len(body) // 2:064x}" + body
        return self.execute(
            label, MULTI, self.f.demo.calldata("multiSend(bytes)", "0x" + payload), 1, reject=reject
        )

    def approve(self, hook, cap, amount=2000 * 10**6):
        d = self.f.demo
        self.batch(
            "safe.approvals",
            [
                (self.f.USDC, d.calldata("approve(address,uint256)", hook, amount)),
                (self.f.USDC, d.calldata("approve(address,uint256)", PERMIT2, amount)),
                (
                    PERMIT2,
                    d.calldata("approve(address,address,uint160,uint48)", self.f.USDC, ROUTER, amount, cap),
                ),
            ],
        )
        assert self.read(self.f.USDC, "allowance(address,address)", self.address, hook)[0] == amount
        assert self.read(self.f.USDC, "allowance(address,address)", self.address, PERMIT2)[0] == amount
        assert self.read(PERMIT2, "allowance(address,address,address)", self.address, self.f.USDC, ROUTER)[
            :2
        ] == [amount, cap]

    def router(self, key, quantity, maximum, deadline):
        d = self.f.demo

        def abi(signature, *args):
            return d.cast("abi-encode", "x(" + signature + ")", *args)

        swap = abi(f"({d.KEY},bool,uint128,uint128,bytes)", f"({key},true,{quantity},{maximum},0x)")
        settle = abi("address,uint256", self.f.USDC, maximum)
        take = abi("address,uint256", self.f.WETH, quantity)
        plan = abi("bytes,bytes[]", "0x080c0f", f"[{swap},{settle},{take}]")
        return d.calldata("execute(bytes,bytes[],uint256)", "0x10", f"[{plan}]", deadline)

    def decide(
        self, hook, lens, markets, quote, wallet, quantity, mark, anchors, premium, writer, plain_exit, presenter=None
    ):
        d, n = self.f.demo, self.n
        parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
        parent_time = n.timestamp
        safe = self.address
        right = lambda: self.read(hook, "balanceOf(address,uint256)", safe, 1)[0]
        native = lambda: int(n.rpc("eth_getBalance", self.owner, "latest"), 16)

        def pool_state(key):
            pool_id = self.f.pool_id(key)
            return dict(
                poolId=pool_id,
                slot0=self.read(self.f.STATE, "getSlot0(bytes32)", pool_id),
                liquidity=self.read(self.f.STATE, "getLiquidity(bytes32)", pool_id)[0],
            )

        states = {venue: pool_state(key) for venue, key in markets.items()}

        def start():
            return dict(
                wallet=wallet(safe),
                ownerWallet=wallet(self.owner),
                right=right(),
                safeNonce=self.nonce(),
                ownerNonce=n.rpc("eth_getTransactionCount", self.owner, "latest"),
                ownerWei=native(),
                pools={venue: pool_state(key) for venue, key in markets.items()},
            )

        initial = start()
        assert initial["right"] == 1 and initial["ownerWallet"] == [0, 0]
        inventory = self.read(hook, "quote(uint256)", 1)[2]
        assert 0 < inventory < quantity
        plans = None
        if presenter is not None:
            from safe_plans import execute_plan, holder_plans
            plans = holder_plans(self, hook, lens, quantity, states["twin"]["poolId"], parent)
        writer_before = wallet(writer)
        result = {}
        spreads = {}
        exercises = {}
        for buy in (inventory, 0):
            encoded = n.call(
                safe, lens, "prepareExerciseWithMinBase(address,uint256,uint128,uint128,uint16,bytes)",
                hook, 1, buy, buy, 0, "0x",
            )
            words = d.words(encoded)
            assert words[0] == buy
            raw = bytes.fromhex(encoded[2:])
            offset = words[7]
            length = int.from_bytes(raw[offset : offset + 32], "big")
            calldata = "0x" + raw[offset + 32 : offset + 32 + length].hex()
            exercises[buy] = (words[1], words[2], calldata)
        selected = presenter.before_sign(initial, plans, anchors["close"]["block"]) if plans else None
        for venue, key in markets.items():
            full_spot = quote(key, quantity)
            routes = [("split", inventory), ("cashSpot", 0)]
            if venue == "twin" and selected == "safe.twin.cashSpot":
                routes.reverse()
            for route, buy in routes:
                label = f"safe.{venue}.{route}"
                snapshot = n.rpc("evm_snapshot")
                claim, strike, exercise = exercises[buy]
                rem = quantity - buy
                maximum, quoter_gas = full_spot if buy == 0 else quote(key, rem)
                focal = label == selected
                if focal:
                    assert not result
                    receipt = execute_plan(self, label, plans[label])
                else:
                    receipt = self.batch(
                        label, [(hook, exercise), (ROUTER, self.router(key, rem, maximum, parent_time + 120))]
                    )
                item = n.receipts[label]
                after = start()
                assert item["parentHash"] == parent and item["timestamp"] == parent_time + 1
                assert (
                    after["right"] == 0
                    and after["safeNonce"] == initial["safeNonce"] + 1
                    and after["ownerWallet"] == initial["ownerWallet"]
                )
                assert after["wallet"] == [
                    initial["wallet"][0] + quantity,
                    initial["wallet"][1] + claim - strike - maximum,
                ]
                assert initial["ownerWei"] - after["ownerWei"] == item["gasUsed"] * self.f.GAS_PRICE
                erc20 = d.cast("keccak", "Transfer(address,address,uint256)")

                def transfer(token, party, out):
                    idx = 1 if out else 2
                    return sum(
                        int(l["data"], 16)
                        for l in receipt["logs"]
                        if l["address"].lower() == token.lower()
                        and len(l["topics"]) == 3
                        and l["topics"][0] == erc20
                        and int(l["topics"][idx], 16) == int(party, 16)
                    )

                for token, i in [(self.f.WETH, 0), (self.f.USDC, 1)]:
                    net = transfer(token, safe, False) - transfer(token, safe, True)
                    assert net == after["wallet"][i] - initial["wallet"][i]
                swap_event = d.cast(
                    "keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)"
                )
                (swap,) = [
                    l
                    for l in receipt["logs"]
                    if l["address"].lower() == self.f.MANAGER.lower()
                    and l["topics"][:2] == [swap_event, states[venue]["poolId"]]
                ]
                delta0, delta1 = d.words(swap["data"])[:2]
                assert delta0 - 2**256 == -maximum and delta1 == rem
                result[label] = dict(
                    after=after,
                    baseFromRange=buy,
                    baseFromSpot=rem,
                    officialQuoteUSDC=maximum,
                    quoterInternalGas=quoter_gas,
                    claim=claim,
                    strike=strike,
                    netUSDC=initial["wallet"][1] - after["wallet"][1],
                    gasUsed=item["gasUsed"],
                )
                assert wallet(writer) == writer_before
                if focal:
                    presenter.after_mined(label, item, initial, after)
                if route == "split":
                    redeemable = d.words(n.call(writer, hook, "redeem(uint256)", 1))
                    n.invoke("writer.redeem." + venue, writer, hook, "redeem(uint256)", 1)
                    writer_after = wallet(writer)
                    assert writer_after == [a + b for a, b in zip(writer_before, redeemable)]
                    result[label]["writer"] = dict(
                        beforeExercise=writer_before,
                        afterExercise=writer_before,
                        redeemable=redeemable,
                        afterRedemption=writer_after,
                    )
                    if venue == "historical":
                        after_historical = plain_exit("plain.afterHistoricalSplit")
                assert n.rpc("evm_revert", snapshot)
                n.timestamp = parent_time
                assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent and start() == initial
                if focal:
                    print("Fork restored. Remaining routes and LP withdrawals are comparison controls.", flush=True)
            physical, cash = [result[f"safe.{venue}.{route}"] for route in ("split", "cashSpot")]
            assert physical["claim"] == cash["claim"]
            token_saving = cash["netUSDC"] - physical["netUSDC"]
            gas_saving = cash["gasUsed"] - physical["gasUsed"]
            spreads[venue] = dict(
                rawUSDCSaving=token_saving,
                gasSaving=gas_saving,
                savingsAt1GweiUSDC=str(Decimal(token_saving) / 10**6 + Decimal(gas_saving) * mark / 10**9),
            )
        # Mine this comparison only after the focal receipt. Each control starts on its own sibling branch.
        snapshot = n.rpc("evm_snapshot")
        plain = plain_exit("plain.sameMarkWithdrawal")
        assert n.rpc("evm_revert", snapshot)
        n.timestamp = parent_time
        assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent and start() == initial
        assert after_historical["proceeds"] == plain["proceeds"]
        plain_base, plain_quote = plain["proceeds"]
        for venue in markets:
            split = result[f"safe.{venue}.split"]
            base, quote_received = split["writer"]["redeemable"]
            assert base == plain_base - split["baseFromRange"]
            assert quote_received == plain_quote + premium + split["strike"] - split["claim"]
            split["writer"]["markedDifferenceUSDC"] = str(
                Decimal(base - plain_base) * mark / 10**18 + Decimal(quote_received - plain_quote) / 10**6
            )
        from safe_rollback import measure

        rejection = measure(self, hook, markets["twin"], quantity, result["safe.twin.split"], initial, start)
        presentation = {}
        if plans is not None:
            presentation["presentationPlans"] = plans
            presentation["presentationSelection"] = dict(
                route=selected,
                safeTransactionHash=plans[selected]["safeTransactionHash"],
                transactionHash=n.receipts[selected]["hash"],
                settlementOrder=list(result),
            )
        return dict(
            **presentation,
            rejection=rejection,
            chainId=31337,
            reference=anchors,
            contracts=self.code,
            safe=self.address,
            owner=self.owner,
            manager=self.f.MANAGER,
            quoter=self.f.QUOTER,
            ordinaryPoolId=self.f.HISTORICAL_POOL_ID,
            hook=hook,
            parent=parent,
            decisionUtc=parent_time + 1,
            initial=initial,
            target=quantity,
            premiumUSDC=premium,
            outcomes=result,
            spreads=spreads,
            plainWriterControl=plain,
            gasPriceWei=self.f.GAS_PRICE,
            closingUSDCperWETH=str(mark),
            safeSignatures=self.envelopes,
            receipts=n.receipts,
        )


def verify_settlement_legs(f, item, sample, result, swap, display):
    """Match the two calls to their ordered token movements in one local receipt."""
    d = f.demo
    safe, manager = int(sample["safe"], 16), int(f.MANAGER, 16)
    logs = item["receipt"]["logs"]
    indices = [int(log["logIndex"], 16) for log in logs]
    assert indices == sorted(set(indices))
    assert all(log["transactionHash"] == item["hash"] and log["blockHash"] == item["blockHash"] for log in logs)

    signature = d.cast("keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)")
    topics = [signature, f"0x{1:064x}", f"0x{safe:064x}"]
    (exercise,) = [log for log in logs if log["address"].lower() == sample["hook"].lower() and log["topics"] == topics]
    bought, strike, claim, price = d.words(exercise["data"])
    assert [bought, strike, claim] == [result["baseFromRange"], result["strike"], result["claim"]]
    assert price == sample["initial"]["pools"]["twin"]["slot0"][0]
    assert int(swap["topics"][2], 16) == int(ROUTER, 16)
    exercise_index, swap_index = (int(log["logIndex"], 16) for log in (exercise, swap))
    assert exercise_index < swap_index

    weth, usdc = f.WETH.lower(), f.USDC.lower()
    transfer = d.cast("keccak", "Transfer(address,address,uint256)")
    range_moves, spot_moves = [], []
    for index, log in zip(indices, logs):
        addr, topics = log["address"].lower(), log["topics"]
        if addr not in (weth, usdc) or len(topics) != 3 or topics[0] != transfer:
            continue
        sender, receiver = (int(t, 16) for t in topics[1:])
        if safe not in (sender, receiver):
            continue
        assert index < exercise_index or index > swap_index
        move = (addr, sender, receiver, int(log["data"], 16))
        (range_moves if index < exercise_index else spot_moves).append(move)

    expected_range = [(weth, manager, safe, bought)] if bought else []
    if strike != claim:
        sender, receiver = (safe, manager) if strike > claim else (manager, safe)
        expected_range.append((usdc, sender, receiver, abs(strike - claim)))
    assert sorted(range_moves) == sorted(expected_range), "Safe transfers disagree with the exercise"
    expected_spot = [(usdc, safe, manager, result["officialQuoteUSDC"]), (weth, manager, safe, result["baseFromSpot"])]
    assert sorted(spot_moves) == sorted(expected_spot), "Safe transfers disagree with the ordinary swap"
    if display:
        print(f"Chain 31337 receipt log {exercise_index} Exercised | {Decimal(bought).scaleb(-18):f} WETH from inventory | "
              f"{Decimal(strike).scaleb(-6):f} USDC strike | {Decimal(claim).scaleb(-6):f} USDC claim")
        print(f"Receipt log {swap_index} Swap | {Decimal(result['baseFromSpot']).scaleb(-18):f} WETH from spot | "
              f"{Decimal(result['officialQuoteUSDC']).scaleb(-6):f} USDC paid | pool {swap['topics'][1]}")


def verify(f, sample):
    """Verify outer signatures, owner EIP-712 signatures, Safe events and ERC-20 transfers offline."""
    d = f.demo
    owner, safe = sample["owner"].lower(), sample["safe"].lower()
    initial = sample["initial"]
    assert sample["chainId"] == 31337 and initial["right"] == 1
    assert all(label in sample["safeSignatures"] and sample["receipts"][label].get("rawSigned")
               for label in sample["outcomes"]), "Missing signed settlement"
    assert {k: v["keccak"] for k, v in sample["contracts"].items()} == EXPECTED
    if "presentationSelection" in sample:
        selection = sample["presentationSelection"]
        selected = selection["route"]
        plans = sample["presentationPlans"]
        from safe_plans import ROUTES
        assert selected in ROUTES and set(plans) == set(ROUTES)
        assert set(plans) <= sample["outcomes"].keys()
        other, = set(ROUTES) - {selected}
        assert selection["settlementOrder"] == [selected, other, "safe.historical.split", "safe.historical.cashSpot"]
        assert selection["safeTransactionHash"] == plans[selected]["safeTransactionHash"]
        assert selection["safeTransactionHash"] == sample["safeSignatures"][selected]["innerHash"]
        assert selection["safeTransactionHash"] != plans[other]["safeTransactionHash"]
        item = sample["receipts"][selected]
        assert item["rawSigned"] and selection["transactionHash"] == item["hash"] == item["receipt"]["transactionHash"]
    type_hash = d.cast("keccak", "SafeTx(" + ",".join(f"{t} {k}" for k, t in SAFE_FIELDS) + ")")
    domain_hash = d.cast("keccak", "EIP712Domain(uint256 chainId,address verifyingContract)")
    domain = d.cast("keccak", d.cast("abi-encode", "d(bytes32,uint256,address)", domain_hash, 31337, safe))
    success = d.cast("keccak", "ExecutionSuccess(bytes32,uint256)")
    transfer = d.cast("keccak", "Transfer(address,address,uint256)")
    right_transfer = d.cast("keccak", "Transfer(address,address,address,uint256,uint256)")

    def check_right(receipt, sender, recipient):
        topics = [right_transfer, *(f"0x{value:064x}" for value in (sender, recipient, 1))]
        (event,) = [
            log
            for log in receipt["logs"]
            if log["address"].lower() == sample["hook"].lower() and log["topics"] == topics
        ]
        assert d.words(event["data"]) == [int(safe, 16), 1]

    def token_net(receipt, token, actor):
        net = 0
        for log in receipt["logs"]:
            topics = log["topics"]
            if log["address"].lower() != token.lower() or len(topics) != 3 or topics[0] != transfer:
                continue
            src, dst = [int(t, 16) == int(actor, 16) for t in topics[1:]]
            net += (int(dst) - int(src)) * int(log["data"], 16)
        return net

    def dynamic(body, offset):
        size = int.from_bytes(body[offset : offset + 32], "big")
        return "0x" + body[offset + 32 : offset + 32 + size].hex()

    with d.fresh_node() as verifier:  # EVM's built-in ecrecover only; no fork or external calls.
        items = dict(sample["receipts"])
        signatures = dict(sample["safeSignatures"])
        tight = "safe.twin.tightLimit"
        if "rejection" in sample:
            items[tight] = sample["rejection"]["signed"]
            signatures[tight] = items[tight]["safeSignature"]
        for label, item in items.items():
            if "rawSigned" not in item:
                continue
            decoded = f.verify_envelope(item)
            receipt = item["receipt"]
            assert receipt["transactionHash"] == item["hash"] and receipt["blockHash"] == item["blockHash"]
            assert receipt["status"] == ("0x0" if label == tight else "0x1")
            assert int(receipt["gasUsed"], 16) == item["gasUsed"]
            assert (
                receipt["from"].lower() == decoded["signer"].lower()
                and receipt["to"].lower() == decoded["to"].lower()
            )
            if label not in signatures:
                continue
            assert decoded["signer"].lower() == owner and decoded["to"].lower() == safe
            signed = signatures[label]
            call_data = decoded["input"]
            assert call_data[:10] == d.cast("sig", SAFE_TX)
            body = bytes.fromhex(call_data[10:])
            words = [int.from_bytes(body[i : i + 32], "big") for i in range(0, 320, 32)]
            to = f"0x{words[0]:040x}"
            data = dynamic(body, words[2])
            signature = dynamic(body, words[9])
            assert signature == signed["signature"]
            if label in sample.get("presentationPlans", {}):
                plan = sample["presentationPlans"][label]
                unsigned = plan["safeTransaction"]
                assert plan["block"]["hash"] == sample["parent"] == item["parentHash"]
                assert plan["safeTransactionHash"] == signed["innerHash"] and plan["chainId"] == sample["chainId"]
                assert int(unsigned["nonce"]) == int(plan["safeNonce"]) == signed["nonce"] == initial["safeNonce"]
                assert unsigned["to"].lower() == to and unsigned["data"] == data and unsigned["operation"] == words[3]
                assert [int(unsigned[k]) for k in ("value", "safeTxGas", "baseGas", "gasPrice")] == [words[i] for i in (1, 4, 5, 6)]
                assert [int(unsigned[k], 16) for k in ("gasToken", "refundReceiver")] == words[7:9]
            assert [words[i] for i in (1, 4, 5, 6, 7, 8)] == [0] * 6
            encoded = d.cast(
                "abi-encode",
                "s(bytes32,address,uint256,bytes32,uint8,uint256,uint256,uint256,address,address,uint256)",
                type_hash,
                to,
                0,
                d.cast("keccak", data),
                words[3],
                0,
                0,
                0,
                d.ZERO,
                d.ZERO,
                signed["nonce"],
            )
            digest = d.cast("keccak", "0x1901" + domain[2:] + d.cast("keccak", encoded)[2:])
            assert digest == signed["innerHash"]
            ecrecover_data = digest + f"{int(signature[-2:], 16):064x}" + signature[2:130]
            recovered = verifier.rpc(
                "eth_call", dict(to="0x" + "00" * 19 + "01", data=ecrecover_data), "latest"
            )
            assert int(recovered, 16) == int(owner, 16)
            if label == "safe.twin.split":
                successful_batch = data
            if label == tight:
                from safe_rollback import verify_rejection

                assert words[3] == 1 and to.lower() == MULTI.lower()
                verify_rejection(f, sample, data, successful_batch)
                continue
            assert any(
                l["address"].lower() == safe and l["topics"][:2] == [success, digest] for l in receipt["logs"]
            )
            if label == "safe.bid":
                assert words[3] == 0 and to.lower() == sample["hook"].lower()
                assert data == d.calldata("bid(uint256,uint256,address)", 1, 10 * 10**6, safe)
                assert token_net(receipt, f.USDC, safe) == -sample["premiumUSDC"]
                check_right(receipt, 0, int(safe, 16))
            if label not in sample["outcomes"]:
                continue
            result = sample["outcomes"][label]
            check_right(receipt, int(safe, 16), 0)
            assert (
                to.lower() == MULTI.lower()
                and words[3] == 1
                and data[:10] == d.cast("sig", "multiSend(bytes)")
            )
            wrapped = bytes.fromhex(data[10:])
            packed = bytes.fromhex(dynamic(wrapped, 32)[2:])
            calls = []
            while packed:
                assert len(packed) >= 85 and packed[0] == 0 and int.from_bytes(packed[21:53], "big") == 0
                length = int.from_bytes(packed[53:85], "big")
                assert len(packed) >= 85 + length
                calls.append(("0x" + packed[1:21].hex(), "0x" + packed[85 : 85 + length].hex()))
                packed = packed[85 + length :]
            assert len(calls) == 2 and calls[0][0] == sample["hook"].lower() and calls[1][0] == ROUTER.lower()
            if label in sample.get("presentationPlans", {}):
                plan = sample["presentationPlans"][label]
                assert plan["simulation"]["status"] == "succeeded" and plan["safe"].lower() == safe
                assert int(plan["netQuoteRaw"]) == result["netUSDC"] and plan["block"]["timestamp"] + 1 == item["timestamp"]
                assert [(leg["to"].lower(), leg["data"]) for leg in plan["innerCalls"]] == calls
                assert int(plan["innerCalls"][0]["minimumBaseRaw"]) == result["baseFromRange"]
                assert int(plan["innerCalls"][1]["exactBaseRaw"]) == result["baseFromSpot"]
                assert int(plan["innerCalls"][1]["maximumQuoteRaw"]) == result["officialQuoteUSDC"]
            buy = result["baseFromRange"]
            assert calls[0][1] == d.calldata(
                "exerciseWithMinBase(uint256,uint128,uint128,uint256,uint256,bytes)",
                1,
                buy,
                buy,
                result["claim"],
                result["strike"],
                "0x",
            )
            assert item["parentHash"] == sample["parent"] and item["timestamp"] == sample["decisionUtc"]
            assert signed["nonce"] == initial["safeNonce"] and result["after"]["right"] == 0
            venue = label.split(".")[1]
            pool = initial["pools"][venue]["poolId"]
            swap_topic = d.cast("keccak", "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
            (swap,) = [
                l
                for l in receipt["logs"]
                if l["address"].lower() == f.MANAGER.lower() and l["topics"][:2] == [swap_topic, pool]
            ]
            focus = sample.get("presentationSelection", {}).get("route", "safe.twin.split")
            verify_settlement_legs(f, item, sample, result, swap, display=(label == focus))
            amount0, amount1 = d.words(swap["data"])[:2]
            assert amount0 - 2**256 == -result["officialQuoteUSDC"] and amount1 == result["baseFromSpot"]
            assert (
                buy + amount1 == sample["target"]
                and result["strike"] + result["officialQuoteUSDC"] - result["claim"] == result["netUSDC"]
            )
            assert (
                token_net(receipt, f.WETH, safe) == sample["target"]
                and token_net(receipt, f.USDC, safe) == -result["netUSDC"]
            )
            assert [x - y for x, y in zip(result["after"]["wallet"], initial["wallet"])] == [
                sample["target"],
                -result["netUSDC"],
            ]
            assert (
                initial["ownerWei"] - result["after"]["ownerWei"] == item["gasUsed"] * sample["gasPriceWei"]
            )
            print(
                label,
                item["hash"],
                item["gasUsed"],
                "gas;",
                result["netUSDC"],
                "raw USDC; owner and Safe signatures verified",
            )
    if "presentationSelection" in sample:
        print(f"Selected {selected} | Safe nonce {initial['safeNonce']} | signed transaction {selection['transactionHash']}")
    if sample.get("kind") == "safe-order-uncertainty":
        from order.replay import verify_routes
        verify_routes(sample)
        return
    if sample.get("kind") == "safe-prepared-routes":
        assert set(sample["receipts"]) == set(sample["safeSignatures"]) == set(sample["outcomes"]) == {
            "safe.twin.split", "safe.twin.cashSpot"
        }
        return
    if sample.get("kind") == "safe-entry-control":
        from safe_entry import verify_spot
        verify_spot(f, sample)
        return
    if sample.get("kind") == "safe-spend-limit-control":
        assert set(sample["receipts"]) == {"safe.twin.split"} and "rejection" in sample
        return
    for venue in ("twin", "historical"):
        name = "writer.redeem." + venue
        tx = sample["receipts"][name]
        values = [token_net(tx["receipt"], token, tx["signer"]) for token in (f.WETH, f.USDC)]
        writer = sample["outcomes"]["safe." + venue + ".split"]["writer"]
        assert writer["beforeExercise"] == writer["afterExercise"] == sample["plainWriterControl"]["before"]
        assert [end - start for end, start in zip(writer["afterRedemption"], writer["afterExercise"])] == values
        assert values == writer["redeemable"]
    for name in ("plain.sameMarkWithdrawal", "plain.afterHistoricalSplit"):
        tx = sample["receipts"][name]
        values = [token_net(tx["receipt"], token, tx["signer"]) for token in (f.WETH, f.USDC)]
        ordinary = sample["plainWriterControl"]
        assert [end - start for end, start in zip(ordinary["after"], ordinary["before"])] == values == ordinary["proceeds"]
    verify_writer_fees(f, sample)


def verify_writer_fees(f, sample):
    """Reconcile the two LPs' fee income from the finalist's signed exercise and withdrawals."""
    d = f.demo
    receipts = sample["receipts"]
    modify = d.cast("keccak", "ModifyLiquidity(bytes32,address,int24,int24,int256,bytes32)")
    exercised = d.cast("keccak", "Exercised(uint256,address,uint256,uint256,uint256,uint160)")

    def logs(label, contract, topic):
        return [event for event in receipts[label]["receipt"]["logs"]
                if event["address"].lower() == contract.lower() and event["topics"][0] == topic]

    assert not logs("safe.bid", f.MANAGER, modify)
    (covered,) = logs("safe.twin.split", f.MANAGER, modify)
    (plain,) = logs("plain.sameMarkWithdrawal", f.MANAGER, modify)
    calldata = f.verify_envelope(receipts["plain.sameMarkWithdrawal"])["input"]
    assert calldata[:10] == d.cast("sig", d.MODIFY)
    currency0, currency1, fee, spacing, hook = d.words("0x" + calldata[10:])[:5]
    assert (currency0, currency1, fee, hook) == (int(f.USDC, 16), int(f.WETH, 16), 500, 0)
    assert plain["topics"][1] == sample["initial"]["pools"]["twin"]["poolId"] == f.pool_id(f.key(spacing, d.ZERO))
    assert covered["topics"][1] == f.pool_id(f.key(spacing, sample["hook"]))
    assert int(covered["topics"][2], 16) == int(sample["hook"], 16)
    assert int(plain["topics"][2], 16) == int(receipts["plain.sameMarkWithdrawal"]["receipt"]["to"], 16)
    lo, hi, raw_delta, series = d.words(covered["data"])
    assert series == 1 and d.words(plain["data"]) == [lo, hi, raw_delta, 0]
    assert (lo, hi) == (200840, 201330) and raw_delta >= 2**255
    liquidity = 2**256 - raw_delta

    (exercise,) = logs("safe.twin.split", sample["hook"], exercised)
    assert [int(topic, 16) for topic in exercise["topics"][1:]] == [series, int(sample["safe"], 16)]
    bought, strike, claim, price = d.words(exercise["data"])
    lower, upper = f.sqrt_even_tick(lo), f.sqrt_even_tick(hi)
    assert lower < price < upper and price == sample["initial"]["pools"]["twin"]["slot0"][0]
    assert sample["reference"]["bid"]["slot0"][0] >= upper
    # WETH is currency1. Core rounds both principal amounts down when removing liquidity.
    base = liquidity * (price - lower) // d.Q96
    quote = liquidity * d.Q96 * (upper - price) // upper // price
    assert bought == base and quote >= claim
    plain_base, plain_quote = sample["plainWriterControl"]["proceeds"]
    writer_base, writer_quote = sample["outcomes"]["safe.twin.split"]["writer"]["redeemable"]
    plain_fees = (plain_base - base, plain_quote - quote)
    writer_fees = (writer_base, writer_quote - (quote - claim + strike + sample["premiumUSDC"]))
    assert plain_fees == writer_fees and plain_fees[0] == 0 and plain_fees[1] > 0
    print(f"Writer and ordinary LP each received {Decimal(plain_fees[1]).scaleb(-6):f} USDC in swap fees.")
