# The writer's downside buffer on the preceding 28 dates

**The average writer result reversed on the adjacent October sample.** At the same exit as an ordinary LP, the original 20 bp RangeCall lost the writer **6.219274 USDC per scheduled one-WETH lot**, compared with a gain of 1.044422 USDC on the 27 non-calibration November dates. The writer won on 21 dates, lost on all five capped terms, and tied on two skipped dates. This comparison cancels the same liquidity fees exactly. [Prespecified October protocols](../PROTOCOL.md) · [November comparison](../../rangecall-reserve/writer-buffer/README.md)

On the ordinary LP's six worst October dates, writing the call improved the same-date average by **17.70 bp** and the self-funded spot cash buffer by **0.35 bp**. On its six best dates the writer-minus-ordinary difference was **-195.18 bp**. The call transfers compensation from days where the writer can deliver a valuable right to days where a small premium is the entire difference. Those are historical economic exposures conditional on a paying holder.

## Equal exits and equal initial capital

Each date starts with one WETH. NAV is denominated in USDC and the return is in basis points of the bid value of that WETH. Each portfolio's worst or best average uses its own ordered dates. The two paired columns instead hold the ordinary LP's dates fixed. All scheduled days remain in the denominator. Sorting propagates possible fee uncertainty. The machine output lists all possible date sets at every horizon.

| Period | Statistic | Full ordinary LP | RangeCall writer | Equal-cash ordinary LP | Writer minus ordinary on the same ordinary dates | Equal-cash LP minus ordinary on those dates |
|---|---|---:|---:|---:|---:|---:|
| Oct 8–21 | Mean | 77.91 to 81.93 | 60.81 to 64.83 | 77.77 to 81.79 | -17.10 | -0.14 to -0.13 |
| Oct 8–21 | Worst 3 | -163.95 to -161.95 | -142.75 to -140.74 | -163.61 to -161.61 | 21.20 | 0.34 |
| Oct 8–21 | Best 3 | 366.84 to 374.60 | 212.48 to 220.23 | 366.21 to 373.96 | -154.36 | -0.64 to -0.63 |
| Oct 22–Nov 4 | Mean | 113.29 to 115.21 | 77.88 to 79.79 | 113.03 to 114.94 | -35.42 | -0.27 to -0.26 |
| Oct 22–Nov 4 | Worst 3 | -193.14 | -171.90 | -192.73 | 21.24 | 0.41 |
| Oct 22–Nov 4 | Best 3 | 648.69 to 654.43 | 412.70 to 418.44 | 647.28 to 653.00 | -235.99 | -1.43 to -1.41 |
| All 28 | Mean | 95.60 to 98.57 | 69.34 to 72.31 | 95.40 to 98.36 | -26.26 | -0.21 to -0.20 |
| All 28 | Worst 6 | -182.84 to -181.14 | -165.13 to -163.43 | -182.48 to -180.79 | 17.70 | 0.35 |
| All 28 | Best 6 | 507.77 to 514.51 | 312.59 to 319.34 | 506.74 to 513.48 | -195.18 | -1.04 to -1.02 |

| Period | Worst ordinary dates | Best ordinary dates |
|---|---|---|
| Early | 10-14, 10-17, 10-19 | 10-08, 10-12, 10-20 |
| Late | 10-22, 10-25, 11-02 | 10-29, 10-30, 11-04 |
| All | 10-14, 10-17, 10-22, 10-24, 10-25, 11-02 | 10-08, 10-12, 10-20, 10-29, 10-30, 11-04 |

The three portfolios have identical worst and best date sets under the matched-exit rule, including after accounting for absolute fees. With the November mean–worst score as a secondary interpretation, an owner who weighs their own worst three days against the mean would robustly prefer the covered position to both alternatives at a worst-day weight of **44.86%** in the first half and **62.80%** in the second. A weight of 62.80% therefore satisfies both fortnight comparisons before costs. These are algebraic break-even preferences, with no observed LP expressing such a preference. An owner maximizing mean wealth prefers an ordinary alternative in each half.

The 26 eligible terms fitted the existing 10 USDC bid maximum. Five ended at the cap, one exercised physically and 20 lapsed. On October 20 and 24 the range entered before the bid, so all three portfolios retain the ordinary position until expiry with zero new cash. All 28 positions opened entirely in WETH. Gross same-close writer differences averaged −4.542015 USDC in the early fortnight and −7.896533 USDC in the late one, or **−6.697680 USDC per accepted sale** across the 26 eligible terms. Gas and financing are excluded.

At every eligible bid the self-funded LP could obtain its precise 4.715126–5.470788 USDC cash on ordinary spot, then hold the remainder on the same ticks. The five single-pool, exact-output quotes required 0.0021042573–0.0021890410 WETH at the best venue. v3/100 won 18 dates, v4/500 won 7 and v3/500 won 1. Reducing deposited WETH lowers the position's future fee share. Principal, fees and retained wei are included as in the November comparison. The recorded quotes are historical read-only calls to official Quoters. They do not record a spot trade or an options sale.

## Keep the ordinary LP until the scheduled close

A simultaneous exit grants an ordinary LP the same intra-swap cap mark as the automated writer. An owner holding ordinary liquidity through the fixed late decision earns subsequent fees and remains exposed to price reversals. The following differences compare the writer's retained cap proceeds with those ordinary holdings. The writer collects and holds the same proceeds under either rule. The first cap observation comes from the ordered Swap log, including its actual square-root price. Three cap blocks had already returned above the lower tick before block end.

| Cap date | First cap tick | Closing v4 USDC/WETH | Writer minus ordinary if both close at cap, USDC | Writer minus ordinary if ordinary stays, USDC |
|---|---:|---:|---:|---:|
| 2026-10-08 | 196159 | 2472.19 | -59.709114 | 158.04 to 161.36 |
| 2026-10-12 | 196598 | 2445.40 | -58.761416 | 141.77 to 146.35 |
| 2026-10-29 | 197397 | 2257.02 | -54.679511 | 135.49 to 146.54 |
| 2026-10-30 | 192940 | 2241.39 | -52.430641 | 67.98 to 71.13 |
| 2026-11-04 | 198322 | 2425.07 | -52.746155 | -54.71 to -53.70 |

| Period | Statistic | Full ordinary LP | RangeCall writer | Equal-cash ordinary LP | Writer minus ordinary on the same ordinary dates | Equal-cash LP minus ordinary on those dates |
|---|---|---:|---:|---:|---:|---:|
| Oct 8–21 | Mean | -40.78 to -35.97 | 60.81 to 64.83 | -40.67 to -35.87 | 99.65 to 101.86 | 0.11 to 0.12 |
| Oct 8–21 | Worst 3 | -374.14 to -364.12 | -142.75 to -140.74 | -373.35 to -363.35 | 397.56 to 407.87 | 0.77 to 0.80 |
| Oct 8–21 | Best 3 | 164.76 to 174.04 | 212.48 to 220.23 | 164.57 to 173.82 | 10.94 | -0.22 to -0.19 |
| Oct 22–Nov 4 | Mean | 11.67 to 17.33 | 77.87 to 79.79 | 11.63 to 17.28 | 61.78 to 66.53 | -0.06 to -0.04 |
| Oct 22–Nov 4 | Worst 3 | -220.36 to -204.03 | -171.90 | -219.88 to -203.60 | 209.15 to 225.06 | 0.43 to 0.49 |
| Oct 22–Nov 4 | Best 3 | 289.13 to 296.04 | 412.69 to 418.43 | 288.50 to 295.39 | 29.67 to 35.93 | -0.65 to -0.62 |
| All 28 | Mean | -14.56 to -9.32 | 69.34 to 72.31 | -14.52 to -9.30 | 80.71 to 84.19 | 0.02 to 0.04 |
| All 28 | Worst 6 | -297.25 to -284.07 | -165.13 to -163.43 | -296.62 to -283.48 | 303.35 to 316.46 | 0.60 to 0.64 |
| All 28 | Best 6 | 226.95 to 235.04 | 312.59 to 319.33 | 226.53 to 234.61 | 20.30 to 23.43 | -0.43 to -0.41 |

Four of the five capped days change sign when the ordinary position stays in the pool. Relative to that continued liquidity, the writer gained **80.71–84.19 bp** per scheduled offer on average. November 4 remains an adverse example even under the continued-liquidity rule. These policies have different worst-day memberships, so comparing the two own-tail averages gives a different number than fixing the ordinary LP’s worst dates.

### How much fee data are bounded?

The full historical digest covers 15,731 swaps, 64 liquidity modifications and zero donations. The original crossing-block fee-growth method applies directly on 25 complete dates. An archive rate limit left 46 StateView calls unavailable across seven crossing blocks on the other three dates. The default pins this measurement boundary. Fifteen tick-bitmap words can be reconstructed from the authenticated liquidity history. Two crossing blocks on October 13 and 14 use verified whole-block growth as the ceiling. Five crossing blocks on the unsold October 20 term use observed swap input fees, step rounding and a floor on historical active liquidity to bound in-range fee growth. No common-fee cancellation was assumed for absolute portfolio wealth. No unobserved fee is recorded as a realized zero. The possible worst/best date memberships remained unique under these bounds at both horizons. The actual cap hashes and ordered log indices, fee data and fallback block hashes are in the archived inputs.

## Reproduce

The offline run uses Python 3. The public capture also requires Foundry `cast` and an Ethereum archive supporting canonical-hash calls. Run from the repository root.

```sh
python3 research/v4-october/writer/study.py > /tmp/october-writer.json
python3 research/v4-october/writer/capture.py --cache /tmp/uhi11-october-cache > /tmp/october-writer-observations.json
python3 research/v4-october/writer/study.py /tmp/october-writer-observations.json > /tmp/october-writer-fresh.json
cmp /tmp/october-writer.json /tmp/october-writer-fresh.json
```

The capture verifies the frozen pool event digest, the historical liquidity modifications and each cap log. Its archive records the per-date liquidity depth floor, full and reduced integer liquidity, five-venue quote amounts, first cap and closing observations, and fee bounds on unchanged historical flow. Counterfactual fees are bounded with original liquidity dilution. A synthetic pool's actual flow after adding this position or paying a holder is unobserved. [October market observations](../market.json.gz) · [Archived writer inputs](observations.json.gz)
