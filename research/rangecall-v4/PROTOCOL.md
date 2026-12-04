# RangeCall on the same pool as the underwriting study

Before computing RangeCall outcomes, use the complete November 19–December 2, 2026 UTC record of
the Ethereum USDC/WETH v4 pool in the paired FloorRange study. The earlier exchange-price replay
and FloorRange outcomes are already known. Test whether the price eligibility, latch frequency and
late-bid advantage survive changing to this venue.

1. Each calendar day offers one simulated one-WETH sell range. At the last block before midnight, round
   the opening raw tick downward to the nearest multiple of 10. WETH is currency1. Set the near
   tick 200 ticks below that center, and the far tick 690 ticks below it. Use one unit of initial
   base inventory and measure premiums and payoffs relative to its value at that day's opening spot.
2. Compare the same two prespecified choices as the timing study's endpoints, 01:30 and 01:59 UTC.
   Append a hypothetical fill to the first observed block on or after the chosen second. Price the
   Dutch auction using that block's timestamp, reserve 20 bp, four-times start multiple, 01:00 start,
   02:00 exclusive end. Skip if the near tick was previously entered, even within a block, or if
   the fill block finishes within the hook's 50-tick buffer. A competing bidder is absent by assumption.
3. Inspect actual PoolManager Swap events in chain order, including multiple swaps in the same block.
   A post-bid event ending below the far tick latches a base-is-currency1 series. An unattended right
   only gets its cap claim. A scheduled holder also checks the last confirmed pool state before 23:59;
   if profitable on that observation and still above strike at the first following block close before
   midnight, exercise for all remaining base. Cap crossings through that block take precedence.
4. A shadow ordinary LP owns the identical range, is removed at the same time and accrues the same
   position fees. Given a marginal added position and a fixed price path, the difference is premium
   minus holder gross, so fees cancel. Use continuous range amounts and a common spot mark. Do not
   claim observed signed hook trades, achievable liquidations, auction demand, or exact token-atom
   reconciliation. The Foundry and Anvil evidence separately checks actual transfers and rounding.
5. Report daily decisions and both per-offered and per-filled outcomes including purchase, lapse,
   cap and missed fills. Keep every day. Report alternate venue outcomes even if they contradict the
   exchange-price study. No parameter tuning or pool selection based on this calculation.
