# Would this Safe buy the right if it already knew it needed 0.75 WETH?

With 2,000 USDC available at the auction bid and a definite 0.75 WETH requirement, the cheapest of three executed choices on this November 15 path was to **buy all 0.75 WETH immediately**. The Safe paid **1,305.171413 USDC** and held its WETH for 22 hours. Buying the right and filling the shortfall at close cost **50.829415 USDC more** before gas. If only the 3.760085 USDC premium could be spent initially, buying the right beat the matched two-purchase spot alternative by **22.453524 USDC** before gas. [Signed Safe transactions, wallets and path states](safe-entry-example.json)

| Safe choice | USDC spent at entry | USDC left until close | USDC spent at close | Total USDC | Final USDC | Actual buyer gas | Total incl. gas, USDC |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Buy all 0.75 WETH and hold | 1,305.171413 | 694.828587 | 0 | 1,305.171413 | 694.828587 | 204,755 | 1,305.546988 |
| Bid for the right, exercise and buy the shortfall | 3.760085 | 1,996.239915 | 1,352.240743 | 1,356.000828 | 643.999172 | 893,940 | 1,357.640551 |
| Buy 3.760085 USDC of WETH, then buy the rest | 3.760085 | 1,996.239915 | 1,374.694267 | 1,378.454352 | 621.545648 | 374,054 | 1,379.140466 |

Each Safe finished with exactly **0.75 WETH** and zero rights. The full spot purchase delivered that quantity at entry. The smaller purchase delivered 0.002164524825544832 WETH at entry and 0.747835475174455168 at close. The covered route received 0.683634796190046459 WETH from the hook and bought 0.066365203809953541 on the ordinary pool. Its closing spend includes 1,234.839488 USDC of gross strike and 121.810223 USDC for spot, less the 4.408968 USDC cash claim. The initial premium is charged once.

Gas is the Safe owner's metered outer transaction gas. The owner paid 1 gwei per unit on this fork. The table converts that separate ETH cost to USDC at the common closing mark of 1,834.265489 USDC/WETH. At this price, the right cost **52.093563 USDC more** than full early spot and **21.499915 USDC less** than the equal-entry-budget spot route. The right used 324,109 gas at bid and 569,831 at close. The two spot purchases used 203,806 and 170,248. All routes inherited the same funded Safe and authorizations. Safe creation and approvals cost the owner 236,464 and 165,674 gas, and funding cost the sponsor 62,248 gas. A spot-only customer starting from scratch could omit the hook allowance.

## What was the deferred cash worth?

The right left **1,301.411328 USDC** more liquid than full early spot for exactly **79,200 seconds**. At an illustrative 5% simple APR and 365 days per year, that extra cash would earn **0.163419 USDC**. To offset the early-spot price advantage using that money alone, the buyer would need a **3.905715% return over those 22 hours** before gas, or **4.002852%** including the measured gas. The replay earned no interest. No short-term borrowing, yield deposit or cash lock was assumed.

The full spot buyer secures the whole quantity and takes WETH price exposure immediately. A buyer with a hard entry spending limit might rule out that purchase. A buyer who is still unsure of the target quantity might value the right to decline. The experiment supplied sufficient cash at close and sufficient ordinary liquidity to cover the inventory shortfall. Future exercise and future spot availability would matter to a real buyer. This single selected path establishes neither willingness to buy the right nor how often either constraint applies. The initial bankroll could fund all three strategies.

## Common parent and price path

All choices start from one local parent with zero WETH, 2,000 USDC, zero rights and identical Safe/owner nonces. Under separate snapshots the same Safe signs either the auction bid or a direct Universal Router exact-output order against the matched ordinary USDC/WETH pool. The 3.760085 USDC spot budget was fixed from the published winning bid. The official Quoter sized that small lot, then quoted its exact output at precisely that cost. ERC-20 wallet changes, Safe success logs, transaction gas, PoolManager swap events, EIP-712 owner signatures and outer signatures are checked for the measured transactions.

| Clock | Bid | Close |
| --- | --- | --- |
| Ethereum archive, Nov 15 2026 UTC | 01:59:11, block 26,417,262 | 23:59:11, block 26,423,850 |
| Local fork receipts, Nov 16 2026 UTC | 01:58:43 | 23:58:43 |

The archived canonical pool supplied the two reference marks, 1,736.263153 and 1,834.265489 USDC/WETH. The fork starts at the historical close block, then creates the hooked pool and a hookless twin at 500 fee units, tick spacing 5 and zero protocol fee. Both start at identical depth and bid mark. The prices were observed on Ethereum. The twin liquidity, bids and market moves are scripted local positions and trades. The study measures executable quotes on that twin and makes no claim about a 0.75 WETH fill on historical mainnet.

Within each alternative, the early purchase moves the twin and pays its swap fee. Both pools then receive separate real swaps capped at the common closing square-root price. On the full-early route the external trader pays 19,649.417575 USDC to reprice the twin, versus 20,954.588987 on the untouched hooked pool. On the premium-sized route the twin takes 20,950.828903 USDC. The final pre-decision mark and active liquidity match the original decision state. Pool fees and trader cash flows follow each route's own history. The early buyer retains its WETH through the close. An EVM snapshot restores the pristine prebid state only between alternatives.

## Reproduce

From a checkout with initialized submodules, Python 3 and Foundry on PATH, run the following commands. The first reads the historical Ethereum state and signs through a private Anvil IPC on chain 31337 using fresh disposable accounts. Set `UHI_ARCHIVE_RPC` if needed. The example run took 31 seconds with the compiler and archive state cached. Fresh signers change the hashes and can slightly change transaction calldata gas. The second command verifies the published five signed envelopes and the wallet and cost accounting offline.

```sh
python3 research/rangecall-fork/safe_entry.py fresh-entry.json
python3 research/rangecall-fork/run.py --verify research/rangecall-fork/safe-entry-example.json
```

Fresh replays also run the [pre-bid wallet comparison](../../tools/rangecall-holder/README.md#compare-purchases-before-paying-the-auction-premium) at the common parent. A separate signed spot fill spends the whole-lot ask visible then, 3.763095 USDC. The archived five-transaction sample uses the next-block bid payment, 3.760085 USDC, to size its equal-realized-outlay control.

The Quoter's exact-input result sized the separate purchase. The Safe then executed an exact-output
order for those 0.002166257839964270 WETH, spending exactly the quoted 3.763095 USDC.
[Six signed transactions and pre-bid wallet quotes](before-bid-example.json).

The finalist presentation covers a later decision by a Safe that already owns the right. [Same-holder closing comparison](SAFE.md)
