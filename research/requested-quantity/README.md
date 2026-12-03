# Can the buyer take exactly 100 BASE?

A buyer requesting **100 BASE from the demo's 1,198.0161 BASE range** still had a positive mean at the 01:59 bid on the 365 ETHUSDT paths in 2025. Its gain fell from **13.46 to 3.46 bp per offered day** when the buyer took only the 8.3471% of opening inventory it needed. Just **50 of 345 purchased rights** beat their premiums. Physical delivery filled the entire request on **55 of 365 days**. A buyer needing the asset every day would still use the market on the other 310. The comparable late bid gained **16.20 bp** in the 2024 window and lost **16.33 bp** in the 2026 window, before expenses.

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

## Protocol recorded before calculating results

Use the [signed demo](../../demo/rangecall/example-receipt.json) to fix the requested and minimum delivery at 100 of 1,198.016133099329708316 opening BASE. Preserve the [timing study](../auction-timing/PROTOCOL.md) and its unmodified full-inventory control. Use all 365 UTC days in 2025 and the same two November 19–December 2 windows in 2024 and 2026. Apply its existing archive hashes, eligibility screen, 01:30 and 01:59 assumed bids, price curve, caps, and 23:58 close / 23:59 open signals. Conditional on auction eligibility, buy the whole right at its original ask. Never scale the ask or cash claim down to the requested fraction.

At 23:59, a prior cap or a cap at that minute's opening locks the cash claim and precludes delivery. Otherwise, request exactly the target when both observed prices exceed strike. If remaining principal base at execution is insufficient, the minimum blocks the entire purchase. Compare (a) immediately exercising for cash alone if available, with (b) leaving the right live after that rejection, which can still reach its cap in the final minute. Model the second cash-only action at the same pre-expiry mark, which assumes time and unchanged price. Any live series hitting the cap later earns the cap claim. Otherwise unused rights lapse. Compare a separate holder always electing cash alone on the same profitable signal and buying the target on the market.

For a buyer who must procure, price all missing units at the common 23:59 open every day, including screened-out offers and previously capped rights. Compare exact quantities to buying the full target on the market at that identical mark without a right. This is a frictionless mark comparison. Report eligibility, ineligible delivery signals, cap/cash/physical components, paid premiums, net-positive buyers and the writer against an identically closed plain LP. A winner must strictly exceed the whole premium. Prices, quantum and schedules are fixed before calculating the results. [Official Binance archive](https://github.com/binance/binance-public-data) · [Hook exercise accounting](../../src/rangecall/RangeCallHook.sol)


## Reproduce

Run the standard-library script from the repository root. It verifies the pinned official archive checksums, minute timestamps and complete date sets, and reconciles the original all-inventory net per offer, exact-quantity procurement budget, and independent matched LP accounting. It prints unrounded results, positive outcomes by type and every insufficient-inventory date. The existing monthly and daily caches are reused.

```sh
python3 research/requested-quantity/replay.py
```
