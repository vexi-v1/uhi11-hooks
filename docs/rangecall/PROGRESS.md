# RangeCall — progress

Specification: `SPEC.md` (revision 2, §5.5 amended in fix round 1). Build stage: **3 of 3 done**, plus fix
round 1. Results: `RESULT.md`.

- Stage 1 (done): skeleton, deposits and withdrawals, the hook-owned position, the latch.
- Stage 2 (done): the falling-price auction and `bid`, the right (ERC-6909, supply one), premium custody and
  `claimPremium`, the stale-auction rule, `close` (void and lapsed series), `redeem`, `claim` of a knocked-out
  right, `quote`.
- Stage 3 (done): `exercise` (cash-only, partial and full purchase, with or without the `onExercise`
  callback that delivers the tokens before payment), its guards, the receipt fields and curator record at
  exercise, and the tests of §10 listed below.

## How to run

```
FOUNDRY_PROFILE=rangecall forge test                         # add -vv for the gas logs and the scenario table
FOUNDRY_PROFILE=rangecall forge test --match-test scenarioTable -vv
FOUNDRY_PROFILE=rangecall forge build --sizes --skip "test/**"
```

`forge build --sizes` without `--skip` also builds the test-only harness, which is above EIP-170 (see
Deviation 13) and makes the command exit non-zero; the production contract is under the limit.

Last full run: 37 suites, **275 tests passed, 0 failed** (every suite except the math suite runs once per
token order; fuzz tests run 256 cases; the stateful run V1 runs 64 sequences of 150 calls per token order,
set with inline `forge-config` comments on its two concrete contracts).

## What is implemented

`src/rangecall/`

| File | Content |
| --- | --- |
| `IRangeCall.sol` | The whole external interface of §5: every function, struct, event and error of the specification, plus the ERC-6909 functions and events of the right. |
| `IRangeCallCallback.sol` | `onExercise` (§5.6). |
| `RangeCallMath.sol` | Every formula of §6: `baseOf`, `strikeQuote`, `capQuote`, `valueQuote`, the saturating `claim`, `auctionBounds` (R and S), `auctionPrice`. |
| `RangeCallRight.sol` | Abstract ERC-6909 of supply one per id with the transfer rule of §5.4. |
| `RangeCallHook.sol` | The hook. |

`RangeCallHook` (extends `src/common/BaseHook.sol`), complete against §5:

- Permissions `beforeInitialize` + `afterSwap` only (0x2040), static fee, no return-delta permission, no
  owner, no setter, no oracle. Constants of §8, immutables of §3.1. Constructor creates the pool.
- `openSeries`, `deposit`, `withdraw`, `bid`, `claimPremium`, `claim`, `close`, `redeem` as in stages 1-2.
- **`exercise`** (T8, §5.2, §7.6), behind the shared reentrancy lock:
  1. `NotHolder`, `WrongPhase` (incl. `Lapsed` and `KnockedOut`); then, before the unlock, status
     `Exercised`, right burned, watch entry released.
  2. Inside the hook's unlock: read `slot0`; remove the whole position; `x, y, feeBase, feeQuote` from
     `callerDelta - feesAccrued` and `feesAccrued`, never recomputed.
  3. `claimAmount = min(capQuote(base0), max(0, y - strikeQuote(base0 - x)))`;
     `baseBought = min(baseToBuy, x)`; `strikePaid = strikeQuote(baseBought)`.
  4. Guards, bare: `ClaimBelowMin`, `StrikeAboveMax`, `NothingToExercise`.
  5. Write `claimFunded`, `baseBought`, `strikePaid`, `claimPaid = true`, the LP pots
     `lpBase = x - baseBought + feeBase`, `lpQuote = y - claimAmount + strikePaid + feeQuote`, the fees, the
     closing price and time; `unpaidBase/Quote += lpBase/lpQuote`; the curator record (`exercised`,
     `cumClaimFunded`, `cumBaseBought`, `cumStrikePaid`, `cumVsPlain += lpVsPlain`). Mint both pots as claims.
  6. `take` `baseBought` base to the holder; `take` `claimAmount - strikePaid` quote if positive, otherwise
     `owed = strikePaid - claimAmount`.
  7. If `data` is non-empty, `onExercise(id, baseBought, owed, claimAmount, data)` on the holder; the
     PoolManager is unlocked and the hook carries `-owed` in quote.
  8. If `owed > 0`: `sync` → `transferFrom(holder → PoolManager)` → `settle()`, which must return `owed`.
  The series is final before the callback. `Exercised` is emitted after the unlock returns.
- `afterSwap` and the latch as in stage 1; the latch shares `_remove` with `exercise` and `close`.
- Views: `phase`, `quote` (equals what an exercise in the same block obtains; test E5; reports amounts only
  in `Open`, `Auction` and `Live` and a price only in `Auction`, §5.5 as amended), `receipt`, `record`,
  `lpVsPlain`, `sharesOf`, `poolKey`, `activeSeries`.
- The watch-entry lookup used by `_release` (exercise, `close`) and `_goLive` (`bid`) panics (`0x01`) when
  the series has no entry instead of falling back to entry 0, which belongs to another series (deviation
  16). `_entered` (the D9 flag) reads the word directly and is false for an id without an entry.

`test/rangecall/` (stage 3 files in bold)

| File | Content |
| --- | --- |
| `RangeCallFixture.sol` | Shared fixture; stage 3 adds `_principal` (the removal amounts by tick branch, v4-core only), `_valueQuote`, `_u`, `_expectExercise`, `_assertExercised` (I8, I9, I10 identities), `_assertCustody` (I3 only since fix round 1: a delta read after the entry point returned is always zero, so the check and its `_hookDelta` helper were removed). |
| **`RangeCallSoldFixture.sol`** | The default series sold to `holder`: background option A (overridable), two LPs (3/4, 1/4), bid at half time, then one day later. |
| **`RangeCallMocks.sol`** | `RangeCallMockBuyer` (holder contract: callback that sells to a venue or into the pool, buys base, refuses to pay, re-enters, or swaps without settling; `claim`; records the hook's quote delta inside the callback), `RangeCallMockVenue`, `RangeCallProbeRouter` (reads the hook's delta right after `swap`), `RangeCallDonor` (mints or transfers claims to the hook), `RangeCallLaggingTrader` (U10), `RangeCallDipBidder` (U9). |
| `RangeCallHookHarness.sol` | Test-only subclass with white-box access (fix round 1 adds `harnessClearEntry`, which simulates a lost watch entry, and `harnessWatchWord`). |
| `RangeCallHandler.sol` | Handler of the stateful run V1 (fix round 1). |
| `RangeCallSeries.t.sol`, `RangeCallDeposit.t.sol`, `RangeCallLatch.t.sol`, `RangeCallAuction.t.sol`, `RangeCallPremium.t.sol`, `RangeCallRight.t.sol` | Stages 1-2 (some tests renamed after their invariant; two adapted to the real `exercise`, see below). |
| **`RangeCallExercise.t.sol`** | E1-E9, E11, E12, re-entry from the callback, the LP result, gas. |
| **`RangeCallPush.t.sol`** | E10 (I20) with background option B, fuzzed from 1 wei. |
| **`RangeCallExpiry.t.sol`** | X1-X3, L6, exercise after a knock-out and after expiry, paying once. |
| **`RangeCallReceipt.t.sol`** | R1 (shadow position), R2 with a per-series ghost ledger (I24) and write-once checks (I25), P2 (donations), P3. |
| **`RangeCallInvariants.t.sol`** | I4 probe router (L7), I6/I22 under fuzzed swap sequences with two live series, too little gas for the latch (L8), I12, I23; V1 and V2 (fix round 1). |
| **`RangeCallLifecycle.t.sol`** | C1 through `IRangeCall` only; the production `RangeCallHook` deployed with a real CREATE2 under EIP-170; U10. |
| **`RangeCallMath.t.sol`** | M1 (the §6.10 vector, both orders, every row), M2-M6. |
| **`RangeCallScenario.t.sol`** | Z1: the comparison table of §10.4, printed and asserted. |
| `RangeCallWatch.t.sol` | Fix round 1: both watch entries in one swap (latch in slot 1 with slot 0 live, latch in slot 0 with slot 1 flagged `Entered`, a freed slot 0 reused while slot 1 is live), the strict entry lookup, `close` on every closed phase, the probe router on an `Entered`-only swap, `quote` by phase. |
| `RangeCallDecimals.t.sol` | Fix round 1: N1 (a 6-decimal quote token, full life cycle) and a lot exactly at `MIN_LOT_QUOTE_FLOOR` sold and knocked out, with a 6-decimal and with an 18-decimal quote. |
| `RangeCallWide.t.sol` | Fix round 1: W1, the wide series (950 ticks): sale, knock-out against the closed form with fees from a twin pool, the cap at this width. |

Every invariant I1-I26 has at least one test whose name starts with `test_I<n>_` or `testFuzz_I<n>_`;
`RESULT.md` lists them.

Stage 2 tests changed in stage 3: `test_onlyTheHolderActs` now expects the owner to reach the exercise and
revert with `NothingToExercise` (cash-only below the strike) instead of the removed `NotImplemented`;
`test_exercise_isTheOnlyStubLeft` became `test_unknownSeries_everyFunctionReverts`.

### Gas (logged by the tests with `-vv`; indicative, measured inside the test)

| Operation | base = currency0 | base = currency1 |
| --- | --- | --- |
| `exercise` cash-only at +400 | 354,573 | 354,712 |
| `exercise` full purchase, paid from the balance | 401,000 | 401,125 |
| `exercise` full purchase through `onExercise` selling into the pool (includes the nested swap) | 700,455 | 700,059 |
| `redeem` after the exercise (premium included) | 51,359 | 51,369 |
| crossing swap with the latch (warm, tick 0 → 800) | 410,842 | 415,632 |
| same swap, latch disarmed | 174,317 | 178,645 |
| same swap, twin pool without a hook | 167,929 | 172,257 |
| one swap crossing two cap ticks (two latches) | 620,536 | 628,141 |
| same swap, twin pool without a hook | 179,952 | 186,633 |

### Contract size (`FOUNDRY_PROFILE=rangecall forge build --sizes --skip "test/**"`)

| Contract | Runtime (B) | Initcode (B) | Runtime margin (B) |
| --- | --- | --- | --- |
| `RangeCallHook` | 24,423 | 26,161 | 153 |
| `RangeCallHookHarness` (test only) | 26,411 | 28,167 | -1,835 |

`test_I1_productionHook_create2UnderEip170_shortLife` deploys the production contract with a real CREATE2
(which enforces EIP-170) at a mined 0x2040 address and runs open, deposit, bid, exercise and redeem on it.

## Not done

Everything of the test plan of §10.3 is built after fix round 1 (V1, V2, U9, S5, N1 and W1 included). The
test ids A1-A4 live in `RangeCallSeries.t.sol` and `RangeCallLifecycle.t.sol` rather than a separate
`RangeCallAccess.t.sol`.

### Untested defensive checks

- `UnexpectedDelta` in `withdraw`, and the sign check on `callerDelta` in the latch, `close` and `exercise`
  (a removal never returns a negative amount).
- `PaymentMismatch` in `deposit`, `bid` and `exercise` (needs a fee-on-transfer token; out of scope §1.3).

## Fix round 1

| Finding | Outcome |
| --- | --- |
| money-1 | Test gap, real. E8 (`test_I6_I4_I24_callbackSwapLatchesASecondSeries`) now asserts each series' ledger (exercised series: `lpBase`, `lpQuote + premium`; latched series: `y_full + feeQuote + premium`, claim against the closed form) and pays both to the end. V1/V2 built. A mutation that credits the nested latch's claim to the exercised series fails E8, the `RangeCallWatch` two-entry tests and V1/V2. No code change needed: the attribution was correct. |
| money-2 | Real. `quote` now gates on the phase (deviation 10, §5.5 amended). |
| money-3 | Test gap, real. U9 (`test_I14_U9_dipBidRestore_inOneTransaction`), S5 (`test_I16_I22_S5_squattingTheRoomUnderMaxBase`) and N1 (`RangeCallDecimals.t.sol`) built; they passed at once. |
| tests-1 | Test gap, real. V1 (`invariant_V1_I3_I6_I16_I24_I25`) and V2 (`test_V2_deterministicWalk_everyActionSucceeds`) built; they passed at once. |
| tests-2 | Real (untested, and the fallback to entry 0 was unsafe). Three two-entry tests added (they passed at once); the lookup now panics instead of falling back (deviation 16); the lost-entry test fails on the old code. |
| tests-3 | Test gap, real; the phase guard was correct. `test_close_onEveryClosedPhase_reverts` (passed at once). |
| tests-4 | Test gap, real. `test_I17_I25_premiumAndRedeem_everyOrder_afterExerciseWithFees` (passed at once). |
| tests-5 | Real: the delta check in `_assertCustody` could never fail. Removed; I4 is listed only for the probe router and the in-callback reads, plus two new reads (`test_I4_probeRouter_enteredOnlySwap_hookDeltaZero`, `test_I4_callbackSwapFlagsEntered_deltaUnchanged`). |
| tests-6 | Test gap, real. Push-down fuzz for the full purchase and for cash-only, plus a large push down (passed at once). Pushing down is not base-neutral (the holder's sold base comes back net of the swap fee), so the full-purchase bound is "no more base than now (within 2 wei) and at most `2u + 4` more quote", and the cash-only bound is "at most `strikeQuote(sold) + 2u + 4` more quote than exercising now and keeping the base". |
| tests-7 | Test gap, real. M6 no longer returns early: it scales the lot to the floor and, if even `type(uint128).max` cannot reach it, asserts so; a 512-input sweep asserts every input reaches the assertions. Integration at the floor in `RangeCallDecimals.t.sol` (6- and 18-decimal quote, both orders). |
| tests-8 | Test gap, real. W1 (`RangeCallWide.t.sol`) asserts `claimFunded` against the closed form at width 950, fees against a twin pool (passed at once). |
| tests-9 | Test gap, real. Operator and spender (`test_I11_operatorAndSpender_cannotExerciseOrClaim`), a callback that leaves its delta open (`test_I19_callbackLeavesItsDeltaOpen_revertsEverything`), P2 for a knock-out (`test_I3_donationsChangeNoKnockOutPayout`), `claimPremium` on an unsold series (`test_claimPremium_unsold_reverts`). All passed at once. |
| tests-10 | Test gap, real. `testFuzz_I26_pushProofCall_afterAnyStrangerSwap` (direction, size, exact input or output, the strike price and the last prices before the cap), plus U9 and S5. Passed at once. |

## Deviations from SPEC.md

1. *(Removed in stage 3.)* The `NotImplemented()` error and the `exercise` stub no longer exist.
2. **The latch skips the removal when the series holds no liquidity.** §5.3 step 1 calls `modifyLiquidity`
   unconditionally. For a position with zero liquidity the PoolManager reverts with
   `CannotUpdateEmptyPosition`, which would revert every swap that reaches the cap. A sold series always has
   liquidity (`bid` requires it), so this is defensive; the latch applies the same rule as `close` (§7.7).
   Covered by `test_zeroDepositSeries_latches`.
3. **The ERC-6909 functions and events of the right are declared in `IRangeCall`** (not a separate
   interface), so `IRangeCall` stays the only external interface (§1.1) and `RangeCallRight` implements it.
4. **Stage 1 latch tests reach `Live` through the harness** (`harnessGoLive`), with no premium and no right.
   The latch's arithmetic is production code. Stages 2-3 add knock-outs after a real sale wherever a holder
   or a premium is involved.
5. **Public getters trimmed (bytecode size).** Of the §8 constants only `HOOK_FLAGS`, `MAX_ACTIVE_SERIES`,
   `WITHDRAW_CUTOFF` and `MIN_LOT_QUOTE_FLOOR` have getters; the others are `internal` constants with the
   same values. The immutables `currency0`, `currency1`, `fee`, `tickSpacing`, `poolId` are `internal`;
   `poolKey()` returns all of them. `baseIsCurrency0`, `curator`, `minLotQuote` stay public.
6. **The watch slot is one `uint256` word with exactly the packing of `struct Watch`** (§3.3), read and
   written with shifts. Storage layout and behaviour are identical. The harness decodes it.
7. **The fee-growth witness reads the PoolManager with one `extsload(bytes32[])` call written in assembly**
   instead of `StateLibrary.getFeeGrowthInside` + `getPositionInfo` (§4.1); same slots, same branches;
   `test_feeGrowthWitness_matchesStateLibrary_everyBranch` compares them. Reason: size.
8. **`openSeries` writes the two configuration slots with two `sstore`s in assembly**, using the packing of
   `Series` (§3.2 calls the packing a recommendation). Reason: size.
9. **`close` of a lapsed series burns the right before removing the position** (T11 lists the burn after
   the pots). One transaction; only the event order differs.
10. **`quote` by phase** (amended in fix round 1, finding money-2, and now written into §5.5). `Open` and
    `Auction` report the lot a sale would fix now (`baseNow = x`, `strikeForAll`, `claimNow` 0 for an
    untouched range); `Live` reports what an exercise in this block finds; `price` is non-zero only in
    `Auction`. `None`, `Void` (stale, below `minLotQuote`, or past `auctionEnd`), `Lapsed` and every closed
    phase report zeros. Before the fix a `Live` series at or after expiry reported a claim although its
    exercise reverts with `WrongPhase(Lapsed)`, and a `Void` series inside its auction window reported a
    price although `bid` reverts. Tests `test_quote_zeroWhereNothingCanSucceed`,
    `test_quote_lotBelowMinimum_noPrice`.
11. **`redeem` does not set `premiumClaimed`.** It sets the shares to zero, after which `claimPremium`
    reverts with `NoShares`, so the premium cannot be paid twice.
12. **The exercise's unlock payload is `abi.encode(ACTION_EXERCISE, ExerciseArgs)`**, decoded by its first
    word, while every other action uses the five-word payload of stage 1. Internal only; the call sequence
    inside the unlock is exactly §7.6.
13. **`forge build --sizes` (without `--skip`) exits non-zero.** The test-only `RangeCallHookHarness`
    (production code plus white-box getters) is 26,411 B, above EIP-170. It is deployed with
    `deployCodeTo`, which does not enforce the limit, so every test can use it. The production
    `RangeCallHook` is 24,423 B (margin 153 B) and is deployed with a real CREATE2 in
    `test_I1_productionHook_create2UnderEip170_shortLife`. §1.1 asks for the hook's size to be reported; it
    is reported with `--skip "test/**"`.
14. **Test plan coverage.** *(Resolved in fix round 1.)* V1/V2, U9, N1, S5 and W1 are built. The V1
    handler biases its inputs so the run reaches sales and exercises often (see deviation 17).
15. **E8 opens its second series one day into the first series' life** (§10.3 does not say when), with a
    two-day term, so both are live at once; I23's selector probe uses guessed setter signatures (the ABI has
    no setter, so no list is complete).
16. **Strict watch-entry lookup (fix round 1, finding tests-2).** The lookup that `_release` and `_goLive`
    use panics with `Panic(0x01)` (`assert`) when the series holds no watch entry. §5.8 lists no error for
    this because it cannot happen: a series in `PreSale` or `Live` always holds an entry. Before the fix the
    lookup fell back to entry 0, so a lost entry would have silently released or overwritten the entry of
    another series (disarming its latch). An `assert` was chosen over a new custom error to keep §5.8 and
    the interface unchanged and the bytecode small (+72 B in total with deviation 10). Test
    `test_lostEntry_panics_neverOverwritesTheOtherSlot` (fails on the old lookup).
17. **V1 inputs are shaped, not uniform.** §10.3 lists the actions; it does not say how they are drawn. With
    uniform inputs almost every series was voided before its auction, so the handler (`RangeCallHandler`)
    opens series 100-599 ticks above the price with a 31-60 minute lead and a 30-119 minute auction,
    deposits 1,200-3,700 base tokens, warps in short steps (one call in two jumps into the auction of a
    series whose lot can be sold, one in eight up to a day), swaps mostly within 100 ticks of the price
    (two in eight into or past an active range, one in eight anywhere in [-1500, +2500]), and `bid` tries
    the other entry when the first is not in auction. One 3,000-call sample per order: about 90 series
    opened, 20-30 sold, 15-25 exercises over the five modes, a few knock-outs and claims. V2 guarantees that
    every action, each exercise mode and a latch inside another series' exercise succeed at least once.
