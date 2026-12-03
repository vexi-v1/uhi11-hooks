"""Complete each previously signed morning budget at the canonical evening markets on a private fork."""

import argparse
from decimal import Decimal
import gzip
import json
from pathlib import Path

from market import CASH, FORK, HERE, TARGET, best, d, f, price, states, v3
from safe_batch import PERMIT2, ROUTER, SafeHolder
from safe_order_proof import event, recover_signed_call, topic
from safe_prepare import router_call

MARKET = HERE / "market.json"
MORNING = HERE.parent / "morning-receipts.json.gz"
ORIGINAL = FORK / "v3/original.json"
FEES = FORK / "fees/results.json"
POLICIES = ("wait", "ask", "ten", "fiveHundred", "full")


def load(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)


def calldata(recipient, row, deadline):
    out, cap, win = (row[k] for k in ("remaining", "closingCost", "winner"))
    if win["protocol"] == "v4":
        return router_call(f.key(10, d.ZERO), True, f.WETH, f.USDC, out, cap, deadline)
    path = f.WETH.lower() + f"{win['fee']:06x}" + f.USDC[2:].lower()
    params = d.cast("abi-encode", "p(address,uint256,uint256,bytes,bool)", recipient, out, cap, path, "true")
    return d.calldata("execute(bytes,bytes[],uint256)", "0x01", f"[{params}]", deadline)


def rate(block):
    return block["baseFeeWei"] + block["effectivePriorityWei"][1]


def mine(m):
    fees = load(FEES)["blocks"]["close"]
    anchor = m["anchors"]["close"]
    f.GAS_PRICE = rate(fees)
    with f.fork(anchor["block"]) as n:
        header = n.rpc("eth_getBlockByNumber", "latest", False)
        assert n.rpc("eth_chainId") == "0x7a69" and header["hash"] == anchor["hash"] == fees["hash"]
        n.timestamp = int(header["timestamp"], 16)
        n.rpc("anvil_setNextBlockBaseFeePerGas", hex(fees["baseFeeWei"]))
        sponsor, owner, *_ = n.actors

        def read(to, sig, *args):
            return d.words(n.call(owner, to, sig, *args))

        safe = SafeHolder(f, n, owner, read, reference_block=anchor["block"])
        assert read(v3.V2, "factory()") == [int(v3.V2_FACTORY, 16)]
        usdc_receipt = n.mine(
            "setup.USDC",
            sponsor,
            v3.V2,
            d.calldata(
                "swapETHForExactTokens(uint256,address[],address,uint256)",
                CASH,
                f"[{f.WETH},{f.USDC}]",
                sponsor,
                n.timestamp + 120,
            ),
            2 * 10**18,
        )
        wrap = n.mine("setup.WETH", sponsor, f.WETH, d.calldata("deposit()"), TARGET)
        assert read(f.WETH, "balanceOf(address)", sponsor)[0] >= TARGET
        close_venues = states(read, anchor)
        assert close_venues == m["venueStates"]["close"]
        needed = [m["rows"][k]["remaining"] for k in POLICIES if m["rows"][k]["remaining"]]
        quoted = price(read, close_venues, needed, exact_input=False)
        for k in POLICIES:
            r = m["rows"][k]
            if r["remaining"]:
                assert quoted[r["remaining"]] == r["closingQuotes"]

        def state():
            return dict(
                tokens=[read(t, "balanceOf(address)", safe.address)[0] for t in (f.WETH, f.USDC)],
                nonce=safe.nonce(),
                payerWei=int(n.rpc("eth_getBalance", owner, "latest"), 16),
                erc20Grant=read(f.USDC, "allowance(address,address)", safe.address, PERMIT2)[0],
                permit=read(PERMIT2, "allowance(address,address,address)", safe.address, f.USDC, ROUTER),
            )

        parent = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
        start = n.timestamp
        samples = {}
        # The morning fixture installed a two-day Permit2 allowance before the two LP seeds and the epoch.
        expiry = load(MORNING)["epoch"] - 3 + 2 * 86400
        assert expiry > start + 120
        for name in POLICIES:
            r = m["rows"][name]
            if not r["remaining"]:
                continue
            snap, ts = n.rpc("evm_snapshot"), n.timestamp
            assert n.rpc("eth_getBlockByNumber", "latest", False)["hash"] == parent
            tokens = [r["morningWETH"], CASH - r["morningSpend"]]
            for token, amount in zip((f.WETH, f.USDC), tokens):
                if amount:
                    n.invoke(
                        "setup.seed." + token,
                        sponsor,
                        token,
                        "transfer(address,uint256)",
                        safe.address,
                        amount,
                    )
            # Rebuild the ordinary grants remaining after the morning exact-input purchase.
            grants = [
                (f.USDC, d.calldata("approve(address,uint256)", PERMIT2, tokens[1])),
                (
                    PERMIT2,
                    d.calldata("approve(address,address,uint160,uint48)", f.USDC, ROUTER, tokens[1], expiry),
                ),
            ]
            if name == "wait":
                safe.batch("setup.grants", grants)
            else:
                for i, (to, data) in enumerate(grants):
                    safe.execute("setup.grant" + str(i), to, data)
            assert states(read, anchor) == close_venues
            before = state()
            assert before["tokens"] == tokens and before["nonce"] == (1 if name == "wait" else 2)
            assert before["erc20Grant"] == tokens[1] and before["permit"] == [tokens[1], expiry, 0]
            deadline = n.timestamp + 120
            decision = n.rpc("eth_getBlockByNumber", "latest", False)["hash"]
            gas_label = "evening." + name
            safe.execute(gas_label, ROUTER, calldata(safe.address, r, deadline))
            tx, auth = n.receipts[gas_label], safe.envelopes[gas_label]
            after = state()
            assert tx["parentHash"] == decision and after["tokens"] == [TARGET, tokens[1] - r["closingCost"]]
            assert after["nonce"] == before["nonce"] + 1
            samples[name] = dict(
                decision=decision, deadline=deadline, before=before, after=after, tx=tx, auth=auth
            )
            assert n.rpc("evm_revert", snap)
            n.timestamp = ts
        assert states(read, anchor) == close_venues
        return dict(
            anchor=anchor,
            payer=owner,
            safe=safe.address,
            parent=parent,
            expiry=expiry,
            seed=dict(sponsor=sponsor, usdc=usdc_receipt["transactionHash"], weth=wrap["transactionHash"]),
            samples=samples,
        )


def gas_usdc(block, gas):
    return Decimal(gas) * rate(block) * Decimal(block["priceUSDCperWETH"]) / 10**18


def verify(m, s):
    morning = load(MORNING)
    original = load(ORIGINAL)
    fees = load(FEES)["blocks"]
    morning_routes = morning["policies"]["v3-and-v4"]["routes"]
    hold = original["hookPlusSpot"]
    assert s["anchor"] == original["anchor"] == m["anchors"]["close"]
    assert morning["source"] == m["anchors"]["bid"]
    assert all(m["anchors"][k]["hash"] == fees[k]["hash"] for k in ("bid", "close"))
    assert m["target"] == TARGET and m["initialUSDC"] == CASH
    for label in ("bid", "close"):
        assert [(v["protocol"], v["fee"]) for v in m["venueStates"][label]] == [
            ("v4", 500),
            *(("v3", tier) for tier in v3.TIERS),
        ]
    for name, row in m["rows"].items():
        if row["remaining"]:
            quotes = row["closingQuotes"]
            assert len(quotes) == 5 and min(quotes) > 0
            assert best(m["venueStates"]["close"], quotes) == (row["closingCost"], row["winner"])
        if name.startswith("extra"):
            assert row["morningSpend"] == int(name[5:]) * 10**6
            assert best(m["venueStates"]["bid"], row["morningQuotes"], exact_input=True) == (
                row["morningWETH"],
                row["morningWinner"],
            )
    assert set(s["samples"]) == set(POLICIES) - {"full"}
    assert s["safe"].lower() != morning["safe"].lower() and s["payer"].lower() != morning["owner"].lower()
    h = m["holder"]
    tail = m["rows"]["holderTail"]
    assert (
        h["physicalNet"] == hold["netUSDC"] == h["strike"] - h["claim"] + tail["closingCost"] < h["cashNet"]
    )
    assert h["cashNet"] == m["rows"]["wait"]["closingCost"] - h["claim"]
    assert h["inventory"] == TARGET - hold["spotWETH"] == TARGET - tail["remaining"]
    assert hold["before"] == morning["bid"]["after"]["tokens"] == [0, CASH - h["premium"]]
    assert morning["bid"]["after"]["right"] == 1 and hold["endRight"] == 0
    assert h["premium"] == original["premium"] and hold["inputUSDC"] == tail["closingCost"]
    assert tail["winner"] == dict(protocol="v3", fee=hold["selectedTier"], pool=hold["pool"].lower())
    trade_topic = d.cast("keccak", "Transfer(address,address,uint256)")

    def compute(entry, close, bidgas, closegas):
        cost = Decimal(entry + close) / 10**6
        a, b = gas_usdc(fees["bid"], bidgas), gas_usdc(fees["close"], closegas)
        return dict(
            entryUSDC=entry,
            closeUSDC=close,
            endUSDC=CASH - entry - close,
            morningGas=bidgas,
            eveningGas=closegas,
            datedGas=str(a + b),
            total=str(cost + a + b),
        )

    out = {
        "right": compute(
            h["premium"], h["physicalNet"], morning["bid"]["signed"]["gasUsed"], hold["signed"]["gasUsed"]
        )
    }
    assert hold["after"] == [TARGET, out["right"]["endUSDC"]]
    with d.fresh_node() as evm:
        for name in POLICIES:
            r = m["rows"][name]
            early = morning_routes.get(name)
            if early:
                assert early["after"]["tokens"] == [r["morningWETH"], CASH - r["morningSpend"]]
            else:
                assert r["morningWETH"] == r["morningSpend"] == 0
            bidgas = early["signed"]["gasUsed"] if early else 0
            assert r["remaining"] == TARGET - r["morningWETH"]
            if name == "full":
                assert r["closingCost"] == r["remaining"] == 0 and r["winner"] is None
                out[name] = compute(r["morningSpend"], 0, bidgas, 0)
                continue
            row = s["samples"][name]
            tx = row["tx"]
            rc = tx["receipt"]
            auth = row["auth"]
            before, after = row["before"], row["after"]
            decoded = f.verify_envelope(tx)
            assert tx["parentHash"] == row["decision"] and row["deadline"] == tx["timestamp"] + 119
            assert rc["blockHash"] == tx["blockHash"] and rc["transactionHash"] == tx["hash"]
            assert rc["to"].lower() == decoded["to"].lower() == s["safe"].lower()
            assert rc["from"].lower() == decoded["signer"].lower() == s["payer"].lower()
            assert int(rc["status"], 16) == tx["status"] == 1 and int(rc["gasUsed"], 16) == tx["gasUsed"]
            assert before["payerWei"] - after["payerWei"] == tx["gasUsed"] * rate(fees["close"])
            assert int(rc["effectiveGasPrice"], 16) == int(decoded["gasPrice"], 16) == rate(fees["close"])
            assert before["tokens"] == [r["morningWETH"], CASH - r["morningSpend"]]
            cap = r["closingCost"]
            assert before["erc20Grant"] == before["tokens"][1] and before["permit"] == [
                before["tokens"][1],
                s["expiry"],
                0,
            ]
            assert (
                after["tokens"] == [TARGET, before["tokens"][1] - cap]
                and after["erc20Grant"] == before["erc20Grant"] - cap
            )
            assert after["permit"] == [before["permit"][0] - cap, *before["permit"][1:]]
            assert before["nonce"] == auth["nonce"] == after["nonce"] - 1 == (1 if name == "wait" else 2)
            data = calldata(s["safe"], r, row["deadline"])
            digest = recover_signed_call(evm, s["safe"], s["payer"], auth, ROUTER, data, 0, decoded["input"])
            event(rc["logs"], s["safe"], d.cast("keccak", "ExecutionSuccess(bytes32,uint256)"), digest)
            destination = r["winner"]["pool"] if r["winner"]["protocol"] == "v3" else f.MANAGER
            for token, src, dst, amount in (
                (f.WETH, destination, s["safe"], r["remaining"]),
                (f.USDC, s["safe"], destination, cap),
            ):
                log = event(rc["logs"], token, trade_topic, topic(src), topic(dst))
                assert int(log["data"], 16) == amount
            out[name] = compute(r["morningSpend"], cap, bidgas, tx["gasUsed"])
            assert out[name]["endUSDC"] == after["tokens"][1]
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--out", type=Path)
    g.add_argument("--verify", type=Path)
    a = p.parse_args()
    if not __debug__ or (a.out and a.out.exists()):
        p.error("Enable assertions and specify a new output path.")
    market = load(MARKET)
    if a.out:
        s = mine(market)
    else:
        s = load(a.verify)
    result = verify(market, s)
    if a.out:
        with a.out.open("xb") as file:
            file.write(gzip.compress(json.dumps(s, separators=(",", ":")).encode(), mtime=0))
    print(json.dumps(result, indent=2))
