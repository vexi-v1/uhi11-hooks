# Would an LP deploying new WETH recognize these range terms?

The standing-position census covers one ordinary Ethereum v4 pool. Check a separate source of
potential sellers: actual additions to the official Ethereum v3 USDC/WETH 500 ppm pool. This
venue supplied the cheapest full spot purchase in the already-published November 15 comparison.
Use every Mint event from the first November 5 opening block (exclusive) through the last
December 2 terminal block (inclusive) in the existing 28-day sample. Use the original 480–960
tick width, 100-tick minimum opening distance, 1 USDC minimum lot and 0.75 WETH order. Fix the
criteria before fetching any of these Mint events. [Standing v4 census](../rangecall-existing-ranges/README.md)
· [Choice of competing venue](../rangecall-fork/v3/README.md).

Count additions first, including increases to existing positions. For each WETH-only Mint at the
specified width, reconstruct the exact price tick immediately before the Mint using the parent
state and any earlier same-pool swaps in the block. Require the current tick to be at least 100
ticks above the upper LP tick. Compute RangeCall's one-sided BASE and strike notional from the
deposited liquidity and tick pair. Report actual token amounts paid on v3, counts and distinct
ranges separately. Report individual additions that could supply 0.75 WETH on their own. A core
position shared by the NFT manager does not identify a person or a single NFT.

Follow the first qualifying addition of at least 0.75 WETH in block and log order. If none qualifies,
follow the first positive qualifying addition. If there is no qualifying addition, report zero.
When the official NFT manager's IncreaseLiquidity event uniquely matches the units and token amounts
in that receipt, follow its identified token ID for 24 hours. Verify its opening ticks and liquidity.
Report subsequent additions, reductions and the first near/cap crossing of the same v3 range.
If the mapping is ambiguous, keep the observed addition and label the missing NFT-level attribution.
No offer, auction scheduling, migration or v4 routing is inferred. A compatible v3 addition shows
that someone funded that geometry on v3; whether they would move to a new v4 pool is a separate
question. The project's matched ordinary v4 LP remains the economic control.
