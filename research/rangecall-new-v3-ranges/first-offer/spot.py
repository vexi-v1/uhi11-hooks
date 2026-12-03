"""Sign the scheduled no-bid outside purchase on an isolated fork of the archived close."""

import argparse
import json
from pathlib import Path

from compare import HERE, TARGET, d, f, v3

# The study import bootstraps the shared fork harness.
# isort: split
from joint.study import signed
from safe_batch import PERMIT2, ROUTER, SafeHolder
from safe_order_proof import recover_signed_call, topic


def verify(market, row):
    anchor = market["blockStates"]["scheduledFill"]
    decision = market["compare"]["scheduledFill"]
    assert row["anchor"] == anchor and row["safeBefore"] == [0, 2_000_000_000]
    quote = decision["bestSpotUsdcAtoms"]
    fee = int(decision["bestSingleVenue"].split("/")[1])
    assert row["safeAfter"] == [TARGET, 2_000_000_000 - quote] and row["quote"] == quote
    venue = v3.VenueStudy(
        {"winner": {"full": fee}, "tiers": {str(fee): {"quotes": {"full": {"usdc": quote}}}}}, "original"
    )
    tx = row["transaction"]
    decoded = f.verify_envelope(tx)
    receipt = tx["receipt"]
    assert int(receipt["status"], 16) == tx["status"] == 1 and int(receipt["gasUsed"], 16) == tx["gasUsed"]
    assert receipt["transactionHash"] == tx["hash"] and receipt["blockHash"] == tx["blockHash"]
    assert decoded["to"].lower() == receipt["to"].lower() == row["safe"].lower()
    assert decoded["signer"].lower() == receipt["from"].lower() == row["owner"].lower()
    assert int(decoded["gasPrice"], 16) == int(receipt["effectiveGasPrice"], 16) == f.GAS_PRICE
    with d.fresh_node() as evm:
        data = venue.router("full", row["safe"], row["deadline"], {"full": TARGET})
        recover_signed_call(
            evm, row["safe"], row["owner"], row["authorization"], ROUTER, data, 0, decoded["input"]
        )
    transfer = d.cast("keccak", "Transfer(address,address,uint256)")

    def net(token):
        return sum(
            int(l["data"], 16)
            * ((l["topics"][2] == topic(row["safe"])) - (l["topics"][1] == topic(row["safe"])))
            for l in receipt["logs"]
            if l["address"].lower() == token.lower() and l["topics"][0] == transfer
        )

    assert [net(f.WETH), net(f.USDC)] == [TARGET, -quote]
    pool = market["v3Pools"][str(fee)]
    assert any(
        l["address"].lower() == pool
        and l["topics"][0] == d.cast("keccak", "Swap(address,address,int256,int256,uint160,uint128,int24)")
        for l in receipt["logs"]
    )


def mine(market):
    anchor = market["blockStates"]["scheduledFill"]
    cs = market["compare"]["scheduledFill"]
    fee = int(cs["bestSingleVenue"].split("/")[1])
    price = cs["bestSpotUsdcAtoms"]
    with f.fork(anchor["height"]) as n:
        head = n.rpc("eth_getBlockByNumber", "latest", False)
        assert head["hash"] == anchor["hash"] and n.rpc("eth_chainId") == "0x7a69"
        n.timestamp = int(head["timestamp"], 16)
        n.rpc("anvil_setNextBlockBaseFeePerGas", "0x0")
        admin, _, owner, _ = n.actors

        def read(to, sig, *args):
            return d.words(n.call(owner, to, sig, *args))

        def wallet(address):
            return [read(t, "balanceOf(address)", address)[0] for t in (f.WETH, f.USDC)]

        venue = v3.VenueStudy(v3.census(n, {"full": TARGET}), "original")
        assert (
            venue.pristine["winner"]["full"] == fee
            and venue.pristine["tiers"][str(fee)]["quotes"]["full"]["usdc"] == price
        )
        safe = SafeHolder(f, n, owner, read, reference_block=anchor["height"])
        n.mine("wrap", admin, f.WETH, d.calldata("deposit()"), 105 * 10**18)

        def approve(label, actor, token, to):
            n.invoke("approve." + label, actor, token, "approve(address,uint256)", to, d.MAX)

        venue.seed(n, admin, approve)
        n.invoke("fund.buyer", admin, f.USDC, "transfer(address,uint256)", safe.address, 2_000_000_000)
        deadline = n.timestamp + 120
        safe.batch(
            "ordinary.approvals",
            [
                (f.USDC, d.calldata("approve(address,uint256)", PERMIT2, price)),
                (
                    PERMIT2,
                    d.calldata("approve(address,address,uint160,uint48)", f.USDC, ROUTER, price, deadline),
                ),
            ],
        )
        assert v3.stable(v3.census(n, {"full": TARGET})) == v3.stable(venue.pristine)
        before = wallet(safe.address)
        receipt = safe.execute(
            "spot", ROUTER, venue.router("full", safe.address, deadline, {"full": TARGET})
        )
        return {
            "anchor": anchor,
            "owner": owner,
            "safe": safe.address,
            "deadline": deadline,
            "quote": price,
            "safeBefore": before,
            "safeAfter": wallet(safe.address),
            "approvalGas": n.receipts["ordinary.approvals"]["gasUsed"],
            "setupFundingV2": venue.funding,
            "authorization": safe.envelopes["spot"],
            "transaction": signed(f, n, "spot", receipt),
        }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--market", type=Path, default=HERE / "market.json")
    p.add_argument("--mine", type=Path)
    p.add_argument("--verify", type=Path)
    a = p.parse_args()
    market = json.loads(a.market.read_text())
    if a.mine:
        row = mine(market)
        verify(market, row)
        with a.mine.open("x") as output:
            json.dump(row, output, indent=2)
            output.write("\n")
    else:
        row = json.loads((a.verify or HERE / "spot.json").read_text())
        verify(market, row)
    print(
        f"Verified private Safe purchase of {TARGET} WETH wei for {row['quote']} USDC atoms, {row['transaction']['gasUsed']} gas."
    )
