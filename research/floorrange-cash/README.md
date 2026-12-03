# How much idle USDC matched a covered LP’s worst three days?

On a 1,000 USDC opening budget, holding **34.1437 USDC idle** and supplying the remaining **965.8563 USDC** to a plain range matched a fully deployed FloorRange LP’s average closing wealth on the three worst dates in the November 5–18 calibration window. Keeping that same 3.414368% cash allocation in the next 14 days produced a higher average, higher minimum and higher worst-three-day average than the covered position. The cash allocation did less on the largest insurance payout in the calibration period, November 14. The test concerns one observed pool and three hypothetical exercise dates.

## Terminal USDC on 1,000 at opening

Every row uses the same exit block, mark and overall range depth for all three portfolios. A separate LP supplies the 3.414368% of range liquidity that the cash holder does not provide. The investor controls the remaining 96.585632%. Figures span the original lower and upper estimates of range fees, with like fee bounds paired across alternatives. Each day starts again at 1,000 USDC.

| Dates | Portfolio | Mean | Worst close | Mean of three worst closes | Mean close on WETH-up days |
| --- | --- | ---: | ---: | ---: | ---: |
| Nov 5–18 | Covered | 985.668–985.720 | 940.217–940.227 | 949.712–949.816 | 1,004.158–1,004.221 |
| Nov 5–18 | Plain | 985.577–985.647 | 936.607–937.019 | 947.934–948.076 | 1,004.484–1,004.569 |
| Nov 5–18 | Plain + idle USDC | 986.069–986.137 | 938.772–939.170 | 949.712–949.849 | 1,004.331–1,004.413 |
| Nov 19–Dec 2 | Covered | 996.392–996.448 | 941.263–941.278 | 974.727–974.732 | 1,008.306–1,008.414 |
| Nov 19–Dec 2 | Plain | 996.615–996.692 | 939.253–939.274 | 974.335–974.342 | 1,008.788–1,008.935 |
| Nov 19–Dec 2 | Plain + idle USDC | 996.731–996.805 | 941.328–941.347 | 975.211–975.218 | 1,008.488–1,008.630 |

The training window's covered worst date was November 5 and the other two portfolios' worst date was November 14. All three had their worst validation close on November 20. On the five validation dates when WETH rose from opening to exit, holding cash sacrificed **0.300–0.305 USDC** per up day versus putting the whole budget into the plain LP. Buying cover cost **0.481–0.520 USDC** versus plain on those same days. On six WETH-up dates during training, the corresponding costs were 0.153–0.156 and 0.326–0.348 USDC. The cash portfolio beat the covered portfolio on 13 of 14 validation dates using the lower fee bound and 14 using the upper bound. Neither count measures willingness to pay.

## Which losses did cash cover?

| Hypothetical exercise | Gross floor transfer | Covered minus full plain | Cash minus covered |
| --- | ---: | ---: | ---: |
| Nov 5 · training | 0.7193 | +0.5142 to +0.5176 | +1.5412 to +1.5443 |
| Nov 14 · training | 5.7729 | +4.9262 to +5.0354 | **−2.8709 to −2.7758** |
| Nov 20 · validation | 2.6423 | +2.0039 to +2.0093 | **+0.0648 to +0.0695** |

The rule matches one historical tail statistic. On an individual steep decline, the cash sleeve reduces exposure proportionally and the funded floor pays at its contract price on the deliverable WETH. November 14 illustrates the difference. The holdout has a single exercise. An LP targeting the three-worst-day average would have exceeded its covered benchmark on this holdout by keeping cash. These 28 observations do not establish that paying 26.5% of post-funding fees to retain the final 34.14 USDC of personal range exposure is worthwhile. The covered holder retained full exposure and did receive greater protection on November 14. An LP’s valuation of that state-specific payoff or an obligation to deploy all its capital was not observed.

## Fee income and the locked choice

| Dates | Full plain fees | Covered LP fees retained | Cash portfolio fees retained | Writer fee received |
| --- | ---: | ---: | ---: | ---: |
| Nov 5–18 | 1.4969–1.5674 | 1.1250–1.1768 | 1.4458–1.5138 | 0.3719–0.3906 |
| Nov 19–Dec 2 | 1.6348–1.7123 | 1.2226–1.2796 | 1.5790–1.6538 | 0.4122–0.4327 |

Fees are marked at each common exit. Let `Fpre` and `Fpost` be the full LP's two fee totals after the original per-day dilution `A/(A+1000)` at activation depth `A`. This scales fees to 87.99–94.40% of their marginal estimate in training and 70.87–87.31% in validation. The denominator always includes the entire 1,000 USDC supplied by investor plus replacement LP. A full plain position closes at `P = marked principal + Fpre + Fpost`. Cover closes at `C = P + floor transfer − 0.265 × Fpost`. A cash allocation of `h` closes at `1000 × h + (1 − h) × P`. As a result, the cash portfolio gives up 3.414368% of its own plain LP fees, averaging **0.0558–0.0585 USDC** in validation. The writer receives 0.4122–0.4327 USDC per term in that window.

At the lower fee bound the training three-worst means were 947.934018 USDC plain and 949.711742 covered. The minimum matching cash share is `(949.711742 − 947.934018) / (1000 − 947.934018) = 3.414368%` using unrounded values. Scaling by a positive constant and adding cash preserves the plain portfolio's day ranking. Each portfolio’s own three worst dates were used. The upper fee endpoints and all validation dates used the original unrounded cash share. The previous window-level returns were already known. No holdout returns were used to fit the allocation. [Prespecified calculation](PROTOCOL.md)

The published studies omitted the LP-only fees from opening to 01:33 because they cancel when two equally funded LPs are compared. An investor leaving cash idle forgoes a fraction of those fees. The rebuild includes 549 early and 454 late pre-funding swaps, with zero donations, zero empty-liquidity observations and zero ambiguous boundary crossings. Marginal pre-funding fees averaged 1.0300 bp early and 0.9324 bp late. Seven additional StateView reads were confirmed by canonical block hash at four distinct block heights. With the cash share fixed, using observed opening depth for the early fee segment instead changes validation mean wealth by under 0.00004 USDC and leaves the worst-three result unchanged. [Pre-funding archive inputs](prefees.json) · [Seven hash-bound reads](pinned-missing-reads.json)

The comparison assumes available coverage at the posted fee rate, a zero yield on idle USDC, a third party replacing the missing liquidity at the same ticks, and every party using the same modeled exercise/expiry mark. Monetary outcomes exclude individual gas, financing, execution costs and taxes. No covered LP, underwriter or replacement LP was observed placing a project-specific order. Pool depth and all fees actually realized by future users could change. Core inputs are the [published holdout at cfc8927](https://github.com/vexi-v1/uhi11-hooks/blob/cfc8927/research/v4-holdout/results.json) and [original terms at d5b50c4](https://github.com/vexi-v1/uhi11-hooks/blob/d5b50c4/research/v4-term-replay/results.json).

## Reproduce

From the repository root, run the first two commands offline. The JSON comparison uses the included pre-funding observations. The optional rebuild verifies each cohort's ordered event digest and both currencies' fee growth from the original caches. Supply an archive endpoint with `--rpc` to fetch missing observations. [Comparison](compare.py) · [Pre-funding rebuild](rebuild_prefees.py) · [Complete results](results.json)

```sh
python3 research/floorrange-cash/compare.py
python3 research/floorrange-cash/compare.py --json > /tmp/floor-cash-results.json
cmp /tmp/floor-cash-results.json research/floorrange-cash/results.json
python3 research/floorrange-cash/rebuild_prefees.py --holdout-cache /path/to/holdout/cache > /tmp/floor-prefees-rebuilt.json
```
