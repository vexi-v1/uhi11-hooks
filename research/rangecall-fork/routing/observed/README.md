# Would a real-sized swap use the sold RangeCall pool?

**The writer collected a trading fee when we sent this order through its sold range. The extra liquidity from that writer alone did not cover the trader's additional gas.** The selected Ethereum swap sold 0.035993483884664933 WETH at 02:48:35 UTC on November 15, 2026. A disposable trader sold the same WETH into each independent fork route. The hook paid more than the existing public pools in these counterfactuals and exactly as much as the equally funded ordinary twin. [Original Ethereum transaction](https://etherscan.io/tx/0x9462edfb9687984c2ea8f06315b61e799da579f9016aab19a1b90e63e383d3c5) · [Signed fork transactions](local.json)

## The historical order

Between the original bid and close, the ordinary USDC/WETH v4 pool emitted 558 swaps on blocks 26,417,263–26,423,850. Its 281 WETH sales used 9.020252 WETH and its 277 WETH purchases delivered 10.534761 WETH. The USDC leg totaled 35,408.290287 across both directions. Min/max WETH per sale were 0.000149755 and 0.154644247. Min/max per purchase were 0.000097460 and 0.170832852. Of those swaps, 430 started inside or traveled through a positive-length segment of the chosen sell range: 225 sales and 205 purchases with 26,344.333776 USDC across their USDC legs. These were actual swaps on the ordinary pool. The count does not establish how many would reroute.

Three earlier range-intersecting legs failed the predeclared state test. The first in block 26,417,486 followed another event in the same pool. The first candidate in 26,417,501 followed a v3-500 swap in the same transaction, and the later candidate in that block followed an earlier change to the canonical v4 pool. The selected v4 Swap was log 131 of block 26,417,509 and sent 65.131346 USDC out. Its canonical starting state matched block 26,417,508. The tick moved from 201298 to 201312, inside the 200840–201330 range. [Selection and skipped legs](market.json) · [Selection rule](PROTOCOL.md)

The sender executed a delegated-account transaction containing 11 recognizable v3/v4 Swap logs and spent 1,421,547 gas across the transaction. The selected swap was its first recognizable swap. We can bound and repeat the individual WETH input. The user's order constraint, aggregate routing objective and willingness to change that transaction remain unknown. The fork also measures the alternative instruction to buy exactly 65.131346 USDC. The latter uses 11,834,396 fewer wei of WETH on canonical v4, which illustrates why the observed expenditure matters. [Raw signed transaction and router context](market.json)

## Same WETH input, outside choices and trader gas

Every local sale uses the same Universal Router, funded EOA, recipient and finite allowance. Each signed instruction requires at least its exact quoted USDC. At the parent, canonical v4 paid more than any public v3 tier. Another trader changed v3-100 before the selected log. That was the only event in that pool in the block. We signed a private alignment swap that reproduced its exact token deltas, sqrt price, liquidity and tick, and then mined the same WETH sale. Its better quote made v3-100 the best observed external direct price available at the selected log. All four v3 tiers are included in the evidence. [Per-venue quotes and within-block state](market.json)

| Independent route | USDC out | Gas on the fork | Trader advantage of hook, after gas at observed fee |
| --- | ---: | ---: | ---: |
| Hook, with sold writer lot | 65.179004 | 157,042 | — |
| Plain v4, same background and writer lot | 65.179004 | 151,859 | −0.007438 USDC |
| Plain v4, background only | 65.178487 | 151,795 | −0.007012 USDC |
| True historical v4 at parent | 65.131346 | 156,282 | +0.046567 USDC |
| v3-500 at parent, best v3 parent quote | 65.120353 | 144,352 | +0.040441 USDC |
| v3-100 at the selected log | 65.141467 | 144,292 | +0.019241 USDC |

The conversion uses the common parent mark of 1,811.905167 USDC/WETH and the original transaction's effective gas price of 0.791978767 gwei. At 1 gwei, the hook's advantage over the in-block v3-100 alternative falls to 0.014435 USDC. For this size that comparison reaches break-even at 1.624852 gwei. Against background alone the added writer liquidity improved the gross price by only 0.000517 USDC and added 5,247 gas. That comparison breaks even at 0.054381 gwei. Equal-depth plain had the same output and used 5,183 fewer gas. These are separate order receipts. The original multileg transaction's gas cannot be assigned to this leg. Multihop, split orders and execution outside the five predefined public pools are unmeasured.

## Who supplied the depth and who received the fee?

Both local pools began with a separate, explicitly funded background LP depositing 30.792766455902330524 WETH and 17,060.592684 USDC. The writer then contributed the original one-WETH nominal range lot to the hooked pool while a separate ordinary LP supplied the same lot in the twin. At the selected parent the local active liquidity was 19,317,479,938,800,637 units against 2,232,368,776,043,291 in the genuine pool, a factor of 8.65. A local actor paid 15,893.845989 USDC and took 8.955177604114916822 WETH per local pool to reach the selected mark after the bid. The fresh pools charged 500 ppm and had no protocol fee. Canonical v4 charged an additional 125 ppm in the selected direction, worth approximately 0.008152 USDC on this input at the common mark. That fee and the different supplied depth both affect the direct venue comparison.

The sold LP lot had 1,756,134,539,890,967 liquidity units. On the hook and equal-depth twin its inside fee growth increased by the same amount, allocating **0.000001636067449302 WETH**, about **0.002964 USDC**, to that lot. To check receipt ownership, we replayed expiry with no subsequent price move on sibling snapshots, once with the order and once without it. The writer redeemed in both. The hook's onchain receipt recorded exactly the additional WETH fee above, zero incremental USDC fees and the same 3.760085 USDC premium. The trade also changed the position's principal mix. The writer's withdrawal includes both principal and fees. [Signed settlements, redemptions, deposits and active-liquidity states](local.json)

The demo can show an LP earning a real fee on a swap routed through a range that already sold a right. To claim organic fee income the pool would also need competitive routing at the liquidity it can actually attract. Neither the historical sender nor the local background LP supplies evidence of that demand.

## Reproduce

Python 3 and Foundry are required. The first two commands verify the archived sender, the isolated trader's signed calls, ERC-20 and pool events, matching quote limits, gas, and the writer's final payments. The last two commands repeat the observation and fresh private forks. Supply unused output paths. The archive receives reads only.

```sh
python3 research/rangecall-fork/routing/observed/market.py
python3 research/rangecall-fork/routing/observed/proof.py
python3 research/rangecall-fork/routing/observed/market.py --refresh /tmp/rangecall-observed-market.json
forge build --quiet && python3 research/rangecall-fork/routing/observed/replay.py --mine /tmp/rangecall-observed-fills.json
python3 research/rangecall-fork/routing/observed/proof.py --sample /tmp/rangecall-observed-fills.json
```
