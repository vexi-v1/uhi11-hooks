# Buy the full 0.75 WETH from the range

On October 13 the writer still had enough inventory to fill the whole order. The holder signed one Safe CALL directly to the hook, received **0.75 WETH** and paid **1,871.149604 USDC** net of its 0.039660 USDC cash claim. The Safe held zero spot router and Permit2 allowances at exercise. Routing this same hook call through MultiSend produced the same amounts and used **4,576 more gas**. A holder who already owned the right saved **1.687447 USDC before gas** over cash plus the best spot fill. Paying the original premium and exercising cost **3.466484 USDC more** than simply waiting to buy the same WETH. [Prespecified decision](PROTOCOL.md) · [Signed receipts](receipts.json.gz)

| Wallet at the historical close | WETH before | USDC before | WETH after | USDC after | Signed purchase gas |
|---|---:|---:|---:|---:|---:|
| Holder, direct hook CALL | 0 | 1,994.806409 | 0.75 | 123.656805 | 517,326 |
| Holder, identical hook call through MultiSend | 0 | 1,994.806409 | 0.75 | 123.656805 | 521,902 |
| Holder, cash claim plus best spot purchase | 0 | 1,994.806409 | 0.75 | 121.969358 | 518,268 |
| Buyer who waited and bought on spot | 0 | 2,000.000000 | 0.75 | 127.123289 | 188,391 |

Both procurement strategies started the day with 2,000 USDC and zero WETH. On the option branch the Safe paid 5.193591 USDC before the close. The late spot leg paid 1,872.876711 USDC into the historical v3 100-pip venue, the cheapest of the five finite quotes. The holder's direct purchase has no spot leg. The collateral, strike and redemption use the official v4 PoolManager and the local RangeCall series. The writer and ordinary LP each deposited 0.999999999999999928 WETH and followed the same local ticks, swaps, fee and liquidity. The table shows wallet balances immediately before and after redeeming.

| Wallet | WETH before | USDC before | WETH after | USDC after | Earned LP fees |
|---|---:|---:|---:|---:|---:|
| RangeCall writer | 1.000000000000000072 | 0 | 1.224378468075555396 | 1,940.338500 | 0.031997 USDC |
| Ordinary LP | 1.000000000000000072 | 0 | 1.974378468075555396 | 63.995305 | 0.031997 USDC |

At the common mark the writer gained **2.831236 USDC** over ordinary liquidity before gas. The verifier independently subtracts the ordinary position's principal at the closing price to recover earned fees. The reverse currency-order run used mock tokens over official forked infrastructure and bought exactly 100 BASE. Lowering the permitted strike by one raw QUOTE unit reverted. The subsequent original Safe authorization executed with the same nonce. A request for 800 BASE exceeded the remaining inventory and generated no payload. [Reverse-order signatures and balances](opposite.json.gz)

## Reproduce

The first two commands verify the checked-in authorizations and outer signatures using a local Anvil. Mining requires a built checkout and an Ethereum archive endpoint. The direct WETH example pins Ethereum close block 26,187,010. Each runner mines locally on chain 31337. Fresh keys produce different transaction hashes. The recorded direct WETH transaction was `0x4a21b0cb753538e3799067b35683d1c74e499c11f46fc3a66e89c71b52107d87`.

```sh
python3 research/v4-october/call/physical/replay.py
python3 research/v4-october/call/physical/opposite.py
git submodule update --init --recursive
forge build
python3 research/v4-october/call/physical/replay.py --mine /tmp/uhi-direct-weth.json.gz
python3 research/v4-october/call/physical/opposite.py --mine /tmp/uhi-direct-base0.json.gz
```
