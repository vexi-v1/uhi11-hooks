# What we measured about LP economics before and after building RangeCall

This note goes with the RangeCall prototype (`RESULT.md` in this folder). It answers a different question from
the prototype's: **can a Uniswap v4 hook make passive liquidity providers better off, so that more capital is
willing to sit in a pool?** We spent most of the hookathon measuring that question on real pools. The short
answer is no, not with any in-pool mechanism we could test, and we say so plainly. One pre-registered test did
pass, and it points at pool selection rather than at a mechanism (see "The one test that passed"). The RangeCall prototype takes a different starting point: an LP can sell a right over the inventory
it has already committed to its range.

## How we measured

- **Position by position, from chain events.** For each pool we rebuilt every liquidity position from every
  Mint, Burn and Collect since the pool's initialization, tied each one to its owner through the position
  manager's NFT logs, and compared each position against simply holding the tokens it deposited. Checks
  that had to hold exactly: active liquidity rebuilt from events equals the pool's on-chain `liquidity()` at
  every 30-minute grid row, and every open position's liquidity at the end equals the chain's own value.
- **"Passive" LPs** are owners who opened one or two positions over the pool's life. They are the people a
  "deposit and forget" product would serve.
- **Bars fixed before measuring.** Every test below had its pass/fail bar written down before any result was
  computed, and every result was recomputed by an independent reviewer with its own code. Bars were never
  changed after a result was seen; a failure is reported as a failure.
- Periods: pool start (June-August 2026) to mid-November 2026. October and November were a hard regime for
  LPs: volume in tokenized-stock pools fell by roughly three quarters from September while volatility
  roughly doubled.

## What we found

| Pools | Passive LPs vs holding (per year) | All LPs |
| --- | ---: | ---: |
| Robinhood Chain, NVDA/USDG 0.05 % (2,991 owners) | −30.3 % | −9.3 % |
| Robinhood Chain, ETH/USDG 0.01 % | −21.1 % | −7.2 % |
| Robinhood Chain, NVDA/WETH 0.05 % (596 owners) | +24.6 % | +20.7 % |
| Robinhood Chain, four further stock/WETH pools (out of sample) | −18.6 % to +37.5 % | −28.8 % to +30.8 % |
| Robinhood Chain, four 0.3 % stock/USDG pools (out of sample) | −36.2 % to +4.4 % | −29.7 % to +10.0 % |
| BNB Chain PancakeSwap v3, NVDAB / TSLAB / GOOGLB / QQQB vs USDT | −37.2 % / +36.2 % / +3.0 % / +16.7 % | |
| Equal-weight basket of all 17 rebuilt stock pools (in sample) | about +0.9 % | |

1. **The stock's own price path decides.** On the same venue, at the same 0.25 % fee, passive LPs lost 37 % a
   year in the NVDA pool and gained 36 % in the TSLA pool. A position's loss against holding depends only on
   the price path and its range; among tokenized-stock pools, fee tier, venue, quote asset and correlation of
   the pair did not separate winners from losers once tested on pools we had not seen.
2. **In the October-November regime fees did not cover the loss to arbitrage.** Measured as fee income per
   unit of in-range liquidity over the loss to price-following trades (LVR) on a 30-minute grid, every
   tokenized-stock pool we measured on BNB Chain was below 1 in November (0.49 to 0.93), and so were most
   Robinhood Chain pools. Even Unichain's WBTC/ETH pools, a low-volatility correlated pair, were below 1
   every month.
3. **Active LPs win, passive LPs mostly lose.** Owners who re-ranged more than once a day were ahead by tens
   to hundreds of percent a year in most pools; owners with one or two positions were behind in most pools.
4. **Stable-pair liquidity is placed, not attracted.** The stablecoin pools that hold real money earn 0.4 % to
   0.6 % a year in fees on their TVL, with few positions.

## The one test that passed: the asset, not the mechanism

After the collar replay below failed, we asked whether the loss is a property of the asset. The same rule was
applied to six assets over the same 12 weeks (2026-08-24 to 11-16): each Monday, $1 into a ±20 % range centred on
the pool price, held seven days, compared with holding the same tokens (which removes the asset's own trend).
Bar fixed before measuring: at least +5 % a year over the 12 weeks and at least −5 % a year over October-November;
a lead if at least two of the four new assets pass.

| Asset (pool) | 12-week move | 30-day volatility | Weekly LP vs holding: 12 weeks / Oct-Nov | Pass |
| --- | ---: | ---: | --- | --- |
| NVDA (NVDA/USDG 0.05 %, Robinhood Chain) | −23 % | 30 % | +0.6 % / +0.2 % | no |
| ETH (ETH/USDG 0.01 %, Robinhood Chain) | −25 % | 47 % | +7.7 % / −7.6 % | no |
| BTC (WBTC/USDC 0.3 %, Ethereum) | −17 % | 29 % | +6.2 % / +6.3 % | yes, narrowly |
| PEPE (PEPE/WETH 0.3 %, Ethereum) | −6 % | 105 % | +77 % / +141 % | yes |
| HYPE (HYPE/USDC 0.05 %, Unichain v4) | −17 % | 67 % | +29.7 % / +58.4 % | yes |
| PONS (PONS/WETH 1 %, Robinhood Chain) | +114 % | 285 % | −1,087 % / +72 % | no |

- **Three of four new assets passed.** Whether a range loses against holding is not "does the token fall" (BTC
  and HYPE fell about as much as NVDA) but "do the fees pay for the volatility it sees"; a token that can
  multiply in a week (PONS) cannot be ranged at all.
- **Corrections from the independent check.** PEPE's figures are recomputed swap by swap with fees clipped to the
  range (a first pass credited fees earned while the price wicked outside the range within a 30-minute step and
  showed +234 % / +448 %). One real event on 2026-10-29 (446 swaps from many bots in 90 minutes during a sharp ETH
  swing) carries part of it; without that week PEPE is +25 % / +39 %. BTC passes by about one point, and most of
  that margin comes from two hours of the same event. HYPE is the sturdiest pass (fees spread across most weeks;
  a conservative bound still gives +18 % / +41 %).
- **Why it is not a hook theme.** The winning pools have no hook and sit on other chains; weekly re-centring is
  what existing off-chain liquidity managers already do. A hook could add an on-chain gate that closes deposits
  when trailing fees fall below the loss, but it would need to resist self-trading that inflates fees and
  re-centring that can be front-run. Twelve weeks of one mostly falling market is not enough to call the
  selection rule predictive; an out-of-sample test across many pools, with a bar fixed in advance, is the next
  step.

## Mechanisms we tested and that failed their own bar

Each was replayed on recorded swaps or rebuilt positions with a bar fixed in advance.

- A fee for the first trade after a market gap (worth $33-169 per event).
- RangeCall, FloorRange and tranche/credit designs: they move value between LPs and holders; the LP group as a
  whole is still behind holding.
- Ladders that flip filled orders to the other side; fees on reverting trades; fees on continuing trades (60
  variants; none beat a flat fee with the same revenue in every bad week).
- A hedged dollar vault (−3.8 % a year after hedge costs, −35 % in November; −11.8 % on an ETH pool).
- Paying resting bids below the price from protocol fees (new depositors −37 % a year against holding USDG).
- A regime gauge that predicts next week from this week (right 56 % of the time).
- Following the best-measured LPs (followers sat 83-99 % idle; failed on a third, unseen pool).
- Charging more to trades that move the pool toward an outside 5-minute stock price: those trades were
  profitable for LPs (the pool leads a 5-minute feed), so the surcharge penalised good flow.
- Dynamic-fee hooks already live on Robinhood Chain ($68k to $1.05M TVL) against unhooked pools of the same
  pair: at best 7-15 % better than the control, still below 1 in November.
- A zero-cash weekly collar (sell a call 10 % above the price, spend the premium on a put; model prices with an
  80 % / 120 % haircut): the floor sat at about 0.90 of the entry price and almost never triggered, because the
  loss came from a steady slide inside the band, not from a tail. Collared LPs were −43 % (NVDA) and −47 % (ETH)
  a year in dollars against a −5 % bar.

## What this means for RangeCall

RangeCall does not claim to bring more liquidity. What it gives an LP is a different trade-off on the same
range: a premium now, in exchange for the gain above the strike if the price runs. Over a full set of paths
the LP's result against the same range without the right is exactly the premium minus what the holder
receives; the prototype's scenario table shows both signs. Its value is as a composable, fully collateralised
primitive (no oracle, no margin, no custom swap accounting, one token backs one unit). The original
research build passed 275 RangeCall tests against the real PoolManager in both
token orders. The [current verification totals](../../README.md) include subsequent exercise and quoting changes.

### What we claim and what we do not

- **Premium income.** A filled bid fixes the premium paid to the LP. The contract computes the offer
  from the curator's reserve, the lot, the cap and elapsed auction time. A buyer may consider expected
  volatility and alternative prices when deciding whether to accept. In the October–November sample,
  volume fell by about three quarters while volatility doubled. Independent bids would be needed
  to measure how buyers price that exposure. [Auction price formula](SPEC.md#66-auction-price)
- **Do not claim:** extra return on average, protection against the token's fall, existing demand from option
  buyers, or more liquidity in the pool. None of these is measured; we have no independent bids yet.
- **Three different returns, kept apart:** swap fees; the result against holding the deposited tokens; and the
  result in dollars. A position can be ahead of holding while losing dollars (every WETH-quoted pool above lost
  heavily in dollars because ETH roughly halved).
- **Bar for calling RangeCall a success, fixed now:** over at least 50 series sold to at least 10 different
  buyers, the sum of premiums received minus value delivered to holders, at matched closure, is at least zero.
  Until that is observed the economics are unproven.
- **Safety scope for a first deployment:** only the full-purchase exercise
  (`exercise(id, max, 0, notionalQuote, data)`), which is immune to a price push; the cash-only and partial
  paths can be pushed by whoever orders transactions (known limit 1 in `RESULT.md`).

## Limits of this research

- One regime dominates the recent months; results for calmer, higher-volume periods were better (September
  fees covered the loss in most pools).
- Event times are interpolated between 30-minute grid rows; LVR on a 30-minute grid understates continuous
  LVR, which only makes the in-range results worse.
- Fees taken from pool-wide fee growth on a 30-minute grid over-credit a range when the price leaves it and comes
  back within a step. This only ever overstates LP income, so it cannot turn any failure above into a pass; where
  it mattered for a pass (PEPE) the figures were recomputed swap by swap.
- The weekly re-centred range in the asset test is a mildly active strategy, not a deposit-and-forget position,
  and its fee yields are for a marginal dollar; in thin pools more capital would dilute them.
- Incentive rewards (for example farming emissions on staked positions) are not counted; where we could size
  them they could not change a verdict.
- Venues not measured: Solana pools, and Ethereum's tokenized-stock pools (almost all younger than 60 days).
