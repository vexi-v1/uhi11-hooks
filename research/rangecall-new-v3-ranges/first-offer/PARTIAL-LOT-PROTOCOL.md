# How much of the original range needs an option?

Keep the selected November 6 deposit, fee tier, range, 20 bp reserve, auction, expiry,
10 USDC premium cap and 0.75 WETH order in the first-offer protocol. Compare three lots:
all added liquidity, the least integer liquidity capable of delivering the order when
the range is entirely WETH, and the least integer liquidity that still delivers it at
the midpoint tick (198340 + 199060) / 2. The second and third choices are fixed before
examining their bid or terminal results. Test one fewer liquidity unit in each case.
The bid buys the entire enrolled lot. The unpledged part stays ordinary.

Use the production hook and official PoolManager on a private fork for bids, guarded
purchases and lapse. For the two split lots, place the unpledged units in a separate
ordinary position with the same ticks to preserve total local depth. An all-ordinary
control holds the original total units on the same local path. Compare the two
private branches at the scheduled inclusion time, with public ordinary outside quotes
and the original v3 fee growth. Keep a midpoint stress separate from the historical
path. Gas is measured by payer. Distinguish eligibility to bid from the decision to
buy, historical fee growth from future volume, and the seller's gain from the
buyer's acquisition cost.
