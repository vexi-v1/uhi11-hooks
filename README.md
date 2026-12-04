# RangeCall

**A stock holder's sell range earns a call premium. A fixed share of the inventory is held out of the
pool for the buyer, so even after public swaps sweep the range and knock it out, the buyer can still
take that share physically at the strike until expiry. The swept part settles in cash. No oracle.**

RangeCall is a Uniswap v4 hook (`src/rangecall`). LPs deposit base tokens (for example NVDA) into a
hook-owned sell range above the price. The hook's curator opens the series. A Dutch auction then sells
one transferable right over it (ERC-6909, supply one). After the sale the range stays in the pool. It
keeps serving swaps and earning fees, and those swaps decide how much base is left to deliver. Before
expiry the holder can buy whatever base the range still holds at the strike `K1`. It also receives a
cash claim on the part swaps already bought. If a swap fills the whole range, the hook closes the
position inside that swap and sets aside the capped cash claim (the "latch"). A later price reversal
cannot undo that.

**The escrowed floor.** The curator's hook is deployed with a floor share, `floorBps`. Every deposit
also pulls `floorBps` of its range base, which the hook holds as PoolManager claims outside the pool.
Swaps never touch that share. A live exercise buys the range's remaining base plus the floor. After a
knock-out the holder can still buy the floor at `K1` until expiry, or take the cash claim and give the
floor up to the LPs. At `floorBps = 2500` the floor is 20% of the inventory. **Only the floor is firm,
and only until expiry.** The amount left in the live range depends on swaps and can fall to zero.

**Status: prototype. Not audited. Do not use with real funds.** MIT licensed.

## Theme fit: Active Management and Curation

UHI11's published theme is *Active Management and Curation* ([sponsors page](https://atrium.academy/sponsors)).
In RangeCall each hook has one curator. Within hard limits, the curator opens each series: strike and
width (480 to 960 ticks), reserve price (10 to 200 bp), auction schedule, term (at most 7 days) and
size cap. The floor share is fixed when the curator's hook is deployed. Many LPs can deposit into one
series. They share the premium, the fees and the outcome pro rata. The curator takes no fee and cannot
touch funds. Its track record (series opened, sold, exercised, knocked out, lapsed, premium and
result against a plain LP) can be rebuilt from the hook's events; the test suite does exactly that
(`_tally` in the fixture). How this maps to the judging criteria
is in [Design and evidence](docs/design-evidence.md#1-theme-fit-and-what-we-know-about-judging). That
document marks which judging facts are public, which come from Atrium's email, and which are our
inference.

## What is new

A single-sided range above the price is already an implicit covered call (Lambert 2021; Panoptic). Here
is how RangeCall differs from the closest prior work. The full table, with sources, is in
[Design and evidence](docs/design-evidence.md#2-what-is-new-against-prior-art).

| Prior work | What it already does | What RangeCall adds |
| --- | --- | --- |
| Panoptic V1/V2, Stryke CLAMM | Options over concentrated liquidity. Buying removes the liquidity from the pool. | The range keeps trading after the sale. |
| OpSwap (UHI6, Uniswap prize), Options Hook (UHI3), Lumis (UHI1, Brevis prize), Cally | Collateralised option tokens, a P2P options book, synthetic options from LP and borrowing, covered calls on any token | One auctioned right bound to one live v4 range. Delivery tracks what is left in it. |
| Call Hook (Robinhood Chain testnet, mock tAAPL pool), Hedgehood (Robinhood Chain mainnet) | Options on stock tokens, per their public pages and docs re-checked on 2026-12-04. Call Hook: an LP sells a transferable, expiring call on its own v4 position, which keeps trading, for a fixed premium; it is settled in USDG from the unwound position after expiry, with no oracle. Hedgehood: options priced by a desk or by market makers in a 4-second auction and settled at a 16:00 New York Chainlink price, in cash or, in its Earn Upfront physical series, by delivery at the strike within a day after expiry; also covered-call funds. | A Dutch-auction price over a live v4 range; physical delivery of the remaining stock at `K1` at any time before expiry; a latch that funds the cash claim inside the crossing swap; and, unlike Hedgehood, no oracle and no desk (Call Hook also uses no oracle) |
| RangeCover (UHI10), BackStop (UHI9 prize) | Escrowed cash cover and IL insurance for LPs | (Closest to our backup FloorRange.) RangeCall escrows base for the *buyer*. |

Parts of this exist. Call Hook already sells a transferable, expiring call over a v4 range that keeps
trading, at a fixed premium and cash-settled after expiry. Hedgehood's Earn Upfront already auctions
transferable, expiring, escrowed options among market makers, but not over a Uniswap range. Removing
crossed liquidity inside `afterSwap` follows Uniswap's LimitOrder example. What none of them does is
the combination: an auctioned right over a live v4 range, with delivery tracked against the remaining
inventory, a cap latch inside the crossing swap that funds the cash claim, and an escrowed floor that
survives the latch. Our directory scan was by keyword and was not exhaustive. Robinhood Chain products
were checked from their public pages and docs on 2026-12-04, not from contract source (OpStock's site
was offline and was read from a 2026-09-19 archive capture).

## Evidence

| Claim | Evidence |
| --- | --- |
| The floor behaves as specified in both token orders | 464 RangeCall tests in 60 suites; 713 tests in 97 suites for the whole repository (CI seed 1203). Floor invariants F1–F7 are checked after every call of a stateful fuzz (64 runs × 150 calls) at `floorBps` 2500 and 10,000 in both token orders, next to the existing `floorBps = 0` run. [SPEC §0](docs/rangecall/SPEC.md#0-revision-3-the-escrowed-floor) · [RESULT](docs/rangecall/RESULT.md#the-escrowed-floor) |
| Public swaps are unaffected | Permissions `0x2040` only (`beforeInitialize`, `afterSwap`), no return delta, static fee. A knock-out swap returns the same `BalanceDelta` as a twin hook with `floorBps = 0` (`test_F_knockOutSwap_sameDeltaAsAFloorZeroTwin`). |
| It fits | `RangeCallHook` runtime 23,576 B, 1,000 B under EIP-170 (optimizer runs 800, no via-IR). The production hook is deployed by CREATE2 in a test. |
| Floor after a real knock-out (Robinhood Chain fork, current hook) | Official PoolManager, real NVDA and USDG. Swaps replay the real 2026-11-23 price path (27 archive end-of-block marks) and knock out both hooks inside a trader's swap. Ten hours later the floor hook (`floorBps = 2500`) delivers 25.000000000033971108 NVDA at the strike, 3,456.569891 USDG, plus the 342.910202 USDG claim. Its `floorBps = 0` twin's `claim()` pays the same cash and 0 NVDA. SPCX (currency0) gives the same result. A selected knock-out day: the NVDA writer ends 982.092377 USDG behind a plain LP that kept the same floor shares. An independent re-derivation passed 132 of 132 checks. [research/stock-floor](research/stock-floor/README.md) · [Check](research/stock-floor/check/evidence/verify.json) |
| Floor on the highest-volume stock token, every day (Robinhood Chain fork, current hook) | Official PoolManager, real ANT and USDG. All 13 complete days of the ANT/USDG pool (2026-11-20 to 2026-12-02) under one rule written first: 8 lapse, 2 void, 1 live exercise, 2 knock-outs. On both knock-out days the floor hook delivers 25 ANT at the strike and the `floorBps = 0` twin pays cash only. Means per day: holder +56.59 USDG with the floor against +33.92 without; writer −46.11 against −23.44 versus a plain LP (ANT rose over the sample; 13 days is not a forecast). Independently re-derived. | [research/stock-floor-ant](research/stock-floor-ant/README.md) |
| Floor on ETH, every day for 90 days (Ethereum forks, current hook) | Official PoolManager on Ethereum, real USDC (currency0) and WETH (currency1), a 10 WETH lot. Every day from 2026-09-04 to 2026-12-02, none dropped, replaying all 593,542 real swaps in each day's term on the highest-volume USDC/WETH pool. 79 lapse, 5 knock-outs, 4 live exercises, 2 void. An executed confirmation of the curator model, not a blind test: outcome and holder result agree on 90 of 90 days. Token conservation is exact on every day and the lens quote equals execution on 11 of 11 exercises. The floor cost the holder 3.34 USDC a day on average (median 12.75), and a few days set that mean (−6.46 without the largest). Fee figures use a uniform copy of real liquidity and one bidder. Independently recomputed, with 20 days re-classified from archive data and 6 re-run. | [research/eth-floor-everyday](research/eth-floor-everyday/README.md) |
| Floor on BTC (Ethereum fork, current hook): negative on real data | Official PoolManager, real WBTC (8 decimals) and USDC. In 60 days the real path of the selected WBTC/USDC pool never passes the cap, so there is no real knock-out; the floor-after-knock-out case is shown only on a sweep labelled CONSTRUCTED. The real live exercise on the pre-registered day is below the strike and loses 1,255.23 USDC against the twin. Independently re-derived. | [research/floor-btc](research/floor-btc/README.md) |
| Floor on real stock tokens, every day for 30 days (Robinhood Chain forks, current hook) | Official PoolManager, real NVDA, SPCX and USDG. Every UTC day from 2026-11-04 to 2026-12-03 (60 token-days, none dropped), one fork per token and day, floor 25% next to a `floorBps = 0` twin, under one rule written first. NVDA: 21 lapse, 2 void, 6 live exercise, 1 knock-out. SPCX: 22 lapse, 1 void, 1 unsold, 5 live exercise, 1 knock-out. On a typical day the holder loses the premium (median −40.41 USDG for NVDA, −35.91 for SPCX, with the floor). The positive means (NVDA +34.36, SPCX +5.37) come almost entirely from one day, 2026-11-23 (95% and 185% of the mean). The floor's effect is a transfer between holder and writer: holder with minus without the floor averages +24.04 USDG for NVDA and −0.41 for SPCX. Independently re-classified from archive data on 60 of 60 days. | [research/stock-floor-everyday](research/stock-floor-everyday/README.md) |
| Floor on real stock tokens, every available day (Robinhood Chain forks, current hook) | Official PoolManager, real NVDA, SPCX, QQQ and USDG. Every earlier day the pools have (276 token-days before 2026-11-04, none dropped; one SPCX day had no liquidity to fork) added to the 60 days above: NVDA 135 days, SPCX 132, QQQ 68. An executed confirmation of the curator model, not a blind test: the forks agree with it on 333 of 333 days that ran. SPCX has 8 knock-outs on 8 dates and the floor delivered stock on 20 dates; holder with minus without the floor averages +8.30 USDG a day, but the largest three days carry 84.5% of that and the median is −7.51. NVDA still has one knock-out in 135 days (−0.26 a day; −5.25 without 2026-11-23). QQQ has none in 68 days (−36.98). The median holder result is negative for every token: the typical day is a lapse. Independently recomputed, with 27 days re-classified from archive data and 12 re-run. | [research/stock-floor-everyday-full](research/stock-floor-everyday-full/README.md) |
| Second, independently written driver (Robinhood Chain forks, current hook) | Written from the rule text and the contracts without reading the first driver, and replaying every real swap (436,942) in place of about 26 sampled prices a day. 15 token-days: all 8 SPCX knock-out dates, NVDA 2026-11-23 and 6 drawn by a seed fixed first. Outcome, knock-out claim, stock delivered and holder result match the committed evidence on 15 of 15 days. One difference: on the 9 knock-out days the sampled runs left out fees a plain LP earns after the knock-out, so the committed writer-versus-plain figures on those days favour the writer (by 0.2 to 166 bp under the same liquidity model; the sign flips on two SPCX days). Both drivers share the hook source, the rule text and a uniform copy of real liquidity. Independently re-run on 4 days. | [research/stock-floor-second-driver](research/stock-floor-second-driver/README.md) |
| Curator table: floor share and reserve per asset (model checked against the forks) | NVDA, SPCX, ANT, QQQ and ETH on real swap paths, floor share 0 to 100%. The model matches the committed fork runs on 98 of 98 amounts (largest gap 0.0425 bp) and 15 of 15 outcomes. The floor delivers stock on 13.6% of sold days for NVDA, 15.5% SPCX, 27.3% ANT, 4.1% QQQ, 8.0% ETH. Buyer plus writer is zero on every row. The per-asset break-even reserves are in-sample and rest on single days (one day is 55% of NVDA's floor value); the first-half reserve failed out of sample on NVDA, ANT and ETH. Independently re-derived. | [research/floor-curator](research/floor-curator/README.md) |
| Floor on a memecoin (Robinhood Chain fork, current hook) | Official PoolManager, real CASHCAT and WETH: the highest-volume eligible memecoin pool ($67.25M in 30 days; the one larger pool, MOW at $227.56M, trades against native ETH). 14 days under one rule: 6 void, 5 lapse, 3 knock-outs. On 2026-11-27 the floor delivers 55,000 CASHCAT at the strike after the knock-out and the twin pays cash only (holder +0.189522 WETH with the floor against +0.130384 without, after premiums; a difference of +0.059138 WETH). Voids dominate: the price enters the range before the bid on 6 days. The premium (26.2 bp of notional with the floor, 21.0 bp without) comes from the 20 bp reserve rule with one bidder; demand is not observed. Ethereum cross-check on PEPE: no knock-out. The verifier corrected one README statement and one pre-registration timestamp, and reproduced every computed result except two: it did not rescan the whole-chain 4663 ranking (111,847 traded pools), so "highest-volume eligible" rests on the builder's table, and it did not re-capture the inner revert reasons of the failing transactions. | [research/floor-meme](research/floor-meme/README.md) |
| The curator's record is on chain, derived from the hook's own storage (added 2026-12-04, after the hookathon window) | `RangeCallRecord` (3,996 B, a separate contract; the hook is unchanged at 23,576 B) adds up a hook's finished series: sold, unsold, exercised, knocked out, lapsed, premiums, claims, base sold at the strike and the LPs' result against a plain range. Nothing is reported to it: anyone calls `count`, it reads the series from the hook's slots, and a series counts once, only when its figures can no longer change (a knock-out waits until the floor is settled or expired). Ten tests, five cases in both token orders, check it against the record rebuilt from events, including two series on one hook. `completeUpTo` shows whether any earlier series was left out. It does not prove skill: a curator who is its own LP and bidder can manufacture counts and premiums, and the result against a plain range is an estimate at the closing spot price, which the closing swap's sender can move (one test shows the same series recording a lower figure after a farther overshoot, with the LPs' payout unchanged). An independent review found no code defect. [`src/rangecall/RangeCallRecord.sol`](src/rangecall/RangeCallRecord.sol) · `FOUNDRY_PROFILE=rangecall forge test --match-test test_R_` |
| A paused token strands nothing, but the clock keeps running | The four stock tokens share one upgradeable implementation with `pause()` and `adminBurn`, and USDG can be paused or frozen (read from the chain on 2026-12-04). Eight tests on the official PoolManager, four cases in both token orders: a paused stock token makes the floor exercise, the live exercise, `redeem` and every swap that buys the stock revert without changing state, and each works again after the pause. If the pause lasts past expiry the holder loses the floor after a knock-out (the cash claim still pays) and a live series lapses. The same check finds the four stock pools byte-for-byte equal to a Uniswap v3 pool on Ethereum apart from their address constants. A burn and a frozen USDG address are not tested. [research/stock-token-controls](research/stock-token-controls/README.md) |
| Real stock tokens on the current hook, floor 0 and 25% (Robinhood Chain fork) | The NVDA and SPCX Safe lifecycle below, ported to the current hook. At floor 0 every token amount equals the earlier run. At 25% the same Safe transaction takes 25 escrowed tokens at the strike in place of 25 spot tokens: the holder saves 317.93 USDG more on NVDA (235.82 SPCX) for 18.46 (16.49) more premium, and the writer is 273.79 (208.46) further behind a plain LP holding the floor. Same hindsight-chosen window. Independently re-derived. | [research/stock-fork-floorhook](research/stock-fork-floorhook/README.md) |
| Curator's reserve and a falling path (Robinhood Chain fork, current hook, floor 25%) | Real NVDA and SPCX, reserve 20 to 70 bp, each cell run twice. The reserve is the curator's per-series parameter and the auction is a falling-price auction: at 70 bp the NVDA premium (323.08 USDG) is about a rough option value, and a bid 600 s in paid 3.5 times the reserve while the later bid reverted. On the falling path the holder does not exercise and loses exactly the premium; the writer is ahead by exactly that premium. On the rising path, at the committed bid time, the writer is behind a plain LP at every reserve the hook allows (200 bp executed); an SPCX bid in the first 16 to 20 s at 123 bp or more could reach break-even. Both paths are the week's extreme windows, chosen by a rule written first. The verifier reproduced every number and corrected the README wording. | [research/stock-fork-reserve](research/stock-fork-reserve/README.md) |
| Real stock tokens, both token orders (Robinhood Chain fork, earlier hook without a floor) | Official PoolManager, real NVDA (currency1) and SPCX (currency0) against USDG. One Safe transaction takes 20.257560 NVDA from the range at the strike and buys the other 79.742440 NVDA on spot. That is 264.110991 USDG less than taking cash and buying all 100 on spot (SPCX: 295.572394 less). The writer ends 620.184294 USDG behind a plain LP (SPCX: 517.137829). The price window was chosen to show an exercise. [Stock fork](research/stock-fork/run.py) |
| Ethereum finalist receipt (earlier hook without a floor) | A Safe needs 0.75 WETH. It takes the range's last 0.683635 WETH and buys 0.066365 WETH on spot in one transaction. It saves 22.030079 USDC before gas against cash plus all-spot. The writer ends 19.777109 USDC behind a plain LP. Fresh runners reproduced it. [Receipts](research/rangecall-fork/SAFE.md) · [Presenter guide](docs/finalist-demo.md) |

The last two rows used hooks from before the floor (the stock fork's hook is 24,495 B, commit `c5a04ce`).
At `floorBps = 0` the current hook passes every earlier test with unchanged expected amounts; only gas
differs. The local demo, the Ethereum finalist fork and the holder tools' check were re-run on the
current hook at `floorBps = 0` before this commit, and every token amount matched the committed
receipts. Gas was lower on the successful paths (local demo: bid 275,390 → 230,273, exercise
471,408 → 377,733), but the demo's failed stale-fill transaction uses more (148,845 → 175,621). The
committed demo receipts, transaction hashes, signed bytes and hook address come from the pre-floor hook
(commit `327616b`); a fresh demo run at this commit gives the same token amounts with a different hook
address and different transaction hashes. The committed receipts, the hosted runs and their READMEs keep
the pre-floor gas and hook addresses.

## Honest limits

- **No added value without price impact.** In a replay that marks trades at the pool's own price, the
  buyer's gain equals the writer's loss on every term. On NVDA/USDG over 132 daily terms the writer
  averaged +9.38 bp against a plain LP and the buyer −9.38 bp against waiting (−9.57 bp against the better of waiting
  and buying early). They were never both ahead. On Ethereum WETH/USDC the buyer
  came out ahead on 7 of 53 dates and the writer on the other 46. The floor gives size certainty, not
  extra value. [Stock replay](research/stock-replay/results/02-summary.json) · [ETH holdout](research/rangecall-reserve/wallet-holdout/README.md)
- **The reserved-depth idea was tested and not supported.** We asked whether a buyer would pay to
  avoid price impact. Across four Robinhood Chain stock pools in 30 days, the 1,318 stock buys that
  moved the price by 20 bp or more paid $17.5k of impact in total. Within 60 s, 83% of those moves
  were reversed, almost all by other addresses. A size-aware replay reported some cells where both
  sides came out ahead. An independent check rejected them: the SPCX passes rested on terms dropped
  outside the pre-registration. The one remaining cell (NVDA at $250k) fails once the buyer splits the
  order or routes across venues. [Census](research/stock-depth/census/results/03-census.json) · [Check](research/stock-depth/verify-depth/results/v5-stats.json) · [Splitting and routing](research/stock-depth/replay/results/05-counter.json)
- **Pricing.** The floor earns no swap fees. Its upside after a knock-out has no cap, but the auction's
  start price is capped at `capQuote(base0 + escrow)`.
- **LPs wait.** After a knock-out with the floor still pending, every LP `redeem` reverts with
  `FloorPending` until expiry. That holds back the LP's base, quote and fees, not only the floor, for at
  most 7 days. The premium is not held back: `claimPremium` still pays the LP's share while the floor is
  pending.
- **Issuer pause.** The stock tokens and USDG can be paused by their issuers and the hook has no rule for
  it. A pause strands nothing, but the clock keeps running: a stock-token pause that lasts past expiry
  costs the holder the floor (the cash claim still pays).
  [Token controls](research/stock-token-controls/README.md)
- **Local only.** Every fork transaction ran on a local Anvil fork (chain 31337). Nothing has been
  deployed to a public network, and no real bidder has priced a right.

## Who it is for

- **A holder who already plans to sell higher.** In the NVDA/USDG v3 pool on Robinhood Chain, about
  360 owners hold $1.19M of all-NVDA ranges above the price. Those ranges earn no fees until the
  price reaches them. Most sit far away or are wider than the hook allows: only 51 positions (about
  $41k, 43 owners) have a width RangeCall accepts (480 to 960 ticks) with the near bound at least 50
  ticks above the price, and only 2 of those (about $2.7k) are within 3% of the price. (The census's
  looser rule, width at least 490 ticks with no upper limit, counts $1.11M.) Moving into RangeCall would
  also mean migrating from v3 to v4 and re-cutting the range.
  [Supply census](research/stock-replay/results/03-supply.json) · [Check](research/stock-replay/check/supply-check.json) · [Positions](research/stock-replay/results/03-stranded-NVDA.csv)
- **A solver or desk** that wants an option on future routing. It can buy a known minimum quantity at a
  known price, and that floor stays available even if the price runs through the range.

## Rerun

Requires [Foundry](https://book.getfoundry.sh/) 1.3.5 and Python 3.10+.

```sh
git submodule update --init --recursive
FOUNDRY_PROFILE=rangecall forge test                       # 464 tests
FOUNDRY_PROFILE=rangecall forge test --match-contract 'RangeCallFloor|RangeCallInvariantsFloor' -vv
forge test --offline --fuzz-seed 1203                      # whole repository, 713 tests
FOUNDRY_PROFILE=rangecall forge build --sizes 2>&1 | grep -E '\| RangeCall(Hook|ExerciseLens) '
```

`forge build --sizes` exits 1 because the test-only harness is larger than EIP-170. The hook itself is
not.

The Ethereum finalist replay needs no archive endpoint. It restores a saved fork state and mines the
holder's Safe transaction ([details](research/rangecall-fork/offline/README.md)):

```sh
python3 research/rangecall-fork/offline/replay.py inventory --evidence reviewer-inventory.json
```

The Robinhood Chain fork runs need an archive RPC for chain 4663. The floor fork reads it from the
environment variable `CHAINSTACK_RPC_4663` and never prints or writes it. Do not put the endpoint in
a file in this repository. About 40 s per run with a warm cache, about 2.5 min without one:

```sh
export CHAINSTACK_RPC_4663=<archive endpoint for chain 4663>
python3 research/stock-floor/run.py --out research/stock-floor/evidence/run3
python3 research/stock-floor/compare.py research/stock-floor/evidence/run1 \
  research/stock-floor/evidence/run3 research/stock-floor/evidence/repeatability-run3.json
```

`compare.py` exits 0 when only local Anvil block hashes differ.

`research/stock-fork/run.py` (the earlier stock fork) still deploys the nine-argument constructor
and reads the env file named by `UHI_4663_RPC_ENV`. Run it from a checkout of commit `c5a04ce`:
`UHI_4663_RPC_ENV=<env file> python3 research/stock-fork/run.py --out research/stock-fork/evidence/run3`.

## FloorRange (backup)

FloorRange (`src/floorrange`) is our second hook and the backup entry. An LP pays for a fully funded
price floor under its own position with a share of the swap fees it earns. On exercise it delivers its
actual base into the underwriter's escrowed quote. Across eight modelled weekly positions, the
underwriter earned 1.54–1.60 USDC more per week than an ordinary funded buy range. The protected LP
averaged 13.23–13.37 USDC less than ordinary liquidity. Its closest prior art is BackStop (UHI9) and
RangeCover (UHI10). [FloorRange result](docs/floorrange/RESULT.md) · [Comparison](docs/design-evidence.md#7-floorrange-the-backup)

| Hook | Tests | Permissions | Runtime size |
| --- | ---: | --- | ---: |
| RangeCall | 464 | `beforeInitialize`, `afterSwap` (0x2040) | 23,576 B |
| FloorRange | 240 | `beforeInitialize`, `afterSwap` (0x2040) | 23,469 B |

Both hooks run against the real `PoolManager` in both token orders, with a static fee, no
return-delta permission, no owner and no price oracle.

## Layout

```
src/common/BaseHook.sol     minimal hook base (callback guard, permission check)
src/<hook>/                 the hook, its interface and lens
test/common/HookTest.sol    fixture: real PoolManager, official test routers, two mock tokens
test/<hook>/                tests for the hook
docs/<hook>/                specification (SPEC.md), results (RESULT.md), build notes
research/                   fork runs and replays; each folder states what is real and what is local
```

## Partner integrations

None. The fork demos use the public Safe 1.4.1 contracts, Permit2, the Uniswap Universal Router and
V4Quoter on Ethereum and on Robinhood Chain (chain 4663), and the official Robinhood stock tokens and
USDG on a local fork of chain 4663. [Ethereum contracts and calls](research/rangecall-fork/SAFE.md).

## License

MIT. See [LICENSE](LICENSE).
