# Would the same hooks have paid two weeks earlier?

On the prespecified **November 5–18, 2026 UTC** holdout, FloorRange writers lost money before gas. RangeCall's 01:59 buyer gained when taking the entire remaining position, but lost **0.44 bp before gas** when requesting the demo's exact quantity. The matched unhooked v4 pool supplies prices and historical fees. It supplies no evidence of executable demand for either hook.

## RangeCall

Mean buyer net in basis points of full opening inventory, equally weighted across **all 14 offers**. The buyer pays the entire auction premium at either size. The exact request is 100 of 1,198.016133099329708316 opening BASE and forbids partial delivery. The comparable plain LP on the same range and closing mark experiences the opposite transfer before costs.

| Timing and procurement | November 5–18 | Positive rights / 14 | Original November 19–December 2 |
| --- | ---: | ---: | ---: |
| 01:30 · all remaining BASE | −23.26 bp | 2 | −38.60 bp |
| 01:30 · exact quantity | −30.04 bp | 1 | −47.17 bp |
| 01:59 · all remaining BASE | +6.34 bp | 2 | −9.00 bp |
| 01:59 · exact quantity | −0.44 bp | 2 | −17.57 bp |

All 14 offers passed the price and timing screen at each bid time. November 12 reached the cap and paid cash. November 15 signaled physical exercise with 68.36% of original inventory remaining, sufficient for the 8.35% order. Twelve rights lapsed. A fallback to cash after an insufficient fill was never needed. The holdout's late ask averaged 21.25 bp. The cash-only alternative averaged −1.38 bp net, so physical delivery improved the exact-order outcome by 0.94 bp. A buyer procuring the remainder on the market at the same closing mark has the same incremental saving or loss against spot, before market trading costs. The original study's exact-size result uses its two published physical exits repriced at their historical StateView marks. [RangeCall protocol](../rangecall-v4/PROTOCOL.md) · [Fixed request and matched market benchmark](../requested-quantity/README.md)

## FloorRange

The 26.5% writer fee share applies to actual range fees from hypothetical funding at 01:33 until the identical plain and covered exit. The denominator is opening LP value. The upper and lower fee bounds come from the same initialized-tick accounting as the original study.

| Mean per offered term | November 5–18 | Original November 19–December 2 |
| --- | ---: | ---: |
| Gross range fees | 15.25–16.00 bp | 18.34–19.26 bp |
| Protection paid to the LP at the common mark | 4.64 bp | 1.89 bp |
| Writer vs matched principal and fees, before costs | −0.60 to −0.40 bp | +2.97 to +3.22 bp |
| Financing the escrow at 5% annual | 1.16 bp | 1.18 bp |
| Maximum mean gas budget after financing and fixed-depth dilution | **0 USDC** | 0.1150–0.1445 USDC |

Two full exercises occurred in the model, November 5 and 14. The funded intervals contain 7,336 swaps, no donations and no observed zero active liquidity. Ten days have exact fee growth, four have crossing-block bounds. At the historical marks the covered LP gained 0.40–0.60 bp on average versus plain, before expenses. The writer would have needed about **36.24–38.03%** of undiluted fees to cover protection and financing before gas. At 26.5% even an arbitrarily small position loses on average before gas. Larger positions only dilute fees in the fixed-flow, fixed-activation-depth sensitivity.

Pricing the published separate writer transactions at their matched block base fees and median priority fees costs **0.2943 USDC/term** with one reusable approval and third-party settlement, or **0.4121 USDC** with writer-paid settlement. Both exceed the zero budget. The original 14-term cohort left 0.0280–0.0575 USDC with third-party settlement. As in that cohort, all 14 hypothetical terms are funded for the main comparison. An optional writer guard requiring WETH to hold its opening price would have passed at only 4 of 14 funding blocks. The other ten fail that price condition. No onchain hook orders, fills, reverts or underwriter commitments occurred in this study. [FloorRange protocol and separate receipt assumptions](../v4-term-replay/README.md)

## Inputs and reproduction

The dates and parameters were fixed in an isolated checkout at `1aee20d6` before fetching the holdout's events. [Recorded protocol](PROTOCOL.md) The new interval ends at the exact opening boundary of the published interval. Both use the same unhooked Ethereum v4 USDC/WETH 0.05% pool, hooks' published widths, schedules, confirmed-state exercise rules and numeraires. The counterfactual positions are marginal. Pricing 100 BASE uses the demo fraction and a common spot mark. It does not demonstrate executable depth for 100 WETH. The funding and gas projections remain conditional on a successful bid and timely delivery. [Pool](https://app.uniswap.org/explore/pools/ethereum/0x4f88f7c99022eace4740c6898f59ce6a2e798a1e64ce54589720b7153eb224a7)

The archive returned **8,257 swaps, 36 liquidity changes and zero donations** across the complete interval. The runner checks a digest over all ordered event payloads, reconciles terminal ticks and active liquidity, and verifies the 15 UTC boundary hashes and timestamps. Etherscan independently matched all 15 boundaries and the full log data and topics for two sampled swaps. The one archive supplied the complete event stream. The explorer checks sample it. [Manifest](manifest.json) · [Opening block](https://etherscan.io/block/26344898) · [Final block](https://etherscan.io/block/26445399) · [Earlier sampled swap](https://etherscan.io/tx/0x831f8b222c0cc63ca4ebaba24d3cc612876d19f01819faa4b084db2e241c039a) · [Later sampled swap](https://etherscan.io/tx/0x9d83e64d264c25d95b79861752a3be7127243f7bee17987db35bc15de5f15ede)

Run from the repository root. Add `--json` for all daily marks or `--rpc` and a fresh `--cache` to replay on another archive. [Daily and aggregate results](results.json)

```sh
python3 research/v4-holdout/replay.py
```
