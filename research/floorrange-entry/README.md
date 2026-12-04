# Would a minimum funding price have helped a FloorRange writer?

The contractual floor would have admitted **all 28 offers**. Requiring WETH to hold its opening price would have admitted **10 of 28**, yet the writer would still have lost **0.7871–0.8120 USDC per fill** on a fixed 1,000 USDC LP position. The stricter limit reduced the loss per offer in the first fortnight and increased it in the second. Across both windows it cost a further **0.0020–0.0127 USDC per offer** when comparing the same fee bound. It enforced the writer's stated minimum entry price, but neither threshold selected a profitable set of underwriting opportunities in this sample. [Entry guard](../../src/floorrange/FloorRangeHook.sol) · [Earlier historical cohort](../v4-term-replay/README.md) · [Earlier-date holdout](../v4-holdout/README.md)

### Writer and LP outcomes

USDC means across equal opening LP deposits. Writer returns include 5% simple funding, its own funding and atomic close, and one approval per fortnight. LP returns are incremental to an identical plain LP exiting at the same mark, before either LP's own expenses. A declined offer leaves the plain position in place. It earns its fees and has zero incremental project cash flow. Bounds reflect uncertain range fees on crossing blocks.

| Offers and minimum | Fills | Writer per offer | Writer per fill | LP vs plain per offer | LP vs plain per fill |
| --- | ---: | ---: | ---: | ---: | ---: |
| Nov 5–18 · all offers / contractual floor | 14/14 | −0.5442 to −0.5255 | −0.5442 to −0.5255 | +0.0731 to +0.0918 | +0.0731 to +0.0918 |
| Nov 5–18 · opening mark | 4/14 | −0.4127 to −0.3952 | −1.4445 to −1.3834 | +0.2885 to +0.3060 | +1.0099 to +1.0710 |
| Nov 19–Dec 2 · all offers / contractual floor | 14/14 | −0.0318 to −0.0113 | −0.0318 to −0.0113 | −0.2440 to −0.2235 | −0.2440 to −0.2235 |
| Nov 19–Dec 2 · opening mark | 6/14 | −0.1673 to −0.1669 | −0.3904 to −0.3895 | +0.0414 to +0.0418 | +0.0966 to +0.0975 |
| All dates · all offers / contractual floor | 28/28 | −0.2880 to −0.2684 | −0.2880 to −0.2684 | −0.0854 to −0.0658 | −0.0854 to −0.0658 |
| All dates · opening mark | 10/28 | −0.2900 to −0.2811 | −0.8120 to −0.7871 | +0.1650 to +0.1739 | +0.4619 to +0.4869 |

### What changed hands

Of the 18 LPs left without cover under the opening-price rule, **one would have benefited from insurance and 17 would have paid for unused cover**. On November 5 the LP lost a modeled gross payment of 0.7193 USDC, worth 0.5142–0.5176 USDC after the fees it would have ceded. The two covered exercises still worth more than their fees were November 14, worth 4.9262–5.0354 USDC to its LP, and November 20, worth 2.0039–2.0093 USDC. The other 17 LPs retained their writer fee share. The strict rule saved the writer 0.2628 USDC in gas per offer in the first window, versus 0.0610 in the second. In the second window it avoided zero protection payments while forgoing 0.2653–0.2854 USDC of fees per offer.

| All 28 offers, USDC | Writer's share of fees | Gross protection paid to LP | Writer carry | Writer gas |
| --- | ---: | ---: | ---: | ---: |
| Fund all / floor minimum, per offer or per fill | 0.3920–0.4117 | 0.3262 | 0.1173 | 0.2365 |
| Opening minimum, per offer | 0.1266–0.1356 | 0.3005 | 0.0415 | 0.0746 |
| Opening minimum, per fill | 0.3546–0.3796 | 0.8415 | 0.1161 | 0.2090 |

The primary calculation assumes a free offchain price check for declines. A separate signed transaction on a disposable Anvil chain used **42,706 gas** to reject an entry below its minimum, with the writer's token balance and full term state preserved. Pricing one such failed attempt for each decline at its historical funding block adds **0.00946 USDC per offer** in the first window, **0.00454** in the second and **0.00700** across both. These are gas sensitivities using an 18-decimal mock pair with matched currency order. The hypothetical historical calls could have different calldata, gas use, priority fees and ordering. [Signed rejection and historical marks](marks.json) · [Local receipt meter](meter_rejection.py)

### Fixed comparison and reproduction

The historical cost estimates use the signed rejection recorded at `91b14cf`. The current contract uses 42,402 gas for that rejection in the matched local fixture. It uses 599 less gas on successful guarded funding and leaves settlement payouts unchanged. [Current transaction measurements](../../docs/floorrange/RESULT.md#underwriting-with-an-entry-price-limit)

Before calculating the guard-conditioned portfolio, we fixed the two price limits and kept both published 14-day windows in full. The unfiltered results were already known. Each policy uses the same 1,000 USDC opening size, opening LP range of ±840 ticks, 26.5% writer fee, and original minute-confirmed full exercise or expiry. The floor threshold comes from the upper raw tick because WETH is currency1. The opening threshold comes from the opening StateView sqrt price. Both accept equality under the hook's integer Q96 quote-per-base calculation. The stored floors were evaluated with the pinned v4 `TickMath` and `FloorMath` and reproduced at quote precision from the tick values. No parameter or size was fitted. [Opening and exercise protocol](../v4-term-replay/PROTOCOL.md) · [Holdout protocol](../v4-holdout/PROTOCOL.md) · [FloorMath](../../src/floorrange/libraries/FloorMath.sol)

The modeled writer acts in the first block at or after 01:33 UTC, before any pool swap in that block, matching the original fee interval. Three of the 28 funding blocks contained one swap each. On November 14, November 16 and December 1 both observed prices agreed on both guard decisions. Within-block ordering can change the fees the writer captures. The calculation uses each day's active-depth haircut `A / (A + 1000)`, the original estimated fee bounds and financing period, and the block's base fee plus its observed median priority fee. It prices a successful funding call and writer-paid `settleAndClaim` at the first eligible settlement block. The standing approval before the first offer of each fortnight is allocated across that fortnight's fills. Funding uses the same gas-unit proxy for every accepted policy to isolate selection. [Funding and closing gas units](../v4-term-replay/atomic-writer-gas.json) · [Block gas pricing](../v4-term-replay/price_gas.py)

These are risk-neutral marked cash flows at the common exit. They exclude the value LPs may assign to tail protection, liquidation slippage, LP transaction expenses and the cost of missed coverage beyond the matched mark. The source pool has no hook. Its prices, fee growth and liquidity were observed. Counterparties, ordering and hook fills were assumed. A rejected term could attract a later underwriter in practice. Here it remains uncovered for the comparison.

From the repository root, the first two commands use the committed daily inputs offline. The optional archive check reconciles opening and funding states, every funding-block swap and both full ordered event digests. It reuses the original cache. Supply `--holdout-cache` if the two windows were cached separately. The final command uses the local demo's Foundry dependencies and writes a fresh signed receipt summary. [Calculation](replay.py) · [Demo prerequisites](../../demo/floorrange/README.md)

```sh
python3 research/floorrange-entry/replay.py
python3 research/floorrange-entry/replay.py --json
python3 research/floorrange-entry/replay.py --verify-chain
python3 research/floorrange-entry/meter_rejection.py --evidence /tmp/floorrange-entry-decline.json
```
