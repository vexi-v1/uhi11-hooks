# How much liquidity would the writer have to commit?

On the two September dates when the original right brought 0.75 WETH within the buyer's 2,000-USDC budget, a smaller auction would have sufficed **if the cap had still been reached and the evening spot fill had stayed the same**. At the 10-bp reserve, September 23 first fits at 21% of the original liquidity on a one-percentage-point grid. September 27 first fits at 24%, leaving just 0.002453 USDC before gas.

| Date | Reserve | Last size that falls short | USDC short | First size that fits | Premium paid | Cap payment | USDC left after spot |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Sep 23 | 10 bp | 20% | 0.371534 | 21% | 0.614237 | 14.636231 | 0.296181 |
| Sep 27 | 10 bp | 23% | 0.650732 | 24% | 0.686711 | 16.363161 | 0.002453 |
| Sep 23 | 20 bp | 21% | 0.318055 | 22% | 1.286972 | 15.333194 | 0.320409 |
| Sep 27 | 20 bp | 25% | 0.059685 | 26% | 1.487873 | 17.726758 | 0.564888 |

Each original lot opened with approximately one WETH. We scale the deposited liquidity by integer percentages, round down to a liquidity unit, then recompute the hook's inventory, strike, capped claim and auction price using its integer rounding. All 400 positive lots clear the finalist series' one-USDC minimum notional. Each premium fits the morning budget. The evening price is the historical best exact-output quote across five ordinary pools. The comparison pays the premium from the buyer's own 2,000 USDC. It treats ETH for gas separately. If the buyer pays more than its stated cushion in transaction costs, its all-in cost exceeds the budget.

Two signed September 27 purchases price that distinction. At 24%, the Safe cleared with 0.002453 USDC left, but charging the owner's measured bid and purchase gas at the historical fees put the order 1.420050 USDC over budget. At 27%, the Safe cleared with 1.962009 USDC left and the same accounting left 0.539443 USDC of the budget. The latter writer redeemed 17.636006 USDC less than the matched ordinary LP. [Both signed purchases, gas and LP redemptions](smaller/README.md).

These two dates were already identified in the original [28-date funding matrix](../FUNDING.md). Smaller lots can change which trades reach a hooked pool and whether a cash entitlement ever becomes available. The signed [full-lot September 23 purchase](README.md) verifies the allowance, payout and full spot debit for that size. Reproduce the sensitivity offline from the repository root.

```sh
python3 research/v4-september/budget-cap/lot_size.py
```
