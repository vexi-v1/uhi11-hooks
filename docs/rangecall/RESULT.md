# RangeCall — result

RangeCall is a Uniswap v4 hook prototype. LPs place base tokens in a hook-owned sell range above the pool
price; the hook auctions one transferable purchase right (an ERC-6909 token of supply one) over that range.
Exercise closes the LP position. A qualifying swap reaching the cap while the right is live also closes
it and funds a cash claim. At expiry an unexercised live right lapses. Anyone can then call `close` to
withdraw the remaining position for its LPs. Revision 3 adds an escrowed floor: a fixed share of the
inventory is held outside the pool, and the holder can buy it at the strike even after a knock-out,
until expiry ([below](#the-escrowed-floor)). Revision 4 moves the floor out of the range at the sale
instead of pulling it with every deposit. Specification: `SPEC.md` (revision 4; section 0 is the
floor); build notes and deviations of revision 2: `PROGRESS.md`.

With the floor (revision 4) the RangeCall profile passes 462 tests in 60 suites with
`FOUNDRY_PROFILE=rangecall forge test`, and the whole repository passes 711
(`forge test --offline --fuzz-seed 1203`). Revision 2 passed 338 tests in 48 suites. Add `-vv` for the
scenario table, gas logs and U9 measurement. Not audited. No real funds.

The independent check below was run on the revision 2 build. Its counts are kept as a record.

Independent check (2026-11-18, forge 1.3.5, v4-core `59d3ecf5`, v4-periphery `c6e4754d`, forge-std
`v1.17.0`): `FOUNDRY_PROFILE=rangecall forge clean`, `forge build` and `forge test -vv` were re-run from
scratch. The build compiles 113 files with solc 0.8.26 with no compiler warning; forge's linter prints 5
`erc20-unchecked-transfer` warnings (all in test files, on mock tokens) and 34 style notes. The test run
reports 275 passed, 0 failed, 0 skipped in 37 suites. Every number in the scenario table and the gas table
below was compared with that run's output.

## Preparing an exercise from a wallet

The [exercise lens](../../src/rangecall/RangeCallExerciseLens.sol) prices the base amount a holder
wants to buy and prepares a transaction to the existing hook. For example, a holder asking to buy
120 raw base units with 25 bp of tolerance can make this read:

```solidity
(RangeCallExerciseLens.ExerciseQuote memory q, bytes memory callData) =
    lens.prepareExercise(hook, id, 120, 25, "");
```

The wallet reads `baseBought` (capped at the remaining base), `strikePaid` (the gross price),
`claimAmount`, and the net quote tokens it pays (`quoteDue`) or receives (`quoteReceived`).
Partial purchases use the hook's double-ceiling strike formula in the correct token order. The
holder can approve the hook to spend the needed quote tokens and send `callData` directly to
the hook. A contract holder can supply its own callback bytes. Only the holder can execute.

With 25 bp of tolerance, the encoded minimum cash claim is rounded up from 99.75% of the quote,
and the maximum gross strike is rounded down from 100.25%. The returned net amounts describe
the current block; a later swap can change the net payment within those gross limits. A tolerance
of zero keeps the exact claim floor and strike ceiling. When the number of base units matters,
`prepareExerciseWithMinBase(hook, id, 120, 100, 25, "")` prepares an exercise for up to 120 raw base
units and requires delivery of at least 100. A subsequent swap that leaves only 99 causes the call
to revert before transfer or callback, and the holder keeps the right. The ordinary five-argument
exercise allows a smaller fill. A knock-out or expiry ends the exercise window. Like the hook, the
lens rejects a cash-only exercise with zero claim.

The local [exercise lens tests](../../test/rangecall/RangeCallExerciseLens.t.sol) send the returned
bytes as the holder and check the token balance changes for cash-only, one-wei, partial and full
purchases in both token orders. They also check a stale quote, expiry, knock-out and callback
encoding, the original five-argument calldata, a stale base minimum, and settlement at the exact
minimum. With a floor, the lens also quotes the exercise of a knocked-out right for the pending
floor (`RangeCallExerciseLensFloor*`). The lens now also serves `receipt(hook, id)`, decoded from the
hook's `seriesSlots`. The lens has 5,226 bytes of runtime code and the hook 23,493 bytes.

## What the prototype proves

Every statement below is a passing test against the real v4 PoolManager (v4-core `59d3ecf5`), in both token
orders (base = `currency0` and base = `currency1`).

- **The hook needs no custom swap accounting.** Permissions are `beforeInitialize` and `afterSwap` only, with
  a static fee. A swap that triggers the latch returns the same `BalanceDelta` as the same swap with the
  latch disarmed and as a twin pool without a hook (I5), and the hook's PoolManager delta is zero right after
  a third party's latching swap (I4, read by a probe router inside its own unlock).
- **The knock-out is exact and complete.** The latch runs inside the swap that reaches the cap tick (exact
  input, exact output, stopping exactly on the tick, two series in one swap, fees pending), mints exactly
  what the removal returned, and sets aside `min(capQuote(base0), max(0, y - notionalQuote))` (I6, I7). Under
  fuzzed swap sequences with two live series, no swap reverts because of the hook and no series is left
  `Live` beyond its cap. With too little gas for the latch the swap reverts as a whole (I22). Both watch
  entries are exercised in one swap in every combination (a latch in either entry while the other is live,
  a latch and an `Entered` flag in one swap, a freed entry reused while the other is live), and a lost entry
  makes the call revert instead of touching the other entry. The latch is also exact for the wide series
  (950 ticks, W1), for a lot exactly at `MIN_LOT_QUOTE_FLOOR`, and with a 6-decimal quote token (N1).
- **Exercise pays the closed-form amounts.** Cash-only, partial and full purchases at several prices inside
  the range (+210 … +680 ticks), below the strike, and at the guards' boundaries, each equal to the formulas
  of §6.2-6.4 recomputed independently from v4-core, with exact conservation
  (`y + feeQuote + strikePaid == claimFunded + lpQuote`, `x + feeBase == baseBought + lpBase`) and exact
  holder balance changes (`+baseBought` base, `claim - strikePaid` quote) (I8, I9, I10). The cash claim also
  matches the real-number formula `L (s - sqrt K1)^2 / s` within `2u + 4` wei.
- **No working capital is needed.** A holder contract that starts with zero balance of both tokens buys the
  whole remaining range at K1, receives the base inside `onExercise` before paying, sells it (to an outside
  venue, or into this very pool through the unlocked PoolManager) and pays the strike from the proceeds,
  keeping the profit. Inside the callback the hook's quote delta is `-owed` before and after the nested swap,
  even when that swap latches a second live series (I4, I6, I19). A callback that does not pay reverts the
  whole exercise and leaves everything unchanged.
- **Re-entry fails.** From inside `onExercise`, every state-changing hook function reverts with
  `Reentrancy` and a nested `unlock` with the PoolManager's `AlreadyUnlocked`.
- **The LPs' result is exactly the design.** After a partial purchase with fees in both currencies, each LP
  receives exactly `floor((strikeQuote(sold) + strikeQuote(baseBought) + feeQuote) * s / L)` quote — K1 per
  token delivered to swappers and to the holder, plus its fee share — and
  `floor((x - baseBought + feeBase) * s / L)` base — its unsold tokens plus base fees — plus
  `floor(premium * s / L)`. Each LP is paid once, in any order of `claimPremium` and `redeem` (I17); the
  per-series ledgers equal a ghost ledger after every step and cover what is owed within rounding dust
  (I24); write-once fields never change (I25); donations of claims or tokens change no payout (I3). The
  same checks hold after every call of a stateful run (V1: open, deposit, withdraw, warp, bid, swaps both
  ways, five kinds of exercise including one whose callback swap latches the other series, claim, close,
  redeem, premium claims, donations), with each series' ledger equal to a ghost ledger kept per series.
  The later actions are reached far less often than the early ones (counts under "What it does not
  prove"); V2 drives each of them at least once.
- **Hard lapse and pay-once.** At `expiry - 1` exercise works; at `expiry` it reverts (also with a callback,
  which never runs), the latch does not fire, the right cannot move, and `close` gives the whole position to
  the LPs (I12). A knock-out claim is paid any time later, also after every LP redeemed (I13). A right pays
  once and then does not exist (I11, I21).
- **Push neutrality and the push-proof call.** With the series as the only liquidity in its range, pushing
  the price up before exercising gains at most `2u + 4` quote wei over exercising at once, for pushes fuzzed
  from 1 wei; pushing it down by selling base into the range yields no more base and at most K1 per token
  sold, plus `2u + 4` (I20). A quote-copied `minClaim` or `maxStrike` fails after a one-tick trade, while
  `exercise(id, max, 0, notionalQuote, data)` succeeds after any fuzzed stranger's swap that leaves the cap
  uncrossed and buys exactly the new `x` (I26).
- **`quote` reports only what can be had.** Amounts only while a bid or an exercise can succeed (`Open`,
  `Auction`, `Live`), a price only in `Auction`; zeros for a lapsed or void series.
- **Receipts are exact.** The receipt is read through the lens. At `floorBps = 0`, against a shadow
  position with the same ticks and liquidity removed at the same state, `lpBase == shadowBase -
  baseBought` and `lpQuote == shadowQuote - claimFunded + strikePaid` for every outcome. The curator
  record is no longer stored. The tests rebuild it from events (`_tally`) and check it against the sum
  of the receipts, with a floor exercise after a knock-out counted once (I18).
- **The production contract fits.** `RangeCallHook` is 23,493 bytes of runtime code (1,083 below
  EIP-170) and is deployed with a real CREATE2 at a mined 0x2040 address in a test that runs a short
  life on it.

## The escrowed floor

Revisions 3 and 4, `SPEC.md` section 0. Every statement is a passing test in both token orders on the
revision 4 hook. The fork figures in this section were measured on revision 3 hooks, which took the
floor at each deposit, and have not been re-run; after the sale a revision 4 series holds the same
range and the same escrow as a revision 3 series with the same floor (`SPEC.md` section 0.7).

- **The floor leaves the range at the sale.** Deposits and withdrawals move the range amount only and
  escrow nothing. In one unlock the winning bid removes exactly
  `floor(liquidity × floorBps / (10,000 + floorBps))` of the position, and then pays the premium; the
  base the removal returns becomes the escrow without leaving the PoolManager
  (`test_F_sale_movesTheFloorOutOfTheRange`). A bid whose premium is not paid, or whose removal
  returns quote or fees, reverts as a whole and takes no premium
  (`test_F_sale_unpaidPremium_leavesTheFloorInTheRange`,
  `test_F_sale_removalThatIsNotAllBase_revertsWhole`, `test_F_sale_feesOnThePosition_revertsWhole`).
  `maxBase` caps the whole deposit (`test_F_maxBase_capsTheWholeDeposit`), and `quote` gives the price
  a bid in the same block pays (`test_F_quote_auctionPriceAndAmounts_matchTheSale`). An unsold series returns every token from the
  range (`test_F_unsold_everyTokenComesBackFromTheRange`).

- **`floorBps = 0` is revision 2.** Every earlier test passes at `floorBps = 0` with unchanged
  expected amounts; only gas changed. With the floor set, a knock-out swap returns the same
  `BalanceDelta` as the same swap on a `floorBps = 0` twin
  (`test_F_knockOutSwap_sameDeltaAsAFloorZeroTwin`). A swap that reaches a cap never reverts because of
  the hook, also at `floorBps = 10,000` with a minimum lot and the widest range.
- **The floor survives a knock-out.** After a third party's swap latches the series, the holder's
  `exerciseWithMinBase` with `minBase = escrowAtSale` delivers exactly the escrow at
  `strikeQuote(escrow)`, plus the funded claim, at any time before expiry (F4). At `expiry` the same
  call reverts and the first `redeem` releases the floor to the LPs; the claim still pays (F5, I12,
  I13).
- **The floor is conserved.** After every call of the stateful run, the hook's base claims equal the
  escrow plus the unpaid base of every series, and each escrow equals a ghost ledger (F1). For every
  closed series `x + feeBase + escrowAtSale == baseBought + lpBase + escrow` (F2, I9). The closure
  fields of a knocked-out series change exactly once, when the escrow settles (I25). Deposits and
  withdrawals move exact range amounts, no escrow exists before a sale or after the last LP leaves, and
  a sold series holds exactly the floor liquidity its sale removed (F6, F7, F8). This
  runs in four stateful configurations (`floorBps` 2500 and 10,000, both token orders), and a
  deterministic walk takes every settlement path (`test_V3_floorWalk_everySettlementPath`).
- **On a fork with real stock tokens.** On a local fork of Robinhood Chain (4663) with the official
  PoolManager, a real sampled 2026-11-23 price path knocks out a `floorBps = 2500` hook and its
  `floorBps = 0` twin. Afterwards the floor hook delivers 25.000000000033971108 NVDA at the strike and
  the twin's `claim()` delivers 0 NVDA, with the same cash claim; SPCX (currency0) gives the same
  result. [research/stock-floor](../../research/stock-floor/README.md)
- **What the floor costs.** It earns no swap fees. After a knock-out every LP waits until expiry while
  the floor is pending. The receipt's `lpVsPlain` values a floor bought after a knock-out at the
  knock-out price. See known limits 12 to 17.

## What it does not prove

- **Nothing about returns.** The scenario table compares mechanics on scripted paths; it is not a
  forecast, a backtest or a measure of curator skill. The receipt is marked at a pool price a trader can
  move.
- **The stateful run is bounded and thin on the later stages.** V1 runs 64 sequences of 150 calls per
  token order, with inputs shaped so that series are sold and exercised (PROGRESS deviation 17); it is a
  search, not a proof. Forge reports `reverts: 0` because the handler skips an action whose preconditions
  do not hold and turns any revert of an attempted action into a failed invariant; most of the 9,600 calls
  per order are such skips. V1 itself asserts no minimum number of successful actions (only V2, the
  deterministic walk, asserts that every action succeeds at least once). Counted once with a temporary
  `afterInvariant` hook in a scratch copy (base = `currency0`, not part of the repository): over the 64
  sequences, 403 series opened, 327 deposits, 73 sales (in 44 of 64 sequences), 50 exercises (1 cash-only,
  11 partial, 16 full purchase, 12 with a nested swap, 10 selling into the pool), 3 nested latches, 7
  knock-out claims, 228 closures, 63 redemptions, 38 premium claims.
- **Most tests run a test subclass.** Nearly every suite deploys `RangeCallHookHarness`, which inherits the
  hook and adds white-box functions without overriding any; it is above EIP-170 and is placed with
  `deployCodeTo`. The production `RangeCallHook` bytecode itself runs in the constructor test (A3) and in
  `test_I1_productionHook_create2UnderEip170_shortLife` (open, deposit, bid, exercise, redeem). The latch
  tests of `RangeCallLatch.t.sol` arm a series with `harnessGoLive` instead of a sale (no premium), which
  also reaches states a public call cannot (a "live" series with zero or dust liquidity); the latch after
  a real sale is covered by the scenario, decimals, wide, expiry, exercise and V2 tests.
- **Not tested:** `PaymentMismatch` (needs a fee-on-transfer token, out of scope), `UnexpectedDelta` in
  `withdraw`, and the defensive sign checks on removal amounts. At the sale, the fee check and the
  exact-base check are not tested separately: every state a test reaches with fees on the position also
  returns quote, so the no-quote check fires first, and v4's rounding always returns exactly
  `baseOf(floorLiquidity)`.
- **The size margin is 1,083 bytes.** Revision 3 made room by moving the receipt and the curator record
  out of the hook. A larger addition will still need the size measures of deviation 4 or a split.
- **Routing cost.** A trader crossing a cap still pays for closing the position. See the paired measurements under Gas.
- The [signed Anvil demo](../../demo/rangecall/README.md) mines a CREATE2 address and exercises the deployed hook through a wallet. Routing by a public interface and live network deployment remain unverified.

## Known limits (SPEC §1.4, in plain words)

1. Whoever orders transactions can move the pool price just before an exercise. A cash-only exercise then
   pays less or reverts on `minClaim`; a partial purchase loses the claim on the part it does not buy; an
   exercise whose `minClaim` or `maxStrike` was copied from `quote()` reverts after a tiny trade; selling the
   base into this pool inside the callback takes the pushed price. Only the full purchase
   `exercise(id, type(uint128).max, 0, notionalQuote, data)`, paid from the holder's own funds or a sale
   outside this pool, is immune; near expiry a holder should use it.
2. A defect in the latch would make every swap that reaches a live cap tick revert until that series
   expires.
3. The 50-tick bid distance is checked only at the moment of the bid. A bidder can dip the pool below the
   distance, bid and restore the price in one transaction, at the cost of two swap fees. Measured (U9, both
   orders, background option A: one wide position with 20 times the series' liquidity, fee 0.05 %): with
   the price 30 ticks short of the strike, the dip to 50 ticks sells 828.4 base tokens; selling them and
   buying them back costs 0.842 quote tokens, against a reserve-time premium of 2.042 on a notional of
   1,020.2 (the cost is 41 % of the premium). The cost grows with the pool's depth and the distance to
   cover.
4. Anyone can void an auction by trading into the range; the LPs then hold an ordinary range order and can
   leave at once.
5. A right that is neither exercised nor knocked out pays nothing, even if it is in the money at expiry
   (scenario row 3).
6. Receipts are marked at the pool price at closure, which a trader can move.
7. The stale-auction check only sees trading in this pool. If other markets have moved and this pool lags,
   a trader can bid at the decayed price, move this pool into the range and exercise in one transaction.
   Measured (U10, both orders): premium 2.042 on a notional of 1,020.2 quote tokens; the LPs' receipt is
   −14.309 quote tokens.
8. Room under `maxBase` can be held at no cost by depositing and withdrawing just before the cut-off
   (S5 runs it: the squatter fills the room, withdraws one second before the cut-off, and the other LP's
   deposit made inside the cut-off window is the lot that is sold).
9. `redeem` pays both tokens and the premium in one call; a token that refuses a transfer to an LP blocks
   that LP's `redeem` (`claimPremium` still works).
10. Tokens or PoolManager claims sent to the hook cannot be recovered.
11. Not audited. No real funds.

Added by the floor (SPEC §0.5):

12. The floor earns no swap fees. After a knock-out its value to the holder grows with the price, but the
    auction's start price is capped at `capQuote(base0 + escrow)`.
13. After a knock-out with the floor pending, every LP waits until expiry for its base, quote and fees, not
    only the floor (`claimPremium` still pays the premium share). A holder who sits on the right keeps LP funds in the hook for up to the full term.
14. `lpVsPlain` with a floor is an estimate marked at the knock-out price, not a ledger value.
15. The floor is rounded up per deposit and down per withdrawal; an LP that withdraws in many pieces can
    lose a few wei to the remaining LPs.
16. At `floorBps = 0` a live exercise still reads and clears the escrow slot, which costs some gas.
17. Receipt tools need `seriesSlots`, which hooks deployed under revision 2 do not have.

## Scenario table (Z1)

Output of `test_I18_I9_scenarioTable` (`RangeCallScenario.t.sol`), base = `currency0`. The run with
base = `currency1` prints the same numbers to the last printed digit. Default series: strike +200 ticks
(K1 ≈ 1.0202 quote per base), cap +690 (K2/K1 = 1.0502), 1,000 base tokens from one LP, reserve 20 bp, bid
at half time of a one-hour auction, seven-day term, background liquidity option A. Amounts in quote tokens
with six decimals; base valued at the final pool price of the path. "Holder net" = quote received + base
bought valued at the closing price − strike − premium.

| row | path | status | premium | LP with right | plain, same close | plain, to expiry | LP minus plain | receipt | holder net | fees |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | never reaches K1: +150, -500, expiry | Expired | 5.101001 | 956.332804 | 951.231802 | 951.231802 | 5.101001 | 5.101001 | -5.101001 | 0.000000 |
| 2 | ends inside: +400; full purchase 30 min before expiry | Exercised | 5.101001 | 1025.513249 | 1036.763137 | 1036.763137 | -11.249887 | -11.249887 | 11.249887 | 0.211928 |
| 3 | ends inside: +400; lapses in the money | Expired | 5.101001 | 1041.864138 | 1036.763137 | 1036.763137 | 5.101001 | 5.101001 | -5.101001 | 0.211928 |
| 4 | reaches K2: +700; knocked out, claims | KnockedOut | 5.101001 | 1025.824334 | 1046.025663 | 1046.025663 | -20.201329 | -20.201329 | 20.201329 | 0.523012 |
| 5 | enters and falls back: +550, -100, expiry | Expired | 5.101001 | 995.878603 | 990.777601 | 990.777601 | 5.101001 | 5.101001 | -5.101001 | 0.727273 |
| 6 | as row 5; cash-only at +550 (minClaim = claimNow) | Exercised | 5.101001 | 1017.134547 | 1024.942582 | 990.777601 | -7.808034 | -7.808034 | 7.808034 | 0.372270 |
| 7 | reaches K2 then crashes: +700, -2000; claims after expiry | KnockedOut | 5.101001 | 1025.824334 | 1046.025663 | 819.671526 | -20.201329 | -20.201329 | 20.201329 | 0.523012 |
| 8 | wide series (cap +1150): +1160; knocked out, claims | KnockedOut | 5.101001 | 1025.836502 | 1070.361830 | 1070.361830 | -44.525327 | -44.525327 | 44.525327 | 0.535180 |

Asserted for every row: the final status; the premium equals the §6.6 price at the bid time; the two amount
identities of I18 against the shadow position; `holder net == -lpVsPlain` from the holder's actual balance
changes; `LP minus plain == receipt` (exactly for rows without a purchase, within 2 wei for row 2); rows 2,
4, 6, 7 and 8 negative, rows 1, 3 and 5 exactly `+premium`.

Reading it: the LPs keep the premium when the right lapses (rows 1, 3, 5), and give up the claim (and, for
a purchase, the gain above K1 on the tokens bought) when the right pays (rows 2, 4, 6, 7, 8). Row 3 shows
known limit 5 (an in-the-money right that is not exercised pays nothing). Row 7 shows that a knock-out
locks the claim: the plain range left to expiry would have bought the base back during the crash
("plain, to expiry" 819.7), while the series had already been closed at the cap. Row 8 shows the wider
range's larger cap.

## Gas

Every measurement in this section was taken on revision 2 builds, before the floor, and has not been
re-measured on revision 3. Revision 3 removed the curator record writes and added escrow reads and
writes to deposit, withdrawal, auction and exercise, so these figures are not current. The fork run in
`research/stock-floor` records revision 3 gas on Anvil: 358,210 for a knock-out swap through the hook
(233,370 without it) and 280,473 for a Safe transaction that takes the floor after a knock-out.

### Settlement gas with the packed base ledger

Each series initializes the fixed LP base pot and the remaining unpaid base balance at its only closure.
Both values fit in a single word. The signed contract comparison used the same Foundry build settings and
pool state as `b046f0f`. The current [buyer demo and receipts](../../demo/rangecall/README.md) reproduce
the 100 BASE physical and cash-only exercises, spot alternative, bid and two LP withdrawals. The saved
quote amounts, wallet deltas and full-width closure receipts agree before and after the change.

| Anvil transaction, BASE is currency0 | Separate base slots | Packed base slots | Change |
| --- | ---: | ---: | ---: |
| Bid | 275,390 | 275,390 | 0 |
| Guarded exercise buying 100 BASE | 493,530 | 471,408 | −22,122 |
| Cash-only exercise from the same state | 373,074 | 350,952 | −22,122 |
| Final redemption by the sole writer | 108,749 | 111,799 | +3,050 |
| Ordinary swap toward the cap, ending inside the range | 182,857 | 182,857 | 0 |
| Ordinary reverse swap inside the range | 142,969 | 142,969 | 0 |
| Cap crossing, with quote fees only | 361,520 | 359,271 | −2,249 |
| Cap crossing, with fees in both tokens | 448,938 | 426,789 | −22,149 |

The cap transactions start at the demo's pre-exercise state with `sqrtPriceX96 = floor(1.02 × 2^96)`.
Both buy BASE up to `floor(1.06 × 2^96)`, crossing the +690 upper tick. The two-fee case first sells
BASE down to `floor(1.015 × 2^96)`; the reverse trade leaves the LP with earned BASE fees even after its
principal is fully sold. The isolated measurements use the same signers, official v4 router, pool fee,
liquidity and input budget as the demo. The signed final redemption costs more because the word still
contains the immutable receipt amount after the unpaid balance falls to zero.

At 3,000 QUOTE per native token, the buyer's lifecycle break-even against the same exact-output spot trade
moves from 0.440497 to 0.456506 gwei. At 1 gwei, spot remains cheaper by 0.992482 QUOTE on this path.
The runtime grows by 79 bytes. The new large-fee test distributes assets through the real v4 donation
router and compares both LP redemptions to an independent position and wallet transfers. It exercises
balances above `2^120` in both token orders. The I24 stateful ghost ledger continues to run independently.

### Earlier build measurements

On December 3, the same isolated exact-input swap away from the strike and cap with one pending and one sold
series consumed **163,899** gas with base as currency0 and **157,150** with base as currency1. At commit
`50c3967` the same fixture and call consumed **167,270** and **160,545**, respectively. These are router
call measurements in a local EVM. Both exact-input and exact-output swaps in that direction now perform
zero hook-storage reads or writes. A subsequent price reversal still enters the unsold range and knocks
out the sold one. Reproduce with
`FOUNDRY_PROFILE=rangecall forge test --isolate --match-test test_swapsAwayFromBothTriggers_skipWatchStorage -vv`.

Sharing the PoolManager unlock path and the currency-order conversion reduced the runtime from 24,509 to
24,329 bytes relative to commit `03815cc` with the same compiler settings. In the two currency orders,
the exercise calls in the gas fixture cost 56 or 75 more gas and the latch cost 16 or 35 more gas. Redeeming
cost 64 more gas. The exact-input swap measured above was unchanged in both orders.

A trader whose swap reaches the cap pays to close the LP position. The preceding optimization at
`b046f0f` packed the two accrued fee amounts into one storage slot. Each comes from a single signed 128-bit
component of the PoolManager fee delta. Public receipts still return full-width integers. Public amounts and the accumulated strike payments retain their original widths.

| Isolated router call | Before (base0 / base1) | After (base0 / base1) | Gas saved per call |
| --- | ---: | ---: | ---: |
| Cross the cap after earning both fee currencies | 530,484 / 531,167 | 508,449 / 509,132 | 22,035 |
| Direct cap crossing, one fee currency | 433,766 / 440,575 | 431,631 / 438,440 | 2,135 |
| Swap away from the thresholds | 163,899 / 157,150 | 163,899 / 157,150 | 0 |

The before build was `103fc92`, with the same gas logging added to the conservation test on both builds.
The two-fee path moves to ticks 450, 300 and 800. It checks both fees against a second position in a plain
pool, plus exact ERC-6909 claims in both currencies. The change met the 10,000-gas target on that path
and added 87 runtime bytes. On the direct crossing, the trader still spends 173,570 / 174,051 more gas
than in the plain pool. Gas savings change the cost of routing through this pool. They do not determine
which route will win an executable quote.

```sh
FOUNDRY_PROFILE=rangecall forge test --offline --isolate --match-path test/rangecall/RangeCallLatch.t.sol --match-test 'test_(I7_I9_latch_exactConservation_withFeesInBothCurrencies|gas_crossingSwap_withLatch_vsNoHook)' -vv
```

The following lifecycle and crossing costs were recorded for the original November 18 build.

Logged by the tests (`-vv`); measured inside the test, indicative only.

| Operation | base = currency0 | base = currency1 |
| --- | --- | --- |
| `exercise` cash-only at +400 | 354,573 | 354,712 |
| `exercise` full purchase, paid from the balance | 401,000 | 401,125 |
| `exercise` full purchase through `onExercise` selling into the pool (includes the nested swap) | 700,455 | 700,059 |
| `redeem` after the exercise (premium included) | 51,359 | 51,369 |
| crossing swap with the latch (tick 0 → 800, pool warmed) | 410,842 | 415,632 |
| same swap, latch disarmed | 174,317 | 178,645 |
| same swap, twin pool without a hook | 167,929 | 172,257 |
| one swap crossing two cap ticks (two latches) | 620,536 | 628,141 |
| same swap, twin pool without a hook | 179,952 | 186,633 |
| crossing swap, cold, without / with the latch (`test_I22_tooLittleGasForTheLatch_revertsAsAWhole`) | 220,296 / 462,700 | 226,888 / 469,754 |

Contract size of that build: `RangeCallHook` runtime 24,495 B, creation bytecode 26,184 B, nine
constructor arguments.

Contract size of revision 4 (`FOUNDRY_PROFILE=rangecall forge build --sizes --skip "test/**"`):
`RangeCallHook` runtime 23,493 B, compiled creation bytecode 25,288 B, runtime margin 1,083 B. The
CREATE2 deployment appends ten 32-byte constructor arguments, bringing the actual initcode to
25,608 B. `RangeCallExerciseLens` runtime 5,226 B. Revision 3 was 23,576 B and 5,179 B.

## Tests by invariant

Every invariant has at least one test named after it (both token orders unless the suite is the math suite).
Many other tests also assert I3 through `_assertCustody` and I8-I10 through `_assertExercised`. I4 is
asserted only where the delta can be read inside an unlock: the probe router and the mock buyer's reads
inside `onExercise` (fix round 1 removed a check after the entry point returned, which could never fail).

| Invariant | Tests |
| --- | --- |
| I1 | `RangeCallLifecycle.test_I1_productionHook_create2UnderEip170_shortLife`, `RangeCallSeries.test_I1_permissions_andPoolCreatedByConstructor` |
| I2 | `RangeCallSeries.test_I2_otherPools_cannotUseTheHook` |
| I3 | `RangeCallReceipt.test_I3_donationsChangeNoPayout`, `RangeCallReceipt.test_I3_donationsChangeNoKnockOutPayout`, `RangeCallInvariants.invariant_V1_I3_I6_I16_I24_I25` |
| I4 | `RangeCallExercise.test_I19_I4_zeroCapital_sellsIntoThePool`, `RangeCallExercise.test_I6_I4_I24_callbackSwapLatchesASecondSeries`, `RangeCallExercise.test_I4_callbackSwapFlagsEntered_deltaUnchanged`, `RangeCallInvariants.test_I4_probeRouter_hookDeltaZeroRightAfterALatchingSwap`, `RangeCallWatch.test_I4_probeRouter_enteredOnlySwap_hookDeltaZero` |
| I5 | `RangeCallLatch.test_I5_crossingSwap_sameDeltaAsWithLatchDisarmed` |
| I6 | `RangeCallExercise.test_I6_I4_I24_callbackSwapLatchesASecondSeries`, `RangeCallInvariants.testFuzz_I6_I22_latchCompleteness_underRandomSwaps`, `RangeCallInvariants.test_I6_I22_deterministicSequence_latchesBoth`, `RangeCallInvariants.invariant_V1_I3_I6_I16_I24_I25`, `RangeCallLatch.test_I6_swapEndsExactlyOnCapTick_latches`, `RangeCallWatch.test_I6_I24_slot1Latches_slot0LiveUnchanged`, `RangeCallWatch.test_I6_oneSwap_latchesSlot0_andFlagsSlot1Entered`, `RangeCallWatch.test_I6_I24_freedSlot0Reused_whileSlot1Live_thenSlot1Latches` |
| I7 | `RangeCallLatch.test_I7_I9_latch_exactConservation_withFeesInBothCurrencies`, `RangeCallMath.testFuzz_I7_latchArithmetic_neverReverts`, `RangeCallMath.test_I7_latchArithmetic_sweep_everyRunReachesTheAssertions`, `RangeCallMath.test_I7_dustLot_saturatingClaimIsZero`, `RangeCallWide.test_I7_I16_wideSeries_saleKnockOutCap`, `RangeCallDecimals.test_I7_floorLot_soldAndKnockedOut` |
| I8 | `RangeCallMath.test_I8_I15_testVector_bothOrders`, `RangeCallMath.testFuzz_I8_I9_claim_monotoneUpToRounding_andIdentities`, `RangeCallMath.test_I8_claimAtTheStrike_baseIsCurrency1`, `RangeCallDecimals.test_I8_I9_I10_lifecycle` |
| I9 | `RangeCallExercise.test_I9_lpEndsWithK1PerTokenDelivered_plusUnsold_plusPremium_plusFees`, `RangeCallLatch.test_I7_I9_latch_exactConservation_withFeesInBothCurrencies`, `RangeCallMath.testFuzz_I8_I9_claim_monotoneUpToRounding_andIdentities`, `RangeCallScenario.test_I18_I9_scenarioTable`, `RangeCallDecimals.test_I8_I9_I10_lifecycle` |
| I10 | `RangeCallExercise.test_I10_cashOnly_atSeveralPricesInsideTheRange`, `RangeCallExercise.test_I10_partialAndFullPurchase_atSeveralPrices`, `RangeCallExercise.test_I10_purchaseBelowTheStrike`, `RangeCallExercise.test_I10_guards`, `RangeCallExercise.test_I10_quoteEqualsTheExercise`, `RangeCallMath.testFuzz_I10_strikeQuote_monotoneSubadditiveRoundedUp`, `RangeCallDecimals.test_I8_I9_I10_lifecycle` |
| I11 | `RangeCallExpiry.test_I11_exerciseAfterKnockOut_revertsAndTheClaimPaysOnce`, `RangeCallExpiry.test_I11_I21_exercisedRight_paysOnce`, `RangeCallRight.test_I11_operatorAndSpender_cannotExerciseOrClaim` |
| I12 | `RangeCallExpiry.test_I12_exerciseAndCloseAtTheExpiryBoundary`, `RangeCallExpiry.test_I12_exerciseAfterExpiry_reverts_callbackNeverRuns`, `RangeCallExpiry.test_I12_I18_inTheMoneyAtExpiry_holderGetsNothing`, `RangeCallInvariants.test_I12_noLatchAfterExpiry` |
| I13 | `RangeCallExpiry.test_I13_claimLongAfterExpiry_afterEveryLpRedeemed`, `RangeCallExpiry.test_I13_crossingAndReversal_claimUnchanged` |
| I14 | `RangeCallAuction.test_I14_stale_enteredDuringAuction_closeAndRedeemWithFees`, `RangeCallAuction.test_I14_U9_dipBidRestore_inOneTransaction`, `RangeCallLifecycle.test_I14_U10_laggingPool_bidSwapExerciseInOneTransaction` |
| I15 | `RangeCallAuction.test_I15_priceSchedule_startMiddleEnd`, `RangeCallMath.test_I8_I15_testVector_bothOrders`, `RangeCallMath.testFuzz_I15_auctionPrice` |
| I16 | `RangeCallDeposit.test_I16_deposit_lotTooLarge_atTheBoundary`, `RangeCallDeposit.test_I16_I22_S5_squattingTheRoomUnderMaxBase`, `RangeCallSeries.test_I16_openSeries_atMostTwo`, `RangeCallWide.test_I7_I16_wideSeries_saleKnockOutCap`, `RangeCallInvariants.invariant_V1_I3_I6_I16_I24_I25` |
| I17 | `RangeCallPremium.test_I17_I25_premiumAndRedeem_everyOrder_identicalPayouts`, `RangeCallPremium.test_I17_I25_premiumAndRedeem_everyOrder_afterExerciseWithFees`, `RangeCallReceipt.test_I17_knockOutWithoutBaseFees_redeemMakesNoBaseTransfer` |
| I18 | `RangeCallExpiry.test_I12_I18_inTheMoneyAtExpiry_holderGetsNothing`, `RangeCallReceipt.test_I18_shadow_exercise_cashPartialFull`, `RangeCallReceipt.test_I18_shadow_knockOut`, `RangeCallReceipt.test_I18_shadow_lapse`, `RangeCallReceipt.test_I18_shadow_unsold`, `RangeCallReceipt.test_I24_I25_I18_recordAndLedgers_overEveryOutcome`, `RangeCallScenario.test_I18_I9_scenarioTable` |
| I19 | `RangeCallExercise.test_I19_zeroCapital_sellsToAVenue`, `RangeCallExercise.test_I19_I4_zeroCapital_sellsIntoThePool`, `RangeCallExercise.test_I19_callbackThatDoesNotPay_revertsEverything`, `RangeCallExercise.test_I19_callbackLeavesItsDeltaOpen_revertsEverything` |
| I20 | `RangeCallPush.testFuzz_I20_pushNeutrality_fullPurchase`, `RangeCallPush.testFuzz_I20_pushNeutrality_cashOnlyVsBuyingTheSameAmount`, `RangeCallPush.test_I20_largePush_isStrictlyWorse`, `RangeCallPush.testFuzz_I20_pushDown_fullPurchase`, `RangeCallPush.testFuzz_I20_pushDown_cashOnly_atMostK1PerTokenSold`, `RangeCallPush.test_I20_largePushDown_isStrictlyWorse` |
| I21 | `RangeCallExpiry.test_I11_I21_exercisedRight_paysOnce`, `RangeCallRight.test_I21_right_supplyAndTransfer` |
| I22 | `RangeCallDeposit.test_I22_withdraw_cutoff_and_auction`, `RangeCallDeposit.test_I16_I22_S5_squattingTheRoomUnderMaxBase`, `RangeCallInvariants.testFuzz_I6_I22_latchCompleteness_underRandomSwaps`, `RangeCallInvariants.test_I6_I22_deterministicSequence_latchesBoth`, `RangeCallInvariants.test_I22_tooLittleGasForTheLatch_revertsAsAWhole`, `RangeCallLatch.test_I22_twoSeries_oneSwapCrossesBoth`, `RangeCallInvariants.invariant_V1_I3_I6_I16_I24_I25` (every swap must succeed) |
| I23 | `RangeCallInvariants.test_I23_noPrivilege`, `RangeCallSeries.test_I23_curator_hasNoOtherPower` |
| I24 | `RangeCallReceipt.test_I24_I25_I18_recordAndLedgers_overEveryOutcome`, `RangeCallExercise.test_I6_I4_I24_callbackSwapLatchesASecondSeries`, `RangeCallWatch.test_I6_I24_slot1Latches_slot0LiveUnchanged`, `RangeCallWatch.test_I6_I24_freedSlot0Reused_whileSlot1Live_thenSlot1Latches`, `RangeCallInvariants.invariant_V1_I3_I6_I16_I24_I25`, `RangeCallInvariants.test_V2_deterministicWalk_everyActionSucceeds` |
| I25 | `RangeCallPremium.test_I17_I25_premiumAndRedeem_everyOrder_identicalPayouts`, `RangeCallPremium.test_I17_I25_premiumAndRedeem_everyOrder_afterExerciseWithFees`, `RangeCallReceipt.test_I24_I25_I18_recordAndLedgers_overEveryOutcome`, `RangeCallInvariants.invariant_V1_I3_I6_I16_I24_I25` |
| F1, F2, F3, F5, F7, F8 | `RangeCallInvariants.invariant_V1_I3_I6_I16_I24_I25` in `RangeCallInvariantsFloor{2500,10000}Base{0,1}Test`, `RangeCallInvariantsFloor.test_V3_floorWalk_everySettlementPath` |
| F4 | `RangeCallFloor.test_F4_latchInAThirdPartySwap_thenTheFloorAtTheStrike`, `RangeCallInvariants.invariant_V1_I3_I6_I16_I24_I25` (floor configurations) |
| F5 | `RangeCallFloor.test_F5_I13_latchExpiryRedeem_releasesTheFloor_claimStillPays` |
| F6 | `RangeCallFloor.test_F_depositWithdraw_threeLpsInEveryOrder_nothingEscrowedBeforeTheSale`, `RangeCallFloor.test_F_sale_movesTheFloorOutOfTheRange`, the V1 handler's deposit, withdraw and bid actions |
| Floor, other | `RangeCallFloor.test_F_knockOutSwap_sameDeltaAsAFloorZeroTwin`, `RangeCallFloor.test_F_record_latchedFloorExercise_countsTheSeriesOnce`, `RangeCallFloor.test_F_constructor_invalidFloor`, `RangeCallFloor.test_F_maxFloor_minLot_widestRange_latchNeverRevertsTheSwap` |
| I26 | `RangeCallExercise.test_I26_pushUnderTheStrike_thenThePushProofCall`, `RangeCallExercise.test_I26_smallTradesBreakQuoteCopiedGuards_notThePushProofCall`, `RangeCallExercise.testFuzz_I26_pushProofCall_afterAnyStrangerSwap` |

Other stage 3 tests: `RangeCallExercise.test_reentrancyFromTheCallback_fails`,
`RangeCallExercise.test_gas_exercise`, `RangeCallLifecycle.test_C1_lifecycle_throughTheInterfaceOnly`,
`RangeCallMath.testFuzz_payoffLowerBound` (M5, §6.11). Fix round 1 also adds
`RangeCallWatch.test_lostEntry_panics_neverOverwritesTheOtherSlot`,
`RangeCallWatch.test_close_onEveryClosedPhase_reverts`, `RangeCallWatch.test_quote_zeroWhereNothingCanSucceed`,
`RangeCallWatch.test_quote_lotBelowMinimum_noPrice` and `RangeCallPremium.test_claimPremium_unsold_reverts`.

## Deviations from the specification

Full text with reasons in `PROGRESS.md` ("Deviations"). In short:

1. The latch skips the removal for a series with no liquidity (a removal of zero reverts in the
   PoolManager; unreachable for a sold series).
2. The right's ERC-6909 functions are declared in `IRangeCall`, the only interface.
3. Stage 1 latch tests reach `Live` through the test harness.
4. Bytecode-size measures with identical behaviour: fewer public getters for constants and immutables
   (`poolKey()` returns the pool fields), the watch slot as one word with the `Watch` packing, the
   fee-growth witness as one `extsload` call in assembly, `openSeries` writing its two slots in assembly.
5. `close` of a lapsed series burns the right before removing the position (event order only).
6. `quote` reports amounts only in `Open`, `Auction` (the lot a sale would fix now) and `Live`, a price only
   in `Auction` (now written into §5.5).
7. `redeem` zeroes the shares instead of setting `premiumClaimed`.
8. The exercise's unlock payload has its own encoding (internal only).
9. `forge build --sizes` without `--skip "test/**"` exits non-zero because the test-only harness is above
   EIP-170; the production hook is 1,000 B under it and is deployed with a real CREATE2 in a test.
10. A series without a watch entry makes the entry lookup panic (`0x01`) instead of falling back to the
    other entry; unreachable while the invariants hold.
11. The V1 handler shapes its inputs (lead, auction length, deposit size, warp and swap steps) so that
    series are sold and exercised; V2 drives every action once.
12. The test ids A1-A4 of §10.3 live in `RangeCallSeries.t.sol` and `RangeCallLifecycle.t.sol`; there is
    no separate `RangeCallAccess.t.sol`.
13. Revision 3: the curator `Record`, `records`, `record`, `lpVsPlain` and `receipt` left the hook to
    make room for the floor. The receipt is on the lens; the record is rebuilt from events.
