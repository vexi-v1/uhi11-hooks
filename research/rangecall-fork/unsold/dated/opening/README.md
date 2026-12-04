# Should a writer list after a down day?

Over 55 dates outside the November 15 pilot, listing when WETH opened at or below its previous UTC opening reduced the writer's loss from **2.746 to 0.538 USDC per calendar date** if every eligible offer sold. At equal 50% fill, the rule lost **0.321 USDC** per date. Staying in the matched ordinary LP earned zero incremental USDC. No common fill probability made the pooled rule break even. No flat opening occurred.

November alone looked more favorable to the writer. Excluding the pilot, the rule earned 1.218 USDC per calendar date with full eligible fills and crossed zero at a 2.81% common fill probability. The prospective buyer spent more than waiting on 14 of those 15 dates, an average disadvantage of 2.224 USDC per eligible date even before buyer gas. In October the rule lost the writer 2.232 USDC per date at full eligible fills. Across both cohorts, none of the 28 eligible selected nonpilot dates left both the writer and the buyer strictly ahead of their respective alternatives at the original terms. These descriptive scenarios give no basis for recommending the filter to prospective writers. [Frozen rule](PROTOCOL.md) · [Daily calculation and outputs](results.json.gz)

## Writer versus the same ordinary v4 LP

Each strategy cell gives **listed/eligible, USDC at 100% fills, USDC at equal 50% fills, minimum common fill probability for nonnegative net value**. USDC means divide by *all* dates in the row, including the days the writer chooses to stay in ordinary v4. A selected October 20 or 24 paid listing and recovery costs after the auction became void. A skipped ordinary LP continues earning its own fees and paying its own ordinary costs. Never-list earns zero incremental USDC at every fill probability. “None” means that even the best endpoint of the linear fill scenario loses money. “n/a” means no listing existed.

| Window | Calendar dates | Always list | Flat/down only | Up only |
|---|---:|---|---|---|
| Oct 8–21 | 14 | 14/13, -4.612, -2.349, none | 7/6, -2.635, -1.347, none | 7/7, -1.976, -1.001, none |
| Oct 22–Nov 4 | 14 | 14/13, -8.088, -4.232, none | 8/7, -1.829, -1.055, none | 6/6, -6.260, -3.177, none |
| October cohort | 28 | 28/26, -6.350, -3.290, none | 15/13, -2.232, -1.201, none | 13/13, -4.118, -2.089, none |
| Nov 5–18, ex pilot | 13 | 13/13, +0.340, +0.147, 11.93% | 6/6, +1.955, +0.966, 1.15% | 7/7, -1.615, -0.819, none |
| Nov 19–Dec 2 | 14 | 14/14, +1.597, +0.769, 3.60% | 9/9, +0.534, +0.244, 8.06% | 5/5, +1.063, +0.525, 1.19% |
| November cohort, ex pilot | 27 | 27/27, +0.992, +0.469, 5.08% | 15/15, +1.218, +0.592, 2.81% | 12/12, -0.227, -0.122, none |
| Nov 15 pilot | 1 | 1/1, -19.885, -10.065, none | 1/1, -19.885, -10.065, none | 0/0, +0.000, +0.000, n/a |
| Both cohorts, ex pilot | 55 | 55/53, -2.746, -1.445, none | 30/28, -0.538, -0.321, none | 25/25, -2.208, -1.124, none |
| Nov 5–18, with pilot | 14 | 14/14, -1.105, -0.582, none | 7/7, +0.395, +0.178, 8.92% | 7/7, -1.500, -0.761, none |
| November, with pilot | 28 | 28/28, +0.246, +0.093, 19.58% | 16/16, +0.465, +0.211, 8.43% | 12/12, -0.218, -0.118, none |

## Buyer with an actual 0.75 WETH procurement target

Positive means buying the right and covering any residual at the published scheduled close cost less than waiting and buying the entire 0.75 WETH then. The comparison includes the original premium, strike, cash and finite quotes from the same five v3/v4 candidate venues. Each full and residual spot leg uses its lowest available individual pool quote. The column entries are mean USDC **per selected, eligible purchase**, followed by counts of buyer gains/losses. No eligible quote was missing and no buyer tied. Both structurally void October dates produced no right. Successful modeled asks met the 10 USDC budget. Buyer figures precede buyer gas.

| Window | All eligible purchases | Flat/down eligible purchases | Up eligible purchases | Flat/down buyer USDC per calendar date, full / 50% fills |
|---|---:|---:|---:|---:|
| Oct 8–21 | +4.843 (2/11) | +5.935 (1/5) | +3.906 (1/6) | +2.544 / +1.272 |
| Oct 22–Nov 4 | +8.504 (3/10) | +3.283 (1/6) | +14.594 (2/4) | +1.642 / +0.821 |
| October cohort | +6.673 (5/21) | +4.507 (2/11) | +8.839 (3/10) | +2.093 / +1.046 |
| Nov 5–18, ex pilot | -0.399 (1/12) | -4.311 (0/6) | +2.954 (1/6) | -1.990 / -0.995 |
| Nov 19–Dec 2 | -1.567 (1/13) | -0.833 (1/8) | -2.890 (0/5) | -0.535 / -0.268 |
| November cohort, ex pilot | -1.005 (2/25) | -2.224 (1/14) | +0.519 (1/11) | -1.235 / -0.618 |
| Nov 15 pilot | +21.043 (1/0) | +21.043 (1/0) | — | +21.043 / +10.522 |
| Both cohorts, ex pilot | +2.762 (7/46) | +0.901 (3/25) | +4.845 (4/21) | +0.459 / +0.229 |
| Nov 5–18, with pilot | +1.133 (2/12) | -0.689 (1/6) | +2.954 (1/6) | -0.344 / -0.172 |
| November, with pilot | -0.217 (3/25) | -0.770 (2/14) | +0.519 (1/11) | -0.440 / -0.220 |

The pilot passed the filter. At its opening the writer had the two historical marks at 26,409,492 and 26,416,669. The earliest possible included listing after the second observation was 26,416,670. At the scheduled close, the priced right and residual cost 1,356.032793 USDC and the best single-pool full order cost 1,377.076157. The buyer saved 21.043364 USDC. The writer gave up 19.777109 USDC before listing and exit gas, or 19.884588 USDC including the published dated gas differences. These alternatives answer a different buyer decision from the finalist film's existing holder choosing how to exercise. [Historical opening](https://etherscan.io/block/26416669) · [Pilot full and residual quotes](../../../../rangecall-reserve/physical-entitlement/pilot.json)

## Reproduce

Only the missing October 7 opening needed a new StateView market observation. The refresh pins the read to its canonical Ethereum block hash and checks the immediate child's parent and timestamp. All subsequent openings reuse the 56 original dated marks. The two price fractions are compared with integer cross-products at the published token ordering. Every row records both opening hashes, timestamps, earliest possible listing height, closing quote block and both counterfactual token/gas flows. Original opening and exit fees price hypothetical inclusion; the opening mark becomes known only after the block and a subsequent transaction can see a different mark. The comparison assumes the same ticks, liquidity, premium mechanics, matched price path, no extra capital carry and the published measured exit gas model. Equal fills are probabilities over eligible offers, without assumptions about priority, supply or demand. [Dated costs and signed exits](../README.md) · [Finite buyer legs](../../../../rangecall-reserve/physical-entitlement/README.md)

```sh
python3 research/rangecall-fork/unsold/dated/opening/study.py > /tmp/uhi-opening.json
gzip -dc research/rangecall-fork/unsold/dated/opening/results.json.gz | cmp - /tmp/uhi-opening.json
python3 research/rangecall-fork/unsold/dated/opening/previous.py /tmp/uhi-previous-opening.json
```

The first two commands work offline. The last refreshes the extra Ethereum observation through the public endpoint or `UHI_ARCHIVE_RPC`. Always-list figures, counts and fill intervals are checked against the previous dated study, and the two disjoint regime contributions sum to always-list on every window.
