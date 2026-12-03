# FloorRange: result

FloorRange is a Uniswap v4 hook in which liquidity providers (LPs) pay for a price floor under their
position with a share of the swap fees that position earns. For each term one underwriter escrows, in the
quote token, the floor price times the most base tokens the range can hold, and is paid a share of the
range's fees set by a rising-offer auction. Once funded and before expiry, an LP can hand over the base tokens its share of
the position holds and receive the floor price for each one from the escrow, in the same transaction.

The contract tests run against the real PoolManager (v4-core under `lib/`) for both token orders with
`FOUNDRY_PROFILE=floorrange forge test`. The linked Anvil replays record separately signed wallet transactions. The specification is `SPEC.md`; `PROGRESS.md` lists the
files and every deviation.

Original prototype check, 2026-11-18 (forge 1.3.5, solc 0.8.26, no via-IR): `FOUNDRY_PROFILE=floorrange forge
clean`, `forge build` (103 files, compiler run successful, no compiler warnings; the linter reports five
`divide-before-multiply` warnings, all in test helpers that round ticks to multiples of 60
(`Setup.t.sol` lines 512 and 518, `Stateful.t.sol` lines 342 and 346), and 20
`screaming-snake-case-immutable` style notes), then `forge test -vv`: **26 suites, 204 tests, 204 passed,
0 failed, 0 skipped.** The December 3 run reproduced the scenario table. The lifecycle gas table records
the original build, while the swap overhead table reflects the current callback.

The FloorRange profile passes 240 tests. Hook runtime is 23,469 bytes and the
account-aware lens is 4,249 bytes (Solidity 0.8.26, Cancun, optimizer 800). The swap overhead
table below uses the current pool-state reader.

## Underwriter settlement and final claim

A writer can settle and collect in one transaction after every share has exercised or the term has expired. If a different account settles first, the writer can send the same call and collect its unpaid balance. The return values include unused escrow, purchased base still owed after any early collection, and fees in both currencies. LPs withdraw their remaining shares and fees normally. At revision `2b748f7`, the entry point added 195 runtime bytes. The current hook has 1,107 bytes of EIP-170 headroom. [Contract and gas study](../../research/v4-term-replay/README.md#paying-settlement-and-collecting-in-one-transaction)

A paired local measurement at `2b748f7` used 124,857 gas after full exercise and 401,704 gas at expiry without exercise. The corresponding two signed calls used 155,121 and 455,371 gas. Relative to the preceding build, separate settlement used 36 additional gas, separate claim used 93 additional gas, and guarded funding used 167,485 gas in the matched fixture. The current pool-state reader preserves those settlement and claim costs and makes guarded funding 599 gas cheaper. Both token orders passed tests for early base and escrow withdrawals, unauthorized callers, repeated calls, a settlement race, and withdrawal of remaining LP principal and fees. [Regression tests](../../test/floorrange/SettleAndClaim.t.sol) · [Signed gas evidence](../../research/v4-term-replay/atomic-writer-gas.json)

## Underwriting with an entry price limit

An underwriter can now decline to lock its quote if the price of base has already fallen below its
signed minimum. In a paired v4 test, a 1,000-liquidity term is quoted before a trade moves base from
1 to roughly 0.75. At the lower price, an unguarded writer is filled and an immediate LP exercise
transfers **14.236246 quote** of principal value to the LP at that spot. With the floor price as the
signed minimum, the writer keeps its entire quote balance, no escrow arrives, and the auction stays
open. When spot recovers sufficiently the same guarded call fills at a 26.5% fee share. Both currency
orders give the same measured transfer. The test compares an LP and a writer who would choose different
actions. It does not estimate the frequency or the probability of this price move.

| Underwriter call in the isolated fee-bearing fixture | Base = currency0 | Base = currency1 |
| --- | ---: | ---: |
| Existing fill without a price limit | 223,644 | 223,115 |
| Guarded fill at the exact minimum | 225,184 | 225,008 |
| Guarded attempt below the minimum | 42,157 | 42,510 |
| Rejected implementation checking only at final activation, failed attempt | 221,257 | 221,081 |

The checks before funding and at activation cut the gas of a stale attempt by over 178,000 relative to
the final-check-only candidate. A successful guarded fill adds 1,540 or 1,893 gas versus an unguarded
fill in this fixture. Ordinary traders do not run this code. The observed price comes from the
pool's current state at the instant checked; available market depth and future price moves determine
what the underwriter can ultimately receive.

```sh
FOUNDRY_PROFILE=floorrange forge test --offline --isolate --match-test 'test_(underwriteWithMinPrice|gas_underwritingAtQuotedSpot)' -vv
```

## Underwriter inventory after a partial exercise

An LP exercised 1,000 of the term's 2,000 liquidity units. The underwriter paid the floor and acquired
84.020495 BASE. The remaining LP continued to hold a fully funded floor. With `claimPurchasedBase`,
the underwriter received those tokens before expiry and could sell them in a separate v4 pool.
Following the final-claim route left the same tokens in the hook until settlement.

| Executed sale of the same inventory | Proceeds after venue fees and price impact (QUOTE) |
| --- | ---: |
| Collect early and sell near 0.75 | 62.825647 |
| Wait and sell after a fall to 0.50 | 41.883208 |
| Wait and sell after a recovery to 1.00 | 83.767732 |

Both token orders produced these amounts. Each branch used an independently funded pool with
`1e25` raw liquidity, a 0.30% fee and 18-decimal tokens. The tests verify identical remaining-LP
payouts, quote escrow returns and underwriter fee distributions across branches. A separate test
exercises successive claims and expiry across two terms. These paths illustrate the underwriter's
choice of sale time. Actual sale proceeds depend on available liquidity and the market path.

The following measurements compare the same pre-change commit `517b540` with this implementation.
The signed local Anvil demo used base as currency0. The partial-exercise and early-delivery figures
come from the isolated Foundry lifecycle with each call priced as a separate transaction.

| Operation | Before (gas) | After (gas) |
| --- | ---: | ---: |
| Full LP exercise, Anvil | 449,382 | 449,404 |
| Settle after full exercise, Anvil | 36,215 | 36,215 |
| Final underwriter claim after full exercise, no early pull, Anvil | 116,510 | 118,799 |
| Partial exercise below floor, currency0 / currency1 as base | 268,015 / 267,729 | 268,037 / 267,751 |
| Partial exercise inside range, currency0 / currency1 as base | 220,510 / 220,501 | 220,532 / 220,523 |
| First optional delivery, initially empty base wallet, currency0 / currency1 | — | 89,779 / 89,789 |
| Subsequent delivery into a funded wallet, currency0 / currency1 | — | 55,579 / 55,589 |

For a 1 gwei gas price and a hypothetical exchange rate of 3,000 QUOTE per native token, the largest
measured delivery costs 0.2694 QUOTE. For this lot that is 0.00321 QUOTE per BASE. At those assumed
prices the falling-path difference of 20.9424 QUOTE covers the extra delivery cost, while the recovery
path favors waiting by 20.9421 QUOTE before gas. At the same exchange rate, the illustrated downside
difference covers the measured delivery up to about 77.7 gwei. Only the early delivery transaction is priced in
this threshold. Either sale also needs spot execution, and chains that charge separate data fees can
cost more. To reproduce, run `FOUNDRY_PROFILE=floorrange forge test --match-contract PurchasedBaseTest -vv`
and `FOUNDRY_PROFILE=floorrange forge test --match-contract GasTest --isolate -vv`.

## LP exercise receipt

`FloorRangeLens` reports the floor payment, removed principal and both fee currencies in one read. An
LP can preview a partial exit and see the full fee payment due on its existing shares, including fees
still in the v4 pool. `ExerciseReceipt.t.sol` compares the quote with actual wallet balance changes in
both token orders and checks that only principal counts toward the exercise's minimum quote output.
It covers two depositors, repeated partial exits, in-range and out-of-range prices, ownership and the
last second of cover. The receipt tests also check the largest signed 128-bit pool delta and one unit
above it per currency. `FeeWrap.t.sol` compares the receipt with both wallet balance changes on the
exercise that wraps the LP fee accumulators. Run `FOUNDRY_PROFILE=floorrange forge test --match-path 'test/floorrange/ExerciseReceipt.t.sol'`.

## What the prototype proves

With exact integer assertions, for the base token as `currency0` and as `currency1`:

1. **A term cannot become live without the whole floor held in quote tokens by the hook.** The one
   `underwrite` call pulls exactly `escrowRequired(totalShares)` (computed independently in the tests) and
   activates the term in the same call; before it `escrowTotal == 0`; it cannot happen before the auction,
   at or after its end, or after the caller's deadline (I2, I8).
2. **Exercise is delivery against payment in one call, and never pays less than the floor.** An exercise
   of `l` shares pays exactly the PoolManager's removal amount in quote plus
   `mulDiv(baseDelivered, floorPriceX96, 2^96)`, at ten prices from above the range down to the lowest price
   the pool allows. When the position holds only base, the LP receives exactly `floorPayout(l)`; at any price
   it receives at least `floorPayout(l) - (floorPriceX96 >> 96) - 2`, and the call never reverts with that
   bound as `minQuoteOut` (I4, I5; fuzzed over liquidity and price, around a base price of 1, of about
   4.9e8, where one base unit is worth many quote units, and at the smallest floor price the hook accepts).
3. **The escrow can never pay out more than it holds and always pays every possible exercise.** Every LP,
   including one holding a single unit of liquidity, exercising everything at the lowest pool price; exercise
   in seven pieces of odd sizes; exercise inside the range; at the last second of the term (succeeds) and one
   second later (`WrongPhase(Expired)`); random sequences of partial exercises at random prices below,
   inside and above the range with releases in between, then full exercises at the lowest price (fuzzed); 5,120 random handler
   calls over twelve kinds of action and several terms per token order (stateful: a call whose
   precondition does not hold returns without acting, the random runs assert only that deposits and swaps
   happened, and a deterministic companion test shows that every kind of action succeeds through the
   handler). In every case the sum paid stays within the escrow, the remaining escrow covers the floor
   payout of every share left, and after a release it equals `escrowRequired(totalShares)` exactly (I2).
4. **Everybody ends with exactly what the specification says.** The underwriter ends with exactly its
   balance before the term minus the escrow, plus the release, plus the unused escrow, plus the base tokens
   it bought, plus its fee share in each currency. Each LP ends with exactly its balance before the term
   minus its deposit, plus what each exercise paid, plus its settled pro-rata principal, plus its fees
   (`test_settle_andClaims_exact`). After all parties have withdrawn and claimed, the hook holds at most two
   units of rounding dust per collection, withdrawal, exercise and claim (I3, I11).
5. **The fee share is bounded and exact.** Every collection after activation credits the underwriter exactly
   `mulDiv(f, sharePips, PIPS)`, never more than half; collections before activation and in a void term
   credit it nothing; its claim is exactly `feesPaid` (I6, I7; fuzzed over share bounds, fill time and trade
   size).
6. **Moving the pool price around a state change takes nobody's funds.** Sandwiching a deposit is stopped by
   its amount caps; sandwiching an exercise is stopped by `minQuoteOut` (and a loose bound still pays the
   floor); pushing the price before `settleTerm` leaves the LPs with more value at the fair price and the
   attacker with less; `underwrite`, withdrawals after settlement and the claim pay the same whatever the
   price; an LP that dumps base into the range, exercises at the floor and buys back ends worse off than
   doing nothing, while the other LP keeps exactly its principal at the fair price plus fees and the
   underwriter buys base for less than it is worth. In every attack that moves value the tests assert
   that the attacker ends with strictly less value at the fair price than it started with (around
   settlement: at least as much less as the LPs gained); the others change no payout. The tests do not
   assert that the loss is at least the attacker's swap fees.
7. **Reentrancy fails.** A quote token that calls back into the hook on every transfer the hook makes tries
   all nine state-changing functions during `deposit`, `underwrite`, `exercise`, `withdraw` and `claim`;
   every nested call reverts with `Reentrancy` and the outer call completes. Calling the hook from inside
   another contract's PoolManager unlock reverts with `AlreadyUnlocked`.
8. **The record is the sum of the events.** `termRecord` equals the sums of the term's events after
   `TermActivated`, includes fees accrued between expiry and settlement, excludes the LP-only collections
   before activation, and `floorReached` / `extremeTick` follow only swaps of the live window, which ends at
   expiry or at an early settlement (I14).
9. **The LP fee accumulator wraps safely.** Donations of about 2^126 to a single unit of liquidity drive
   it past 2^256 inside `deposit`, `withdraw`, `underwrite`, `exercise` and `settleTerm`; every party is
   still paid exactly and the hook ends with dust (section 6.6).
10. **A depositor cannot fill the term and leave when nobody can take its place.** Withdrawals in the deposit
   window close halfway through it, and a term below the curator's minimum size at `depositEnd` is void, so
   a one-unit leftover cannot be underwritten for one wei to hold the term slot (fix round 1).
11. **Swaps are untouched.** Through a whole term, including an exercise and the settlement mirrored in a pool
   without a hook, every swap returns the same `BalanceDelta` as that pool (I13). The hook adds about
   8,500 to 8,700 gas to a swap when measured inside one test transaction, and about 11,000 (record only
   read) to 14,100 (record written) when each swap is its own transaction (`--isolate`); see Gas.
12. **The trade-off in numbers** (scenario table below): when the price ends where it started, the floor costs
    the LP 0.58 percentage points of its deposit value in fees (+1.61% instead of +2.19%); when it falls 25%
    and stays there, the LP loses 4.58% instead of 21.35%; when it falls 25% and recovers, the LP that
    exercised at the low loses 4.35% and the one that waited gains 1.83%.

## What the prototype does not prove

- **Demand.** Nothing shows that underwriters would accept a variable, dilutable fee share as their only
  income, or that LPs would deposit. The table shows three price paths, not a market.
- **Fair pricing of the cover.** The fee share is set by an auction among whoever shows up; insured LPs can
  divert most of the underwriter's income to liquidity they add outside the hook (non-goal 16, shown in
  `test_outsideLiquidity_dilutesUnderwriterFees`: the underwriter's credit fell by more than half).
- **That LPs stay for the term.** An LP can leave a live term at any market price for round-trip swap fees by
  pushing the price above the range and exercising (Q1, shown in `test_earlyExit_manufactured_andEscrowRelease`).
  The freed escrow is released to the underwriter, but a tiny remaining holding keeps the single term slot
  occupied until expiry.
- **That a large depositor cannot keep others out.** The liquidity cap is first come, first served: a
  depositor that takes every place and stays until `depositEnd` keeps other LPs out of that term, at the
  cost of exposing its liquidity (Q3).
- **Protection of `openTerm` and `deposit` against a price moved for free while the pool has no liquidity in
  range** (non-goal 15): they can be made to revert; recovery needs a contract account.
- **Behaviour with non-standard tokens** (fee-on-transfer, rebasing, callbacks), native currency, dynamic
  fees, several pools or overlapping terms: all out of scope.
- **Capital efficiency.** The escrow is idle and about 94% of the value the LPs deposit.
- **Production safety.** The prototype has had neither an audit nor formal verification. The [local demo](../../demo/floorrange/README.md) deploys the hook using CREATE2 on Anvil, and the [gas measurements](#gas) compare the optimized swap callback with its predecessor.
  Attack tests cover the manipulations listed in section 4.3 within single blocks; they are not a general
  analysis of transaction ordering.
- **That the record measures the market.** `floorReached` says a swap ended at that tick; anyone can pay
  for such a swap.

## Scenario table

`FOUNDRY_PROFILE=floorrange forge test --match-test test_scenarioTable -vv`. One LP deposits 1,000e18
liquidity in `[-840, 840]` through the hook (pool A); the same liquidity sits in the same range of a pool
without a hook (pool B). The underwriter fills at 1,980 s into the one-hour auction: 26.5%. Ten round trips
between +300 and -300 ticks, then back to 1, all while the term is live. Value = quote + base x the final
price; amounts in whole tokens, four decimals; changes in basis points. Printed after every exact assertion
of section 10.4 passed.

### Base token is currency0

```
FloorRange scenario, base is currency0. Liquidity 1,000e18 in [-840, 840], fill at 26.5%. Value = quote + base x final price.
Value deposited by the LP (at price 1): 82.2564; escrow placed: 77.2513
```

| Ending | LP+floor quote | LP+floor base | LP+floor value | vs deposit (bps) | No-floor quote | No-floor base | No-floor value | vs deposit (bps) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A  (stays at 1) | 41.7916 | 41.7916 | 83.5833 | +161 | 42.0309 | 42.0309 | 84.0618 | +219 |
| B  (falls to 0.75) | 77.9148 | 0.7583 | 78.4836 | -458 | 0.9026 | 85.0522 | 64.6918 | -2135 |
| C1 (0.75 then 1, exercised) | 77.9148 | 0.7583 | 78.6732 | -435 | 42.1546 | 42.1599 | 84.3146 | +250 |
| C2 (0.75 then 1, not exercised) | 41.8826 | 41.8865 | 83.7691 | +183 | 42.1546 | 42.1599 | 84.3146 | +250 |

| Ending | UW escrow back | UW base bought | UW fees quote | UW fees base | UW result at mark | UW result / escrow (bps) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A  (stays at 1) | 77.2513 | 0.0000 | 0.2392 | 0.2392 | +0.4784 | +61 |
| B  (falls to 0.75) | 0.0000 | 84.0204 | 0.2392 | 0.2734 | -13.7917 | -1785 |
| C1 (0.75 then 1, exercised) | 0.0000 | 84.0204 | 0.2392 | 0.2734 | +7.2817 | +942 |
| C2 (0.75 then 1, not exercised) | 77.2513 | 0.0000 | 0.2720 | 0.2734 | +0.5454 | +70 |

| Ending | feesEarned0 | feesEarned1 | feesPaid0 | feesPaid1 | Fees paid, value at mark | floorReached | baseBought | escrowPaid |
| --- | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: |
| A  (stays at 1) | 0.9026 | 0.9026 | 0.2392 | 0.2392 | 0.4784 | no | 0.0000 | 0.0000 |
| B  (falls to 0.75) | 1.0317 | 0.9026 | 0.2734 | 0.2392 | 0.4442 | yes | 84.0204 | 77.2513 |
| C1 (0.75 then 1, exercised) | 1.0317 | 0.9026 | 0.2734 | 0.2392 | 0.5126 | yes | 84.0204 | 77.2513 |
| C2 (0.75 then 1, not exercised) | 1.0317 | 1.0264 | 0.2734 | 0.2720 | 0.5454 | yes | 0.0000 | 0.0000 |

### Base token is currency1

```
FloorRange scenario, base is currency1. Liquidity 1,000e18 in [-840, 840], fill at 26.5%. Value = quote + base x final price.
Value deposited by the LP (at price 1): 82.2564; escrow placed: 77.2513
```

| Ending | LP+floor quote | LP+floor base | LP+floor value | vs deposit (bps) | No-floor quote | No-floor base | No-floor value | vs deposit (bps) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A  (stays at 1) | 41.7916 | 41.7916 | 83.5833 | +161 | 42.0309 | 42.0309 | 84.0618 | +219 |
| B  (falls to 0.75) | 77.9148 | 0.7583 | 78.4836 | -458 | 0.9026 | 85.0522 | 64.6918 | -2135 |
| C1 (0.75 then 1, exercised) | 77.9148 | 0.7583 | 78.6732 | -435 | 42.1546 | 42.1599 | 84.3146 | +250 |
| C2 (0.75 then 1, not exercised) | 41.8826 | 41.8865 | 83.7691 | +183 | 42.1546 | 42.1599 | 84.3146 | +250 |

| Ending | UW escrow back | UW base bought | UW fees quote | UW fees base | UW result at mark | UW result / escrow (bps) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A  (stays at 1) | 77.2513 | 0.0000 | 0.2392 | 0.2392 | +0.4784 | +61 |
| B  (falls to 0.75) | 0.0000 | 84.0204 | 0.2392 | 0.2734 | -13.7917 | -1785 |
| C1 (0.75 then 1, exercised) | 0.0000 | 84.0204 | 0.2392 | 0.2734 | +7.2817 | +942 |
| C2 (0.75 then 1, not exercised) | 77.2513 | 0.0000 | 0.2720 | 0.2734 | +0.5454 | +70 |

| Ending | feesEarned0 | feesEarned1 | feesPaid0 | feesPaid1 | Fees paid, value at mark | floorReached | baseBought | escrowPaid |
| --- | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: |
| A  (stays at 1) | 0.9026 | 0.9026 | 0.2392 | 0.2392 | 0.4784 | no | 0.0000 | 0.0000 |
| B  (falls to 0.75) | 0.9026 | 1.0317 | 0.2392 | 0.2734 | 0.4442 | yes | 84.0204 | 77.2513 |
| C1 (0.75 then 1, exercised) | 0.9026 | 1.0317 | 0.2392 | 0.2734 | 0.5126 | yes | 84.0204 | 77.2513 |
| C2 (0.75 then 1, not exercised) | 1.0264 | 1.0317 | 0.2720 | 0.2734 | 0.5454 | yes | 0.0000 | 0.0000 |

The two token orders give the same results; only the currency columns of the fee record swap, because the
fees of the fall to 0.75 are paid in the base token.

Reading the table:

- The specification's floating-point estimates (A +1.6 / +2.2 / +0.6%, B -4.6 / -21.4 / -17.9%,
  C1 -4.4 / +2.5 / +9.4%, C2 +1.8 / +2.5 / +0.7%) are matched to within 0.1 percentage point in every cell.
- In A and C2 the LP with the floor holds exactly the principal of pool B's position and 73.5% of its fees
  (26.5% went to the underwriter; asserted to the unit).
- In B the LP sold `maxBase(1,000e18)` = 84.0204 base at the floor price 0.9194 for exactly 77.2513 quote,
  the whole escrow; pool B's position ended as exactly those 84.0204 base (plus fees), worth 64.69 at 0.75.
- In C1 the LP exercised at the low and missed the recovery (-4.35% against +2.50%); the underwriter, who
  bought at 0.9194 what is worth 1.0 at the end, gains 9.42% of its escrow. In C2 the floor was reached but
  not used, and the LP pays only the fee share.
- The underwriter's fee income is 0.6% to 0.7% of its escrow over the term in A and C2, and it carries
  the whole loss of B: -17.85% of the escrow.
- The LP's base in B and C1 (0.7583) is its fee share of the fall to 0.75, paid in the base token.

## Gas

`test_gas_lifecycle` logs the gas of every user function over one representative term. The first two
columns are each call in its own transaction (`FOUNDRY_PROFILE=floorrange forge test --match-test test_gas_
--isolate -vv`: storage is priced as in a fresh transaction, and the numbers include the 21,000 intrinsic gas
and calldata). The last column is what the plain `forge test -vv` run logs: the whole test is one
transaction, so accounts and slots touched earlier in it are warm and no intrinsic gas is counted. Those
numbers are lower and are not what a user pays.

| Call | `--isolate`, base = currency0 | `--isolate`, base = currency1 | plain run, base = currency0 |
| --- | ---: | ---: | ---: |
| `openTerm` | 156,748 | 157,091 | 136,684 |
| `deposit`, first of the term (initialises both ticks) | 335,161 | 335,161 | 298,221 |
| `deposit`, collects fees for the earlier LP | 363,790 | 363,790 | 273,050 |
| `withdraw` in the Deposit phase | 156,853 | 156,853 | 51,749 |
| `underwrite` (pull the escrow, collect fees, activate) | 148,490 | 147,969 | 85,334 |
| swap through the range, record written (router call) | 182,493 | 182,602 | 106,789 |
| `exercise` above the range (no base, plain exit, first write of the record fields) | 301,397 | 301,390 | 173,553 |
| `releaseEscrow` | 82,452 | 81,931 | 35,948 |
| `exercise` below the floor | 268,015 | 267,729 | 133,771 |
| `exercise` inside the range | 220,510 | 220,501 | 61,466 |
| `settleTerm` (removes the remaining liquidity) | 225,895 | 225,895 | 115,591 |
| `withdraw` in the Settled phase | 86,778 | 86,778 | 18,574 |
| `claim` | 82,310 | 82,299 | 19,706 |

Swap overhead of the hook while a term is live (`test_gas_swapWithAndWithoutHook`, 2e18 exact input through
the official swap router; before each measurement every touched account is made cold with `vm.cool`, and the
state is restored afterwards). In the plain run all measurements happen inside one test transaction, so the
record write is priced as a re-write of a slot already changed in it. With `--isolate` each swap is its own
transaction.

| Swap | Plain run: hooked | Plain run: no hook | Plain run: overhead | `--isolate`: hooked | `--isolate`: no hook | `--isolate`: overhead |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Base price down, record written (base = currency0) | 88,906 | 80,312 | 8,594 | 144,626 | 130,672 | 13,954 |
| Base price up, record skipped (base = currency0) | 76,009 | 73,388 | 2,621 | 129,109 | 123,928 | 5,181 |
| Base price down, record written (base = currency1) | 81,990 | 73,386 | 8,604 | 137,890 | 123,926 | 13,964 |
| Base price up, record skipped (base = currency1) | 76,877 | 74,256 | 2,621 | 129,797 | 124,616 | 5,181 |

Measured on December 3 with the same fixture as commit `50c3967`. In isolated transactions the previous
overhead on base-price increases was 11,042 and 11,052 gas respectively. Skipping the term and pool reads
saves 5,861 or 5,871 gas on those swaps. Compared with `f566c49`, the hook now computes its pool storage
slot once at deployment and decodes the current price and signed tick with v4's official `Slot0` library.
This saves the trader **295 gas on a live floorward swap** in both token orders. It saves the same amount
after a recovery when the trade approaches a previous extreme without reaching it. The two orders above
retain the same fills, fees and trader gas on the way up. The change also reduces runtime by 498 bytes.
`test_swapAwayFromFloor_skipsTermStorage` records storage accesses during actual exact-input and exact-output
trades in both token orders. It compares each trade to the same trade in the twin pool.

## Tests by invariant

204 tests in total: the 102 below, each run for base = currency0 and base = currency1 (I17); all 204
passed in the last run. Fuzz tests run 256 cases; the stateful test runs 64 sequences of 80 calls per token
order (5,120 calls, 0 reverts) and fails on any revert.

| Invariant | Dedicated test | Other tests that check it |
| --- | --- | --- |
| I1 Shares are liquidity | `test_I1_sharesAreLiquidity` | `test_lpShares_exactToTheWei_severalLps`, `test_withdraw_inDepositPhase`, `test_exercise_belowFloor_exact`, `test_secondTerm_isIndependent`, `test_activation_touchesThePositionOnce_liquidityUnchanged`, `invariant_fundingAndShares` |
| I2 Full funding | `test_I2_fullFunding` | `test_underwrite_fillsWholeTargetAndActivates`, `test_escrowTarget_isFloorPriceTimesMaxBase`, `test_exercise_belowFloor_exact`, `test_exercise_atSeveralPrices_exact`, `test_exercise_inSeveralPieces_neverOverpays`, `test_escrow_everyLpExercisesEverythingAtTheLowestPrice`, `test_earlyExit_manufactured_andEscrowRelease`, `test_settle_earlyWhenNoSharesLeft`, `test_views_agreeWithIndependentMath`, `testFuzz_escrowCoversEveryExercise`, `test_escrowCoversEveryExercise_largeRelease`, `invariant_fundingAndShares` |
| I3 Cash, not marks | `test_I3_cashNotMarks` | `test_settle_andClaims_exact`, `test_feeSplit_exact`, `test_escrow_everyLpExercisesEverythingAtTheLowestPrice`, `test_secondTerm_isIndependent`, `test_reentrancy_isBlocked`, `test_void_whenNobodyUnderwrites_refundsEveryoneExactly`, `test_lpFeeAccumulator_wrapsInEveryCollection`, `invariant_fundingAndShares` (with the `afterInvariant` drain) |
| I4 Delivery against payment | `test_I4_deliveryAgainstPayment` | `test_exercise_belowFloor_exact`, `test_exercise_insideRange_exact`, `test_exercise_aboveRange_succeedsWithoutDelivery`, `test_exercise_atSeveralPrices_exact`, `test_earlyExit_manufactured_andEscrowRelease` |
| I5 Floor bound | `test_I5_floorBound` | `test_exercise_belowFloor_exact`, `test_exercise_atSeveralPrices_exact`, `test_exercise_pushDownIsStoppedByMinQuoteOut`, `test_exercise_aboveRange_succeedsWithoutDelivery`, `test_views_agreeWithIndependentMath`, `testFuzz_exerciseNeverBelowFloor`, `test_I5_floorBound_highPrice`, `test_I5_floorBound_lowPrice`, `testFuzz_exerciseNeverBelowFloor_highPrice`, `testFuzz_exerciseNeverBelowFloor_lowPrice` |
| I6 Fee cap | `test_I6_feeCap` | `test_feesBeforeActivation_goToLpsOnly`, `test_feeSplit_exact`, `test_outsideLiquidity_dilutesUnderwriterFees`, `testFuzz_feeSplitNeverExceedsCap` |
| I7 Auction pricing | `test_I7_auctionPricing` | `test_auction_shareCurve`, `test_auction_flatCurveWhenMinEqualsMax`, `test_underwrite_fillsWholeTargetAndActivates`, `test_feeSplit_exact`, `testFuzz_feeSplitNeverExceedsCap` |
| I8 Activation | `test_I8_activation` | `test_underwrite_fillsWholeTargetAndActivates`, `test_underwrite_reverts`, `test_underwrite_severalCandidates_oneFullFillOneShare`, `test_attack_pushAroundUnderwrite_changesNothing`, `invariant_fundingAndShares` |
| I9 Void | `test_I9_void` | `test_void_whenNobodyUnderwrites_refundsEveryoneExactly`, `test_withdraw_inDepositPhase`, `test_minLiquidity_voidBelowAuctionAt`, `test_attack_capSquat_leftoverUnitIsVoid` |
| I10 Lock | `test_I10_lock` | `test_lock_noJoinNoLeave`, `test_withdraw_closesHalfwayThroughDepositWindow`, `test_attack_capSquat_leavesInTimeOrStays`, `test_deposit_reverts`, `test_exercise_reverts`, `test_settle_reverts`, `test_claim_reverts`, `test_underwrite_reverts`, `test_releaseEscrow_nothingBeforeAnyExit` |
| I11 Conservation at settlement | `test_I11_conservationAtSettlement` | `test_settle_andClaims_exact`, `test_exercise_lastSecondAndOneSecondLate` |
| I12 Curator | `test_I12_curator` (its configuration hash omits `minLiquidity` and `withdrawEnd`; the whole stored `Term` is compared in `test_openTerm_afterVoidTerms`) | `test_openTerm_onlyCurator`, `test_openTerm_limits_*`, `test_openTerm_floorPriceTooSmall`, `test_openTerm_onlyWhenPreviousTermFinished`, `test_openTerm_afterVoidTerms`, `test_void_whenNobodyDeposits`, `test_emptyPool_priceGrief`, `test_secondTerm_isIndependent` |
| I13 Swaps are untouched | `test_I13_swapsUntouched` | `test_swap_matchesPoolWithoutHook_throughAFullTerm`, `test_swap_matchesPoolWithoutHook_voidTerm`, `test_callbacks_onlyPoolManager` |
| I14 Record | `test_I14_record` | `test_termRecord_matchesEvents`, `test_afterSwap_recordsLowestBasePrice`, `test_activation_afterPriceMovedBelowRange`, `test_settle_earlyFreezesTheRecord` |
| I15 One pool | `test_I15_onePool` | `test_initialize_onlyTheOnePool`, `test_constructor_rejectsBadArguments` |
| I16 Permissions | `test_I16_permissions` | `test_permissions_matchAddressFlags` |
| I17 Both token orders | `test_I17_bothTokenOrders` | every test contract has a `_Base0` and a `_Base1` instance |

Tests that are not tied to one invariant: the price-manipulation attacks (`test_attack_sandwichDeposit_stoppedByAmountCaps`,
`test_attack_sandwichExercise_failsAndCostsTheAttacker`, `test_attack_pushAroundSettlement_costsTheAttacker`,
`test_attack_pushAroundUnderwrite_changesNothing`, `test_attack_pushAroundSettledClaims_changesNothing`,
`test_attack_lpDumpsThenExercises_costsTheAttacker`, `test_attack_strangerTakesNothing`), reentrancy
(`test_reentrancy_isBlocked`, `test_reentrancy_insideAnotherUnlockFails`), the exercise edge cases
(`test_exercise_lastSecondAndOneSecondLate`, `test_exercise_inSeveralPieces_neverOverpays`,
`test_escrow_everyLpExercisesEverythingAtTheLowestPrice`), `test_scenarioTable`, the stateful companion
`test_stateful_handlerReachesEveryAction`, `test_storage_hotSlotIsOneSlot`, `test_immutables_andPoolKey`,
`test_openTerm_storesConfigAndEmits`, `test_openTerm_poolNotInitialized`, `test_escrowTarget_matchesWorkedExample`,
`test_escrowRequired_isZeroWithoutShares`, `test_activation_afterPriceMovedAboveRange` and the gas tests.

## Deviations from the specification

The mechanism follows SPEC.md. Fix round 1 changed one rule, in SPEC.md and in the code together: a
minimum term size `minLiquidity` and a withdrawal cutoff `withdrawEnd` halfway through the deposit window
(finding money-1; new `TermParams`/`Term` fields, `TermOpened` arguments and the error `WithdrawalsClosed`).
The other deviations are in the tests and the tooling (details and reasons in `PROGRESS.md`):

1. `FloorMath` also holds the auction offer, the fee-split and accumulator formulas, the pro-rata share and
   the removal amounts used by `previewExercise`; no formula changed.
2. `invariant_fundingAndShares` is declared in each concrete test contract, because forge's inline run
   settings are not applied to inherited test functions.
3. The stateful handler's `openTerm` also makes a first deposit, its swap steps 60 ticks when the random
   target equals the current price, and `afterInvariant` makes one swap if a run made none, so that every
   run contains deposits and swaps.
4. The stateful test's dust bound counts every hook call, a slightly looser count than the specification's.
5. `test_outsideLiquidity_dilutesUnderwriterFees` uses fixed-size swaps: with swaps defined by a target price
   the hook's fees do not depend on other liquidity, so no dilution would show.
6. Gas of the hook's functions comes from `vm.lastCallGas()` in `--isolate` mode, because the etched hook is
   not listed by `--gas-report`.
7. Stage-1 deviations from the stage-1 brief (partial fills, minting at activation, price checks at
   activation, test names), all in favour of the specification.
8. The stateful run checks I1, I2, I3 and I8 after every call, but its random sequences assert only that
   deposits and swaps happened; that fills, exercises, releases, settlements and claims are reached is shown
   by the deterministic companion `test_stateful_handlerReachesEveryAction`, not by a count in the random
   runs.
