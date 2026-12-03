"""Price local route gas at the Ethereum order's observed fee and archived WETH mark."""

from decimal import Decimal as D
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
SRC = json.loads((HERE.parents[1] / "market.json").read_text())
HEIGHT = 26_419_988
PARENT = SRC["states"][str(HEIGHT)]
ORDER_BLOCK = SRC["states"][str(HEIGHT + 1)]


def fetch():
    import os

    fees = runpy.run_path(str(HERE.parents[2] / "fees/fees.py"))
    url = os.getenv("UHI_ARCHIVE_RPC", "https://gateway.tenderly.co/public/mainnet")

    def rpc(m, *p):
        return fees["rpc"](url, m, *p)

    assert rpc("eth_chainId") == "0x1"
    tx = rpc("eth_getTransactionReceipt", SRC["cowTransaction"])
    header = rpc("eth_getBlockByNumber", hex(HEIGHT + 1), False)
    assert tx["status"] == "0x1" and tx["transactionHash"] == SRC["cowTransaction"]
    assert header["number"] == tx["blockNumber"] == hex(HEIGHT + 1)
    assert header["hash"] == tx["blockHash"] == ORDER_BLOCK["hash"] and header["parentHash"] == PARENT["hash"]
    rewards = rpc("eth_feeHistory", "0x1", hex(HEIGHT + 1), [50])
    assert int(rewards["oldestBlock"], 16) == HEIGHT + 1 and rewards["baseFeePerGas"][0] == header["baseFeePerGas"]
    tag = {"blockHash": PARENT["hash"], "requireCanonical": True}
    state = rpc(
        "eth_call",
        {
            "to": "0x7ffe42c4a5deea5b0fec41c94c136cf115597227",
            "data": "0xc815641c4f88f7c99022eace4740c6898f59ce6a2e798a1e64ce54589720b7153eb224a7",
        },
        tag,
    )
    sqrt = int(state[2:66], 16)
    assert sqrt == int(PARENT["sqrtPriceX96"])
    return dict(
        transaction=tx["transactionHash"],
        block=HEIGHT + 1,
        blockHash=header["hash"],
        parentHash=header["parentHash"],
        sqrtPriceX96=str(sqrt),
        effectiveGasPriceWei=int(tx["effectiveGasPrice"], 16),
        baseFeeWei=int(header["baseFeePerGas"], 16),
        p50PriorityFeeWei=int(rewards["reward"][0][0], 16),
    )


def price(fee, extra_weth, extra_gas):
    assert fee["transaction"] == SRC["cowTransaction"] and fee["blockHash"] == ORDER_BLOCK["hash"]
    assert fee["parentHash"] == PARENT["hash"] and int(fee["sqrtPriceX96"]) == int(PARENT["sqrtPriceX96"])
    mark = D(10**12 * 2**192) / int(fee["sqrtPriceX96"]) ** 2
    gross = D(extra_weth) * mark / 10**18
    gas = D(extra_gas) * fee["effectiveGasPriceWei"] * mark / 10**18
    p50 = D(extra_gas) * (fee["baseFeeWei"] + fee["p50PriorityFeeWei"]) * mark / 10**18
    return dict(
        extraWei=extra_weth,
        extraGas=extra_gas,
        markUSDCperWETH=str(mark),
        outputValueUSDC=str(gross),
        extraGasCostUSDC=str(gas),
        netUSDC=str(gross - gas),
        p50NetUSDC=str(gross - p50),
        maximumExtraGasAtObservedFee=extra_weth // fee["effectiveGasPriceWei"],
        breakEvenGasPriceWei=str(D(extra_weth) / extra_gas) if extra_gas > 0 else None,
    )


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    dest = p.parse_args().output
    data = fetch()
    with dest.open("x") as out:
        out.write(json.dumps(data, indent=2) + "\n")
