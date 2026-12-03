# Does the LP need a fixed exit price?

**At the three original floor signals, selling the entire plain LP exit on spot beat exercising once and lost twice.** For the 1,000 USDC position, FloorRange's mean all-USDC advantage was only 0.166–0.205 USDC before gas. Using measured gas units and the next Ethereum block's base fee plus median tip, the mean became a 2.684–2.723 USDC loss. The underlying v4 pool could signal a floor breach while another pool offered the LP a better price. [Study design](PROTOCOL.md) · [Five-venue quotes](quotes.json) · [Signed exits](local/receipts.json)

| Day, UTC decision | Exit block | Escrow paid | Ordinary WETH principal sold | Floor LP's final USDC, low fee bound | Plain LP's final USDC, low fee bound | Floor minus plain, both fee bounds, before gas | After historical exit gas proxy |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Nov 5, 15:55 | 26,349,662 | 939.579861 | 945.356267 | 940.220043 | 946.198930 | −5.9824 to −5.9789 | −11.7970 to −11.7935 |
| Nov 14, 21:15 | 26,415,846 | 939.557226 | 934.201681 | 941.643432 | 937.025294 | +4.5090 to +4.6181 | +2.7350 to +2.8442 |
| Nov 20, 18:48 | 26,458,196 | 939.331575 | 936.723397 | 941.263112 | 939.287104 | +1.9706 to +1.9760 | +0.8917 to +0.8971 |

Each LP held the same liquidity in the same range. Its full WETH principal at exit was 0.421226607487629159, 0.529607099066283729 and 0.581662575768216512 respectively. The ordinary LP sold its withdrawn WETH principal **plus its WETH fees** in one bounded spot sale and kept its USDC fees. The protected LP received the contract's rounded-down escrow payout and its retained USDC fees, then sold its retained WETH fees. Pre-funding fees belonged to the LP. The writer received 26.5% of post-funding fees. We used the published fee-growth bounds in both currencies and the original depth-dilution assumption. These estimates are counterfactual fees earned by adding this position to a historical market. [Original fee method](../floorrange-cash/README.md)

## Timing and execution

The original monitor checked the last confirmed state before the minute. All three signals occurred at second 59. The next Ethereum block was 12 seconds later at second 11. Both LP paths use that block's ending state. At the preceding block, FloorRange's three-day mean advantage before gas was 0.326–0.366 USDC. Execution in a live block depends on transaction inclusion and ordering. On November 5, the v4 mark rose from 2,228.872970 USDC/WETH at the measured exit to 2,236.296726 one block later, crossing back above the floor of 2,230.580511. [Archived gas-block marks](../v4-term-replay/price_gas.py) · [Existing signed recovery and within-block reversal](../floorrange-standing-bid/local/README.md)

The direct v3 100 ppm pool won each full exit and fee-only sale at the three end states. Principal execution prices were 2,244.293808, 1,763.952339 and 1,610.424043 USDC/WETH. Relative to each winning venue's own pre-trade midpoint, selling the principal cost 0.120205, 0.218852 and 0.425144 USDC in swap fees, price movement and rounding. Of those costs, estimated price movement after subtracting the nominal fee at the midpoint was 0.025657, 0.125410 and 0.331429 USDC. The control takes the greatest direct output among four public v3 fee tiers and the original public v4 pool. Additional venues or routing could improve a sale.

For each date a private fork of official Ethereum contracts reconstructed the inactive position at the exit mark, deposited its exact liquidity and physically withdrew it. The LP submitted withdrawal and bounded sale as **two signed EOA transactions in the same local block**. Its ending WETH balance was zero. The v3 Swap and ERC-20 Transfer logs match the archive quote. Lower and upper fee-bound branches store separate receipts. The local fixture credited each path's modeled fees and, for the fee-only control, its modeled escrow payout. No historical onchain LP or historical protection payout is claimed. The ordinary route's direct costs were 226,751, 235,825 and 239,253 gas respectively at the low fee bound. Historical-pool rebalance funding came from a separate v2 pool and the local out-of-range addition left active liquidity and slot0 unchanged. [Local replay](local/exit.py)

For the LP gas comparison, the standing position that accrued fees uses gas from the existing matched exercise and ordinary withdrawal in one synthetic block, 449,404 and 160,545 units. Adding each date's signed WETH sale gives historical gas estimates for the protected and plain LPs of 11.3573 vs 5.5427, 3.5742 vs 1.8002 and 2.1764 vs 1.0974 USDC. The original matched exits use the opposite token order with 18-decimal mock tokens. Applying those exit units to historical WETH/USDC is a proxy. At a flat 1 gwei and the common exit mark, the mean incremental LP outcome is −0.3633 to −0.3240 USDC. The escrow funding and settlement bill belongs to the underwriter separately. [Matched exercise and withdrawal](../../demo/floorrange/example-receipt.json)

## What the LP can choose

The trading rule chooses when to exercise. The live hook lets the holder exercise all or part of its shares and choose a minimum quote return. It removes the shares' underlying liquidity, delivers its WETH principal to the writer and pays the floor on that WETH plus any quote principal. The holder can also wait. Ordinary `withdraw` accepts Deposit before the cutoff, Void or Settled. A live holder cannot take its principal as WETH to sell elsewhere. After expiry, `settleTerm` can move the term to Settled, when the holder can withdraw. A same-block ordinary sale on November 5 was available to someone who had initially chosen the plain LP. [Exercise, withdrawal and settlement implementation](../../src/floorrange/FloorRangeHook.sol)

A hypothetical live exit could let the holder forfeit the remaining floor, take its WETH and retain its already-earned share of fees. Among these three signals, only November 5 would select it. The LP gains 5.776384–5.776385 USDC against exercising. The underwriter's immediately realizable value falls 5.776399 USDC if it also sells the WETH and keeps its earned fees. The principal alone was worth 945.356267 USDC against 939.579861 paid out of escrow. The writer keeps approximately 0.202–0.205 USDC of marked fees under either design. The protected LP would still earn 0.203–0.206 USDC less than the ordinary LP before gas that day. Both sides selling on the same v3 pool send exactly the same combined WETH. Adding the separate unchanged-pool quotes gives −0.000015 to −0.000014 USDC across both parties. Actual sequential trades would share price impact. The new exit's contract gas, potential earlier capital release and competition for writer collateral remain unpriced. This evidence supports keeping the existing contract for now.

## Cost across 28 offers

The 25 non-triggering terms still gave up 9.405193–9.836004 USDC of marked fees. The full 28 terms gave up 10.977396–11.526231. Counting the three all-cash exits above and using the published expiry marks on the other 25 gives a loss of **0.314–0.334 USDC per term before gas**. Including the three measured-proxy exit bills makes the loss 0.623–0.643 per term. The LP's opening, deposit and non-trigger expiry gas are outside these figures. Conditional abandonment on November 5 would add about 0.2063 USDC per term to the LP and take about the same amount from the writer. The existing all-funded scenario separately estimated 6.622989 USDC of writer funding, closing and amortized approval gas across 28 terms, plus 3.284454 USDC of illustrative capital carry. The 25 non-trigger exits use marked assets rather than signed all-cash sales. All dates assume full subscription. [28-term fee and underwriter studies](../floorrange-entry/README.md)

## Reproduce

From the repository root with Python and Foundry on PATH, this command recovers the stored signatures, checks the matching pool and transfer events, and prints all portfolio differences including the possible forfeiture.

```sh
python3 research/floorrange-spot/report.py
```

With an Ethereum archive endpoint, these commands refresh the canonical quotes by block hash and mine the 12 branches again on private chain 31337. Supply unused output paths. The archive serves reads and the local Unix socket accepts the signed test transactions.

```sh
python3 research/floorrange-spot/compare.py --refresh /tmp/floorrange-stop-quotes.json
forge build --quiet && python3 research/floorrange-spot/local/exit.py --mine /tmp/floorrange-stop-fills.json
```
