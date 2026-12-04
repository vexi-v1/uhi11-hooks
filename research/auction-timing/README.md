# What did waiting to bid cost a RangeCall buyer?

On the 365 ETH paths from 2025, bidding at **01:59 UTC** improved the simulated buyer's net mark by **27.76 basis points per offered day** relative to bidding at 01:30. The cheaper bids saved 28.80 bp per offer in premium while the change in eligible days cost 1.04 bp in gross payoff. The buyer gained 13.46 bp per offer at the later time and the seller gave up 13.46 bp against an equal plain LP. A 01:45 bid nearly broke even. These prices assume nobody bought the right before the scheduled bid. [Fixed study protocol](PROTOCOL.md)

The late strategy ended positive in every quarter of 2025, with **72 of 345** filled rights profitable after the modeled premium. Its average per offered day was +21.59 bp in the 2024 window and −8.07 bp in the 2026 window. The late quote improved the buyer's economics across all three samples. The counterparty accepting that quote earned less than a matched plain LP in two of them. Actual competition and the ability to exercise and monetize the remaining base determine whether this price was accessible.

## Entire policy, including days without a fill

Values are bp of one day's opening base value. Each offered day receives equal weight. A buyer who cannot bid pays zero premium and receives zero payoff. On that day the selling LP keeps the equivalent plain position. Both short samples run November 19 through December 2 inclusive.

| Sample | Bid UTC | Buyer gross | Premium paid | Buyer net | Seller vs plain | Buyer change vs 01:30 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 2025 | 01:30 | 34.75 | 49.05 | −14.30 | +14.30 | — |
| 2025 | 01:45 | 33.71 | 33.95 | −0.24 | +0.24 | +14.07 |
| 2025 | 01:59 | 33.71 | 20.25 | +13.46 | −13.46 | +27.76 |
| 2024 window | 01:30 | 43.01 | 51.01 | −8.00 | +8.00 | — |
| 2024 window | 01:45 | 43.01 | 35.71 | +7.31 | −7.31 | +15.30 |
| 2024 window | 01:59 | 43.01 | 21.42 | +21.59 | −21.59 | +29.59 |
| 2026 window | 01:30 | 11.82 | 47.37 | −35.54 | +35.54 | — |
| 2026 window | 01:45 | 11.82 | 33.16 | −21.33 | +21.33 | +14.21 |
| 2026 window | 01:59 | 11.82 | 19.89 | −8.07 | +8.07 | +27.47 |

## Filled rights only

All values except the counts are bp per assumed fill. Positive fills count strictly positive buyer net marks. At 01:59 in 2025, 24 rights reached the cap, 55 exercised physically and 266 lapsed. Rare profitable paths carried most of the mean.

| Sample | Bid UTC | Fills/offers | Buyer gross | Ask | Buyer net | Seller vs plain | Positive fills |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2025 | 01:30 | 351/365 | 36.14 | 51.01 | −14.87 | +14.87 | 67 |
| 2025 | 01:45 | 347/365 | 35.46 | 35.71 | −0.25 | +0.25 | 71 |
| 2025 | 01:59 | 345/365 | 35.66 | 21.42 | +14.24 | −14.24 | 72 |
| 2024 window | 01:30 | 14/14 | 43.01 | 51.01 | −8.00 | +8.00 | 3 |
| 2024 window | 01:45 | 14/14 | 43.01 | 35.71 | +7.31 | −7.31 | 3 |
| 2024 window | 01:59 | 14/14 | 43.01 | 21.42 | +21.59 | −21.59 | 3 |
| 2026 window | 01:30 | 13/14 | 12.73 | 51.01 | −38.28 | +38.28 | 1 |
| 2026 window | 01:45 | 13/14 | 12.73 | 35.71 | −22.98 | +22.98 | 1 |
| 2026 window | 01:59 | 13/14 | 12.73 | 21.42 | −8.69 | +8.69 | 1 |

## What waiting missed

In 2025 the 01:45 buyer lost six days eligible at 01:30 and picked up two others. The 01:59 buyer lost eight and picked up the same two. For both delays, three missed midpoint fills had positive gross payoff (January 17, September 26 and December 8). The first two also exceeded the midpoint premium. The two regained days (May 7 and November 21) had recovered sufficient distance from strike by the later bid and produced no payout. Both short windows kept exactly the same eligible days at all three times.

| 2025 quarter | Buyer net/offer at 01:30 | At 01:45 | At 01:59 |
| --- | ---: | ---: | ---: |
| Q1 | −19.43 | −6.38 | +7.66 |
| Q2 | −13.66 | +1.02 | +14.44 |
| Q3 | −5.67 | +7.75 | +21.42 |
| Q4 | −18.56 | −3.46 | +10.20 |

## How the auction and payoff were calculated

One assumed eligible lot holds one base at an opening mark of one. The reserve is 20 bp of strike notional. The opening ask is the greater of the reserve and the lesser of four reserves or the full-range cash cap. The discount from that opening ask grows linearly with elapsed seconds from 01:00. At exactly 02:00 bids are closed. The contract rounds reserve up and rounds each elapsed discount down in quote atoms. This normalized comparison uses continuous token amounts throughout. The bid screens require an untouched range since the 00:00 opening and at least 50 whole ticks to the +200 strike at the bid's open. Using prior bar highs approximates pre-sale entry. The actual hook also checks fee-growth staleness and minimum lot size. [Auction math](../../src/rangecall/RangeCallMath.sol) · [Bid and settlement implementation](../../src/rangecall/RangeCallHook.sol)

A live high reaching the +690 cap locks the claim. Otherwise the holder signals after the 23:58 close and buys the remaining base if both that close and the 23:59 opening print exceed strike. If the buyer takes no action the final live minute can still reach the cap. Other rights lapse at midnight. The physical payoff values cash plus purchased base at the exercise price after subtracting strike paid. The benchmark LP holds the identical liquidity until the same exit. Common range fees cancel. All dates were cross-checked against the prior 01:30 eligibility, premium and managed payoff. [Original midpoint replay](../decision-replay/replay.py) · [Unrounded timing results](results.json)

CEX bars proxy v4 swaps and give no evidence of an offered lot, competitor arrival, fee growth, block inclusion or market depth. The study assumes every eligible scheduled bid fills, the buyer can fund exercise, and the remaining base can be marked at the observed price. Gas, funding, liquidation costs, slippage and impact are excluded. The returns describe a hypothetical bilateral transfer on these historical paths. [Binance archive documentation](https://github.com/binance/binance-public-data)

## Reproduce

Run from the repository root using Python 3.9 or newer. The first run caches 12 monthly ZIPs and 28 daily ZIPs, verifies the pinned 2025 archive hashes and both daily window manifests, and prints the JSON report.

```sh
python3 research/auction-timing/replay.py
```

For custom cache directories, pass `--monthly-cache` and `--daily-cache`. [Monthly SHA-256 hashes](../annual-replay/SHA256SUMS) · [Daily window manifest hashes](../decision-replay/replay.py)
