# The twelve hardest questions

The questions an investor judge or an options trader is most likely to ask, with an answer of three
sentences each. Every answer stays inside what the repository shows; where we do not know, the answer
says so. Paths are relative to the repository root.

## 1. Who buys this?

We do not know yet: no real bidder has priced a right, and every fork transaction ran on a local
Anvil fork. The intended buyer is a solver or desk that wants a known minimum quantity of stock at a
known price until expiry, which is what the escrowed floor gives and the live range does not. Whether
such a buyer values that above the premium is untested, and `docs/market-questions.md` sets out the
private accept-or-pass invitation to a buyer and an LP that we would run to find out (it is written
for an Ethereum WETH/USDC series, not yet for a stock series with a floor); no quotes have been
collected.

Sources: [design-evidence §6 and §5](../design-evidence.md#6-who-it-is-for) · [market-questions.md](../market-questions.md)

## 2. Why not a plain limit order, or an RFQ desk?

A sell range above the price is already a resting limit order, and RangeCall keeps it one: after the
sale the range stays in the pool, keeps earning fees and keeps filling swaps until a swap fills it to
the cap and the hook closes it. What RangeCall adds is
an auctioned upfront premium for a right over whatever that order has not filled yet, plus an escrowed
floor that no swap can fill; an RFQ product such as Hedgehood (per its public docs, re-checked 2026-12-04) instead has a desk or
competing market makers quote options that settle at a 16:00 New York Chainlink price (its Earn Upfront
physical series also allow delivery at the strike within a day after expiry), while RangeCall needs
neither a desk nor an oracle. We have no evidence that buyers prefer this
to buying on spot: across four Robinhood Chain stock pools in 30 days, the 1,318 stock buys that moved
the price by 20 bp or more paid $17.5k of impact in total, and in 83% of them the price came back to
within 25% of the move within 60 s.

Sources: [design-evidence §2](../design-evidence.md#2-what-is-new-against-prior-art) · `research/stock-depth/census/results/03-census.json` · `research/stock-depth/verify-census/results/v3-totals.json` (pool `ALL`: 1,318 buys, $17,485 impact, 1,099 reversed) · `research/stock-depth/census/RULES.json` (`reversion`: the 25% rule)

## 3. Isn't it zero-sum?

Yes, without price impact it is, by construction: when every trade is marked at the pool's own price,
the buyer's gain is the writer's loss. On NVDA/USDG over 132 pre-registered daily terms the writer
averaged +9.38 bp against a plain LP and the buyer −9.38 bp against waiting, and they were both ahead
on 0 terms. The
floor does not change this: on the one fork day the holder's +668.171276 USDG after premiums is
exactly writer A's −668.171276 USDG against the no-floor writer, so the floor buys certainty of size,
not value.

Sources: `research/stock-replay/results/02-summary.json` (`tokens.NVDA.primary`: `meanWriterVsPlainBp`, `meanBuyerVsWaitBp`, `daysBothAhead`) · [research/stock-floor/README.md](../../research/stock-floor/README.md#holder-vs-the-cash-only-twin-at-the-2359-mark)

## 4. What does the LP earn, and what is its worst day?

In the NVDA/USDG replay the writer beat a plain LP by +9.38 bp on average and +21.43 bp at the
median over 132 terms, with 114 lapses, 17 physical deliveries and 1 cap latch; the worst term was
−231.68 bp. NVDA is the favourable single-stock sample: on the same replay the writer lost on average
on SPCX (−4.75 bp over 129 terms) and ANT (−42.20 bp over 11). At the demo's `floorBps = 2500` the
curator model's writer means are NVDA +7.42, SPCX −11.82 and ANT −71.35 bp, and the 20 bp reserve
under-reserves SPCX at every floor share; those break-even reserves are in-sample, and the first-half
reserve failed out of sample on NVDA, ANT and ETH. On the one selected knock-out day on the fork, the
floor writer ended 982.092377 USDG behind a plain LP that kept the same floor shares, and the no-floor
writer 313.921101 USDG behind. On top of that, while a floor is pending after a knock-out, every LP `redeem` reverts with `FloorPending`
until expiry, which holds back the LP's base, quote and fees for at most 7 days (`claimPremium` still
pays the LP's premium share while the floor is pending).

Sources: `research/stock-replay/results/02-summary.json` (`tokens.NVDA.primary`, `tokens.SPCX.primary`, `tokens.ANT.primary`: `meanWriterVsPlainBp`) · [research/floor-curator/README.md](../../research/floor-curator/README.md) · [research/stock-floor/README.md](../../research/stock-floor/README.md#writers-vs-a-plain-lp-at-identical-ticks-after-expiry-at-the-same-mark) · [design-evidence §5](../design-evidence.md#5-honest-limits)

## 5. Why does this need to be a hook?

The cap latch has to run inside the swap that crosses the range: `afterSwap` removes the position and
sets aside the capped cash claim in that same swap, so a later price reversal cannot undo the
assignment. A covered call written outside the pool on an LP NFT, as Cally would do it, would deliver
the whole position and could not close it at the cap inside a swap. The hook uses only
`beforeInitialize` and `afterSwap` (permissions `0x2040`) with no return delta, and a test shows the
knock-out swap returns the same `BalanceDelta` as a twin with `floorBps = 0`
(`test_F_knockOutSwap_sameDeltaAsAFloorZeroTwin`) and, on the Robinhood Chain fork, as a hookless
pool, so in those cases the swapper got the same amounts (it paid more gas: 358,210 against 233,370).

Sources: [design-evidence §2](../design-evidence.md#2-what-is-new-against-prior-art) · `test/rangecall/RangeCallFloor.t.sol` · [README Evidence](../../README.md#evidence) · `research/stock-floor/evidence/run1/NVDA.json` (`knockOut.swapDeltaHookedEqualsPlain`, `knockOut.txHookA.gasUsed`) · [research/stock-floor/README.md](../../research/stock-floor/README.md#contracts) (233,370 on the plain pool)

## 6. How is this different from Panoptic and Stryke?

Panoptic V1/V2 and Stryke CLAMM V2 sell options over concentrated liquidity, but buying the option
removes that liquidity from the pool. In RangeCall the range stays in the pool after the sale, and
the swaps that keep hitting it decide how much stock is left to deliver at the strike before a fixed
expiry. We claim as new only the combination (an auctioned transferable right over a range that keeps
trading, inventory-tracked physical delivery, an in-swap cap latch and an escrowed floor), and our
prior-art directory scan was by keyword over 759 rows and is not exhaustive.

Sources: [design-evidence §2](../design-evidence.md#2-what-is-new-against-prior-art) (pinned source links for Panoptic and Stryke)

## 7. Call Hook already does covered calls for Robinhood stock tokens on testnet. What is left?

Per its public site, Call Hook lets an LP sell a transferable call on its own v4 position (strike
inside the range) for a fixed USDG premium. The position keeps trading and its withdrawals lock until
expiry; after expiry the unwound position pays the holder in USDG at the pool price, with no oracle.
Its live deployment is a mock tAAPL/tUSDG pool on testnet; the site names AAPL and NVDA. RangeCall differs by
an auction instead of a fixed ask, physical delivery of the remaining stock at the strike at any time
before expiry, a latch that funds the claim inside the crossing swap with no return-delta permission,
and the escrowed floor. These comparisons were re-checked against the public pages on 2026-12-04
(OpStock from a 2026-09-19 archive). OpStock, and Hedgehood Earn Upfront's physical series, do give a
fixed share count at the strike, exercised at or just after expiry; RangeCall gives a fixed count only
for the floor.

Sources: [design-evidence §2](../design-evidence.md#2-what-is-new-against-prior-art) (Call Hook, Hedgehood and OpStock rows)

## 8. What does the curator actually do?

One curator per hook opens each series within hard limits: strike and width (480 to 960 ticks),
reserve (10 to 200 bp), auction schedule, a term of at most 7 days and a size cap, and the floor share
is fixed when the curator's hook is deployed. The curator takes no fee and cannot move funds, and its
track record is not stored on chain but rebuilt from the hook's events, which the test fixture's
`_tally` does and checks against the per-series receipts. That this matches the theme's
curator-controlled vault family is our inference, and the repository defines no curator compensation
and has no track record from a real series.

Sources: [README theme fit](../../README.md#theme-fit-active-management-and-curation) · [design-evidence §1](../design-evidence.md#1-theme-fit-and-what-we-know-about-judging) · `test/rangecall/RangeCallFixture.sol` (`_tally`)

## 9. Why stock tokens?

Robinhood Chain has real stock tokens in Uniswap pools, and in the NVDA/USDG v3 pool about 360 owners
already hold $1.19M of all-NVDA ranges above the price, earning no fees until the price reaches them.
Little of it fits RangeCall's range rules (a 480 to 960 tick width and a near bound at least 50 ticks
above the price): about $41k in 51 positions, of which about $2.7k is within 3% of the price. Most
ranges are wider than 960 ticks or sit far away, and moving any of it into RangeCall also means
migrating from v3 to v4. In past cohorts
3 of 25 "Tokenized Stocks" rows won a prize, against about 22.5% expected, a gap within chance
(one-sided p = 0.15), and the mechanism is not stock-specific: earlier versions of the hook also ran
on WETH/USDC on an Ethereum fork.

Sources: `research/stock-replay/results/03-supply.json` · `research/stock-replay/check/supply-check.json` · `research/stock-replay/results/03-stranded-NVDA.csv` (filtered to `widthTicks` 480 to 960 and `nearDistanceTicks` >= 50) · [design-evidence §1 and §4](../design-evidence.md#1-theme-fit-and-what-we-know-about-judging) · `research/judging-refresh/rules.json` (last rule: 3 of 25, 22.5%, tail 0.15) · `research/judging-refresh/directory-scan.json` (the rows)

## 10. Is it deployed? Has anyone traded it?

No: every fork transaction ran on a local Anvil fork (chain 31337) against the official PoolManager
and the real token contracts, nothing was sent to a public network, and no real bidder has priced a
right. The code is a prototype and is not audited. The hook's runtime is 23,576 B, 1,000 B under
EIP-170, and the production hook is deployed by CREATE2 in a test and on the fork, but a public
deployment does not exist.

Sources: [README honest limits](../../README.md#honest-limits) · [research/stock-floor/README.md](../../research/stock-floor/README.md#what-is-real-and-what-is-local) · [design-evidence §4](../design-evidence.md#tests-invariants-size)

## 11. What breaks?

LPs can be stuck: after a knock-out with the floor pending, every `redeem` reverts with
`FloorPending` until expiry (at most 7 days), and a right sent to an address nobody controls makes
them wait the full term. The floor is priced loosely: it earns no swap fees, its value to the holder
after a knock-out has no cap while the auction start price is capped at `capQuote(base0 + escrow)`,
and the holder decides after seeing the price. The tokens have issuers: the stock tokens can be
paused and USDG can be paused or frozen, and the hook has no rule for it. A pause strands nothing,
but the clock keeps running, so a stock-token pause that lasts past expiry costs the holder the floor
(the cash claim still pays). Smaller issues are that the lens's `lpVsPlain`
receipt is approximate with a floor, and that the floor exercise after a knock-out cost 280,473 gas
on the fork against 131,458 for the twin's `claim()` (both through a Safe, local Anvil gas).

Sources: [design-evidence §5](../design-evidence.md#5-honest-limits) · [token controls](../../research/stock-token-controls/README.md) · [SPEC §0.5](../rangecall/SPEC.md#05-known-limits-added) · `research/stock-floor/evidence/run1/NVDA.json` (`focal`, `controlClaimTwinB`)

## 12. What is next?

The missing observation is a buyer and an LP each answering the same future auction before seeing the
other's answer or the price path, and `docs/market-questions.md` defines that invitation; no quotes
have been collected. Before any real funds the hook would need an audit and a public deployment, and
neither exists. If quotes do overlap, the floor share and the auction bounds are the obvious
parameters to tune, because the floor is priced loosely today; that last point is our inference, not
a tested result.

Sources: [market-questions.md](../market-questions.md) · [README status and honest limits](../../README.md#honest-limits) · [design-evidence §5](../design-evidence.md#5-honest-limits)
