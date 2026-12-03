# Did lowering the reserve help a buyer with a hard cash limit?

**With 2,000 USDC in total, the 0.75-WETH order fit on 14 of 28 dates at either reserve and on 12 dates under either ordinary strategy.** On September 23 and 27 the right's cash payment covered the ordinary spot shortfall. On 14 dates every policy fell short. No date required choosing 10 instead of 20 bps to secure delivery. The buyer had 25 USDC in the morning and retained the change after bidding. Both prices passed the 10-USDC bid cap on all 27 eligible dates. The other auction voided before bidding. [Four-policy daily funding matrix](FUNDING.md) · [Predeclared decisions](PROTOCOL.md)

| First qualifying date | Premium | Cap claim | Total spent for 0.75 WETH | Writer vs matched ordinary LP |
|---|---:|---:|---:|---:|
| September 23, 10 bp | 2.924936 | 69.696341 | 1,946.954408 | −66.771405 |
| September 23, 20 bp | 5.849870 | 69.696341 | 1,949.879342 | −63.846471 |
| Wait to buy spot | — | — | 2,013.725813 | — |
| Buy with 25 USDC early, finish late | — | — | 2,014.338071 | — |

All amounts in the table are USDC before gas. Five offers hit the cap, 22 lapsed, and the buyer took no physical WETH from the LP on any date. The writer and ordinary LP withdrew at the same cap-triggering swap. The buyer subsequently priced the full 0.75 WETH on the evening market. September 23 illustrates an insured procurement budget and the corresponding writer loss. [Matched exits and fee bounds](WRITER.md) · [420 positive quotes at 56 block states](quotes.json.gz)

Both budget-saving claims were triggered in the studied v4 pool. On September 23 and 27 all four v3 pools were below the cap at the triggering event, and the v4 price fell back below it in that block. The simulated one-WETH listing assumes the recorded price path persists after adding the position. [Swap-by-swap marks, actual flow and direct quotes](cap-marks/README.md).

## Which preferences survived the holdout?

A 28-date cost score for completed orders is **undefined under the hard limit**. Fourteen orders failed even with the right. We report the completion counts above and leave failed orders unpriced in that comparison. The two strategies can be compared on the same delivered target on 11 dates in the first half and only October 7 in the second. The sample was selected by realized affordability. On October 7 the right lapsed. Waiting beat 10 bp by 2.864155 USDC and 20 bp by 5.728309 at every buyer risk weight. Across the two comparable subsets neither reserve has a jointly feasible preference pair. [Daily costs, shortfalls, preference intervals and tail dates](results.json.gz)

For a **separate financing sensitivity**, retain the 25-USDC morning limit and make the evening wallet large enough to complete all four policies. A total of 2,083.159239 USDC is sufficient on every date. No borrowing fee is charged. In the table, savings are positive when the buyer prefers the right. Writer gains are basis points of the opening value of one WETH. The score puts 15% weight on the buyer's highest-cost fifth and 90% on the writer's lowest-return fifth. Each strategy ranks its own dates. [Selection of the fixed weights on the previous 55 dates](../rangecall-reserve/wallet-holdout/preference/minimum/README.md)

| Reserve and funding | New half | Dates | Buyer vs wait (USDC) | Buyer vs early 25 (USDC) | Writer vs ordinary (bp) |
|---|---|---:|---:|---:|---:|
| 10 bp, all four fit | Sep 10–23 | 11 | +17.430824 | +17.257606 | +3.715305 |
| 10 bp, all four fit | Sep 24–Oct 7 | 1 | −2.864155 | −2.007980 | +10.624878 |
| 20 bp, all four fit | Sep 10–23 | 11 | +14.762416 | +14.589199 | +14.335487 |
| 20 bp, all four fit | Sep 24–Oct 7 | 1 | −5.728309 | −4.872134 | +21.249752 |
| 10 bp, funded shortfalls | Sep 10–23 | 14 | +15.063349 | +14.885638 | +3.311950 |
| 10 bp, funded shortfalls | Sep 24–Oct 7 | 14 | +1.278324 | +1.281542 | +8.819144 |
| 20 bp, funded shortfalls | Sep 10–23 | 14 | +12.659745 | +12.482033 | +13.856833 |
| 20 bp, funded shortfalls | Sep 24–Oct 7 | 14 | −1.582842 | −1.579624 | +19.445799 |

With the evening funding sensitivity, the 10-bp strict advantage in both new halves extends from buyer weight 0 to below 0.405234450 and from writer weight above 0.854684037 through 1. Intersecting both earlier cohorts and both new halves tightens the buyer ceiling to 0.292720162, with the same writer threshold. At those thresholds equality is allowed for weak preference. At the preselected point the weakest of the four windows leaves **0.479326 USDC** for a uniform extra buyer cost and **3.311950 bp** for the writer. The original 20-bp offer fails the second new half at every buyer weight even with financing. Eligible-only and pooled results, both relative and absolute own-tail scores, and all strict/weak endpoints are in the replay. No real trader preferences or paid premiums were observed. [Full results](results.json.gz)

## Transaction cost and reproduction

The primary comparisons are before gas. A sensitivity prices earlier signed gas units at 1 gwei and each date's opening USDC/WETH mark. A 324,121-gas Safe bid, plus an 86,869-gas separate collection on cap, costs 0.777442–1.131861 USDC per sold date. These figures cover the specified legs only. Ordinary early purchases have their own gas and venue-dependent closing costs. For the writer, incremental deposit plus exit is +1.75796 bp on lapse, −0.15115 bp at cap and +1.10855 bp on the void listing. Paying the curator adds 1.47834 bp to each listing. The cost scenario uses earlier private receipts. The September study placed no orders. [Safe bid receipt](../rangecall-fork/safe-example.json) · [Sold exits](../rangecall-fork/unsold/sold/README.md) · [Listing and void recovery](../rangecall-fork/unsold/ECONOMICS.md)

The market capture covered all 16,973 swaps and 58 position modifications. Tenderly supplied the primary Ethereum archive observations. PublicNode independently matched three boundary hashes and the recorded swap from each half. Each exact-size spot quote pinned a canonical block hash and checked the v4 StateView price, PoolManager and v3 pool identities. These two-clock comparisons hold the original order flow fixed. [Market inputs](market.json.gz) · [Independent checks](corroboration.json)

```sh
p=research/v4-september
python3 "$p/evaluate.py"                         # offline economic and funding check
python3 "$p/evaluate.py" --funding               # daily shortfalls in USDC atoms
python3 research/v4-october/market.py --first 2026-09-10 --cache /tmp/uhi-sep-market > /tmp/uhi-sep-market.json
python3 research/v4-october/market.py --rpc https://ethereum-rpc.publicnode.com \
  --cache /tmp/uhi-sep-independent --corroborate /tmp/uhi-sep-market.json
python3 "$p/evaluate.py" --acquire /tmp/uhi-sep-spot.json.gz --cache /tmp/uhi-sep-spot
```

Refreshing quotes requires Foundry's `cast` and a public Ethereum archive. The ordinary LP fee replay and October cross-check have separate commands. [Writer replay](WRITER.md)
