# Can the buyer take exactly 100 BASE?

A buyer requesting **100 BASE from the demo's 1,198.0161 BASE range** still had a positive mean at the 01:59 bid on the 365 ETHUSDT paths in 2025. Its gain fell from **13.46 to 3.46 bp per offered day** when the buyer took only the 8.3471% of opening inventory it needed. Just **50 of 345 purchased rights** beat their premiums. Physical delivery filled the entire request on **55 of 365 days**. A buyer needing the asset every day would still use the market on the other 310. The comparable late bid gained **16.20 bp** in the 2024 window and lost **16.33 bp** in the 2026 window, before expenses.

[Execution costs and the buyer’s historical break-even price](COSTS.md)

## If the buyer already knows it needs 100 ETH

The buyer can pay for **100 ETH at the bid minute's open** and hold it, wait and buy all 100 at the **23:59 UTC open**, or buy the whole right when eligible and complete any shortfall at 23:59. An ineligible auction leaves the third strategy buying all 100 at 23:59. All three therefore end with 100 ETH on every date, including days with a cap, lapse or skipped auction. The right's bill includes the full premium, strike paid and cash received. The spot bills use the contemporaneous ETHUSDT minute opens, before gas, fees, price impact and funding. They are marks for a fixed quantity; the archive does not establish an executable 100 ETH fill.

### Full calendar year 2025

At 01:59 the right reduced the average bill by **814.49 USDT against buying immediately** and **858.61 USDT against waiting**. Buying immediately was cheaper than the right on **246 of 365 days**. The right beat waiting on 50 days, tied on 20 skipped auctions and cost more on 295 days. At 01:30 the right was the most expensive strategy on average.

| Bid UTC | Buy at bid, mean USDT | Right + market, mean USDT | Buy at 23:59, mean USDT | Early beats right | Early beats wait | Right beats wait |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 01:30 | 306,656.71 | 316,215.04 | 306,643.58 | 302/365 | 182/365 | 43/365 |
| 01:59 | 306,599.46 | 305,784.97 | 306,643.58 | 246/365 | 185/365 | 50/365 |

Buying immediately funds the entire position and holds its price exposure until cutoff. On the 01:59 schedule the buyer spent **306,599.46 USDT upfront** on average. The right cost **7,481.65 USDT upfront** averaged across all 365 offers, with zero on the 20 skips. The waiting strategy spends zero at the bid. The latter two strategies still need cash to complete purchases at cutoff. A 5% simple annual financing charge on cash spent at the bid, for the 22 hours to cutoff, makes their respective mean bills **306,637.96 / 305,785.91 / 306,643.58 USDT** in the table's column order. The 01:30 interval is 22 hours 29 minutes. This sensitivity finances the upfront spot payment or premium. It assumes no advance strike reserve, reinvestment of cap claims or yield on held ETH.

### What happens to the buyer's budget on expensive days?

A buyer with enough cash to acquire all 100 ETH at the bid minute can fix its gross purchase bill immediately. A buyer funding only the auction premium could instead spend that same amount on ETH at the bid and buy the rest at 23:59. We compare that split purchase, waiting, and RangeCall against **the cost of 100 ETH at the bid minute on each date**. Every route ends with 100 ETH. On a skipped auction both the split buyer and the right strategy wait. The exchange marks exclude fees, impact, carry and gas.

| 2025, 01:59 bid, 365 dates | Wait | Spend premium-sized cash on spot, buy the rest later | Buy the right, fill any shortfall on spot |
| --- | ---: | ---: | ---: |
| Mean of each strategy's 37 largest budget overruns | 7.88% | 7.68% | 5.11% |
| Days more than 2% over budget | 87 | 85 | 160 |
| Days more than 5% over budget | 36 | 35 | 8 |
| Largest overrun | 21.04% | 20.50% | 17.91% |

These numbers describe a trade a buyer could care about. The late right reduced the frequency of large overruns in 2025 but produced more moderate overruns. On February 3 the buyer made its decision after an early price drop. The price recovered enough to put its final bill **17.91% above the bid-time budget** while the right lapsed. On May 8, waiting overshot the budget by **21.04%**, but the cap cash brought the right buyer's bill under budget despite zero physical delivery.

The higher-priced 01:30 bid in the same year raised the worst-decile average to **8.28%**, against **7.29%** for the split spot purchase. At 01:59 in the 2024 window, buying the right averaged **4.65%** on its two most expensive dates versus **8.89%** for split spot. In the 2026 window the figures were **4.54% versus 2.87%**. Each short window has 14 dates. The study ranks each strategy's overrun dates separately and also reports outcomes on the same worst waiting dates in `budget_risk`. A buyer's acceptable size and frequency of overruns, executable depth and available capital determine whether these tradeoffs are worth a premium. [Two signed spot orders with the same opening cash](../../demo/rangecall/README.md#if-the-buyer-can-commit-only-the-premium-amount-today)

### Separate 14-day windows

Each window covers November 19 through December 2 UTC. The late-bid right had the lowest average bill in the 2024 window, although early spot beat it on 11 of 14 days. In the 2026 window, waiting had the lowest average bill at both bid times.

| Window and bid UTC | Buy at bid, mean USDT | Right + market, mean USDT | Buy at 23:59, mean USDT | Early beats right | Early beats wait | Right beats wait |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2024 · 01:30 | 340,975.00 | 350,906.61 | 344,523.00 | 12/14 | 8/14 | 2/14 |
| 2024 · 01:59 | 341,280.14 | 338,805.24 | 344,523.00 | 11/14 | 8/14 | 2/14 |
| 2026 · 01:30 | 168,812.36 | 176,770.84 | 167,886.93 | 12/14 | 6/14 | 0/14 |
| 2026 · 01:59 | 168,505.50 | 171,215.40 | 167,886.93 | 12/14 | 6/14 | 1/14 |

The JSON also gives a descriptive count across the 393 distinct dates. Early spot beat the right on 326 days at 01:30 and 269 days at 01:59. The two short windows repeat the same part of the calendar in different years, and ETH's USDT price differs substantially across them. The separate tables preserve those differences. Each date has equal weight in each table, with exactly 100 ETH purchased per date. The subsequent basis-point tables instead normalize each day's opening LP inventory to the same value.

## What paid the buyer?

All amounts are basis points of the entire opening LP inventory value, averaged over **all offered days**. A skipped auction contributes zero premium and zero option payoff. The buyer pays for the whole right. An eligible fill costs 51.01 bp at 01:30 or 21.42 bp at 01:59. The cash column includes both booked cap claims and cash paid on voluntary exercise. Physical value is the 100 BASE purchased at strike, marked against the same 23:59 opening quote.

| Sample and bid UTC | Rights / offers | Premium | Cash | Physical value | Buyer net | Writer vs plain LP | Positive rights / bought |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2025 · 01:30 | 351/365 | 49.05 | 22.20 | 1.98 | −24.87 | +24.87 | 43/351 |
| 2025 · 01:59 | 345/365 | 20.25 | 21.85 | 1.87 | +3.46 | −3.46 | 50/345 |
| 2024 window · 01:30 | 14/14 | 51.01 | 36.98 | 0.64 | −13.39 | +13.39 | 2/14 |
| 2024 window · 01:59 | 14/14 | 21.42 | 36.98 | 0.64 | +16.20 | −16.20 | 2/14 |
| 2026 window · 01:30 | 13/14 | 47.37 | 2.38 | 1.19 | −43.80 | +43.80 | 0/13 |
| 2026 window · 01:59 | 13/14 | 19.89 | 2.38 | 1.19 | −16.33 | +16.33 | 1/13 |

The late 2025 result splits into 16.64 bp of cash from **24 caps**, 5.21 bp of cash from **55 physical exercises**, and 1.87 bp of value from buying the target at strike. Of those 55 physical exercises, 26 surpassed the original premium. The other 24 winners came from caps and received no physical delivery. The two 2024 winners both received cap cash. Writer outcomes are marked against withdrawing an identical plain range at the same time. Common LP fees cancel.

## Buying the asset anyway

| Sample and bid UTC | Full delivery / cap / lapse | Insufficient inventory on a signal | Buyer net with cash fallback | Buyer net with no fallback | Cash-only exercise + market net |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2025 · 01:30 | 58 / 24 / 269 | 0 | −24.87 | −24.87 | −26.86 |
| 2025 · 01:59 | 55 / 24 / 266 | 0 | +3.46 | +3.46 | +1.60 |
| 2024 window · 01:30 | 1 / 2 / 11 | 0 | −13.39 | −13.39 | −14.03 |
| 2024 window · 01:59 | 1 / 2 / 11 | 0 | +16.20 | +16.20 | +15.55 |
| 2026 window · 01:30 | 2 / 0 / 11 | 0 | −43.80 | −43.80 | −44.99 |
| 2026 window · 01:59 | 2 / 0 / 11 | 0 | −16.33 | −16.33 | −17.51 |

A buyer can procure 100 BASE every day by filling any shortfall on the market. Under the common frictionless 23:59 price, market fills on the non-delivery days cancel in the comparison against a buyer who goes directly to market every day. On the late 2025 schedule the ordinary market bill averaged **835.04 bp of initial inventory** per day. The physical policy plus market purchases averaged **831.58 bp**, including the whole premium and cash payouts. This gives the same 3.46 bp difference, or **0.415% of the market procurement bill**. An existing holder always taking cash on the same signal and purchasing on the market would already capture **1.60 bp net** after the premium. The incremental 1.87 bp from physical delivery is the relevant distinction for that holder.

In the continuous inventory model the requested quantity is available through approximately 1.06701 times the opening price. Between that point and the 1.07143 cap a profitable signal can still leave too little BASE. None of the scheduled signals landed there in these samples. Synthetic boundary checks exercised the cash fallback, the no-action lapse, and a cap reached after a failed attempt. They add no historical outcomes.

A retrospective positive mean does not establish demand or executable savings. The historical source is a centralized exchange. It supplies minute prices but no same-size v4 liquidity, exact-output swap fee or impact, auction competition, stale fee-growth checks, guard execution latency, funding or actual gas bills. Caps use historical bar highs as pool-path proxies. All portfolios keep the same market marks and daily weights. In the separate local demo, actual wallet debits measure spot execution at that fixture's depth. [Signed exact-output comparison](../../demo/rangecall/README.md) · [All-inventory timing comparison](../auction-timing/README.md)

## When a smaller lot needs an ordinary spot top-up

Keep the request at 100 ETH and the total liquidity on the original ticks. Enroll all, half or
one sixth of the original liquidity in the right, the same three fractions as the signed sizing
study. A holder short of 100 may collect cash and buy all 100 at the cutoff, or take the remaining
BASE at strike and buy only the deficit at that same mark. The holder pays the same whole-lot
premium and collects the same cash claim in the two choices. Before fees, impact and gas, its
incremental saving equals the BASE taken multiplied by the difference between the cutoff mark and the strike. The seller
gives up the same marked amount. These are fixed-path calculations with market marks, and
neither route changes a historical market price.

| 2025 bid time | Eligible physical signals | Shortfalls at full / half / one-sixth size | Incremental gain with one-sixth, bp of original inventory per offered day |
| --- | ---: | ---: | ---: |
| 01:30 UTC | 58 | 0 / 0 / 14 | 0.726 |
| 01:59 UTC | 55 | 0 / 0 / 13 | 0.670 |

At the late bid the extra choice mattered on 13 of 365 dates, and only in the one-sixth lot.
Across the two separate 14-day windows in 2024 and 2026 it changed neither route at any
tested lot size or bid time. This supports keeping the full-lot, single-exercise demo as the
main presentation. The smaller-lot holder can inspect an additional choice when inventory is
short. The model uses continuous quantities. At very small sizes, integer rounding and
transaction gas can eliminate or reverse the apparent benefit.
[Signed sizing controls](../rangecall-sizing/README.md) · [Reproduce the size and date counts](shortfall.py).

## Protocol recorded before calculating results

Use the [signed demo](../../demo/rangecall/example-receipt.json) to fix the requested and minimum delivery at 100 of 1,198.016133099329708316 opening BASE. Preserve the [timing study](../auction-timing/PROTOCOL.md) and its unmodified full-inventory control. Use all 365 UTC days in 2025 and the same two November 19–December 2 windows in 2024 and 2026. Apply its existing archive hashes, eligibility screen, 01:30 and 01:59 assumed bids, price curve, caps, and 23:58 close / 23:59 open signals. Conditional on auction eligibility, buy the whole right at its original ask. Never scale the ask or cash claim down to the requested fraction.

At 23:59, a prior cap or a cap at that minute's opening locks the cash claim and precludes delivery. Otherwise, request exactly the target when both observed prices exceed strike. If remaining principal base at execution is insufficient, the minimum blocks the entire purchase. Compare (a) immediately exercising for cash alone if available, with (b) leaving the right live after that rejection, which can still reach its cap in the final minute. Model the second cash-only action at the same pre-expiry mark, which assumes time and unchanged price. Any live series hitting the cap later earns the cap claim. Otherwise unused rights lapse. Compare a separate holder always electing cash alone on the same profitable signal and buying the target on the market.

For a buyer who must procure, price all missing units at the common 23:59 open every day, including screened-out offers and previously capped rights. Compare exact quantities to buying the full target on the market at that identical mark without a right. This is a frictionless mark comparison. Report eligibility, ineligible delivery signals, cap/cash/physical components, paid premiums, net-positive buyers and the writer against an identically closed plain LP. A winner must strictly exceed the whole premium. Prices, quantum and schedules are fixed before calculating the results. [Official Binance archive](https://github.com/binance/binance-public-data) · [Hook exercise accounting](../../src/rangecall/RangeCallHook.sol)


## Reproduce

Run the standard-library script from the repository root. It verifies the pinned official archive checksums, minute timestamps and complete date sets, and reconciles the original all-inventory net per offer, exact-quantity procurement budget, and independent matched LP accounting. It prints unrounded results, positive outcomes by type and every insufficient-inventory date. The `known_need` records include pairwise ties and the cheapest-of-three counts at zero carry and 5% APR. They verify the full 100 ETH early and cutoff bills against the raw archive prices for each day. The existing monthly and daily caches are reused.

```sh
python3 research/requested-quantity/replay.py
```
