# One year of ETH paths challenges the FloorRange and RangeCall assumptions

At the example auction price of **51.01 bp**, RangeCall's scheduled buyer fell short in all four quarters of 2025. A buyer earned a positive mark on **67 of 351** eligible rights after paying that premium. The modeled annual mean was **−14.87 bp per filled right**, before gas or financing.

FloorRange exercised on **21 of 365** assumed funded terms. With a 26.5% underwriter fee share, the underwriter needed average gross fees of **5.86 bp of the opening LP deposit per funded day** to cover the transferred principal under the fixed first-breach policy. The quarterly threshold ranged from **0.18 to 13.66 bp**. These hurdles measure the fees a range would have needed. This study did not observe range-specific fees or auction bids.

## Implications for a finalist

- **RangeCall.** The buyer policy mattered: exercising before lapse increased average gross value from 17.30 to 36.14 bp. The scheduled policy came closest to the fixed ask in Q3, at 45.15 bp. Over the year its mean payoff exceeded the example's 20.40 bp reserve, so the exercise outcomes alone cannot rule out cheaper fills later in an auction. The median holder lost the whole assumed premium. The writer's worst transfer relative to the matching plain LP was −202.01 bp after the premium, including in quarters where the writer had a positive average.
- **FloorRange.** The holder's median principal gain among the 21 exercises was 16.83 bp of the opening deposit. The underwriter's worst loss under that same policy was 110.21 bp of the deposit on April 7, about 1.17% of starting escrow. The separate best-in-hindsight bound gives a much larger annual fee hurdle, **88.71 bp**, and a worst single loss of **19.46% of escrow** at the February 3 trough. The low hurdle for immediate exercise is sensitive to how the holder times the transaction.
- **Selection.** FloorRange's escrow-funded payout and the underwriter's obligations can be demonstrated directly in the transaction demo. At these terms its economic viability remains open: the annual paths show how widely the fee hurdle changes and how much capital an underwriter needs. The RangeCall results weaken the case for its assumed midpoint premium. The two payoffs use different denominators and counterparties, so a direct comparison of their basis-point magnitudes would not select a winner.

## Quarterly results

Coverage: 365 UTC days, 525,600 one-minute bars. Assumed ask: 51.01001599 bp. Initial escrow: 93.915346%.

### RangeCall buyer outcomes (bp of opening base value; wins require gross payoff above the ask)

| Period | Eligible/offered | Passive gross | Scheduled gross | Passive net | Scheduled net | Passive wins | Scheduled wins |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Q1 | 88/90 | 14.38 | 31.13 | -36.63 | -19.88 | 5/88 (5.7%) | 17/88 (19.3%) |
| Q2 | 85/91 | 23.81 | 36.38 | -27.20 | -14.63 | 8/85 (9.4%) | 15/85 (17.6%) |
| Q3 | 89/92 | 19.90 | 45.15 | -31.11 | -5.86 | 7/89 (7.9%) | 21/89 (23.6%) |
| Q4 | 89/92 | 11.37 | 31.83 | -39.64 | -19.18 | 4/89 (4.5%) | 14/89 (15.7%) |
| 2025 | 351/365 | 17.30 | 36.14 | -33.71 | -14.87 | 24/351 (6.8%) | 67/351 (19.1%) |

### RangeCall distribution (scheduled policy, bp of opening base value)

| Period | Unattended latches | Scheduled manual exercises | Median holder net | Worst holder net | Median seller vs plain | Worst seller vs plain |
| --- | --- | --- | --- | --- | --- | --- |
| Q1 | 5 | 16 | -51.01 | -51.01 | 51.01 | -202.01 |
| Q2 | 8 | 10 | -51.01 | -51.01 | 51.01 | -202.01 |
| Q3 | 7 | 18 | -51.01 | -51.01 | 51.01 | -202.01 |
| Q4 | 4 | 14 | -51.01 | -51.01 | 51.01 | -202.01 |
| 2025 | 24 | 58 | -51.01 | -51.01 | 51.01 | -202.01 |

### FloorRange first-below-close policy (bp of opening LP deposit unless stated)

| Period | Exercises/funded | Mean transfer | Median if exercised | Worst if exercised | Worst / initial escrow | Mean fees required |
| --- | --- | --- | --- | --- | --- | --- |
| Q1 | 11/90 (12.2%) | 3.62 | 22.39 | 81.43 | 0.867% | 13.66 |
| Q2 | 4/91 (4.4%) | 1.46 | 10.17 | 110.21 | 1.173% | 5.53 |
| Q3 | 1/92 (1.1%) | 0.05 | 4.48 | 4.48 | 0.048% | 0.18 |
| Q4 | 5/92 (5.4%) | 1.12 | 21.88 | 35.76 | 0.381% | 4.23 |
| 2025 | 21/365 (5.8%) | 1.55 | 16.83 | 110.21 | 1.173% | 5.86 |

### FloorRange oracle hindsight bound (same units; hindsight choices are unavailable to a holder)

| Period | Mean bound | Gross fees at the bound | Worst bound / initial escrow |
| --- | --- | --- | --- |
| Q1 | 52.45 | 197.93 | 19.461% |
| Q2 | 15.21 | 57.41 | 7.408% |
| Q3 | 1.75 | 6.60 | 1.386% |
| Q4 | 25.16 | 94.93 | 14.471% |
| 2025 | 23.51 | 88.71 | 19.461% |

All RangeCall statistics condition on price eligibility and an assumed auction fill. The passive holder receives only a cap latch. The scheduled holder can purchase remaining base and mark it at the same price at exercise. The seller's difference versus a matched plain LP is the premium less the holder's gross mark. The reference holds the same liquidity through that exact exit. Ordinary range fees cancel under the assumed common path. These are synthetic comparisons driven by exchange bars. Intrabar ordering, on-chain liquidity, slippage, integer rounding, funding, gas and actual fills can change an executable result.

All FloorRange dates assume the underwriter escrows 93.92% of initial LP value at the 01:33 auction fill. The matched LP removes the same range at the same instant. “Transfer” in the tables is the incremental **principal** marked at that exit, before reallocating fees. The median and worst conditional transfers count only exercised terms; the mean and fee hurdle count all assumed funded terms. For an exercised term, with matched post-fill marked fees F and principal transferred D, the LP receives D − 0.265F more than plain and the underwriter receives 0.265F − D before its costs. The oracle bound assumes the holder can choose the lowest remaining live print after seeing the full day. It does not describe an executable policy.

## Reproduce

Run from the repository root with Python 3.9+:

```sh
python3 research/annual-replay/annual.py
```

The first run downloads twelve monthly ETHUSDT Spot 1m ZIPs (about 24 MB); use `--cache DIR` to choose a cache. Every run checks all twelve publisher SHA-256 digests, the OHLC bounds and the expected UTC open and close microsecond timestamps for **525,600 consecutive bars**. The date check requires January 1 through December 31 inclusive. Dates are grouped by calendar quarter and terms are equally weighted at their normalized opening sizes. [Binance public data](https://github.com/binance/binance-public-data) · [Monthly archive directory](https://data.binance.vision/?prefix=data/spot/monthly/klines/ETHUSDT/1m/) · [Pinned publisher checksums](SHA256SUMS)

The [retrospective analysis protocol](PROTOCOL.md) was recorded before retrieving or computing the annual sample. Its SHA-256 is `76c0eb5262c5b67aa3ceeae951abdd10b6c2d124393a0db6bbc3f4936ca7b017`. An independent decimal calculation over the twelve archives reproduced the eligible and winning counts in each quarter, average physical buyer payoffs, policy fee hurdles and worst dates. Changes to the original [payoff model](../decision-replay/replay.py) affect this runner. The payoff model source used for these results has SHA-256 `4abd42e03cc1c751c0fd2f414eb807c489889f003c0504961bc742df4d460b5e`.
