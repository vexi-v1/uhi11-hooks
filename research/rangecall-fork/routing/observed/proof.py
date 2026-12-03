"""Recover the real sender and local signers, verify execution and explain the incremental fee."""

import argparse
import json
from decimal import Decimal as D
from pathlib import Path

import replay as r

f, d = r.f, r.d


def verify(m, s):
    historical = m["parent"]
    assert (historical["height"], historical["hash"]) == (r.HEIGHT, r.PARENT)
    assert (
        s["sourceParent"]["hash"] == historical["hash"]
        and s["poolBefore"]["v4.historical"]["slot"] == historical["slot0"]
    )
    event = m["selected"]
    original = json.loads(d.cast("decode-transaction", "--json", m["mainnetTx"]["rawSigned"]))
    assert int(original["chainId"], 16) == 1 and original["hash"] == event["transactionHash"]
    assert (
        original["signer"].lower() == m["mainnetTx"]["from"].lower()
        and original["signer"].lower() != s["trader"].lower()
    )
    assert d.words(event["data"])[:2] == [r.USDC_OUT, 2**256 - r.WETH_IN]
    assert (
        m["window"]["logCount"] == 560
        and m["window"]["size"]["window"]["sellWETH"]["swaps"]
        + m["window"]["size"]["window"]["buyWETH"]["swaps"]
        == 558
    )
    assert (s["lotLiquidity"], s["seriesPremiumUSDC"]) == (r.LOT, 3_760_085)
    hook = s["hook"]
    trader = s["trader"]
    keys = s["keys"]
    assert s["poolBefore"]["hook"] == s["poolBefore"]["plain"]
    assert all(v["slot"][0] == historical["slot0"][0] for v in s["poolBefore"].values())

    def signed(item):
        receipt = item["receipt"]
        tx = f.verify_envelope(item)
        assert tx["hash"] == receipt["transactionHash"] and item["blockHash"] == receipt["blockHash"]
        assert (
            int(receipt["blockNumber"], 16) == item["block"]
            and item["status"] == int(receipt["status"], 16) == 1
        )
        assert (
            item["gasUsed"] == int(receipt["gasUsed"], 16)
            and int(receipt["effectiveGasPrice"], 16) == int(tx["gasPrice"], 16) == f.GAS_PRICE
        )
        assert (
            tx["signer"].lower() == receipt["from"].lower() and tx["to"].lower() == receipt["to"].lower()
        )
        return tx

    def logs(item, addr, topic):
        return [
            l
            for l in item["receipt"]["logs"]
            if l["address"].lower() == addr.lower() and l["topics"][0] == topic
        ]

    def delta(item, actor, token):
        return sum(
            (
                int(int(l["topics"][2], 16) == int(actor, 16))
                - int(int(l["topics"][1], 16) == int(actor, 16))
            )
            * int(l["data"], 16)
            for l in logs(item, token, r.TRANSFER)
        )

    for item in [s["bid"], s["seriesOpen"], *s["setup"].values()]:
        signed(item)
    (sold,) = logs(
        s["bid"], hook, d.cast("keccak", "Sold(uint256,address,address,uint256,uint256,uint256)")
    )
    assert d.words(sold["data"])[0] == 3_760_085
    mod = d.cast("keccak", "ModifyLiquidity(bytes32,address,int24,int24,int256,bytes32)")
    for key, lo, hi, liq in (("seed", 200000, 202000, 10 * r.LOT), ("deposits", r.LO, r.HI, r.LOT)):
        for label in (
            ("seed.hook", "seed.plain") if key == "seed" else ("writer.deposit", "plain.deposit")
        ):
            (l,) = logs(s["setup"][label], f.MANAGER, mod)
            assert d.words(l["data"])[:3] == [lo, hi, liq]
    mark = (D(d.Q96) / historical["slot0"][0]) ** 2 * 10**12
    effective = m["mainnetTx"]["gasPriceWei"]
    print(
        "Canonical log",
        event["transactionHash"],
        "real transaction gas",
        m["mainnetTx"]["gasUsed"],
        "effective wei/gas",
        effective,
    )
    for mode, routes in s["fills"].items():
        assert set(routes) == {
            "hook",
            "plain",
            "background",
            "v4.historical",
            "intrablk.100",
            *s["pubV3Pools"],
        }
        print(mode)
        hook_order = routes["hook"]
        for venue, fill in routes.items():
            quote = fill["receivedUSDC"] if mode == "exactInput" else fill["paidWETH"]
            key = keys.get("plain" if venue == "background" else venue)
            addr = venue if venue != "intrablk.100" else "v3.100"
            if venue == "intrablk.100":
                assert quote == m["quotesAtLeg"][mode]["v3-100"]
                align = fill["v3Alignment"]
                signed(align)
                assert (
                    fill["signed"]["parentHash"] == align["blockHash"]
                    and align["parentHash"] == s["localParent"]
                )
                (align_log,) = logs(align, s["pubV3Pools"][addr], r.V3SWAP)
                (earlier,) = [
                    l
                    for l in m["allOutsidePoolEventsInBlock"]
                    if l["address"].lower() == s["pubV3Pools"][addr].lower()
                ]
                assert align_log["data"] == earlier["data"]
            else:
                assert fill["v3Alignment"] is None and quote == s["quotes"][mode][venue]
                if venue.startswith("v3.") or venue == "v4.historical":
                    external = "v4-500" if venue == "v4.historical" else venue.replace(".", "-")
                    assert quote == m["quotesAtParent"][mode][external]
            item = fill["signed"]
            tx = signed(item)
            assert tx["signer"].lower() == trader.lower() and tx["to"].lower() == r.ROUTER.lower()
            assert tx["input"] == r.route_calldata(addr, key, trader, mode, quote, s["localDeadline"])
            assert (fill["paidWETH"] if mode == "exactInput" else fill["receivedUSDC"]) == (
                r.WETH_IN if mode == "exactInput" else r.USDC_OUT
            )
            if venue == "background":
                removed = fill["plainWithdrawal"]
                signed(removed)
                assert (
                    item["parentHash"] == removed["blockHash"]
                    and removed["parentHash"] == s["localParent"]
                )
            elif venue != "intrablk.100":
                assert item["parentHash"] == s["localParent"]
            spent, received = fill["paidWETH"], fill["receivedUSDC"]
            assert [delta(item, trader, z) for z in (f.WETH, f.USDC)] == [-spent, received]
            if key:
                (l,) = logs(item, f.MANAGER, r.V4SWAP)
                assert l["topics"][1] == f.pool_id(key)
                assert d.words(l["data"])[:2] == [received, 2**256 - spent]
            else:
                (l,) = logs(item, s["pubV3Pools"][addr], r.V3SWAP)
                assert d.words(l["data"])[:2] == [2**256 - received, spent]
            gas_delta = hook_order["signed"]["gasUsed"] - item["gasUsed"]
            gross = (
                D(hook_order["receivedUSDC"] - received) / 10**6
                + D(spent - hook_order["paidWETH"]) * mark / 10**18
            )
            actual = gross - gas_delta * D(effective) * mark / 10**18
            fixed = gross - gas_delta * mark / 10**9
            print(
                f"  hook vs {venue:14s} gross {gross:+.6f} USDC, incremental gas {gas_delta:+d}, 1 gwei {fixed:+.6f}, observed fee {actual:+.6f}"
            )
        assert (
            routes["hook"]["feeGrowthBefore"] == routes["plain"]["feeGrowthBefore"]
            and routes["hook"]["feeGrowthAfter"] == routes["plain"]["feeGrowthAfter"]
        )
        assert routes["hook"]["phaseAfter"] == 4 and routes["plain"]["phaseAfter"] == 4
    fee = lambda path: [
        (b - a) * r.LOT // 2**128 for a, b in zip(path["feeGrowthBefore"], path["feeGrowthAfter"])
    ]
    fee_quote, fee_base = fee(s["fills"]["exactInput"]["hook"])
    settled = s["expirySettlement"]
    for row in settled.values():
        w = row["receipt"]
        assert len(w) == 20 and w[0] == 5 and w[8] == s["seriesPremiumUSDC"]
        for label in ("close", "redeem"):
            signed(row[label])
        assert (
            row["redeem"]["signer"].lower() == s["writer"].lower()
            and row["close"]["blockHash"] == row["redeem"]["parentHash"]
        )
        assert (
            [delta(row["redeem"], s["writer"], z) for z in (f.WETH, f.USDC)]
            == [w[13], w[14] + w[8]]
            == [b - a for a, b in zip(row["before"], row["after"])]
        )
    without, with_order = (settled[k]["receipt"] for k in ("withoutOrder", "withOrder"))
    assert [with_order[i] - without[i] for i in (15, 16)] == [fee_base, fee_quote]
    print(
        "Incremental writer fee",
        fee_base,
        "wei WETH,",
        fee_quote,
        "USDC raw; mark",
        f"{D(fee_base) * mark / 10**18:+.6f} USDC",
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sample", type=Path, default=r.HERE / "local.json")
    args = ap.parse_args()
    verify(json.loads((r.HERE / "market.json").read_text()), json.loads(args.sample.read_text()))
