# Historical fee sensitivity for the November 15 fork

The day, fork fills, quantities and gas used were already fixed in the public RangeCall fork example. We will price the decision at the three Ethereum blocks pinned by that example plus the direct child of its closing block. This protocol was written before reading any of those blocks' fees.

| Action | Historical fee block |
| --- | --- |
| Writer and ordinary LP deposit, curator opens the series | Opening |
| RangeCall buyer bids, scripted trader moves either pool | Bid |
| Physical exercise, cash-only exercise, standalone ordinary/historical spot, scripted close swaps | Close |
| Separate spot following cash-only exercise | Close + 1 |
| Covered writer redeems and ordinary writer withdraws | Close + 1 for both. Also show same-close fees for both exits as a sensitivity. |

For each Ethereum block independently, price the example's local execution gas using four fee assumptions. Start with the block's base fee alone. Then add the observed effective priority fee at the gas-weighted 25th, 50th and 75th percentiles of that block's included transactions. Use the same percentile for every leg within a scenario. Read the header, full block receipts and, if supported, one-block eth_feeHistory with rewards. Reconcile transaction order, receipt block hashes, base fee, gas sum and amount represented by each selected percentile. Flag discrepancies. Never substitute transactions from a nearby block or aggregate days. The closing child must name the pinned close as its parent. If reward history is unavailable, compute percentiles from all block receipts and disclose the coverage.

Convert each hypothetical native fee to USDC with the actual historical WETH/USDC pool mark at its leg's block, including a separate StateView lookup for the child. If a child mark is unavailable, explicitly use the closing decision mark for child fees. Leave signed fork token debits unchanged, keep the original 1-gwei fixed-price/closing-mark scenario for reproducibility, and report quote-token and fee deltas separately. This measures fee sensitivity for a selected three-mark local scenario. It supplies neither an actual Ethereum hook fill nor an inclusion guarantee. Common pre-existing approvals are assumed in the primary comparison. Price a separate first-use approval sensitivity if fees differ due to the role's transaction time. Absolute out-of-band builder payments, L1 blob fees, capital cost and changes in route quotes between blocks are outside the calculation.
