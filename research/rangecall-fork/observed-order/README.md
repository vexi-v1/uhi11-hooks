# Could the existing RangeCall have filled an actual WETH order?

At 11:05:11 UTC on November 15, an Ethereum CoW order spent **1,400 USDC** for **0.765171137863897650 WETH**. Its buyer had signed a sell order requiring at least 0.757276858299182323 WETH. It had no RangeCall. This was the only order in the preselected 0.70–0.80 WETH size band in two CoW settlement windows covering 11,971 trades. The 01:59 auction had already ended when the order first appeared in the CoW book at 11:04:56. The signature supplies no timestamp for the buyer's decision. [Original onchain trade](https://etherscan.io/tx/0xbabef634fab6d7daacef674b4c616d905545b07dd5b28abecfcffd377a19e3b9) · [Signed customer instruction, funding and fees](../../call-demand/cow-buyers/README.md) · [Selection rule](PROTOCOL.md)

**A holder of the earlier right could have sourced the same quantity within that budget.** On the last block before the real trade, 0.750033424724760461 WETH remained in the hypothetical range. Exercising for it required 1,354.774355 USDC at strike and paid 2.748025 USDC in cash. The ordinary v3/100 Quoter priced the remaining 0.015137713139137189 WETH at 27.687313 USDC. This gives a closing cost of **1,379.713643 USDC**, or **1,383.473728 USDC** with the original premium. The cheapest ordinary direct quote for the full quantity was **1,399.695906 USDC**. These historical snapshots exclude execution gas. [Every quote and pinned block](market.json) · [Settlement parent](https://etherscan.io/block/26419988)

| Last available observation, UTC | Best ordinary full purchase | Ordinary top-up | RangeCall total including entry premium | Saving vs actual 1,400 USDC | Saving vs direct ordinary spot |
| --- | ---: | ---: | ---: | ---: | ---: |
| 11:04:47, before order-book creation | 1,399.138276 | 27.676283 | 1,383.462698 | 16.537302 | 15.675578 |
| 11:04:59, before settlement | 1,399.695906 | 27.687313 | 1,383.473728 | 16.526272 | 16.222178 |
| 11:05:11, end of settlement block | 1,400.085962 | 27.697058 | 1,383.483473 | 16.516527 | 16.602489 |

All amounts in the table are USDC. The actual CoW order offered a fixed sell amount, and a better clearing price could deliver more WETH. The table fixes output to compare procurement costs. The v3/100 pool won all direct quotes except the full purchase after settlement, where v3/500 was cheaper. The ordinary v4 pool did not move between these three observed blocks. Every one of its **246 swaps** since the bid was checked through settlement. The lowest observed tick was 201127, above the 200840 cap tick. The counterfactual 1 WETH sell range could therefore still deliver inventory.

At the common ordinary v4 mark of 1,828.339365 USDC/WETH, an LP writing this right would have ended **15.529221 USDC behind** an equally funded ordinary LP after premium and exercise, before gas, if both pools earned the same fees. At that known price, keeping the writer whole would require a premium of at least **19.289306 USDC**. At the actual parent quotes the buyer could pay at most **19.982263 USDC** to tie direct spot, or **20.286357 USDC** to tie the observed CoW spend. This leaves only about 0.69 USDC or 1.00 USDC respectively before allocating extra costs. Independent LP and buyer reservations at the earlier auction remain unobserved.

The real wallet held zero USDC and WETH but 0.093905 ETH at the auction. The ETH was worth about 163.04 USDC at the pool mark. It later received USDC, first at 04:49:59 and again shortly before the actual order. A competing solver seeking this order would need to acquire the right without knowing it would win a customer. The observed settlement's solver paid transaction gas. The reported order fee is already in the customer's 1,400 USDC. Completing a privately funded Safe order or obtaining a retrospectively attractive quote establishes neither a public RangeCall order nor willingness to bear the writer's loss.

## Reproduce the historical comparison

The archive capture uses the original lot, official Ethereum v4 and v3 Quoter contracts, factory bindings and block hashes. It checks both the last confirmed state available at order-book creation and the canonical blocks immediately around settlement. Run these commands from the repository root with Python 3 and Foundry's `cast`. Supply a populated cache and an unreachable local RPC to verify that all source observations can be reproduced offline.

```sh
study=research/rangecall-fork/observed-order
python3 "$study/market.py" --cache /tmp/uhi-observed-order > /tmp/uhi-observed-order.json
cmp "$study/market.json" /tmp/uhi-observed-order.json
```
