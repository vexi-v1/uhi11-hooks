# FloorRange on a local chain

One LP buys a fully escrowed floor with a share of swap fees. Another LP supplies the same range in a plain Uniswap v4 pool. This demonstration closes both positions after the base asset falls 25% and tracks what the underwriter pays and later receives.

From the repository root, with the pinned Git submodules initialized, run:

```sh
python3 demo/floorrange/run.py
```

Requires Python 3, Foundry (`forge`, `cast`, `anvil`), and the configured solc 0.8.26 installed locally. The runner builds offline into a temporary directory and starts its own loopback-only Anvil with a fresh mnemonic. The local node signs each participant's transaction. Setup, swaps, exercise, the plain withdrawal, settlement, the underwriter's claim and a final sale into each pool all produce mined receipts. The node and build directory disappear when the run finishes. Addresses and hashes change with every run.

To keep the signed exercise bytes, local wallet and contract addresses, raw 18-decimal balances before and after the exit block, fee and principal breakdowns, the underwriter’s booked amounts and the mined receipts, choose a new output file:

```sh
python3 demo/floorrange/run.py --evidence /tmp/floorrange-local.json
```

## What the comparison checks

- A production `FloorRangeHook` is deployed with CREATE2 at its required permission address. Both pools use the same `PoolManager`, mock token pair, static fee of 0.30%, tick spacing of 60 and initial price of 1.00 QUOTE per BASE.
- The two LPs start with equal wallets and provide 1,000 liquidity units over ticks −840 to +840. A separate account also supplies 10,000 liquidity units over ticks −6,000 to +6,000 in each pool. This funded range stays active throughout the path, including the 0.75 closing price. An underwriter wins the rising-offer auction at a 26.50% share of swap fees and transfers the full escrow. Anvil moves the local clock into the auction window.
- Actual router swaps move both pools first to tick +300, then to −300 and finally to a price of 0.75. The comparison contract checks the price after each move and requires both pools to have identical token deltas for each trade.
- The covered LP signs a direct call to `exercise` with the principal minimum prepared from `FloorRangeLens`. The plain LP signs a withdrawal through the official test liquidity router. Both transactions are included in the **same block**. The checker compares the covered wallet against the preview and checks the plain wallet against the full position principal and fees. Base balances are marked at the common closing price.
- The exercise draws quote from escrow and records the purchased base for the underwriter. A subsequent settlement and signed `claim` transfer those proceeds. The checker validates both token amounts from the term record.
- After settlement, a separate trader sells exactly **1 BASE in each pool**. Before trading, the checker reads both pools' closing price and 10,000 active liquidity units. It verifies identical fills and the trader's token balance changes. At the starting mark of **0.75 QUOTE per BASE**, each sale pays **0.747685442795626167 QUOTE** after the swap fee and price impact. The LP and underwriter values below mark all BASE at the starting price; this one-unit sale records executable proceeds for that size.

| Example result, including realized fees | BASE received | QUOTE received | Value at 0.75, in QUOTE |
| --- | ---: | ---: | ---: |
| Covered LP exercise | 0.1278 | 77.2848 | 77.3807 |
| Plain LP withdrawal | 84.1944 | 0.0455 | 63.1912 |
| Underwriter claim | 84.0666 | 0.0121 | 63.0620 |

Each LP supplied 41.1282 BASE and 41.1282 QUOTE at inception. The underwriter posted 77.2514 QUOTE. This price path shows the downside protection and its corresponding cost to the underwriter. For scenarios where the price stays in range or recovers, see [the scenario results](../../docs/floorrange/RESULT.md).

## Present and inspect a mined transaction

Use `python3 demo/floorrange/run.py --present` to pause on the LP's live quote before signing, then pause
on both parties' balance changes before the underwriter claims. The [example exercise](example-receipt.json)
was mined in block 34, used 449,404 gas and is paired with the control withdrawal in that same block.
The file retains signed bytes, token balances and five receipts from a 39-transaction local run, including the writer's price-guarded funding transaction.
That sample was recorded at revision `446890c`. Fresh runs randomize the wallets and produce new hashes. [Presentation guide](../../docs/floorrange/DEMO.md).
