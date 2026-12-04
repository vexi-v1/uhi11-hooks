# Is a 10-bp reserve worth offering to the 25-USDC buyer?

**The existing contract's 10-bp minimum is a candidate for a funded trial.** At 20 bp the November buyer would always prefer at least one ordinary purchase policy. At 10 bp a buyer focused on average procurement cost and a writer focused on protecting its worst LP returns could both prefer the offer in each cohort. The maximum budget for extra costs is small. The mean-focused buyer can absorb less than **0.983101 USDC per scheduled order**, and the downside-focused writer less than **8.727988 bp of opening capital per scheduled position**. These are separate budgets under the assumed preferences. No funded external customer or writer has yet accepted these terms. [Predeclared comparison](PROTOCOL.md) · [Original preference study](../README.md)

The buyer needs 0.75 WETH, has 25 USDC in the morning and 2,000 USDC over the day. It bids up to 10 USDC and keeps the change until the close. Its ordinary choices are always waiting or always buying 25 USDC of WETH early. The writer starts with the same one WETH as an ordinary LP, in the same ticks with equal liquidity and a common exit. Reducing the reserve reduced the average payment across the 53 eligible sales from **4.516960 to 2.258481 USDC**. Every micro-USDC saved by the buyer is one less paid to the writer. The average-purchase-cost buyer benefits. The writer's mean return at 10 bp fell short of the ordinary LP by 35.6967 bp in October and 4.9382 bp in November, while its worst fifth improved by 8.7280 and 10.6241 bp respectively.

| Reserve and cohort | Buyer tail weight that beats both ordinary policies | Writer tail weight that beats the ordinary LP |
| --- | --- | --- |
| 20 bp, same preferences in both cohorts | None | Above 59.6778% |
| 10 bp, October's 28 scheduled positions | Any | Above 80.3533% |
| 10 bp, November's 27 scheduled positions | Below 29.2720% | Above 31.7320% |
| **10 bp, same preferences in both cohorts** | **Below 29.2720%** | **Above 80.3533%** |
| 10 bp, same preferences in both cohorts, 53 eligible positions | Below 29.2720% | Above 78.3455% |

The October cohort runs October 8 through November 4. The November cohort runs November 5 through December 2, excluding the previously filmed November 15. A weight of zero scores the mean. A weight of one scores the buyer's most expensive fifth or the writer's worst-returning fifth, including fractional boundary observations. Each party can have a different weight and keeps it fixed across cohorts. At the exact boundary one comparison ties. The November buyer saved 0.983101 USDC against waiting on average, but paid 2.375401 USDC more in its most expensive fifth. At buyer weight zero and writer weight one, November waiting and the October ordinary LP limit the two cost budgets shown above. Among the 53 eligible positions the corresponding budgets are 0.983101 USDC and 10.624051 bp. Variable or concentrated costs require repricing the individual observations. Full mean and tail scores, weak and strict intervals, worst-cohort margins, raw asks and paid premiums are in the [results](results.json.gz).

### One funded auction on a private historical fork

The preselected October 13 lot had a 2,494.919018-USDC strike notional. The Safe saw a 2.598875-USDC ask and paid **2.596796 USDC** in the next local block. Its balance went from 25 to 22.403204 USDC and its right balance went from zero to one. The writer collected the full 2.596796 USDC in the next transaction. At 20 bp, the archived original bid for the same lot paid 5.193591 USDC. The modeled 10-bp full-day acquisition cost was 1,873.746400 USDC against 1,872.876711 for waiting and 1,872.510255 for buying 25 early. The buyer still lost against both ordinary policies on this date. The modeled writer was ahead of the ordinary LP by 0.9587 bp before gas. [Signed purchase and claim](signed.json.gz) · [Original 20-bp fork sample](../../signed.json.gz)

The 10-bp Safe purchase used 324,209 gas and the writer's separate claim used 96,119. Repricing those units at the October 13 bid block's base fee, median priority fee and WETH/USDC pool mark gives 0.096548 and 0.028624 USDC. The signatures are from private chain 31337 anchored at Ethereum block 26,180,437. Only the auction and writer claim were mined for the 10-bp control. The full-cohort estimates exclude gas, curator expenses, funding, the cost of finding a counterparty, and the writer's lost withdrawal flexibility. The original 55 dates informed the choice to try 10 bp. An untouched cohort and observed bids from independent parties remain necessary to test adoption.

### Reproduce

Run from this directory with Python 3.10+. The first command uses saved data only. The second additionally uses Foundry's `cast` and local `anvil` to verify the signatures, calldata, minted right, receipt logs, and both token transfers offline.

```sh
python3 reserve.py | cmp - <(gzip -dc results.json.gz)
python3 auction_receipt.py
```

To mine a fresh local sample, initialize the repository submodules and build once with `FOUNDRY_PROFILE=default forge build` at the repo root, then run `python3 auction_receipt.py --mine /tmp/uhi-minimum-auction.json.gz` from this directory. It reads a historical Ethereum RPC and signs only on the local fork. Each run creates new local actors and transaction hashes.

Both settings rebuild the integer liquidity, deliverable lot, twice-rounded-up notional, reserve and capped opening ask. The modeled displayed ask is one second before the paid block. Two October listings had already entered their range and use ordinary waiting at either reserve. Each close compares the same exact-output spot size and the original exercise or cash alternative across the five fee-inclusive direct routes. The largest 10-bp order cost 1,904.082213 USDC. WETH is marked in USDC using the original pool's square-root price. Ordinary range fees are bounded from archived swaps at matched exits. The fee bounds preserve the ordering of the writer's and ordinary LP's worst-fifth dates in each scheduled cohort. [Five-pool quotes](../../README.md) · [Opening capital, fee bounds and tail conventions](../README.md)
