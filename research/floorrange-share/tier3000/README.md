# Does the 3000 ppm v4 pool support a two-sided FloorRange fee share?

**No fee share from 0% through 50% works in either fortnight.** In the specified Ethereum USDC/WETH pool, even giving a single 1,000 USDC position every available LP fee would leave its fully funded writer losing money at the maximum contractual share. The observed flow was 125 swaps across 26 of 28 days, totaling 8.480075 USDC and 0.015369800108889036 WETH of input, plus two liquidity changes and zero donations.

| Mean USDC per 1,000 USDC term | Nov 5–18 | Nov 19–Dec 2 | Pooled |
|---|---:|---:|---:|
| Swaps / modeled floor exercises | 51 / 1 | 74 / 1 | 125 / 2 |
| Required fully funded collateral | 940.3415 | 940.7452 | 940.5433 |
| Protection paid | 4.944066 | 0.157500 | 2.550783 |
| 5% simple carry | 0.116645 | 0.118205 | 0.117425 |
| Gas for funding, atomic close and one approval per window | 0.132195 | 0.135959 | 0.134077 |
| **Upper bound on all post-funding fees available to the position** | **0.002986** | **0.005365** | **0.004176** |
| Best possible writer net at 50% | ≤ −5.191413 | ≤ −0.408981 | ≤ −2.800197 |
| Best possible writer net at 50%, zero carry and gas | ≤ −4.942573 | ≤ −0.154817 | ≤ −2.548695 |
| Writer shares satisfying both LP downside comparisons | 0–50% | Empty | 0–50% |
| Two-sided share interval | Empty | Empty | Empty |

The writer's net increases with fee share. A loss at 500,000 pips therefore eliminates every allowed integer share. In a separate stress bound, give the LP the **entire calendar day's combined LP and protocol fees**, allow up to 30,000 fee-rounding atoms on every swap, and forgive every protection payout and gas expense. The writer's 50% share still falls short of 5% collateral carry by at least 0.106810 and 0.106713 USDC per term in the respective windows.

**LP downside differs between windows.** At a 50% writer share the covered LP's average terminal wealth on its three worst dates exceeds equally sized plain liquidity by 23.0715–23.0727 USDC early and 0.7103–0.7473 USDC late. Against a plain LP retaining the fixed 3.414368% USDC sleeve, the covered LP wins by 20.6807–20.6820 USDC early, but loses by 0.5342–0.5703 late. Even with the LP keeping every fee at 0% writer share, it trails the late cash comparator by at least 0.5218 USDC. The two simulated protection transfers occurred Nov 9 and Nov 20. The pooled test uses six worst days. LP values are gross of each LP's own execution costs. Cash earns zero and comparison liquidity is held equal.

The original 500 ppm pool also produced no joint interval. There the early writer needed 62.15–65.28% of fees and the late LP's cash comparison permitted just 0.24–0.25%. The 3000 ppm pool exhibits much less trading relative to a 1,000 USDC position. These are two separate path-and-flow histories, so the difference cannot be attributed to the fee tier alone. [Original 500 ppm results](../README.md)

## Why an upper bound is sufficient

The [protocol](PROTOCOL.md) keeps the original UTC windows, 01:33 hypothetical entry, first confirmed below-floor minute, 5% carry, receipt gas units, scheduled block median gas pricing and fixed cash fraction. Daily range centers round down to spacing 60. The original ±840 tick width spans exactly 14 spacings on each side. Each term compares the same pool, ticks, opening budget and exit mark. Both early and late states use the specified zero-hook pool ID `0xb9fd8b8b6580b80432037a379071b6fb22bbceff6bafbd57390889c01d8757b9`.

All 125 swaps emitted 3499 ppm combined fees. For gross input `g`, each v4 swap step rounds the combined charge upward by at most one input atom and rounds the protocol deduction down by less than one. The LP part therefore stays below `ceil(g × 3000 / 1,000,000) + 2 × steps`, capped at gross input. The number of monotonic step endpoints is bounded by the number of spacing-60 tick intervals traversed plus three. The looser stress gives every swap the combined fee and 30,000 whole atoms, more than the number of spacing-60 boundaries across the entire valid tick domain. Both token fees are marked at that term's exit price, even if paid outside the LP's range. Assigning every eligible fee to the study LP deliberately overstates its income. LP tail intervals allow the position's earned fees to lie anywhere between zero and this ceiling and re-sort the worst portfolios at both ends.

Funding-time active liquidity, expressed as the capital needed to supply those units in the study's range, was only **0.105–0.129 USDC**. This measures same-range depth. Adding a 1,000 USDC position could materially change flows, the price path and the exercise decision. These outcomes price a fixed observed path and flow with hypothetical contracts; they provide no evidence of actual FloorRange uptake. Signed writer gas units are from the existing local lifecycle benchmark and repriced with this pool's mark at the corresponding historical fee blocks.

## Reproduce

The [observations](observations.json) contain all 127 ordered manager events, per-term state and fee marks, plus the transaction hash and log index of the first checked Swap receipt in each window. The archive capture scans bounded ranges serially, checks every event's canonical block hash, reads StateView by hash, verifies the last observed swap price against each terminal state, and honors HTTP 429 delays. The economics run offline with standard Python. Fresh capture also requires Foundry's `cast` and Ethereum archive access.

```sh
python3 research/floorrange-share/tier3000/compare.py
python3 research/floorrange-share/tier3000/compare.py --json
python3 research/floorrange-share/tier3000/capture.py /tmp/floor-3000-new.json --cache /tmp/floor-3000-rpc
cmp /tmp/floor-3000-new.json research/floorrange-share/tier3000/observations.json
```
