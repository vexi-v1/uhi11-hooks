# Can one week of fees pay both parties?

**A seven-day FloorRange produces a pooled fee window, but no share clears both four-week periods independently.** With a 1,000-USDC reference position and an ordinary LP held until the same weekly expiry, 34.4764%–50% of post-funding fees clears all three pooled hurdles even at adverse fee endpoints. The hurdles are nonnegative mean writer income after gas and Aave, and LP mean and worst-week wealth at least as high as both a full ordinary LP and the fixed 3.414368% cash sleeve. Four October offers expired without an exercise. Three November offers delivered their WETH before expiry. A future writer's willingness to lock capital and the availability of equivalent flow in a hooked pool remain unmeasured. [Predeclared terms](PROTOCOL.md) · [Per-week cash flows and exhaustive share thresholds](results.json.gz)

A writer waiting for the [last auction minute](late/README.md) could receive 39.5916% on the original curve. A writer selling the WETH faces [measured sale proceeds and gas](liquidation/README.md). The [standing position history](standing/README.md) shows which ordinary LPs had capital available at their own ticks and retained it for a week.

| Pooled or four-week award of post-funding fees | First four | Last four | All eight |
|---|---:|---:|---:|
| Writer releases and marks at exercise or expiry, ordinary LP stays until week end | None | None | 34.4764%–50% |
| Same timing with fixed-depth fee dilution for an added position | None | None | 37.7556%–50% |
| Writer releases and marks one block after an early exercise, ordinary LP stays until week end | None | 46.7123%–50% | 21.0551%–50% |
| Same one-block delay and fixed-depth fee dilution | None | None | 23.0576%–50% |
| Ordinary and covered LPs both withdraw and mark at exercise, or at expiry | None | None | None |

The table gives the intersection under adverse crossed fee bounds, assigning lower fees to hook participants and higher fees to the ordinary controls. The last row stays empty with either writer timing and either depth assumption, even at favorable crossed endpoints. If both LPs instead withdraw at exercise and **hold the resulting tokens to the same weekly mark**, the first four rows retain the same acceptance windows. The covered LP owns mainly USDC after exercise while its ordinary counterpart owns the withdrawn WETH. The change in holdings explains most of the November common-date difference. A separate sale would require its own executable quote, gas and timing. [Arithmetic with both withdrawal policies](compare.py)

At the actual 01:33 funding-block offer each week the writer received 26.5916% of post-funding fees. Each half below contains four independent 1,000-USDC terms. Ranges use both matched marginal fee endpoints. LP amounts omit investor-specific transaction expenses across the protected, ordinary and cash portfolios.

| Per funded week, USDC | Oct 8–Nov 4 | Nov 5–Dec 2 |
|---|---:|---:|
| Writer fee income | 2.790–2.895 | 1.271–1.317 |
| Mean transfer to LP above exercise-state WETH value | 0 | 2.268 |
| Writer gas / foregone Aave supply income | 0.216 / 0.766 | 1.755 / 0.259 |
| Writer net at release | +1.808 to +1.913 | −3.012 to −2.965 |
| Protected LP mean minus full ordinary LP at week end | −2.895 to −2.790 | +21.256 to +21.726 |
| Protected LP worst minus ordinary-with-cash worst at week end | −3.693 to −3.684 | +68.178 to +68.408 |

In October, paying even a small share reduced LP wealth and no protection was delivered. The protected LP also trails the full plain position at zero by token-accounting dust and the cash sleeve by materially more. In November, early exits improved the covered LP's common-date mean and worst week despite a rebound on the third exercised position. The writer could not clear the 50% cap at the exercise block. At the next block, the marginal writer needed 45.0644%–46.7123% of fees. The 46.7123% floor also meets both LP hurdles at adverse fee endpoints. That floor exceeds the original auction's 40% maximum. It would require a newly specified auction or fixed share; the original offer did not clear it. The delayed marginal window disappears with fixed-depth dilution. At the actual offer, marking the writer after one block still yields a November loss of 0.916–0.962 USDC/week. Holding its received tokens idle to week end instead yields a November loss of 25.479–25.526 USDC/week, using immediate-release gas. A mark establishes exposure; it does not establish cash sale proceeds. [Opening, exercise, subsequent and expiry observations](observations.json.gz)

### What changed from one block to the next

The LP delivers all WETH principal at the contractual floor and keeps its accrued fee tokens less the writer's share of post-activation fees. The writer pays about 939.5 USDC each time and receives the delivered WETH, its fee tokens and the remaining escrow dust. The *transfer above market* is the floor payment less the WETH's same-block mark. It is much smaller than the escrow payment. These are hypothetical cash flows at actual Ethereum pool states.

| Week beginning | Funding / exercise / next / week-end blocks | WETH delivered | Floor paid / above market USDC | Post-funding writer fees¹ | WETH price at exercise / next / week end |
|---|---|---:|---:|---:|---:|
| Nov 5 | 26345364 / 26349662 / 26349663 / 26395134 | 0.421227 | 939.579860 / 0.719261 | 0.215 | 2228.87 / 2236.30 / 2053.78 |
| Nov 12 | 26395597 / 26410242 / 26410243 / 26445400 | 0.497205 | 939.429757 / 2.483514 | 1.125 | 1884.43 / 1893.53 / 1774.84 |
| Nov 19 | 26445864 / 26457380 / 26457381 / 26495643 | 0.574258 | 939.508158 / 5.869788 | 1.290 | 1625.82 / 1625.82 / 1692.34 |
| Nov 26 | 26496106 / expired at 26545882 | 0 | 0 / 0 | 2.454 | Expiry with both principal tokens retained by the LP |

¹ USDC mark at release, lower fee endpoint and historical auction share. The receipts and block hashes in the observations also distinguish the minute signal's confirmed parent from the first eligible post-minute block. If the writer pays next-block gas and incurs the additional Aave carry but keeps WETH marked at the exercise price, the last four weeks still have no clearing share. The two price rebounds drive the conditional late window. Over all eight weeks the same gas-only change puts the lower-bound marginal window at 33.5923%–50%.

### Capital, fees and execution

- The weekly position opens with the reference pool's tick rounded down to ten and the original ±840-tick width. Its auction closes at 02:00 on day one; the Thursday-to-Thursday term expires 6 days 22 hours later, within the contract's 30-day limit. Each writer escrows 939.23–939.59 USDC. Funds remain locked for 166.45 hours on the five expiries and 14.37, 48.95 and 38.52 hours on the three exercises. A weekly term does not replace released exposure or earn Aave yield for the rest of the week. Exercising and atomically settling in the same block requires the LP transaction first. The separate next-block result measures the effect of delaying the writer's release.
- The historical pool supplies 31,031 post-funding swaps through the eight week ends. Every applicable opening/funding/exit price and terminal active liquidity reconciles with StateView. The fee reconstruction uses actual global growth while inside and bounds 183 crossing blocks. For 140, bounds include the full block on at least one end. No donation or zero-depth swap was observed in these post-funding intervals. The sensitivity scales marginal fees by the funding block's active liquidity divided by active liquidity plus the added lot. The cash sleeve's missing range depth is supplied by a passive third party for comparison. A real new pool would still need matching flow. [Original fee-growth method](../v4-term-replay/replay.py) · [Fee observations](observations.json.gz)
- Four weekly funding transactions, four atomic writer releases and one approval cost 0.866 USDC in October and 7.021 in November at the primary blocks. At the next block after early exercise the November figure is 6.481. The separate 28-reset daily programs cost 12.263 and 6.623 USDC respectively, with an approval each fortnight and release after the original daily exit. October saved repeated gas. The two expensive November exercise blocks absorbed it. The daily LP resets its strike, inventory and fee range every day; these totals compare writer expenses across different portfolios. The writer model includes guarded funding (167,485 gas), atomic release on full exercise (124,857) or expiry (401,704), and approval (46,487). All are local signed gas measurements repriced with dated Ethereum base plus gas-weighted median tip. Curator opening, LP deposits, LP exercise/withdrawal, Aave entry/exit transactions and any WETH sale are outside these participant comparisons. [Signed gas measurements](../v4-term-replay/atomic-writer-gas.json)
- Early exercise captures three downside movements in four November weeks and none in October. The four-week subperiods and pooled thresholds describe these eight terms. They are conditional on full funding at the same timestamp at every posted share, unencumbered Aave capital and on-chain ordering. No paid buyer, underwriter or transferable willingness-to-pay observation was used.

Rebuild the economics offline with Python 3. Recollecting the observation file uses a public read-only Ethereum archive and Foundry's `cast` for the Aave multicall.

```sh
study=research/floorrange-week
python3 "$study/compare.py" | cmp - <(gzip -dc "$study/results.json.gz")
python3 "$study/capture.py" --cache /tmp/uhi-weekly-archive | cmp - <(gzip -dc "$study/observations.json.gz")
```
