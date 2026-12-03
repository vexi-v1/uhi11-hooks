# What one v4 WETH/USDC range earned on December 2

An Ethereum v4 LP holding the unhooked **0.05% USDC/WETH pool** across the modeled FloorRange funding window on December 2, 2026 would have earned **13.90–15.72 bp** of opening deposit value in fees, marked in USDC at the terminal pool price. At the fixture's hypothetical **26.5%** underwriter share this is **3.68–4.17 bp** of deposit, or **3.92–4.43 bp** of escrow. The calculation measures fee growth on the actual pool for a marginal LP. Auction demand, a FloorRange deployment, execution costs and the effect of moving new liquidity to another pool remain unmeasured. [Ethereum pool](https://app.uniswap.org/explore/pools/ethereum/0x4f88f7c99022eace4740c6898f59ce6a2e798a1e64ce54589720b7153eb224a7)

| Per 1,000 USDC of initial LP value | Lower bound | Upper bound |
| --- | ---: | ---: |
| USDC fees | 0.68230 | 0.77014 |
| WETH fees | 0.00043007 | 0.00048707 |
| Combined fees at terminal mark, USDC | 1.39025 | 1.57192 |
| Underwriter's modeled share, USDC | 0.36842 | 0.41656 |

The example escrows 939.56 USDC per 1,000 USDC of deposited liquidity. The opening pool mark was 1,662.67 USDC/WETH and the terminal mark was 1,646.14. The range was centered on the last 10-tick boundary at or below the opening tick, then extended 840 ticks in each direction. Every **end-of-block** pool price in the funded interval remained inside that range. A holder checking confirmed state at minute boundaries therefore had no exercise signal. The modeled LP pays the fee share for cover, the underwriter earns that share before expenses, and the plain LP keeps the full fee amount. The price briefly traded outside within a single block. Whether a holder could have exercised at an intermediate swap price depends on transaction ordering.

## How the bounds are obtained

The normalized range is **[201310, 202990)** in raw pool ticks. USDC is currency0, so a higher tick means a lower WETH price in USDC. We use the last canonical block before each UTC boundary and accrue fees only after the hypothetical underwriting fill.

| UTC boundary | Ethereum block |
| --- | --- |
| Opening 00:00 | [26,538,707](https://etherscan.io/block/26538707) |
| Funded 01:33 | [26,539,169](https://etherscan.io/block/26539169) |
| End 24:00 | [26,545,881](https://etherscan.io/block/26545881) |

1. Read the official StateView's slot0 and both global fee-growth accumulators. Check the ordered PoolManager logs for the pool. Over the funded interval there were 345 swaps and no donations. The final swap's square-root price reproduces the terminal state. A swap moves price monotonically, so when its opening and closing ticks are in range all its LP fee growth belongs to that range per unit of active liquidity. Blocks without swaps keep the preceding price. [Uniswap v4 deployment records](https://developers.uniswap.org/docs/protocols/v4/deployments) · [Uniswap v4 core pool accounting](https://github.com/Uniswap/v4-core/blob/59d3ecf53afa9264a16bba0e38f4c5d2231f80bc/src/libraries/Pool.sol)
2. One block crossed the hypothetical upper boundary and returned. The observed swap ticks in the interval reached 219664. The virtual upper tick 202990 had zero gross liquidity before and after the crossing block. Reading fee growth at this uninitialized boundary would include growth earned outside the virtual range. [Crossing block 26,540,411](https://etherscan.io/block/26540411)
3. Replace that block's global fee-growth delta with two on-chain **inside** deltas. The ranges ending at initialized ticks 202770 and 203070 enclose the desired upper boundary. No liquidity modification occurred in this block, and the common lower boundary was never crossed. The smaller range gives the lower bound and the larger range the upper bound, separately for both currencies. Each delta is checked against the full block's growth. All other blocks contribute their full measured global growth. This tightens the interval from 9.89–129.99 bp to 13.90–15.72 bp. [StateView interface](https://github.com/Uniswap/v4-periphery/blob/c6e4754dab11bd38c6f08ac51c3c868569e93d64/src/interfaces/IStateView.sol)
4. Value one unit of liquidity at the opening slot0 using its two principal amounts. Divide each accumulated Q128 fee-growth delta by 2¹²⁸, convert WETH fees to USDC at the terminal slot0, then divide by opening LP value. Escrow equals the maximum WETH the range can hold times the floor price. Scaling the marginal result to 1,000 USDC illustrates units and assumes the position leaves prices and liquidity materially unchanged.

For scale, the separate 14-term ETHUSDT exercise study implied gross fee hurdles of 1.29 bp per deposit under its first-breach rule and up to 53.68 bp under its hindsight timing bound. This one pool-day falls between them. The day, quote asset, execution venue and exercise opportunities differ. A sustainable underwriting spread would require many matched pool-days, actual underwriter fills and capital costs. [Paired exercise study](../decision-replay/README.md)

## Reproduce

Run from the repository root with Python 3.9+ and an archive-capable public Ethereum RPC. The default uses Tenderly's public endpoint.

```sh
python3 research/v4-fees/measure.py
```

The script pins the three block hashes and a digest of all ordered swap logs, and reads the original Q128 accruals each run. The results were cross-checked using Alchemy's public endpoint for historical state and PublicNode for log queries. All calls are public reads.
