"""Add a block-parent check for the LP shares used to back the preselected call."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
from probe import block, rpc, MARKET, sig
from verify import words, address

P = Path(__file__).parent


def call(contract, method, args, header):
    data = subprocess.check_output(["cast", "calldata", method, *map(str, args)], text=True).strip()
    return words(
        rpc(
            "eth_call",
            {"to": contract, "data": data},
            {"blockHash": header["hash"], "requireCanonical": True},
        )
    )


def main():
    r = json.loads((P / "receipt.json").read_text())
    o = json.loads((P / "observations.json").read_text())
    e = o["chosen"]
    height = e["block"]
    parent = block(height - 1)
    cur = block(height)
    assert cur["parentHash"] == parent["hash"] and cur["hash"] == r["blockHash"] == e["blockHash"]
    origin = r["from"].lower()
    router = r["to"].lower()
    wanted = sig("LogUsePosition(uint256,uint128)")
    positions = [(l["address"], *words(l["data"])) for l in r["logs"] if l["topics"][0] == wanted]

    def verify_pos(item):
        handler, key, used = item
        total, supply, already_used, *_ = call(handler, "tokenIds(uint256)", [key], parent)
        (prior_origin,) = call(handler, "balanceOf(address,uint256)", [origin, key], parent)
        (prior_router,) = call(handler, "balanceOf(address,uint256)", [router, key], parent)
        assert total - already_used >= used and supply > 0
        return dict(
            handler=handler,
            key=str(key),
            totalLiquidity=str(total),
            shareSupply=str(supply),
            priorInUse=str(already_used),
            availableBefore=str(total - already_used),
            borrowed=str(used),
            signerParentShares=str(prior_origin),
            routerParentShares=str(prior_router),
        )

    with ThreadPoolExecutor(max_workers=5) as es:
        result = list(es.map(verify_pos, positions))
    preceding = cur["transactions"][: int(r["transactionIndex"], 16)]
    preceding_receipts = [rpc("eth_getTransactionReceipt", tx) for tx in preceding]
    handlers = {x[0].lower() for x in positions}
    earlier = [
        (p["transactionHash"], l["address"], l["topics"][0])
        for p in preceding_receipts
        for l in p["logs"]
        if l["address"].lower() in handlers
    ]
    assert not earlier and all(
        int(z["signerParentShares"]) == int(z["routerParentShares"]) == 0 for z in result
    )
    data = call(MARKET, "opData(uint256)", [e["tokenId"]], cur)
    (owner,) = call(MARKET, "ownerOf(uint256)", [e["tokenId"]], cur)
    signed = lambda x: x - 2**256 if x >= 2**255 else x

    def view(method):
        return address(call(MARKET, method, [], cur)[0])

    assert address(owner) == origin and data[0] == len(positions) and data[4] == 1
    return dict(
        parentHash=parent["hash"],
        blockHash=cur["hash"],
        utcTimestamp=int(cur["timestamp"], 16),
        precedingTransactions=preceding,
        earlierHandlerLogs=earlier,
        positions=result,
        ownerAtBlockEnd=address(owner),
        optionTicks=[signed(x) for x in data[1:3]],
        expiry=data[3],
        ttlSeconds=data[3] - int(cur["timestamp"], 16),
        callAsset=view("callAsset()"),
        putAsset=view("putAsset()"),
        positionManager=view("positionManager()"),
        feeTo=view("feeTo()"),
        primePool=view("primePool()"),
    )


if __name__ == "__main__":
    print(json.dumps(main(), indent=2))
