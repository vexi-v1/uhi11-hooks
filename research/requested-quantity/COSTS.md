# What could the 100-BASE buyer pay?

In the 2025 replay, the 01:59 buyer paid **21.42 bp per purchased right**. At the scale of a hypothetical **100 ETH** order, its historical break-even ask after modeled execution and premium funding was **25.08 bp of the full opening range value**. The demo itself uses untickered BASE and QUOTE on local Anvil. A buyer with a **100 USDT opening purchase budget** would have lost about **2.98 USDT per offered day** at the same fee profile. Order size changes the answer. [Fixed quantity and historical control](README.md) · [Local transaction evidence](../../demo/rangecall/example-receipt.json)

**Purchasing rule.** For the chosen order size, estimate the gross value from cash claims plus the exact deliverable quantity, subtract the incremental execution and capital costs against buying the asset directly, and divide the remaining budget by the expected number of bought rights. Pass when the quoted whole-right premium meets or exceeds that break-even. The 2025 scenario clears at 100 ETH. At a constant 1,000 USDT opening purchase budget its maximum ask falls to 22.09 bp, only 0.67 bp above the auction price. The price-path payoff, ability to enter at 01:59, and matched market depth must all hold for these figures to apply. Across the four 2025 quarters, net returns after modeled costs were **−2.54, +7.10, +9.45 and −0.29 bp** per offered day. The 2026 exchange-price window also lost money before costs. A customer bid or executable market quote supplies different evidence from this historical price ceiling.

## Fixed 100 ETH, compared with buying 100 ETH on spot every day

Every offer uses opening inventory of 1,198.0161330993 ETH and a purchase target of 100 ETH. This preserves the demo's 8.3471% fraction. The table averages each day's return divided by that day's full opening inventory value. Values are daily basis points and are never annualized.

| Mean per offered day, 365 days | Result |
| --- | ---: |
| Gross buyer payoff / premium | 23.7140 / 20.2503 bp |
| Premium funding at 5% annual simple for 22 hours | 0.0025 bp |
| Incremental gas using each day's average network gas price | 3.39 USDT / 0.0094 bp |
| Buyer net after both costs | **+3.4518 bp** |
| Strictly profitable bought rights | **50 / 345** |
| Matched market-only / right-plus-market procurement bill | 306,645.04 / 305,790.76 USDT |
| Difference per day / aggregate spot bill | **854.28 USDT / 0.2786%** |

Both bills include the baseline local spot gas priced at that day’s gas rate. The 854.28 USDT saving uses fixed ETH quantity and weights high-price days more heavily in dollars. The 3.4518 bp result gives every day's normalized outcome equal weight. Neither is a customer quote. The mean-dollar saving crosses zero at a flat **877.8 gwei** across all eligible calls; the equal-day mean normalized return crosses zero at **1,306.1 gwei**. At flat 1, 10, 30 or 100 gwei, the latter mean was +3.459, +3.435, +3.382 or +3.196 bp. These large thresholds arise from pricing gas on a hypothetical six-figure purchase.

## Fixed purchase budget, scaled range

For this sensitivity keep the **opening quote value of the desired purchase constant** and scale the range to preserve the 8.3471% ratio. Keep the fee units, gas rates, size-independent price path and auction eligibility fixed. The target at expiry is priced at each day's 23:59 mark. At the original ask the mean buyer had 3.4612 bp of the full opening inventory available for gas after premium carry. Dividing the 3.39 USDT mean gas cost by that margin gives **9,800 USDT of opening range inventory**, equivalent to an **818 USDT opening purchase budget**. At exactly that size mean profit is zero.

| Incremental costs borne by buyer | Mean gas / offer | Break-even opening purchase budget |
| --- | ---: | ---: |
| Bid, settlement, one reusable hook approval and premium funding | 3.39 USDT | 818 USDT |
| Also reserve the 100-unit gross strike budget from bid until procurement at 5% | 3.39 USDT | 843 USDT |
| Also pay to close every worthless lapse, without the extra strike reserve | 5.34 USDT | 1,289 USDT |
| Charge both additional items | 5.34 USDT | 1,328 USDT |

The contract collects the premium at bid and strike payment at exercise. Charge the extra reserve only if the buyer must fund it earlier than the matched spot buyer. The model charges financing on the premium even when it is lost. Capital raised equally early by both routes cancels. The first two rows assume another participant closes a lapsed series. The buyer has no proceeds to collect on those lapses.

## Gas allocation and provenance

- **345 eligible bids** used 275,390 local gas each. **55 full deliveries** used 471,408 each and avoided one 138,093-gas spot purchase. On the other 310 days the same spot purchase appears on both sides. **24 cap payouts** each required a separate signed 76,433-gas claim. The 266 worthless lapses triggered no holder payout and the 20 screened-out offers incurred no bid. One extra 46,487-gas approval covered the hook for the year. A recurring spot user already needs the router allowance. In total this is **315,679 incremental gas per offered day**. The independent local expiry branch measured 271,055 gas for an optional permissionless close with no buyer proceeds. [Guarded exercise and spot receipts](../../demo/rangecall/example-receipt.json) · [Cap and lapse receipts](cap-gas.json) · [Measurement script](meter_cap.py)
- Convert the network's daily average gas price from wei to gwei. For each call multiply gas units by gwei divided by one billion, then by actual ETHUSDT at the 01:59 bid or 23:59 procurement. The study verifies that all 24 caps were claimable by that decision. The post-expiry cleanup sensitivity uses the preceding 23:59 price and gas day as a proxy. The median network daily gas price was 2.10 gwei. These daily averages do not establish executable time-specific inclusion fees. The 365 original CSV rows preserve the source's header and values. The full export downloaded on 2026-12-03 had SHA-256 `ef99aff32099833a8990cc9de4e204a330840887852eb3a1b58896bea1e3c21f`. The fixed 2025 extract had SHA-256 `696bcf226cf7a4dbccc4327ed2995906fc4c0e49589297b9e86a7f2e1afc1fd0`. [Etherscan chart and source definition](https://etherscan.io/chart/gasprice) · [Original CSV export](https://etherscan.io/chart/gasprice?output=csv) · [Pinned 2025 extract](ethereum-average-gas-2025.csv)
- All 365 procurement jobs use the same 23:59 market mark on both sides. This assumes a full spot fill without fee, slippage, price impact, routing failure or rebate. Incremental costs of the purchase are unknown beyond the measured local spot gas. A physical fill could save spot trading costs or fail against a different inventory. Fixed gas units across sizes, the proxy v4 price path, optional last-minute filling, free price monitoring, one reusable allowance, and a buyer who can pay all calls individually are explicit assumptions. Keeper or marginal crossing costs charged to another participant, failed bids and additional chain fees are outside the buyer account. The study contains no observed historical RangeCall sale.

From the repository root, run `python3 research/requested-quantity/costs.py` to reproduce the tables. To remeasure the two additional signed local branches with Foundry, run `forge build --offline --quiet` followed by `python3 research/requested-quantity/meter_cap.py`.
