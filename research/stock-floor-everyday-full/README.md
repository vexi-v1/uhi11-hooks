# RangeCall escrowed floor on every NVDA, SPCX and QQQ day before 2026-11-04, replayed on 4663 forks

`research/stock-floor-everyday` forked every NVDA and SPCX day of 2026-11-04 to 2026-12-03. Its verifier's strongest
objection was that both tokens had one knock-out each, on the same date (2026-11-23), so every holder mean rested on
one market day. This folder forks every earlier day that the floor-curator model lists
(`research/floor-curator/results/terms.csv`): NVDA 2026-07-22 to 11-03 (105 days), SPCX 2026-07-24 to 11-03
(103 days), QQQ 2026-08-28 to 11-03 (68 days). The rule is the everyday rule, unchanged, and no day was dropped.
The results are combined with the 60 committed days of `research/stock-floor-everyday/evidence/run1`.

**This is an executed confirmation of a model, not a blind test.** The outcome class and holder result of every day
here were already known from the floor-curator model when `PREREG.json` was written (2026-12-04T04:36:28Z, `date -u`).

## Headline

- **SPCX now has 8 knock-outs on 8 distinct dates** (7 before 11-04, plus 11-23), and the floor delivered stock on
  20 distinct SPCX dates. Over 132 SPCX days, holder A (floor 2500) − holder B (floor 0) has mean **+8.30 USDG**
  (+6.61 bp of lot value), median −7.51. The largest day (08-07) is 38.5% of that mean and the largest three days
  are 84.5%. Without the largest day the mean is +5.14. The SPCX result no longer rests on one date, but it still
  rests on a handful of knock-out days: on a typical day the floor costs the holder the extra premium.
- **NVDA gained no knock-out.** Its 105 earlier days are 94 lapses and 11 live exercises. Over 135 NVDA days the only
  knock-out is still 2026-11-23. Holder A − B has mean −0.26 USDG (+1.49 bp), median −11.51; without 11-23 the mean
  is −5.25 USDG. Of the committed window's +24.04, that one day contributed +22.27; the other 29 committed days average +1.83.
- **QQQ: 67 lapses and 1 live exercise in 68 days, no knock-out.** The floor delivered stock once (09-21). Holder A −
  B mean −36.98 USDG (−5.10 bp): the holder paid the floor's 25% premium uplift on 67 days for nothing.
- **Holder means after premium are negative for NVDA (−22.26 A, −22.00 B) and QQQ (−185.39 A, −148.41 B), positive
  for SPCX (+13.16 A, +4.86 B).** Medians are negative for every token and hook: the typical day is a lapse.
- **The fork agrees with the floor-curator model on every day it ran: 333 of 333** compared days (outcome class and
  holder A − B within max(0.10 bp, 0.2%); largest difference 0.0085 bp). The one listed disagreement is a day the
  fork could not run: SPCX 2026-07-24 has zero active liquidity in the real pool at its opening block (PREREG
  `notForked`), while the model priced it as a lapse.
- **Every check held** on all 275 forked days: lens quote = execution on all 28 exercise and knock-out days here,
  token conservation for every holder transaction and every lifecycle, the knock-out floor proof on all 7 new
  knock-out days, and the 8-day repeat (2 knock-out days) matched run1 in every field except local block hashes.

## Results

### Outcomes

| Token | Scope | Days | Lapse | Void | Unsold | Live exercise | Knock-out | Distinct knock-out dates | Floor-delivery days (hook A) |
|---|---|---|---|---|---|---|---|---|---|
| NVDA | thisFolder | 105 | 94 | 0 | 0 | 11 | 0 | 0 | 11 |
| NVDA | committed | 30 | 21 | 2 | 0 | 6 | 1 | 1 | 7 |
| NVDA | combined | 135 | 115 | 2 | 0 | 17 | 1 | 1 | 18 |
| SPCX | thisFolder | 102 | 85 | 0 | 1 | 9 | 7 | 7 | 15 |
| SPCX | committed | 30 | 22 | 1 | 1 | 5 | 1 | 1 | 5 |
| SPCX | combined | 132 | 107 | 1 | 2 | 14 | 8 | 8 | 20 |
| QQQ | thisFolder | 68 | 67 | 0 | 0 | 1 | 0 | 0 | 1 |
| QQQ | combined | 68 | 67 | 0 | 0 | 1 | 0 | 0 | 1 |

### Means and concentration, combined days (USDG; no-sale days count 0)

| Token | Series | n | Mean | Median | Mean, bp | Largest day | Its share of the mean | Largest 3 days' share | Mean without the largest day |
|---|---|---|---|---|---|---|---|---|---|
| NVDA | holderA | 135 | -22.26 | -57.57 | -7.41 | 2026-11-23 (982.09) | -32.7% | -60.8% | -29.76 |
| NVDA | holderB | 135 | -22.00 | -46.06 | -8.89 | 2026-08-04 (343.92) | -11.6% | -31.7% | -24.74 |
| NVDA | holderAMinusB | 135 | -0.26 | -11.51 | 1.49 | 2026-11-23 (668.17) | -1922.5% | -2551.6% | -5.25 |
| NVDA | writerA_vsPlain | 135 | 22.26 | 57.57 | 7.41 | 2026-11-23 (-982.09) | -32.7% | -60.8% | 29.76 |
| NVDA | writerB_vsPlain | 135 | 22.00 | 46.06 | 8.89 | 2026-08-04 (-343.92) | -11.6% | -31.7% | 24.74 |
| SPCX | holderA | 132 | 13.16 | -37.56 | 11.60 | 2026-08-07 (687.52) | 39.6% | 107.6% | 8.01 |
| SPCX | holderB | 132 | 4.86 | -30.05 | 4.99 | 2026-10-05 (369.12) | 57.6% | 165.2% | 2.08 |
| SPCX | holderAMinusB | 132 | 8.30 | -7.51 | 6.61 | 2026-08-07 (422.41) | 38.5% | 84.5% | 5.14 |
| SPCX | writerA_vsPlain | 132 | -7.34 | 37.62 | -6.82 | 2026-08-07 (-687.52) | 70.9% | 193.0% | -2.15 |
| SPCX | writerB_vsPlain | 132 | 0.96 | 30.10 | -0.22 | 2026-10-05 (-369.12) | -291.3% | -835.8% | 3.79 |
| QQQ | holderA | 68 | -185.39 | -192.48 | -25.58 | 2026-09-21 (383.23) | -3.0% | 0.2% | -193.87 |
| QQQ | holderB | 68 | -148.41 | -153.98 | -20.48 | 2026-09-21 (299.94) | -3.0% | 0.3% | -155.10 |
| QQQ | holderAMinusB | 68 | -36.98 | -38.50 | -5.10 | 2026-09-21 (83.29) | -3.3% | -0.1% | -38.77 |
| QQQ | writerA_vsPlain | 68 | 185.39 | 192.48 | 25.58 | 2026-09-21 (-383.23) | -3.0% | 0.2% | 193.87 |
| QQQ | writerB_vsPlain | 68 | 148.41 | 153.98 | 20.48 | 2026-09-21 (-299.94) | -3.0% | 0.3% | 155.10 |

### Same series by scope (mean / median, USDG)

| Token | Scope | n | Holder A | Holder B | Holder A − B | Writer A vs plain LP | Writer B vs plain LP | Holder A: largest day share / largest 3 share |
|---|---|---|---|---|---|---|---|---|
| NVDA | thisFolder | 105 | -38.44 / -58.44 | -31.24 / -46.75 | -7.20 / -11.69 | 38.44 / 58.44 | 31.24 / 46.75 | -11.5% / -23.8% |
| NVDA | committed | 30 | 34.36 / -40.41 | 10.33 / -32.33 | 24.04 / -8.08 | -34.36 / 40.41 | -10.33 / 32.33 | 95.3% / 155.1% |
| NVDA | combined | 135 | -22.26 / -57.57 | -22.00 / -46.06 | -0.26 / -11.51 | 22.26 / 57.57 | 22.00 / 46.06 | -32.7% / -60.8% |
| SPCX | thisFolder | 102 | 15.45 / -38.61 | 4.58 / -30.89 | 10.87 / -7.72 | -11.32 / 38.84 | -0.46 / 31.08 | 43.6% / 118.6% |
| SPCX | committed | 30 | 5.37 / -35.91 | 5.78 / -28.73 | -0.41 / -7.18 | 6.19 / 36.06 | 5.78 / 28.84 | 184.7% / 457.2% |
| SPCX | combined | 132 | 13.16 / -37.56 | 4.86 / -30.05 | 8.30 / -7.51 | -7.34 / 37.62 | 0.96 / 30.10 | 39.6% / 107.6% |
| QQQ | thisFolder | 68 | -185.39 / -192.48 | -148.41 / -153.98 | -36.98 / -38.50 | 185.39 / 192.48 | 148.41 / 153.98 | -3.0% / 0.2% |
| QQQ | combined | 68 | -185.39 / -192.48 | -148.41 / -153.98 | -36.98 / -38.50 | 185.39 / 192.48 | 148.41 / 153.98 | -3.0% / 0.2% |


"thisFolder" is the days run here, "committed" the 60 days of `research/stock-floor-everyday/evidence/run1` read as
they are, "combined" both. No-sale days count 0 for holder and writer. A share of the mean is the day's value (or the
three days' sum) divided by the sum over all days, so it is negative when the day has the opposite sign of the sum
and above 100% when the other days sum to less than zero. The largest days are the largest by |value|. bp are of
the lot's value at the open. QQQ has no committed days after 11-03, so its "combined" row is this folder only.
Per-day rows for all 336 token-days: [`DAYS.md`](DAYS.md). Every statistic above, including the largest-three day
lists and the sold-day premium means, is in `evidence/summary.json`.

## Knock-out days (SPCX here, plus the two committed 2026-11-23 days)

| Day | Source | Latching real swap (block) | 23:59 mark vs strike | Rational branch | Holder A / B | Holder A − B (USDG) | A − B bp, fork / model | Writer A / B vs plain LP | Lens = exec | Conservation |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-08-04 | here | 27,807,684 (capSwap) | 116.11 ≤ 117.47 | claim on both | 260.55 / 266.71 | -6.16 | -5.35 / -5.36 | 161.21 / 155.05 | yes | holds |
| 2026-08-07 | here | 30,271,359 (capSwap) | 133.91 > 116.77 | A exercises the floor | 687.52 / 265.11 | +422.41 | +369.24 / +369.24 | -687.52 / -265.11 | yes | holds |
| 2026-08-12 | here | 34,645,241 (capSwap) | 146.66 > 135.66 | A exercises the floor | 575.95 / 308.01 | +267.93 | +201.55 / +201.54 | -577.82 / -309.89 | yes | holds |
| 2026-09-03 | here | 53,568,120 (capSwap) | 150.11 > 143.62 | A exercises the floor | 480.95 / 326.08 | +154.87 | +110.05 / +110.04 | -479.63 / -324.76 | yes | holds |
| 2026-10-02 | here | 78,483,227 (capSwap) | 159.16 > 151.89 | A exercises the floor | 518.72 / 344.86 | +173.87 | +116.83 / +116.82 | -518.96 / -345.10 | yes | holds |
| 2026-10-05 | here | 81,048,495 (capSwap) | 172.35 > 162.58 | A exercises the floor | 605.05 / 369.12 | +235.93 | +148.15 / +148.14 | -605.05 / -369.12 | yes | holds |
| 2026-10-20 | here | 93,809,928 (capSwap) | 159.39 > 151.89 | A exercises the floor | 524.51 / 344.86 | +179.65 | +120.73 / +120.73 | -524.54 / -344.89 | yes | holds |
| 2026-11-23 | committed | 121,479,555 (capSwap) | 133.82 ≤ 134.04 | claim on both | 297.31 / 304.34 | -7.03 | -5.35 / -5.36 | 49.43 / 42.41 | yes | holds |
| 2026-11-23 | committed (NVDA) | 121,457,952 (capSwap) | 165.28 > 138.26 | A exercises the floor | 982.09 / 313.92 | +668.17 | +493.20 / +493.20 | -982.09 / -313.92 | yes | holds |

- On each new knock-out day the full floor proof of `research/stock-floor-ant` ran (`knockOutProof` in the day
  file): focal `exerciseWithMinBase` with lens quote = execution, `maxStrike` one atom low reverts with
  `StrikeAboveMax()`, writer A's `redeem` while the floor is pending reverts with `FloorPending()`, `claim()` on A
  forfeits the floor, the floor lapses to writer A at expiry, and lifecycle conservation holds.
- Of 8 SPCX knock-outs, 6 closed above the strike at 23:59, so the rational holder took the floor. On 08-04 and
  11-23 the mark was below the strike: both hooks claim, and A's holder paid the higher premium for nothing.
- Writer vs plain LP is positive on the two below-strike days because the plain LP kept its range after the
  knock-out and the comparator is not the mirror of the holder there (see Caveats). Writer A − writer B is.

## Fork vs the floor-curator model, day by day

| Token | Days compared | Outcome class agrees | Outcome and holder A − B agree | Disagreements | No model row |
|---|---|---|---|---|---|
| NVDA | 134 | 134 | 134 | 0 | 2026-12-03 |
| SPCX | 132 | 131 | 131 | 1 | 2026-12-03 |
| QQQ | 68 | 68 | 68 | 0 | none |

- Compared: every fork day of this folder and the committed 60 that has a terms.csv row (terms.csv ends at
  2026-12-02). Outcome map: fork lapse = lapse, live exercise = exercise, knock-out = knockOut, void = void, unsold
  with `TooCloseToStrike` = too close. Holder A − B: fork `holderA_bp − holderB_bp` against the model's
  `holderBp_f2500 − holderBp_f0` (0 on no-sale days). Tolerance max(0.10 bp, 0.2% of |fork|), as in the
  floor-curator validation.
- Largest |model − fork| in holder A − B: 0.0085 bp (NVDA 2026-10-15). Every knock-out, void and too-close day
  matches, including the committed SPCX 11-09 (`TooCloseToStrike`) and 11-06 (void).
- **The one disagreement: SPCX 2026-07-24.** The real pool's active liquidity was 0 at the opening block 17,701,436
  and stayed 0 at the hour01 and bid marks (price unchanged at tick −228,658). The pool was created the day before.
  `PREREG.json` lists such a day as `notForked`: there is no background depth to copy, so no fork ran. The model
  priced it as a lapse (holder A − B −5.36 bp). It is listed in `evidence/run1/SPCX/2026-07-24.json` with its path.
- This agreement is expected. The model was validated against the fork before (98/98), and both use the same
  boundaries, the same swap cache and the same entry, cap and distance rules. What the fork adds is execution: the
  hook's own code ran on each day and the checks below held.

## What ran, and how long it took

- **Every listed day ran.** 105 NVDA, 103 SPCX (102 forked, 07-24 `notForked`) and 68 QQQ days, 276 token-days. The
  last day finished at 05:41 UTC, 65 minutes after `PREREG.json` was written, within the 75-minute budget, so the
  time-budget fallback did not cut any day. SPCX was given priority anyway, as the fallback order says.
- Path reads (`run_full.py paths`): about 04:38 to 04:55 UTC (the earliest path file is dated 04:38:01Z; the start time is not otherwise recorded). It found the boundaries of all 105 calendar days (12 threads),
  then was stopped to free the archive endpoint; each fork process read the marks of its own day (same cache).
- Forks: started 04:40:48 with two processes per token. The archive endpoint began returning HTTP 429, so the run was
  stopped and restarted four times with a different split of processes (04:49: 7 SPCX, 5 NVDA and 3 QQQ processes,
  which finished 15 days before being stopped at about 04:55; 04:55: 10 SPCX processes;
  04:57: plus 5 NVDA; 05:20: 2 SPCX, 9 NVDA, 4 QQQ). A stopped process loses only its unfinished day; evidence
  files are written when a day completes, and a restart skips days that have one.
- 11 day attempts failed on archive HTTP errors (429 inside Anvil's fork backend, or `eth_call failed: HTTPError`):
  NVDA 08-15, 08-29 (twice), 08-31, 10-11, 10-12, 10-25, 10-30; SPCX 10-06, 10-09; QQQ 10-23. Each was re-run
  (`--failed-only`), and the re-run replaced the failure file. No day in `evidence/run1` is a failure.
- A day took 36 to 342.5 s of wall time (median 144 s, `runSeconds` in each file), most of it waiting on the archive.
  The committed everyday run took about 25 s a day with two processes.
- Repeat: `evidence/run2`, 05:16 to 05:21 UTC.

## Checks

- **Day boundaries.** The opening, bid and decision blocks equal `research/stock-replay/results/01-days.json` on all
  105 calendar days, and every boundary (opening, 23 hours, bid, decision) holds against the fetched block headers on
  either side. Brackets for the header search came from block timestamps already on disk (the stock-replay swap
  caches and `timestamps.json`); they only narrow the search, every boundary is a fetched header.
- **Swap source.** The 275 forked days hold 3,475,128 NVDA, 2,551,138 SPCX and 658,193 QQQ swaps, all from
  `research/stock-replay/cache/swaps-<SYMBOL>.json.gz` (every block is below its head 129,185,073). At all 6,875
  end-of-block marks, the last cached swap at or before the mark's block has exactly the archive's `slot0` price.
- **Path replay.** The local tick equals the real tick at every replayed mark except SPCX 2026-10-18 hour14 (real
  −226,631, local −226,630; strike edge −226,350, so 280 ticks away from the local tick, 281 from the real one). As with the committed SPCX 11-16 case, the
  price is at the tick boundary and the two pools label it with adjacent ticks; no hook state changed.
- **Hooked vs plain.** `run.py` checks on every day that hook A and twin B swaps have equal `BalanceDelta`s at every
  mark, and equal the plain pool's until the knock-out; a difference would have stopped the day. None did.
- **Lens, conservation.** Lens quote = execution on all 28 exercise and knock-out days here (NVDA 11, SPCX 16, QQQ 1).
  Token conservation held for every holder transaction and every lifecycle on all 275 days.
- **Repeatability.** `evidence/run2` re-ran the 8 token-days drawn in `PREREG.json` with seed 4663046: NVDA 10-29,
  QQQ 10-15, SPCX 07-27, 08-04 (knock-out), 08-21, 09-20, 10-05 (knock-out), 10-28. `evidence/repeatability.json`
  passes: each day differs from run1 only in 102 to 130 local block-hash fields (and the wall-clock `runSeconds`).
  The draw took its two knock-out days from the model's classes; both were knock-outs on the fork too.

## Method

The everyday rule, unchanged (`research/stock-floor-everyday/README.md`, Method; `PREREG.json` `dailyRule`): one
private Anvil fork per token and day pinned at the opening block; hook A (floorBps 2500), twin hook B (floorBps 0)
and a hookless plain pool at the real opening price with the real pool's active liquidity as uniform background;
range strike edge 200 and cap 690 ticks above the open; lot of 100 stock tokens; auction 01:00 to 02:00 UTC,
reserve 20 bp, one Safe bids for both rights after the real 01:59 mark; the real path sampled at the opening, every
hour, the bid and 23:59 blocks plus the first entering and the first cap-crossing real swap; the rational holder at
23:59; writers and the plain LP exit at expiry. QQQ (`0xd5f3879160bc7c32ebb4dc785f8a4f505888de68`, currency1 of the
v3 QQQ/USDG 0.05% pool `0xd60a5d14db690b7afad71f76b108071d7175597d`) uses the same orientation rule as NVDA.

`run_full.py` imports `term()`, `day_path()`, the archive client, the Anvil node and `stats.py` from
`research/stock-floor-everyday` without changing them. It supplies only: the day lists, the QQQ pool, ports
18750-18769, this folder's cache, boundary brackets from cached timestamps, the full stock-replay swap cache (the
everyday runner reads it only from block 100,000,000), and one evidence file per day (the fork metadata is in the
day file's `fork` key instead of a per-token `fork.json`).

## Evidence

- `evidence/run1/<TOKEN>/<day>.json`: the full day record of `run.py` (path, boundaries, marks, every receipt,
  holder and writer branches, the knock-out proof), written as compact JSON. Nothing is dropped; the 276 files are
  19 MB in all, so the 40 MB limit for trimming was not reached.
- `evidence/run2/`: the 8-day repeat. `evidence/repeatability.json`: its comparison with run1.
- `evidence/summary.json`: every statistic, per token and scope, the model comparison and all combined rows.
- `DAYS.md`: one row per token-day (fork and model).

## Rerun

You need Foundry (`anvil`, `forge`, `cast`) and Python 3 (standard library only). Set `CHAINSTACK_RPC_4663` to an
archive endpoint for chain 4663, or name another variable in `UHI_4663_RPC_VAR`. The URL is never printed or
written. From the repo root:

```sh
D=research/stock-floor-everyday-full
export FOUNDRY_OUT=<scratch>/out FOUNDRY_CACHE_PATH=<scratch>/cache PYTHONDONTWRITEBYTECODE=1
forge build --offline --quiet src/rangecall/RangeCallHook.sol src/rangecall/RangeCallExerciseLens.sol \
  lib/v4-periphery/lib/v4-core/src/test/PoolSwapTest.sol lib/v4-periphery/lib/v4-core/src/test/PoolModifyLiquidityTest.sol
python3 $D/run_full.py paths                                  # boundaries, marks, swap paths; cached in $D/cache
$D/run_all.sh $D/evidence/run3 <log dir>                      # all days, 15 processes on ports 18750-18764
$D/run_all.sh $D/evidence/run3 <log dir> "SPCX:7 NVDA:5 QQQ:3" # same, explicit split; reruns skip finished days
UHI_FULL_ANVIL_PORT=18765 python3 $D/run_full.py fork --token NVDA --failed-only --out $D/evidence/run3 --no-build
python3 $D/compare_full.py $D/evidence/run1 $D/evidence/run3 $D/evidence/repeatability-run3.json
python3 $D/report_full.py $D/evidence/run1 $D/evidence/summary.json $D/DAYS.md   # tables, no RPC, no fork
```

- `run_full.py fork` takes `--days` (comma-separated), `--shard k/n` (every n-th remaining day, newest first) and
  `--failed-only`. It skips days that already have a non-failure file in `--out`, so a stopped run resumes.
- The repeat in `evidence/run2` was run with `--days` and `--out $D/evidence/run2` on ports 18765-18769 (SPCX in three
  shards, NVDA and QQQ one process each).
- `report_full.py` and `compare_full.py` need no RPC and work with the committed evidence alone.
- If the endpoint returns HTTP 429, use fewer processes; failed days are recorded and can be re-run with
  `--failed-only`.

## What is real and what is local

- **Real:** 4663 state at each opening block, every price mark, and the Swap events that place the two swap marks.
- **Local:** chain id 31337, accounts from `--mnemonic-seed-unsafe 4663023`, funding by `anvil_dealERC20`, hooks,
  lens, routers, pools, the uniform background shape, every trade and every timestamp.

## Caveats

- **Not blind.** Every outcome here was known from the floor-curator model before the forks ran. The forks confirm
  that the hook, executed, gives what the model says; they are not new evidence about what the market will do.
- **Still few knock-outs.** NVDA has 1 knock-out in 135 days, QQQ none in 68. SPCX has 8 in 132, and its
  three largest days carry 84.5% of the holder A − B mean. The SPCX sign is positive in this sample; a different
  window could still change it.
- **One bidder, the hook's price.** The premium is the hook's Dutch price at 01:59 with one bidder: 26.2 bp of
  notional on A and 21.0 bp on B on every sold day. Demand is not observed.
- **Sampled path, constructed swaps.** 26 to 27 marks a day here (26 to 28 in the committed days), each reached by one local swap against a uniform copy of
  the real active liquidity. Moves between marks are not replayed; the plain LP earns fees only on replayed swaps.
- **Writer vs plain LP after a knock-out** depends on the plain LP's path afterwards. Only writer A − writer B is the
  exact mirror of holder A − holder B.
- **Same driver.** The forks run the same `run.py` as the committed everyday days, and the model shares its
  boundaries and swap cache. An error common to the term setup (lot sizing, the benchmark, the order of the holder's
  actions) would be reproduced on every day, not caught.
- **QQQ coverage stops at 11-03.** The task covered days before 2026-11-04. QQQ's 11-04 to 12-03 days were not
  forked, here or in `research/stock-floor-everyday`.
- **Local gas only.** L1 data fees are not modelled.


**Writer vs plain LP on knock-out days (added 2026-12-04).** `research/stock-floor-second-driver` replayed every real swap on 15 of these token-days instead of the sampled marks used here. Holder results agree. Writer vs plain LP agrees on days without a knock-out, but on all 9 knock-out days the sampled path here omits fee income the plain LP earns after the knock-out (0.2 to 166 bp under the same uniform-liquidity model), so the writer figures in this folder favour the writer on knock-out days; on SPCX 2026-08-04 and 2026-11-23 the sign changes from writer ahead to writer behind. Writer means that include knock-out days should be read with that in mind.

Substituting the second driver's full-replay value on those 9 days (all of the knock-out days in this history) and
keeping the committed value on every other day moves the writer-versus-plain means as follows. The substituted values
also carry the second driver's 2-second-earlier bid (0.04 to 0.32 USDG a day).

| Token | Days | Writer A mean, committed | Writer A mean, substituted | Writer B mean, committed | Writer B mean, substituted |
|---|---|---|---|---|---|
| NVDA | 135 | +22.26 | +22.24 | +22.00 | +21.98 |
| SPCX | 132 | −7.34 | −10.45 | +0.96 | −2.15 |

The SPCX no-floor writer's mean changes sign. The difference between the floor writer and the no-floor writer
(−8.30 USDG a day on SPCX, +0.26 on NVDA) does not move, because the omitted fees are the same for both. QQQ has no
knock-out day and is unchanged. Source: `research/stock-floor-second-driver/evidence/comparison-run1.json`,
`writerAVsPlain` and `writerBVsPlain`.

## Verifier's notes

An independent verifier recomputed every count, mean, median and concentration share in this README from the evidence
files with its own code, compared all 336 `DAYS.md` rows, re-classified 27 token-days from raw archive data (20 drawn
at random, all 7 knock-out days before 11-04, and SPCX 07-24) and re-ran 12 days on its own forks (the same 7
knock-out days and 5 random days). Every result held. It corrected five statements of wording, timing or rounding
in this README (the run2 time span, the number of restarts, the share of the committed NVDA mean due to 11-23, the
longest day's run time, and the SPCX 10-18 tick distance); they are fixed above. Its outputs are in `check/`.

Its strongest objection stands: the fork, the model and the re-run share one term setup (lot sizing, range ticks, a
uniform copy of the real liquidity, one bidder at the hook's own falling price, about 26 sampled marks a day), so an
error common to that setup would pass every check here. 249 of the 276 days were checked only through their evidence
files, and the committed 2026-11-23 knock-outs were not re-run in this round.
