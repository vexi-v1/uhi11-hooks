# Would a funded v4 buy range acquire the BASE more cheaply?

Two wallets each started with **77.251393462712414633 QUOTE** and zero BASE. One underwrote a FloorRange term at a 26.5% share of fees. The other posted its QUOTE as one tick spacing of ordinary v4 liquidity immediately below the floor. Both made actual deposits on the same local PoolManager. When the market fell to 0.75 and both could exit the next block, the ordinary bidder received **84.104566 BASE** and the underwriter received **84.028154 BASE** plus **0.002003 QUOTE**. The ordinary bid acquired more BASE and earned slightly more marked value on that path. [Rules fixed before measuring](PROTOCOL.md) · [Signed transactions, token transfers and balances](receipts.json)

| Final market and withdrawal | Writer BASE / QUOTE | Ordinary bid BASE / QUOTE | Writer minus bid, marked QUOTE before gas | Writer / bid gas | Writer minus bid after illustrative gas |
| --- | ---: | ---: | ---: | ---: | ---: |
| Return to 1, expire without exercise | 0.003977 / 77.255370 | 0 / 77.251393 | +0.007954 | 654,240 / 334,910 | −0.950036 |
| Drop to 0.75, withdraw next block | 84.028154 / 0.002003 | 84.104566 / 0 | −0.055305 | 348,589 / 342,533 | −0.073473 |
| Same exits, then recover to 1 | 84.028154 / 0.002003 | 84.104566 / 0 | −0.074408 | 348,589 / 342,533 | −0.092576 |
| Recover to tick −845 **before** next-block withdrawal | 84.028154 / 0.002003 | 42.068055 / 38.640189 | −0.077881 | 348,589 / 397,480 | +0.068792 |

Both wallets paid exactly 1 gwei per gas from their separate native ETH balances. Their own totals include a finite ERC-20 approval, funding and withdrawal or settlement. A native ETH valued at an illustrative 3,000 QUOTE converts those receipts into the last column. A flat term gives the writer 0.007954 QUOTE more before gas but costs it 319,330 more gas. That gain pays the difference only below 24.91 QUOTE per native ETH at this gas price. In the reversal, the writer saves 48,891 gas and overtakes the ordinary bid on marked value only above 1,592.95 QUOTE per native ETH. The mock tokens have no observed exchange rate to ETH.

**What determines the acquisition?** The plain v4 buy range at ticks −850 to −840 exchanges QUOTE for BASE continuously over about 10 basis points of price. If the price remains below the band, the bidder can withdraw all BASE and its earned input fees. Its position is still exposed until removal. In the reversal branch a real swap moved price through part of the band in block 35 *before* the removal. This converted part of the bidder's BASE back to QUOTE. The LP exercised after that move while the market was still below its −840 floor. The underwriter then received twice as much BASE as the bidder. This tests a specific timing preference. Other LPs may choose to hold or exercise only part of their positions. The underwriter cannot initiate another LP's exercise.

**Equal terms of comparison.** Both pools use the same two 18-decimal tokens, fee, tick spacing, wide background liquidity and ±840 underlying LP position. The underlying LP shares are removed at the same mark on the drawdown paths. The bidder's narrow order adds depth only over its own ten ticks. Separate signed swaps take both pools to identical prices. Reaching 0.75 on the ordinary pool requires **84.104566 more BASE input** than on the protected pool. The comparison fixes prices and allows flow to respond. It does not predict that outside traders would supply those extra tokens. The prespecified paths are controlled local transactions on chain 31337.

Funding at 5% simple annual interest on the same initial QUOTE costs each side **0.010781 QUOTE** through expiry on the flat branch or **0.005293 QUOTE** through the matched early exits. Subtract the same carry from each standalone result. Fees, swaps, exercises and wallet transfers are real within this simulation. Interest and the terminal mark are valuation assumptions. The protected LP paid for its own exercise, the plain underlying LP paid for its own exit, and the separate path trader paid the swaps' gas. The flat writer's atomic settlement removed the still-open protected position, which increased the writer's own gas.

## Reproduce

With the pinned submodules and Foundry available, run from the repository root:

```sh
forge build
python3 research/floorrange-standing-bid/local/replay.py --record /tmp/new-floor-bid-receipts.json
python3 research/floorrange-standing-bid/local/replay.py --verify research/floorrange-standing-bid/local/receipts.json
```

The evidence includes each investor's raw signed transactions and its fixed input, gas, receipt and ERC-20 transfers. The verifier reconstructs the two portfolios from those transfers, checks PoolManager swap price and token deltas for both paths, and checks block ordering for the before-withdrawal reversal. In the drop example the LP exercised in local transaction `0xd82646796ffd29ab07ae3b91928abd0013e39d6edf48085e759c64704e304ccc`; both investors withdrew in that same block. The signer is a disposable Anvil account.
