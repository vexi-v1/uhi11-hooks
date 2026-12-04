# Would a buyer pay the repriced premium with access to Ethereum v3?

## Best direct venue for each leg

The cheapest way to buy 0.75 WETH outright was Ethereum v3 at 500 ppm (1,377.076157 USDC). For the 0.066365203809953541 WETH top-up, the cheapest was the matched ordinary v4 twin (121.810223 USDC). Its full order cost 1,378.679790 USDC. The historical v4 pool quoted 1,390.447720 and 121.914969 USDC respectively. All four v3 tiers appear below. The same Safe started both alternatives with 2,000 USDC and no right. Its bid and the alternative full purchase used the same Safe nonce. Exercise used the next nonce. Each portfolio ended with 0.75 WETH and no right.

| Signed premium (USDC) | Buyer saving before gas | At 1 gwei | At historical median fees |
| ---: | ---: | ---: | ---: |
| 3.760085 | +21.075329 | +19.765247 | +20.616888 |
| 24.484533 | +0.350881 | −0.959205 | −0.107562 |

At the higher premium the bid, mixed close and direct full purchase used 324,123, 569,831 and 179,725 gas. The ordinary LP received no fee from the competing full purchase on v3. The independent twin earned the option holder's top-up fee. At 1 gwei the covered writer needed 23.437366 USDC and the buyer could pay 23.525328 USDC. All allowed integer reserve settings at the fixed auction second missed this interval. The adjacent premiums were 23.415512 and 23.593682 USDC. [Original mixed receipts](hybrid-original.json) · [Repriced mixed receipts](hybrid-repriced.json)

## Can this lot pay for opening its own auction?

The curator signed a separate `openSeries` transaction consuming **147,834 gas**. Its block immediately precedes the writer’s deposit in the 134 bps mixed run. An ordinary LP and a spot buyer need no series. This single-writer lot pays no opening fee to the curator. An independent sponsor therefore spends **0.271167 USDC** at 1 gwei and the common closing mark, or **0.134556 USDC** using the historical opening block’s 0.514215617 gwei and 1,770.035495 USDC/WETH. The sponsor leaves the two parties’ payoffs above unchanged. [Signed opening and both branches](hybrid-repriced.json) · [Historical fees](../fees/README.md)

| Ordinary alternative | Buyer ceiling less writer floor, 1 gwei | After paying curator | Two-party room, historical P50 | After paying curator |
| --- | ---: | ---: | ---: | ---: |
| Best direct venue for each leg | 0.087963 | **−0.183204** | 0.861049 | **+0.726493** |
| Matched v4, buyer swaps first | 1.434506 | +1.163339 | 2.196144 | +2.061589 |
| Matched v4, LP withdraws first | 1.935107 | +1.663940 | 2.699008 | +2.564453 |

All figures are USDC for one lot and assume existing approvals. At 1 gwei **no premium can cover all three parties** in the mixed comparison if the measured fills, closing mark and gas units stay fixed. Changing only the premium transfers USDC between buyer and writer. At historical P50, if the writer covers the opening bill, both can gain at premiums strictly between **23.650478** and **24.376971** (rounded). The executed 24.484533 still exceeds the buyer’s ceiling. Both equal-depth orderings at that premium can cover the opening bill even if one party pays it in full. Another bidding second can change eligibility, inclusion fees, gas and execution. The continuous bounds are an accounting sensitivity on the signed path. [Both signed equal-depth orderings](../joint/repriced.json)

## Using v3 for both legs

**On this November 15 fork, the 24.484533 USDC premium lost to direct v3 spot after gas.** A Safe that held 2,000 USDC until close spent **1,377.076157 USDC** for 0.75 WETH. The other branch paid the premium, exercised for 0.683634796190046459 WETH and bought the remaining 0.066365203809953541 WETH in that transaction, spending **1,376.757241 USDC** across bid and close. Its 0.318916 USDC token saving became a **0.999204 USDC loss at 1 gwei** or a **0.140935 USDC loss** at historical median inclusion fees. The original 3.760085 premium still saved the buyer 19.725314 USDC at 1 gwei, while the writer gave up 19.677281 USDC against the ordinary LP. [Repriced signed branches](repriced.json) · [Original signed branches](original.json)

## All direct v3 fee tiers on the pinned block

The canonical Factory returned all four pools. QuoterV2 priced both exact outputs against Ethereum block 26,423,850. We chose the lowest gross USDC input separately for each size, before signing any buyer transaction. The full purchase used 500 ppm; the top-up used 100 ppm. Both mined Universal Router swaps paid their respective quoted amounts. [Selection protocol](PROTOCOL.md) · [Pool addresses, active liquidity and raw quotes](quotes.json) · [Official v3 deployments](https://developers.uniswap.org/docs/protocols/v3/deployments/v3-ethereum-deployments)

| v3 fee, ppm | Pre-trade USDC/WETH | 0.75 WETH costs | Top-up costs |
| ---: | ---: | ---: | ---: |
| 100 | 1,835.730489 | 1,377.111188 | **121.842188** |
| 500 | 1,835.170511 | **1,377.076157** | 121.852469 |
| 3,000 | 1,832.541091 | 1,378.590353 | 121.983295 |
| 10,000 | 1,820.823626 | 1,382.715571 | 122.085743 |

The matched ordinary v4 twin remains the equal-depth control. Its pre-trade mark was 1,834.265489 USDC/WETH. Moving the full purchase to v3 saved 1.603633 USDC: the higher v3 starting mark added 0.678766, while fees and price movement relative to each venue's mark cost 2.282399 less. On the small top-up the v3 mark added 0.097225 and fees plus price movement saved 0.065260, increasing that leg's cost by 0.031965. Together the venue choices reduced the repriced buyer's pre-gas 1.954514 USDC advantage over the matched twin to 0.318916. [Matched v4 comparison](../joint/README.md)

## Who pays?

The repriced Safe paid 324,123 gas to bid and 574,211 to exercise and top up; the direct Safe spot purchase used 179,725. Both alternatives used the same funded Safe with existing approvals. Each v3 branch left the ordinary v4 LP outside the buyer's trade. The ordinary position returned 0.683634796190046459 WETH + 576.142859 USDC, while the covered writer redeemed 1,831.057912 USDC. At 1 gwei, after both LPs' deposit and exit gas, the writer's minimum premium was **23.437366 USDC** and the buyer's maximum was **23.485329 USDC**. That 0.047964 interval remained narrower than the step between 128 bps (23.415512) and 129 bps (23.593682) at the fixed auction second. Other timing and fee conditions can change these bounds. Only 20 and 134 bps were exercised here. [Historical gas methodology](../fees/PROTOCOL.md)

This is a single selected historical block with local orders. Acquiring the right still required an auction fill. The direct v3 routes used existing deployed contracts; the hook and matched twin ran on private chain 31337. Setup sourced USDC by selling disposable WETH directly in a separate v2 pool. The runner checked each v3 pool's price, active liquidity and both quoted debits against the pristine fork before settlement. [Official v2 deployments](https://developers.uniswap.org/docs/protocols/v2/deployments)

```sh
python3 research/rangecall-fork/v3/replay.py --verify research/rangecall-fork/v3/repriced.json
python3 research/rangecall-fork/v3/replay.py --verify research/rangecall-fork/v3/hybrid-repriced.json
forge build
python3 research/rangecall-fork/v3/replay.py --terms quote
python3 research/rangecall-fork/v3/replay.py --terms original > /tmp/v3-original.json
python3 research/rangecall-fork/v3/replay.py --terms repriced > /tmp/v3-repriced.json
python3 research/rangecall-fork/v3/replay.py --terms repriced --hybrid > /tmp/v3-hybrid-repriced.json
```
