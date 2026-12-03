# FloorRange: progress

The 2026-12-03 inventory update lets an underwriter collect purchased base while other LPs still
have live cover. `PurchasedBase.t.sol` compares executed sales in an independent v4 pool against
waiting until settlement, in falling and recovering markets. `Stateful.t.sol` independently tracks
base bought, base delivered early and base returned at final settlement. The economic and gas
measurements are in [the results](RESULT.md#underwriter-inventory-after-a-partial-exercise).


Both build stages are done. The hook implements every function of SPEC.md section 5: the skeleton and
permissions, pool binding, `openTerm` with every hard limit, LP deposits and withdrawals, the escrow target,
the fee-share auction and activation, the void path, `releaseEscrow`, exercise (partial, at any price, with
`minQuoteOut`), settlement (at expiry, or early when no shares are left), LP withdrawals after settlement,
the underwriter's claim, the fee split between LPs and the underwriter, the per-term record and every view.
`RESULT.md` in this folder summarises what the prototype shows, with the scenario table and gas numbers.
Fix round 1 (review of the implementation) is done: one mechanism change (money-1) and six test additions;
see "Fix round 1" below.

## How to run

```bash
FOUNDRY_PROFILE=floorrange forge build
FOUNDRY_PROFILE=floorrange forge test                                               # everything, a few seconds once compiled
FOUNDRY_PROFILE=floorrange forge test --match-test test_scenarioTable -vv           # prints the comparison table
FOUNDRY_PROFILE=floorrange forge test --match-test test_gas_lifecycle --isolate -vv # gas of every user function
FOUNDRY_PROFILE=floorrange forge test --match-test test_gas_swapWithAndWithoutHook -vv
```

Never via-IR. Every test contract is abstract over `_baseIsCurrency0()` and runs twice, once with the base
token as `currency0` and once as `currency1` (I17). Result after fix round 1: 204 tests, 204 passed
(102 per token order), including 5 fuzz tests (256 runs each) and one stateful invariant test (64 runs of
depth 80 per token order, fail on any revert).

## Files

| File | Content |
| --- | --- |
| `src/floorrange/FloorRangeHook.sol` | The hook. |
| `src/floorrange/interfaces/IFloorRangeHook.sol` | Phase enum, structs, events, errors, function declarations. |
| `src/floorrange/libraries/FloorMath.sol` | The pure formulas of section 6 (floor price, max base, escrow, floor payout, removal amounts for the preview, auction offer, fee split, LP fee accumulator, pro-rata settlement). |
| `test/floorrange/FloorRangeFixture.sol` | Real PoolManager through `test/common/HookTest.sol`, the hook and its pool, a twin pool without a hook, funded actors, price helpers, and an independent model (v4-core libraries only) of every amount: deposits, removals, the LP fee accumulator, the underwriter's fee share, the escrow, exercises, releases, settlement, withdrawals and claims. Also the checks of I1, I2 and I3 computed from storage. `AtomicLp` (sets the price and deposits in one transaction). |
| `test/floorrange/Setup.t.sol` | Permissions, constructor, pool binding, callbacks, `openTerm` and every hard limit, storage packing. |
| `test/floorrange/Deposits.t.sol` | LP share accounting to the wei, deposit reverts, withdrawals in the Deposit phase, LP-only fees before activation, the empty-pool price grief. |
| `test/floorrange/Escrow.t.sol` | Escrow target, auction schedule, underwriting and activation, price moves before activation, the void path, the lock, `releaseEscrow` before any exit, the `afterSwap` record. |
| `test/floorrange/Exercise.t.sol` | Exercise below, inside and above the range, at ten prices down to the lowest the pool allows, in many pieces, at the last second and one second late, every LP exercising everything at the lowest price, the push-down stopped by `minQuoteOut`, the manufactured early exit (Q1) with the release, the views. `ExitingLp` helper. |
| `test/floorrange/Settlement.t.sol` | Fee split per collection, settlement and every withdrawal and claim with each party's end balance checked from its start balance, early settlement, settle and claim reverts, the record against the events, a second independent term, dilution by outside liquidity (non-goal 16). |
| `test/floorrange/Attacks.t.sol` | Price pushed around a deposit, an exercise, settlement, `underwrite` and the settled claims; an LP that dumps base into the range and exercises; a stranger with no stake; the cap squat (money-1); reentrancy through a callback token (`ReentrantToken`) and through another contract's unlock (`NestedUnlocker`). |
| `test/floorrange/Invariants.t.sol` | One test per invariant, `test_I1_...` to `test_I17_...`, the three fuzz tests of section 10.3 and `test_escrowCoversEveryExercise_largeRelease`. |
| `test/floorrange/FeeWrap.t.sol` | `test_lpFeeAccumulator_wrapsInEveryCollection`: the LP fee accumulator wraps past `2^256` inside each fee-collecting function (section 6.6). |
| `test/floorrange/PriceExtremes.t.sol` | I5 on a second deployment around a high base price (`floorPriceX96 >> 96` about 4.8e8) and around the smallest floor price, unit and fuzz. |
| `test/floorrange/Stateful.t.sol` | `invariant_fundingAndShares` with `FloorRangeHandler` (twelve actions), `afterInvariant` drain, and the deterministic companion `test_stateful_handlerReachesEveryAction`. |
| `test/floorrange/Scenario.t.sol` | `test_scenarioTable` (section 10.4). |
| `test/floorrange/Swaps.t.sol` | Third-party swaps against a twin pool without the hook; gas of a swap with and without the hook. |
| `test/floorrange/Gas.t.sol` | `test_gas_lifecycle`: gas of every user function in one representative term. |

## What is implemented

Stage 1 (unchanged):

- Permissions `beforeInitialize` and `afterSwap` only (address suffix `0x2040`), checked by `BaseHook`.
- Constructor checks, immutables of section 3.1, `beforeInitialize` binding the deployment to one key.
- `afterSwap`: the constant-size record of the tick furthest towards the floor while the term is live.
- `Term` storage with the hot slot packed in one slot.
- `openTerm` with all nine checks of section 5.3 in order.
- The one liquidity routine of section 7.1.
- `deposit`, `withdraw` in Deposit and Void, `underwrite`, `releaseEscrow`, the reentrancy lock.

Stage 2:

- `exercise` (section 5.7): checks in the specified order (`WrongPhase`, `ZeroAmount`, `InsufficientShares`,
  then `SlippageExceeded` once the PoolManager has returned the principal); the liquidity is removed through
  the liquidity routine; `quoteFromEscrow = mulDiv(baseDelivered, floorPriceX96, 2^96)`; fees split with the
  share count before the decrease; the LP's pending fees on all its shares; storage updated before any
  transfer; the base delivered stays in the hook for the underwriter. Events `FeesCollected`, `Exercised`,
  `LpFeesPaid` in that order.
- `settleTerm` (section 5.8): Expired, or Live with no shares left; the PoolManager is not called when no
  shares are left.
- `withdraw` in the Settled phase (section 5.5): pro-rata principal, rounded down, plus pending fees.
- `claim` (section 5.9): exactly the unused escrow, purchased base still held after optional early deliveries, and `feesPaid0/1`, in kind.
- The fee split of section 6.6 for activated terms: `toUnderwriter_c = mulDiv(f_c, sharePips, PIPS)`,
  `feesEarned`/`feesPaid` recorded, the LPs' part into the wrapping accumulator.
- `previewExercise`: the removal amounts of section 6.3 at the current price with the PoolManager's rounding,
  and the floor payment for the base.
- `NotImplemented()` is gone.

Fix round 1 (findings of a review of the implementation; each finding first got a test that failed on
the old code or, for a test-adequacy finding, the missing test, checked against a mutation of the hook):

- money-1 (mechanism, accepted): a depositor could fill `maxLiquidity`, leave in the last second of the
  deposit window and underwrite a one-unit leftover for about one wei, holding the term slot until expiry.
  Fixed with `withdrawEnd` (withdrawals in the Deposit phase close halfway through the window, new error
  `WithdrawalsClosed`) and `minLiquidity` (new `TermParams` and `Term` field; a term below it at
  `depositEnd` is Void; `InvalidLiquidityCap` also when `minLiquidity > maxLiquidity`). `TermOpened` carries
  both. SPEC.md changed (Deviation 11). Tests: `test_attack_capSquat_leavesInTimeOrStays`,
  `test_attack_capSquat_leftoverUnitIsVoid`, `test_withdraw_closesHalfwayThroughDepositWindow`,
  `test_minLiquidity_voidBelowAuctionAt`, additions to `test_openTerm_limits_timingShareCap` and
  `test_openTerm_storesConfigAndEmits`; the stateful handler opens terms with and without a minimum and
  respects `withdrawEnd`.
- tests-1: `test_lpFeeAccumulator_wrapsInEveryCollection` (wrap inside deposit, withdraw, underwrite,
  exercise and settleTerm). Removing either `unchecked` block now fails it (no test failed before).
- tests-2: `test_settle_earlyFreezesTheRecord`. Removing `!t.settled` from `afterSwap` now fails it (no
  test failed before).
- tests-3: `testFuzz_escrowCoversEveryExercise` exercises below, inside and above the range and ends at the
  lowest price with exact `floorPayout`; `test_escrowCoversEveryExercise_largeRelease`. An over-release of
  0.1% of the excess is now caught by the fuzz test too.
- tests-4: `test_attack_lpDumpsThenExercises_costsTheAttacker` asserts A's shares, the position's liquidity
  and A's settled amounts against the baseline instead of a formula compared with itself.
- tests-5: `PriceExtremes.t.sol` (four tests per token order).
- tests-6: `test_I14_record` asserts `extremeTick == 0` right after the swap before activation. Removing
  the activation check from `afterSwap` now fails it.

## Not done

Nothing in the specification is left unimplemented. Out of scope by the specification itself: everything in
section 1.2 (non-goals), a deployment script with CREATE2 salt mining, gas optimisation and an audit.

## Deviations

From SPEC.md:

1. `FloorMath` holds more than the formulas of section 6 that the hook pays with: the auction offer, the LP
   fee accumulator, the underwriter's fee part, the pro-rata settlement share and `removalAmounts`, so the
   hook keeps no arithmetic of its own. `removalAmounts` restates section 6.3 and is used only by the view
   `previewExercise`; every payout uses the amounts the PoolManager returns. No formula changed.
2. `invariant_fundingAndShares` is declared in each concrete test contract (base = currency0, base =
   currency1) and calls a shared `_checkInvariants`, because forge's inline configuration (64 runs, depth 80,
   fail on revert) is not applied to inherited test functions. The checks are those of section 10.3.
3. In the stateful handler, `openTerm` also makes a first deposit, and a swap whose random target equals the
   current price steps 60 ticks towards the middle instead of doing nothing. Without these, a run of 80 calls
   occasionally contained no deposit or no successful swap, and `afterInvariant` (which asserts that both
   happened) failed for a reason unrelated to the hook. Even so a run of 80 calls among eleven actions
   contains no swap about once in two thousand runs (seen once in fix round 1); `afterInvariant` now makes
   one swap before the drain when the run made none, so every drain follows a swap.
4. The stateful test's dust bound counts every hook call (2 units each, plus 2) rather than only collections,
   withdrawals, exercises and claims; the extra calls are deposits, fills and settlements (each of which is
   also a collection) and releases. The per-test dust checks elsewhere use the specification's count.
5. `test_outsideLiquidity_dilutesUnderwriterFees` uses ten pairs of fixed-size swaps (2e18 exact input each
   way) as "the same swaps". Swaps defined by a target price would not show dilution: with the price path
   fixed, the fee growth per unit of liquidity is the same whatever other liquidity is in range, so the
   hook's position would earn exactly the same fees. With fixed trade sizes the test asserts that the hook's
   `feesEarned` plus the stranger's fees equal the undiluted `feesEarned` within 20 units, and that the
   underwriter's credit falls by more than half.
6. Gas of the hook's functions is measured with `vm.lastCallGas()` in `--isolate` mode rather than with
   `--gas-report`: the fixture places the hook with `deployCodeTo` (etched code), which the gas report does
   not list. The cheatcode is read with a raw static call because the installed forge-std declares a longer
   `Gas` struct than the forge binary in use (1.3.5) returns.

From the stage-1 brief (the brief was written against an earlier version of the specification; the
specification was followed, and the tests check what it says instead):

7. "Partial fills by several underwriters and the single clearing share": the specification removed partial
   fills (non-goal 14, D5, finding abuse-1). `test_underwrite_severalCandidates_oneFullFillOneShare` shows
   several candidates, one full fill and one share.
8. "Activation mints exactly once and at the expected liquidity": liquidity is added at each deposit (D3, Q2).
   `test_activation_touchesThePositionOnce_liquidityUnchanged` checks the `ModifyLiquidity` events.
9. "Activation fails or adapts if the pool price moved": `underwrite` reads no price (D5 (e)).
   `test_activation_afterPriceMovedBelowRange` / `...AboveRange` show the fill succeeding and the record.
10. Test names: the tests of section 10.2 are present under their names, with these splits:
    `test_openTerm_limits` is `..._timingShareCap`, `..._rangeShape`, `..._boundaryDistances` and
    `test_openTerm_floorPriceTooSmall` (with `test_openTerm_poolNotInitialized`);
    `test_deposit_exactAmountsAndShares` is `test_lpShares_exactToTheWei_severalLps`;
    `test_swap_matchesPoolWithoutHook` is `..._throughAFullTerm` and `..._voidTerm`;
    `test_void_whenNobodyUnderwrites` is `..._refundsEveryoneExactly`. Stage 2 adds `test_I1_...` to
    `test_I17_...` (one per invariant, as the stage-2 brief asked) next to the tests of section 10.

From SPEC.md, changed in fix round 1 (SPEC.md was updated; the code follows the updated text):

11. `TermParams` and `Term` gain `minLiquidity`, `Term` gains `withdrawEnd`, `TermOpened` gains both, and the
    error `WithdrawalsClosed()` is new (finding money-1). The phase function returns Void at `depositEnd`
    when `totalShares < minLiquidity`; `withdraw` in the Deposit phase reverts from `withdrawEnd =
    depositEnd − (depositEnd − openTerm time) / 2`. Reason: with withdrawals open until `depositEnd` and no
    minimum size, a depositor could fill the cap, leave when nobody could take its place, and activate a
    one-unit leftover for about one wei of escrow, holding the single term slot for up to 30 days. A fixed
    half-window rule was chosen over a curator parameter for the cutoff to keep `TermParams` small; the
    minimum size is a parameter because the right size depends on the pool. Sections 3.3, 4.1, 4.2, 5.3,
    5.5, 5.11, 8, 10.2, 10.3, I10, Q1, Q3, D10, the known weak points and a "Fix round 1" table under
    "Review dispositions" were updated. Residual risk (Q3): a depositor that keeps every place until
    `depositEnd` still keeps others out of that term, as a real LP with its liquidity exposed.

Observations, not deviations:

- After every share has been exercised with the position holding only base, the remaining escrow is the
  rounding of the target (at most 2 units observed) and `releasableEscrow` returns it; anyone may release
  it, always to the underwriter (`test_attack_strangerTakesNothing`). This is the behaviour section 6.2 and
  5.6a describe.
- The scenario table reproduces the specification's floating-point estimates to within 0.1 percentage point
  in every cell (RESULT.md).

No change to `src/common`, `test/common`, `foundry.toml` or `lib/` was needed. Stateful runs write their
failure records to `cache/invariant/failures/StatefulTest_*` (forge's default location, outside the profile's
cache folder).
