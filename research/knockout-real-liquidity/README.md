# Knock-out days against the real tick map, the real swap sizes and the real LP events (14 days)

**Headline.** On the 14 knock-out days of the committed histories (9 stock token-days on Robinhood Chain 4663, 5 ETH
days on Ethereum mainnet), each local v4 pool was seeded with the real v3 pool's tick map at the opening, every real
swap was replayed by its real input amount and direction, and (method `realLp`) every real Mint and Burn of the day
was replayed in log order. Where this replay tracks the real price, the committed fee model holds:

- **ETH, 5/5 days:** the local price stays within 3 to 8 ticks of the real price after every swap (48 ticks on
  2026-11-04), the outcome class is unchanged, and writer vs plain LP moves by -14.29 to +8.91 USDC (-6.29 to +3.64
  bp) from the committed uniform-background value. The plain LP's fee income after the knock-out, the quantity every
  verifier flagged as modelled, is 141.34 / 7.04 / 106.75 / 51.12 / 137.16 USDC here against 139.36 / 15.96 / 105.91
  / 51.10 / 123.88 committed. The 90-day writer means move by -0.09 USDC (A +45.70 -> +45.60, B +42.36 -> +42.27).
- **Stock, 5 of 9 token-days (SPCX 08-04, 08-07, 10-20, 11-23; NVDA 11-23):** still knock-outs, and writer vs plain
  moves by -2.79 to +1.19 USDG (at most 2.44 bp). Substituting these into the full-history means (and keeping the
  second driver's value on the other 4 days) gives SPCX writer A -10.48 and writer B -2.18 USDG a day, against
  -10.45 / -2.15 with the second driver's full replay; NVDA +22.25 / +21.99 against +22.24 / +21.98.
- **Stock, 4 of 9 token-days change class (SPCX 2026-08-12, 09-03, 10-02, 10-05): knock-out -> live exercise.**
  Replayed by amount, the local price never reaches the cap on these days; the real price went past the cap by
  552, 103, 20 and 95 ticks, and the local pools sit 35 to 354 ticks below the real price at the decision mark. The
  local pools carry the 100-token lot on top of the real liquidity, which on these thin pools is 3% to 77% of the
  real in-range liquidity, so the same real order flow moves the local price less through the range. Reported as
  is; nothing was tuned. On those days this method does not reproduce the event being studied, so it says nothing
  new about the writer after a knock-out there. A follow-up with 10-token and 1-token lots (addendum2, below)
  turns all 4 back into knock-outs.

Without the Mint/Burn replay (method `real`, the method as first pre-registered) the stock pools drift up to 1,578
ticks, because real LPs change the liquidity profile all day (the logged post-swap liquidity equals the opening
profile on 0.002% to 13% of swaps), and the writer-vs-plain differences it produces (-322.53 USDG on SPCX 09-03,
+33.38 USDC on ETH 09-11) are artefacts of that drift: with the LP events replayed, ETH 09-11 shrinks to -1.98 USDC; SPCX 09-03 no longer
knocks out under `realLp`, so it has no like-for-like figure (`realLp` minus committed there is +80.20 USDG, +56.99
bp, across a change of outcome class).
**This is not a blind test**: every outcome was known before `PREREG.json` was written.

## What was fixed in advance (`PREREG.json`)

- Written 2026-12-04T07:51:09Z (`date -u`) before any archive read or fork: the 14 days, the `committed` and `real`
  methods, the fee measurement, the report, no tuning.
- **Addendum** written 2026-12-04T08:19:08Z, after the first `committed`/`real` runs had been tabulated and before
  any `realLp` fork: the `realLp` method (the same plus every Mint/Burn), added because `real` drifted far on the
  stock pools. Its results are reported next to the other two; `real` is not dropped.
- **Addendum2** written 2026-12-04T09:01:59Z, after all of the above and the verifier's pass, and before any fork
  with a lot other than 100 tokens: `realLp` with 10-token and 1-token lots on the 4 changed SPCX days and two
  controls, with the prediction that the days return to knock-out and the drift shrinks if the lot is the cause.

## Method

`run_stock.py` and `run_eth.py` are copies of `research/stock-floor-second-driver/run.py` and
`research/eth-floor-everyday/run.py` (originals unchanged; they read the original folders' `PREREG.json` for pools,
tokens and the PoolManager). `sol/KRActor.sol` is a copy of their `SDActor.sol`. Boundaries, range, lot, schedule,
bid, holder rule, exits and metrics are untouched: 128 changed lines per driver, all in the background, the replay,
or added records. One `--method` flag selects:

| method | background on each of the three local pools | replay |
|---|---|---|
| `committed` | real `liquidity()` at the opening, uniform over [min path tick - 2000, max path tick + 2000] | every real swap that moved the price, as a price target |
| `real` | real v3 tick map at the opening, one position per segment between initialized ticks inside [min(path, range) - 4000, max + 4000] | every real swap by its real input amount (the positive log amount, fee included) and direction, no price limit |
| `realLp` | as `real`, on a finer grid (every opening initialized tick and every Mint/Burn edge of the day inside the span) | as `real`, plus every Mint and Burn in (block, logIndex) order, applied to all three pools on the grid segments it covers |

- **Tick map** (`tickmap.py`): `tickSpacing()`, every `tickBitmap` word of the whole tick range, `ticks(t).liquidityNet`
  of every initialized tick, at the opening block. Check: the sum of `liquidityNet` over initialized ticks at or below
  the opening tick equals `liquidity()` on 14/14 days, and the sum over all ticks is 0. 181 to 1,529 initialized
  ticks. The seeded profile at the opening tick equals the real `liquidity()`, and so does the local pools'
  `liquidity()` after seeding, on every day and method.
- **Tick spacing.** Every real pool has spacing 10. The local spacing (5 on ETH, NVDA and SPCX 08-04/08-07; 2 on
  SPCX 08-12 and later, chosen by the committed rule) divides 10, so every real initialized tick is a valid local tick and
  the map is exact, no rounding.
- **Mint/Burn** (`lpevents.py`): every Mint and Burn log of the pool in (opening, decision]; 31 to 1,317 mints and 61
  to 1,594 burns a day. Burns of amount 0 (fee pokes, 22 to 341 a day) are skipped; 4 events in all lay wholly outside the span
  (ETH 09-11: 2, ETH 10-31: 1, NVDA 11-23: 1) and were skipped; no grid segment went negative. They are owned by the replay actor, so it seeds the `realLp` background itself.
- **Drift** = local tick - real post-swap tick from the log, after every replayed swap, per pool; max, mean, last,
  and at the bid and decision marks.
- **Fees** = L x the change in `feeGrowthInside` of the lot range over a window, valued at the real decision price.
  Windows: deposit -> the replayed move after which hook A reads `KnockedOut` (snapshot taken inside the replay
  transaction), and that move -> the decision mark. The writers' position liquidity after the knock-out is 0 (read
  on every day). The writers' pre-knock-out fee is the plain LP's, because the three pools are identical through the
  latching move (A and B never differ; the first A-vs-plain difference comes after it, or never
  occurs, as on SPCX 2026-10-05 under `real`); the hook clears
  the range's ticks when it removes the writer's range, so a direct read after that move is not the writer's (it is
  recorded as `preKnockOut_directRead`). On days without a knock-out the window is deposit -> decision.
- **Holder rule and valuation** are the committed ones: the holder acts on the real decision price (above or below
  the strike), and every net is valued at the real decision price. A second valuation at the local plain pool's
  decision price is recorded (`atLocalPlainPrice`) for reference only.
- Speed only: before seeding, the zero value of every PoolManager slot the background will touch in these fresh
  pools is written with `anvil_setStorageAt`, so the fork does not fetch thousands of empty slots from the
  rate-limited archive. A test with and without it on SPCX 2026-11-23 gave identical records;
  that test's output was not kept, so this cannot be rechecked from the folder. The seeded local maps do equal the
  archive's (checked independently, see the verifier's notes).

## Per-day results (USDG on stock, USDC on ETH; C = committed, R = real, RL = realLp)

| token-day | outcome C / R / RL | writer A vs plain C / R / RL | writer B vs plain C / R / RL | plain LP fee after KO C / R / RL | writer fee before KO C / R / RL | max drift (ticks) R / RL | drift at decision R / RL |
|---|---|---|---|---|---|---|---|
| SPCX 2026-08-04 | KO / KO / KO | -29.58 / -3.70 / -29.16 | -35.75 / -9.86 / -35.32 | 196.65 / 170.77 / 196.22 | 135.47 / 89.06 / 127.71 | 458 / 221 | -161 / 12 |
| SPCX 2026-08-07 | KO / KO / KO | -689.52 / -687.80 / -692.31 | -267.12 / -265.40 / -269.91 | 2.05 / 0.33 / 4.83 | 111.76 / 109.50 / 97.23 | 545 / 641 | -194 / -591 |
| SPCX 2026-08-12 | KO / KO / live ex. | -618.88 / -584.06 / -635.93 | -350.96 / -316.14 / -368.01 | 42.99 / 8.17 / - | 144.46 / 145.18 / 156.15 | 296 / 613 | 42 / -354 |
| SPCX 2026-09-03 | KO / KO / live ex. | -562.31 / -884.83 / -482.11 | -407.45 / -729.98 / -327.26 | 84.86 / 402.81 / - | 103.36 / 49.81 / 303.45 | 1578 / 132 | -56 / -56 |
| SPCX 2026-10-02 | KO / KO / live ex. | -523.63 / -528.57 / -519.88 | -349.77 / -354.72 / -346.03 | 5.76 / 9.91 / - | 71.22 / 69.10 / 73.41 | 34 / 41 | 28 / -35 |
| SPCX 2026-10-05 | KO / KO / live ex. | -605.38 / -604.99 / -620.60 | -369.46 / -369.07 / -384.68 | 0.39 / 0.00 / - | 68.00 / 95.91 / 64.59 | 401 / 141 | 395 / -134 |
| SPCX 2026-10-20 | KO / KO / KO | -534.44 / -530.18 / -537.17 | -354.80 / -350.54 / -357.53 | 10.09 / 5.74 / 11.11 | 110.31 / 144.52 / 104.45 | 78 / 38 | 73 / -36 |
| SPCX 2026-11-23 | KO / KO / KO | -29.28 / -32.16 / -28.88 | -36.31 / -39.19 / -35.92 | 86.34 / 84.85 / 85.95 | 51.07 / 49.85 / 49.63 | 73 / 19 | 59 / -16 |
| NVDA 2026-11-23 | KO / KO / KO | -985.05 / -983.07 / -983.86 | -316.89 / -314.91 / -315.70 | 3.01 / 1.04 / 1.82 | 27.78 / 30.03 / 28.92 | 457 / 71 | 111 / 4 |
| ETH 2026-09-11 | KO / KO / KO | -393.75 / -360.38 / -395.73 | -336.33 / -302.96 / -338.31 | 139.36 / 105.97 / 141.34 | 87.23 / 90.35 / 86.86 | 44 / 3 | -2 / 1 |
| ETH 2026-09-18 | KO / KO / KO | -853.63 / -850.59 / -844.71 | -579.18 / -576.14 / -570.26 | 15.96 / 12.55 / 7.04 | 149.00 / 150.88 / 157.44 | 19 / 3 | -12 / 2 |
| ETH 2026-10-29 | KO / KO / KO | 1493.89 / 1488.68 / 1493.04 | 1481.36 / 1476.16 / 1480.51 | 105.91 / 111.11 / 106.75 | 19.94 / 18.88 / 19.87 | 277 / 6 | -136 / -1 |
| ETH 2026-10-31 | KO / KO / KO | 374.91 / 371.78 / 374.88 | 363.11 / 359.98 / 363.08 | 51.10 / 54.23 / 51.12 | 11.74 / 11.74 / 11.74 | 66 / 8 | -41 / -3 |
| ETH 2026-11-04 | KO / KO / KO | -892.37 / -866.25 / -906.66 | -644.39 / -618.27 / -658.68 | 123.88 / 97.76 / 137.16 | 105.49 / 139.21 / 105.36 | 69 / 48 | -2 / 33 |

Drift columns: the larger of hook A's pool and the plain pool (they differ only after the knock-out). The writers'
fee after the knock-out is 0 by construction on every knock-out row. On the 4 live-exercise rows the writer fee is
the whole day's and no plain-LP split exists. The full table per method and pool (holder nets, every fee field, drift
at the bid, conservation, lens) is `evidence/tables.md`; every number is in `evidence/summary.json` and the 42
per-day files `evidence/{committed,real,realLp}/<TOKEN>-<day>.json`.

**Holder results.** Holder A and B are identical in all three methods on every day whose class is unchanged (the
holder's value depends on the latch claim, the real decision price and the premium). On the 4 days that became live
exercises, holder A / B are 635.93 / 368.01 (SPCX 08-12), 482.11 / 327.26 (09-03), 519.88 / 346.03 (10-02), 620.60 /
384.68 (10-05) instead of the committed 575.89 / 307.97, 480.89 / 326.03, 518.66 / 344.81, 604.99 / 369.07.

### Checks, every day and method (42/42)

- Conservation: the sum of token deltas over every tracked account (PoolManager, hooks, lens, the three actors, both
  writers, both holders, deployer) is exactly 0 for both tokens; both hooks hold 0 ERC-6909 claims at the end.
- Lens quote = execution on every exercise transaction (34: 10 floor exercises in `committed`, 10 in `real`, and in
  `realLp` 6 floor exercises plus 8 on the 4 live-exercise days).
- Hook A and twin B returned identical `BalanceDelta`s on every replayed move (`mismatchAB` 0); no swap hit the
  TickMath price bound (local liquidity never ran out inside the span).
- The local pools' `liquidity()` after seeding equals the real opening `liquidity()` on all three pools (42/42).
- The `committed` method run here reproduces the committed evidence (`research/stock-floor-second-driver/evidence/run1`,
  `research/eth-floor-everyday/evidence/run1`) exactly: same outcome on 14/14 and difference 0.0 in premium, holder
  net and writer vs plain on both hooks. So the copied drivers did not change the committed method.
- Bid-mark drift is 0 ticks on every `realLp` day (the first two hours carry little flow).

## What the comparison does to the full-history writer means

Substituted like `research/stock-floor-everyday-full/README.md`: the knock-out days' writer-vs-plain values are
replaced, every other day keeps its committed value (USDG or USDC a day).

| token | writer | days | committed mean | 2nd driver substituted | real substituted | realLp substituted | realLp only where the class is unchanged (second driver elsewhere) |
|---|---|---:|---:|---:|---:|---:|---:|
| NVDA | A | 135 | +22.26 | +22.24 | +22.26 | +22.25 | +22.25 (1 day) |
| NVDA | B | 135 | +22.00 | +21.98 | +22.00 | +21.99 | +21.99 (1 day) |
| SPCX | A | 132 | -7.34 | -10.45 | -12.44 | -10.09 | -10.48 (4 days) |
| SPCX | B | 132 | +0.96 | -2.15 | -4.14 | -1.79 | -2.18 (4 days) |
| ETH | A | 90 | +45.70 | (= committed: already a full replay) | +46.30 | +45.60 | +45.60 (5 days) |
| ETH | B | 90 | +42.36 | (= committed) | +42.96 | +42.27 | +42.27 (5 days) |

The "realLp substituted" column also counts the 4 SPCX days that became live exercises (writer vs plain there is
minus the holder's gain); the last column keeps the second driver's knock-out value on those days and is the like-
for-like figure. Either way the second driver's correction stands: SPCX's no-floor writer is behind the plain LP on
average over 132 days (-2.15 to -2.18 USDG a day with the like-for-like substitution), and the floor writer minus the
no-floor writer (-8.30 USDG a day on SPCX) does not move, since the fees are the same for both writers.

## Lot-size test on the 4 changed days (`PREREG.json` addendum2)

Written 2026-12-04T09:01:59Z, after the three-method evidence and the verifier's pass, and before any fork with a
lot other than 100 tokens. The method is `realLp`, unchanged; only the lot of the two writers and of the plain LP
changes: 100 tokens (the committed files above), 10 and 1 (`KR_LOT_TOKENS`). Days: the 4 changed SPCX days and two
controls that knock out at 100 tokens. All 12 new forks are reported (`evidence/lot10/`, `evidence/lot1/`,
`evidence/lot-tables.md`, `evidence/lot-summary.json`). Drift is local minus real tick for the plain-LP pool; bp are
of the lot's opening value.

| day | lot (tokens) | outcome | drift at decision (ticks) | max drift | writer A vs plain (bp) | writer B vs plain (bp) | holder A - B (bp) |
|---|---|---|---|---|---|---|---|
| SPCX-2026-08-12 | 100 | liveExercise | -354 | 613 | -478.38 | -276.84 | +201.54 |
| SPCX-2026-08-12 | 10 | knockOut | -138 | 326 | -434.68 | -233.14 | +201.54 |
| SPCX-2026-08-12 | 1 | knockOut | -6 | 20 | -468.65 | -267.10 | +201.54 |
| SPCX-2026-09-03 | 100 | liveExercise | -56 | 132 | -342.59 | -232.55 | +110.04 |
| SPCX-2026-09-03 | 10 | knockOut | -50 | 119 | -413.36 | -303.32 | +110.04 |
| SPCX-2026-09-03 | 1 | knockOut | -43 | 112 | -492.58 | -382.54 | +110.04 |
| SPCX-2026-10-02 | 100 | liveExercise | -35 | 41 | -349.33 | -232.51 | +116.82 |
| SPCX-2026-10-02 | 10 | knockOut | -13 | 14 | -351.70 | -234.88 | +116.82 |
| SPCX-2026-10-02 | 1 | knockOut | -2 | 3 | -351.94 | -235.12 | +116.82 |
| SPCX-2026-10-05 | 100 | liveExercise | -134 | 141 | -389.69 | -241.55 | +148.14 |
| SPCX-2026-10-05 | 10 | knockOut | -17 | 19 | -380.82 | -232.68 | +148.14 |
| SPCX-2026-10-05 | 1 | knockOut | -7 | 7 | -380.18 | -232.04 | +148.14 |
| SPCX-2026-11-23 | 100 | knockOut | +9 | 15 | -21.99 | -27.34 | -5.36 |
| SPCX-2026-11-23 | 10 | knockOut | +1 | 2 | -22.09 | -27.45 | -5.36 |
| SPCX-2026-11-23 | 1 | knockOut | +0 | 1 | -22.28 | -27.64 | -5.36 |
| NVDA-2026-11-23 | 100 | knockOut | +4 | 71 | -726.22 | -233.03 | +493.20 |
| NVDA-2026-11-23 | 10 | knockOut | +0 | 8 | -724.88 | -231.68 | +493.20 |
| NVDA-2026-11-23 | 1 | knockOut | +0 | 1 | -727.12 | -233.92 | +493.20 |

- **All 4 changed days are knock-outs again at 10 tokens and at 1 token**; both controls stay knock-outs at every
  size. The lot is what turned these days into live exercises under `realLp`.
- **The drift shrinks with the lot on 3 of the 4 days** (decision mark: 08-12 -354 -> -138 -> -6 ticks, 10-02 -35 ->
  -13 -> -2, 10-05 -134 -> -17 -> -7). **On SPCX 09-03 it does not** (-56 -> -50 -> -43, maximum 132 -> 119 -> 112):
  that day knocks out again with a smaller lot, but its replay stays about 40 ticks below the real price whatever
  the lot, so the lot is not the main source of its drift. The second half of the prediction fails on that day.
- **With the 1-token lot the committed fee model is reproduced on 3 of the 4 days.** Writer A against the plain LP
  is -351.94 bp on 10-02 (committed -351.85), -380.18 bp on 10-05 (-380.13) and -468.65 bp on 08-12 (-465.55); the
  no-floor writer moves by the same amounts. On 09-03 it is -492.58 bp against -399.58 committed, on a replay that
  is 43 ticks off at the decision mark, so that figure is not a like-for-like check. Counting the 5 days that
  already matched, the uniform-liquidity fee model holds on the real tick map on 8 of 9 stock token-days once the
  lot is small against the pool; SPCX 09-03 stays open.
- At 10 tokens 08-12 is a knock-out but still 138 ticks off at the decision mark, and writer A is 30.87 bp above
  the committed value there; the 1-token row is the like-for-like one.
- The controls move by at most 0.29 bp (SPCX 11-23) and 2.24 bp (NVDA 11-23) across the three sizes.
- Holder A minus B, in bp of the lot, is the same at every size on every day, also across the change of class: the
  floor shares, the strike and the marks all scale with the lot.
- Checks on the 12 new forks: conservation over the tracked accounts is zero in all 12; the lens quote equals the
  execution on every exercise (the SPCX 11-23 runs have none); no run stopped at a price limit.
- **What this does and does not say.** A 100-token writer is a large part of these SPCX pools. With the order flow
  held fixed, that extra depth alone keeps the local price below the cap. Real flow is not fixed (arbitrage follows
  the external price), so neither lot size is the right answer for what a 100-token writer would have seen; the
  test only locates the cause of the class change in the lot's depth, not in the hook or the fee measurement.
- The default lot still reproduces the committed files: SPCX 11-23 `realLp` re-run with the patched driver and no
  `KR_LOT_TOKENS` gives the same results and drift (only addresses, transaction hashes and timings differ).
- Not blind, and not re-run by an independent verifier.

## What is still modelled

- **The lot changes depth.** All three local pools carry the writer's 100-token (10-WETH) lot in the range on top of
  the real liquidity. Replayed by amount, the real order flow therefore moves the local price less inside the range
  than it moved the real one. On ETH the lot is about 1% of the real in-range liquidity and this does not matter; on
  the stock pools it is 3% to 77% and it decides 4 of 9 knock-outs (the lot-size test above confirms this on
  forks). In reality arbitrage would trade more against a
  deeper pool to follow the external price; neither replay models that (the price-target replay assumes the price
  follows the real one whatever the depth, the amount replay assumes the flow is fixed).
- **Arbitrage and routing are not re-simulated**; real swaps are replayed with the real sizes in the real order, not
  re-optimised against the local state.
- **Fee tier (not a source of drift).** The local pools charge 0.05%. The real pools' fee is also 0.05%: `fee()`
  returns 500 at the opening block on the ETH pool and on both 4663 pools, and the logged swaps imply 0.0500%.
- **Liquidity outside the span** ([min(path, range) - 4000, max + 4000] ticks) is not seeded and Mint/Burn edges are
  clipped to it; no local price came near the span edge (largest drift 1,578 ticks, margin 4,000).
- **JIT and same-block ordering** are replayed only as their logs order them; there is no MEV or block builder.
- **One bidder** per hook at the hook's own Dutch price, local chain id 31337, local timestamps and gas, as in the
  committed drivers.
- **Fees are valued at the real decision price**, as the committed drivers value everything; the local decision price
  differs by the drift.
- 14 known knock-out days only, chosen because they were knock-outs; this says nothing about other days.

## Timeline (`date -u`, 2026-12-04)

| step | UTC |
|---|---|
| `PREREG.json` written | 07:51:09 |
| tick maps read (`tickmap.py`, 14 days) | 07:54 to about 08:08 |
| test forks of SPCX 11-23 (both methods) and of SPCX 08-04 (stopped), output not used | 07:59 to 08:12 |
| first `committed` and `real` runs, tabulated, then superseded by the final run below (same code except the realLp additions) | 08:15:28 to 08:17:00 |
| `PREREG.json` addendum (`realLp`) written (stated time; the file was last modified at 08:19:48, after the ETH Mint/Burn caches of 08:19:10 to 08:19:15 and before any `realLp` fork) | 08:19:08 |
| Mint/Burn logs read (`lpevents.py`) | 08:19 to 08:23 |
| `realLp` test forks of ETH 10-29 and SPCX 11-23 (output not used; same code as the final run) | 08:20:39 to 08:20:47 |
| final run, `evidence/` (42 forks, 2 at a time) | 08:23:07 to 08:26:59 |
| `PREREG.json` addendum2 (lot size) written | 09:01:59 |
| a first lot-size launch that stopped before any fork (shell argument error) | about 09:02 |
| lot-size run, `evidence/lot10/` and `evidence/lot1/` (12 forks, 2 at a time) | 09:02:25 to 09:03:37 |

Every Anvil was stopped by its driver (SIGTERM to the recorded PID, `anvilPid` in each day file); one test Anvil
whose driver had died was stopped by its PID. None was left running.

## Rerun

Foundry (`anvil`, `forge`, `cast`; Anvil 1.3.5 here) and Python 3 (standard library). Set `CHAINSTACK_RPC_4663` and
`CHAINSTACK_RPC_1` to archive endpoints for chain 4663 and Ethereum mainnet (or name other variables in
`SD_RPC_VAR`/`EF_RPC_VAR` for the drivers and `KR_RPC_VAR_4663`/`KR_RPC_VAR_ETH` for the readers); the URLs are never
printed or written. From the repo root:

```sh
D=research/knockout-real-liquidity
export FOUNDRY_OUT=<scratch>/out FOUNDRY_CACHE_PATH=<scratch>/cache
forge build $D/sol/KRActor.sol src/rangecall/RangeCallHook.sol src/rangecall/RangeCallExerciseLens.sol
# day paths (every swap): copy cache/path-*.json from the two original folders' cache/, or run their archive.py
python3 $D/tickmap.py SPCX:2026-11-23 ETH:2026-09-11 ...   # tick map at the opening, cached in $D/cache (gitignored)
python3 $D/lpevents.py SPCX:2026-11-23 ETH:2026-09-11 ...  # Mint/Burn logs, cached
BUILD=$FOUNDRY_OUT OUT=<empty dir> $D/run_all.sh           # 14 days x 3 methods, about 4 minutes
python3 $D/report.py                                       # evidence/summary.json, evidence/tables.md
```

`run_eth.py` skips a day whose file already exists, so write to an empty folder (or set `EF_FORCE=1`); pointing
`OUT` at the committed `evidence/` keeps the old ETH files silently.

One day and method: `python3 $D/run_stock.py SPCX:2026-11-23 --method realLp --port 18990 --out <dir> --build <out>`
or `python3 $D/run_eth.py 2026-09-11 --method realLp --port 18992 --out <dir> --build <out>`. Run at most 3 at once;
the 4663 endpoint rate-limits (`tickmap.py` reads it in batches of 8).

Lot-size test: `KR_LOT_TOKENS=10 python3 $D/run_stock.py SPCX:2026-08-12 --method realLp --port 18994 --out
<dir>/lot10 --build <out>` for each of the six days and for `KR_LOT_TOKENS=1` into `<dir>/lot1`; copy the day files
to `$D/evidence/lot10` and `$D/evidence/lot1`, then `python3 $D/lot_report.py`.

## Files

- `PREREG.json` - days, methods, report, no tuning; `addendum` for `realLp`, `addendum2` for the lot-size test.
- `tickmap.py`, `lpevents.py` - archive reads; `realmethod.py` - background segments, grid, packed replay operations.
- `run_stock.py`, `run_eth.py`, `sol/KRActor.sol` - the copied drivers with the background and replay changed.
- `run_all.sh`, `report.py`; `evidence/{committed,real,realLp}/` (42 day files), `evidence/summary.json`,
  `evidence/tables.md`.
- `lot_report.py`; `evidence/{lot10,lot1}/` (12 day files), `evidence/lot-summary.json`, `evidence/lot-tables.md`.

## Verifier's notes

An independent pass (separate tick-map reader, own Anvil, own recomputation) reproduced the results and corrected
the text above:

- **Reproduced.** All 126 table cells recomputed from the 42 day files with 0 differences; `report.py` on a scratch
  copy gives byte-identical `summary.json` and `tables.md`. The real tick map, read again from the archive on 6
  pool-days, equals the cached map and the local PoolManager profile at every initialized tick in the span. 12
  day-method runs re-run on a separate Anvil differ only in hook addresses, transaction hashes and `replayGas`.
  Conservation from raw Transfer logs is 0 with no untracked party; lens quote equals execution on every exercise.
  The committed-method control equals the two earlier folders' evidence on all 14 days.
- **The lot decides the 4 changed SPCX days.** An offline replay without the writer's lot stays within 1 tick of the
  real price on 13 of 14 days (39 ticks on SPCX 09-03, float noise over 103k swaps); with the lot it reproduces the
  drift reported here exactly.
- **Corrected in this README:** the local tick spacing on SPCX 08-12 (2, not 5); the fee tier (the 4663 pools'
  `fee()` returns 500, it does not revert, so the fee is not an open problem); the SPCX 09-03 sentence (the day
  changes class under `realLp`, it does not shrink to the small figures); "on every day" for the first A-vs-plain
  difference; the unrecorded speed-only test; the `PREREG.json` modification time; the `EF_FORCE` note for reruns.
- **Not blind**, as stated at the top: every outcome was known before `PREREG.json` was written.

