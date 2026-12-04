# Did the paid call rights lead to exercise?

Start with the same 150 calls opened on July 1, 2024 in the selected Arbitrum WETH/USDC market.
Retain every call, including zero-payoff positions. Follow their NFT IDs and any descendants
created by the market's split event until seven days after the latest expiry in the cohort.
Establish each expiry from contract state. Use the market's canonical exercise, settlement,
split and NFT transfer events. Record any IDs or historical state that cannot be reconciled.

Report the originally selected call (17158) regardless of what happened to it. Check the first
positive exercise in block and log order among the tracked IDs. Inspect its receipt, transfers
and returned liquidity to establish which asset the exercising party actually received and
how the LP position was restored. Distinguish holder-authorized exercise from a settler's
post-expiry restoration of liquidity. Do not infer that a mere NFT transfer is a sale.

Use gross paid premium, protocol fee and exercise cash separately. A receipt can establish that
a particular contract paid. Distinct addresses, route intermediaries and exercising delegates do
not identify independent customers. The Stryke terms differ from the RangeCall terms.
