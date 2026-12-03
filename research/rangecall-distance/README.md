# Would a closer strike deliver more WETH?

**Keep the 200-tick opening distance for the finalist's 0.75 WETH request.** Moving the strike to 100 ticks reduced the number of lapses from 24 to 20 across 28 offers. Neither the number of physical exercise dates nor the number of full 0.75 WETH deliveries increased. The closer series sold on three fewer dates and delivered **0.408738 WETH less** across the sample. These are hypothetical auction and exercise decisions replayed against observed Ethereum pool prices. [Protocol fixed before calculating the candidate](PROTOCOL.md) · [Market inputs](market.json)

| UTC window, 2026 | Opening gap | Sold / offered | Dates with physical / full 0.75 | WETH from range | Lapses | Cash caps | Lost before or at bid | Buyer savings vs late spot per offer | Writer vs matched plain LP per offer |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Nov 5–18 | 200 | 14 / 14 | 1 / 0 | 0.683635 | 12 | 1 | 0 | +1.042067 USDC | −1.042067 USDC |
| Nov 5–18 | 100 | 13 / 14 | 1 / 0 | 0.479136 | 11 | 1 | 1 | +2.108239 USDC | −2.108239 USDC |
| Nov 19–Dec 2 | 200 | 14 / 14 | 2 / 1 | 1.381845 | 12 | 0 | 0 | −1.643659 USDC | +1.643659 USDC |
| Nov 19–Dec 2 | 100 | 12 / 14 | 2 / 1 | 1.177605 | 9 | 1 | 2 | +3.689633 USDC | −3.689633 USDC |
| Both windows | 200 | 28 / 28 | 3 / 1 | 2.065480 | 24 | 1 | 0 | −0.300796 USDC | +0.300796 USDC |
| Both windows | 100 | 25 / 28 | 3 / 1 | 1.656742 | 20 | 2 | 3 | +2.898936 USDC | −2.898936 USDC |

All 28 offers met the opening requirements. The sale model assumes a buyer accepts any admissible 20-bps Dutch quote within the original 10 USDC ceiling. Every admissible premium was at or below that ceiling. Unfilled dates retain a full 0.75 WETH late spot purchase and zero option cash flows. Each configuration used spot to complete the same total demand of 21 WETH. The above savings use spot at the late marginal price. Gas, venue impact, financing and spot trading fees are excluded. The two-sided price transfer is equal and opposite under those assumptions. Positive buyer savings carry an equal cost for the matched writer. The hypothetical positions leave the observed price path unchanged.

## Why four fewer lapses did not produce another physical delivery

- On **Nov 9 and Nov 26**, swaps entered the closer range before the fixed 01:59 bid, permanently disqualifying those auctions. On **Nov 27** the buyer reached the bid block only 34 ticks from the closer strike, below the contract's 50-tick minimum.
- On **Nov 23** the closer series hit its cap. The modeled buyer collected 43.127973 USDC against a 3.619890 USDC premium and bought the entire 0.75 WETH at late spot. The 200-tick series lapsed that day. On Nov 12 both series reached their cash caps.
- On **Nov 15**, the finalist anchor, the ordinary price path had already converted more of the closer range to USDC. It could deliver **0.479136 WETH** rather than the original **0.683635 WETH**, leaving 0.270864 WETH to source separately. On **Nov 21**, physical delivery fell from 0.631845 to 0.427605 WETH. **Nov 22** remained the only full physical delivery in both configurations.

Of the 24 original lapses, six followed an intraday visit to the range before the fixed late decision. The closer configuration had ten such visits among 20 lapses. An intraday holder policy would be a different experiment.

Excluding Nov 15 puts this result on the same denominator as the earlier reserve study. With 200 ticks, 27 of 27 offers sold and 24 lapsed. With 100 ticks, 24 of 27 sold and 20 lapsed. Both settings still produced two physical exercise dates, including one full delivery. The closer setting misses the prespecified mechanical and economic thresholds. [Earlier reserve study](../rangecall-reserve/README.md)

## What happens to the ordinary LP?

The USDC/WETH pool uses WETH as currency1. The tick grid puts the actual opening distance at 100–109 or 200–209 ticks across the 28 dates. Moving both boundaries 100 ticks lowers the WETH strike and cap prices by approximately 0.995%. The 490-tick width and 1 WETH opening budget stay fixed, so the closer position has approximately 0.499% less raw v4 liquidity. At the opening mark both ranges still hold all WETH. Once price reaches the closer boundary, that position begins selling WETH while the farther range can still hold it all.

The observed price path entered the closer ordinary range on **18 days**, compared with **10** for the farther one. An ordinary position held through each late mark would have retained an aggregate 26.656887 WETH for the closer settings, versus 27.271482 WETH for the farther ones across 28 separate 1-WETH deposits. This close-mark principal diagnostic excludes fees. Each covered writer's economic benchmark uses its **own** equal-liquidity, equal-tick ordinary position, with the same fee accrual and removal point, including any earlier cap. Different tick ranges can earn different fees.

Across the offers the 200-tick writers took 111.108050 USDC in premium and gave up 102.685764 USDC of cash and marked physical value relative to those ordinary positions. The 100-tick writers took 98.429740 USDC and gave up 179.599951 USDC. This explains why the closer strike improved buyer economics while worsening writer economics. Customer willingness to bid, writer participation, alternate intraday exercise policies and executable venue prices remain unmeasured in this study.

## Reproduce

From the repository root, the following commands use Python's standard library with no network access. The first prints both windows, counts and the two decision tests. The second includes every day's integer premium, claim and strike, delivered and residual WETH, plus its paired ordinary LP mark. The replay asserts that the original 200-tick dates, admission and physical quantities reproduce the published series.

```sh
python3 research/rangecall-distance/replay.py
python3 research/rangecall-distance/replay.py --json > distance-results.json
```

The compact input retains five block states a day and the ordered record-low swap ticks before and after the bid. Those extrema preserve the first crossing of either tested boundary. Across the two windows the source contained 8,257 and 7,358 swaps, with 36 and 15 liquidity modifications and zero donations. To audit the input against previously populated raw RPC response caches, run the following offline comparison. [First-window manifest](../v4-holdout/manifest.json) · [Second-window replay](../rangecall-v4/replay.py)

```sh
python3 research/rangecall-distance/inputs.py --first-cache "$FIRST_CACHE" --second-cache "$SECOND_CACHE"
```
