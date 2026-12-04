# Can one FloorRange fee share work for both parties?

**No share from 0% through the contract maximum of 50% cleared both parties' criteria.** A fully funded writer had to cover its realized payouts, financing and own gas on average. A downside-focused LP required its average wealth on the worst days to match both full ordinary v4 liquidity and an ordinary LP keeping 3.414368% in USDC. All three portfolios started each term with 1,000 USDC. The result holds in each fortnight and over the pooled 28 days. [Decision rule](PROTOCOL.md) · [Integer share limits and outcomes](results.json)

| Window | Fee estimate | Writer minimum after costs | LP maximum vs full plain | LP maximum vs plain + cash | Overlap with both LP alternatives |
| --- | --- | ---: | ---: | ---: | --- |
| Nov 5–18 | Lower | 65.2762% required | 50.0000% | 26.5000% | None |
| Nov 5–18 | Upper | 62.1548% required | 50.0000% | 24.4553% | None |
| Nov 19–Dec 2 | Lower | 28.5477% | 47.7580% | 0.2417% | None |
| Nov 19–Dec 2 | Upper | 27.1936% | 47.5830% | 0.2533% | None |
| All 28 days | Lower | 45.9682% | 50.0000% | 0.5964% | None |
| All 28 days | Upper | 43.7794% | 50.0000% | 0.7122% | None |

The variable is the writer's share of **earned post-funding range fees**. The curator sets minimum and maximum in integer parts per million, with a 500,000-pip ceiling. Equal minimum and maximum post a constant offer. The first two writer percentages above are theoretical break-even rates beyond that ceiling. The remaining bounds are rounded onto the permitted grid. The original 26.5% is one possible offer. No buyer, underwriter or replacement LP accepted these modeled rates onchain. [Term opening and bounds](../../src/floorrange/FloorRangeHook.sol) · [Auction and LP fees](../../docs/floorrange/SPEC.md)

**The alternative matters.** In the later window both parties could meet their hurdles against only the full plain LP at a writer share of 28.5477%–47.7580% under the lower fee estimate, or 27.1936%–47.5830% under the upper estimate. At the writer's minimum, the covered LP's worst-three mean beats full plain by **0.3543–0.3774 USDC**, yet falls **0.4987–0.5220 USDC short of plain plus cash**. At the largest share the LP accepts against cash, the writer loses **0.4399–0.4403 USDC per term**. Across all 28 days the corresponding covered worst-six shortfall at writer break-even is **0.7782–0.7862 USDC**. On the early dates the writer still loses **0.1791–0.2144 USDC per term at the 50% cap**.

For a daily post-funding fee pot F, floor transfer H and writer costs K, expected writer USDC is the sample mean of share × F − H − K. Covered LP wealth is its matched plain wealth + H − share × F. At writer break-even, the covered LP gives up the writer's cost on average relative to full plain: approximately **0.2553 USDC per late term**, or **0.3538 USDC pooled**. We allowed the LP to accept that mean loss if protection delivered sufficient downside value. The three lowest days for each fortnight, or six for both combined, are chosen anew for each portfolio and share. [Original matched portfolios and cash allocation](../floorrange-cash/README.md) · [Writer cost model](../floorrange-entry/README.md)

**Cost assumptions.** The writer pays 5% simple carry on escrow, the original funding and atomic close gas at each action block's median rate, and one approval per fortnight. The earlier published 36%–38% estimate assessed marginal liquidity before writer gas. The calculation here uses the diluted 1,000-USDC position and charges both carry and gas. LP terminal wealth includes ordinary pre- and post-funding fees for all three portfolios and excludes each LP's own execution expenses. An unmeasured constant **cost saving** of at least 0.4987–0.5220 USDC per late term for the covered LP versus the cash sleeve would bridge the downside gap at writer break-even. Extra insurance execution cost or interest on idle cash would favor the alternative. Actual LP-specific gas, routing, liquidity replacement, collateral financing and preference for particular crash outcomes can differ.

**Sensitivity.** At each individually paired fee endpoint, even a writer with zero carry and zero gas has no overlap with the LP's cash comparison. As an additional bound on uncertain fees, allow both the writer and the covered LP to receive the high estimate on every day and let the competing plain/cash portfolios receive the low estimate. This gives more favorable comparisons than any shared set of daily fees within the published bounds. The modeled writer paying costs still has no overlap in any window. Combining these deliberately inconsistent fee endpoints with zero writer costs does create an interval in the early window. The day-level fee estimates and pooled portfolio arithmetic precede per-token onchain fee rounding, so a printed one-pip boundary is an exact threshold of this model. Four weeks with three hypothetical exercises are insufficient to estimate a market risk premium.

From the repository root:

```sh
python3 research/floorrange-share/compare.py > /tmp/floor-share-results.json
cmp /tmp/floor-share-results.json research/floorrange-share/results.json
```

The script matches the published 26.5% writer means and LP tail means, then searches the complete monotone interval of allowed shares and checks adjacent pips at each finite boundary. It uses the already published cash fraction at full precision. [Calculation](compare.py)
