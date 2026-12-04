# What did access to the remaining WETH add to the cash claim?

On **3 of 53 eligible non-calibration dates**, taking range inventory reduced the holder's cost of acquiring 0.75 WETH relative to claiming the same cash and buying the whole target on spot. The combined buyer saving across those dates was **24.359762 USDC before gas**. On the other 50 eligible dates the two routes had identical token costs. Two additional auctions were void before the scheduled bid. Averaging over all 55 scheduled dates gives **0.442905 USDC** per date, or **0.459618 USDC** per eligible right if every eligible offer sells. [Frozen comparison](PROTOCOL.md) · [Daily accounting and endpoint selection](replay.py)

The writer gave up WETH worth **23.925845 USDC more than the additional strike it received**, at the ordinary pool's contemporaneous mark. Buyer savings plus writer value change came to **+0.433917 USDC across all 55 dates**. That difference measures finite spot execution versus the ordinary pool's marginal mark. It can be negative, as on October 13. The value of the holder's physical choice came chiefly from buying the writer's WETH at the contractual strike. The closing price, available inventory and actual order size determine its value on a given day. [October finite quotes](../../v4-october/call/quotes.json.gz) · [November non-fit finite quotes](../finite/quotes.json)

## Two ways to finish with 0.75 WETH

The cash route submits zero base to buy and can collect the cash claim calculated from the position's range principal. The physical route takes up to the still-available WETH at the contracted strike, receives exactly the same cash entitlement and buys any shortfall. Both pay the same original premium. Each full or residual purchase takes the cheapest positive direct exact-output quote for that quantity at the same late block across the ordinary v4/500 pool and v3/100, 500, 3000 and 10000. The quotes include fee and finite trade size. Only the pilot has separately signed candidate routes. [Hook settlement calculation](../../../src/rangecall/RangeCallHook.sol) · [Pilot five-pool quotes](pilot.json)

| Dates | Eligible / listed | Strict physical wins | Buyer saving, total USDC | Writer change, total USDC | Combined, total USDC | Buyer saving per listing / eligible right |
|---|---:|---:|---:|---:|---:|---:|
| Oct 8–21 | 13/14 | 1 | 1.687447 | −2.322695 | −0.635248 | 0.120532 / 0.129804 |
| Oct 22–Nov 4 | 13/14 | 0 | 0 | 0 | 0 | 0 / 0 |
| Oct 8–Nov 4 | 26/28 | 1 | 1.687447 | −2.322695 | −0.635248 | 0.060266 / 0.064902 |
| Nov 5–18 excluding Nov 15 | 13/13 | 0 | 0 | 0 | 0 | 0 / 0 |
| Nov 19–Dec 2 | 14/14 | 2 | 22.672315 | −21.603150 | +1.069165 | 1.619451 / 1.619451 |
| Nov 5–Dec 2 excluding Nov 15 | 27/27 | 2 | 22.672315 | −21.603150 | +1.069165 | 0.839715 / 0.839715 |
| Nov 15 calibration only | 1/1 | 1 | 20.394481 | −19.128226 | +1.266255 | 20.394481 / 20.394481 |
| All dates excluding calibration | 53/55 | 3 | 24.359762 | −23.925845 | +0.433917 | 0.442905 / 0.459618 |
| All dates including calibration | 54/56 | 4 | 44.754243 | −43.054071 | +1.700172 | 0.799183 / 0.828782 |

All six caps eliminated physical inventory and funded an identical cash claim on both routes. All 44 lapses required the identical full ordinary spot purchase. On each of the four exercise dates, taking the modeled WETH amount was cheaper than exercising for zero base. A holder that selected the cheaper of those two endpoints therefore obtained the same result as the fixed physical policy on these dates. The study does not vary intermediate exercise amounts.

| Live exercise | WETH from range / spot | Cash route total | Physical route total | Buyer saving | Writer change |
|---|---:|---:|---:|---:|---:|
| Oct 13 | 0.750000 / 0 | 1,878.030642 | 1,876.343195 | 1.687447 | −2.322695 |
| Nov 15 pilot | 0.683635 / 0.066365 | 1,376.427274 | 1,356.032793 | 20.394481 | −19.128226 |
| Nov 21 | 0.631845 / 0.118155 | 1,260.239022 | 1,240.915392 | 19.323630 | −18.857200 |
| Nov 22 | 0.750000 / 0 | 1,294.200405 | 1,290.851720 | 3.348685 | −2.745950 |

Dollar amounts are USDC and include the same premium and cash claim on both routes. Across the 55 non-fit dates, the cash route spent **87,253.766803 USDC** in total and the physical route spent **87,229.407041 USDC**. For a one-WETH writer, the difference between its physical and cash-only closing portfolios is the strike collected minus the marked value of WETH delivered. Cash, opening inventory and range fees are common. The opportunity cost uses a mark; a writer liquidating its remaining WETH would need a sell-side execution quote.

## What the evidence adds

The earlier requested-quantity study compared cash with a smaller exact-minimum order at marginal marks. The two 0.75-WETH cohort studies supplied finite external spot quotes and writer-versus-ordinary results. This calculation reuses those same paths to isolate how the physical choice changes cash flows for **both parties**. The comparison keeps the cash entitlement's original premium fixed. It supplies no independent buyer, observed market price for cash-only coverage, or measured fee the buyer would pay for delivery. Gas remains route-specific. [Earlier exact-size comparison](../../requested-quantity/README.md) · [October procurement study](../../v4-october/call/README.md) · [November procurement study](../../rangecall-procurement-risk/README.md)

On the pilot's signed Safe snapshot, committing both ordinary legs to the matched v4 twin saved the holder **22.030079 USDC before gas** from taking WETH. The inventory batch used **569,831 gas**, versus **517,422** for cash plus full spot there. With the historical v4 pool alone the corresponding token saving was **33.693263 USDC**, and the batches used 574,565 and 544,311 gas. Here the best finite full order came from v3/500 and the best small top-up from v3/100, so the five-pool pilot increment is **20.394481 USDC**. The four v3 levels and both v4 pilot quotes reconcile independently to the earlier pilot quotes and signed v4 wallet routes. Those signed gas deltas describe their two v4 routes; they do not measure the best-venue v3 trades or the other 55 dates. [Signed Safe branches](../../rangecall-fork/SAFE.md) · [Independent v3 quotes](../../rangecall-fork/v3/quotes.json)

## Reproduce

Run from the repository root. The first command uses committed observations; the final commands refresh the one missing pilot row with the same official Quoter and compare it byte for byte. The script checks all 55 overlapping original finite right/ordinary acquisition totals, every dated block and all writer-token identities. Its output retains the integer payments and quantities, selected venues and the two endpoint comparisons for each day.

```sh
p=research/rangecall-reserve/physical-entitlement
python3 "$p/replay.py" > /tmp/physical-entitlement.json
jq '.summary.all55ExFit, [.days[] | select(.physicalWei > 0)]' /tmp/physical-entitlement.json
python3 "$p/replay.py" --fetch-pilot /tmp/physical-pilot-quotes.json
cmp "$p/pilot.json" /tmp/physical-pilot-quotes.json
```
