# Independent check of research/stock-floor-everyday-full

Written by a separate verifier on 2026-12-04. The scripts here do not import the builder's arithmetic
(`run_full.py`, `report_full.py`, `compare_full.py`, or `run.py`, `stats.py`, `compare.py` of
`research/stock-floor-everyday`). The one exception is `rerun.py`: it drives the builder's `run_full.py fork_days()`
(and through it the unchanged `run.py`) only to produce the same transactions on the verifier's own Anvil forks, and
captures the raw local chain before Anvil stops. Every number below comes from this folder's own arithmetic on the
evidence JSON, on raw archive data, or on raw local receipts.

The repository's root `.gitignore` ignores every `out/` directory, so `check/out/` is not seen by git unless it is
added with `git add -f`.

## Result

Every count, mean, median and concentration share in `../README.md` was recomputed and matches. Two statements about
the run history are not exact (listed below); neither changes a result.

| Check | Script, output | Result |
|---|---|---|
| `PREREG.json` predates the evidence; its time is true | `prereg_check.py`, `out/prereg_check.json` | Holds. Birth time 2026-12-04T04:36:28Z, never modified, equal to `writtenUtc` to the second. The first cache file was born at 04:39:06Z (158 s later), the first evidence file at 04:44:18Z (470 s later). No cache or evidence file is older than `PREREG.json`. |
| No listed day is missing | `prereg_check.py` | Holds. The PREREG lists equal every terms.csv day before 2026-11-04 (NVDA 105, SPCX 103, QQQ 68; 276), each list is consecutive, and run1 has exactly one file per listed day: no missing, extra or failed file. The only non-forked day is SPCX 2026-07-24 (`notForked`). The last run1 file was written at 05:41:36Z, 65.1 minutes after `writtenUtc`. |
| README counts, means, medians, shares | `readme_check.py`, `out/readme_check.json` | 62 checks. Every cell of the outcome table, the combined means-and-concentration table, the by-scope table, the knock-out table and the model-comparison table matches, as do the text statements (knock-out dates, 6 of 8 SPCX knock-outs above the strike, negative medians, 28 lens days, 275 conservation days, 26.2 / 21.0 bp premium, marks per day, the one tick mismatch, the 7 floor proofs). Three checks differ only in wording or rounding, see below. |
| DAYS.md | `days_md_check.py`, `out/days_md_check.json` | All 336 rows match the evidence and terms.csv (the 5 differences are "no sale" written for 0.00 / 0.00 premiums). |
| Outcome of every day vs terms.csv | `readme_check.py` (`modelComparison`) | NVDA 134/134, SPCX 131/132, QQQ 68/68 on outcome class and holder A − B (max(0.10 bp, 0.2%)). The one disagreement is SPCX 2026-07-24, notForked on the fork and lapse in the model. Largest difference 0.0085 bp (NVDA 2026-10-15). |
| Outcome from raw archive data | `archive_classify.py`, `out/archive_classify.json` | 27 token-days: 20 drawn with `random.Random(20261209)` from all 276, every run1 knock-out day (7, one also drawn), and SPCX 07-24. All 27 agree with the fork; 26 agree with terms.csv (07-24 is the exception above). Header checks hold at every boundary; 702 of 702 archive slot0 marks equal run1; every swap count equals run1's `swapsInTerm`; on all 7 knock-out days the first cap-reaching real swap after the bid block has the same block and log index as run1's capSwap, and the 23:59 price vs strike (exact TickMath) gives the same branch as run1. |
| SPCX 2026-07-24 | `archive_classify.py`, `evidence_check.py`, `pool_facts.py` | Holds: real pool liquidity 0 at the opening (17,701,436), hour01 and bid blocks, tick −228,658; the pool's code first exists on 2026-07-23 (block 17,268,377). The model's A − B is −5.36 bp. |
| Re-run on own Anvil | `rerun_plan.py`, `rerun.py`, `out/rerun/` | Ports 18770-18773. All 7 knock-out days (SPCX 08-04, 08-07, 08-12, 09-03, 10-02, 10-05, 10-20) plus 5 days drawn with `random.Random(20261208)` from the 268 other forked days: NVDA 08-07, NVDA 10-15, QQQ 10-24, SPCX 08-09, SPCX 10-28 (all lapses). Each re-run record equals run1 in every field except local block hashes and `runSeconds`. All Anvil processes were stopped. |
| Numbers from raw receipts | `derive.py`, `out/derive.json` | Hold on all 12 days. Premium from the `Sold` logs equals run1 and equals the Safe's USDG outflow in the bid transaction. Holder net (Safe Transfer logs per hook, valued at the archive's 23:59 slot0, minus the premium), its bp of lot value (writer B's stock deposit times the archive opening price), writer A and B vs plain LP, the mark and the lot value each equal run1 to 6 decimals. Writer A − writer B is exactly −(holder A − holder B). The last local plain-pool swap price equals the archive's 23:59 slot0. Lens quote = the `Exercised` log on the 6 exercised knock-out days (08-04 is claim-both, no exercise on the final chain). Conservation: in every block after the funding block, every tracked address's balance change equals its Transfer logs; over the lifecycle the tracked sum is 0 for both tokens. The only unlogged balance changes are the `anvil_dealERC20` funding in one block per day. |
| Run1 internal consistency | `evidence_check.py`, `out/evidence_check.json` | On all 275 forked days, holder A/B, writer A/B vs plain, holder A bp, lot value and mark recomputed from the day's own receipt fields equal the summary row. Day boundaries are the same across tokens and equal `01-days.json` on all 105 calendar days. Swap sums 3,475,128 / 2,551,138 / 658,193 and 6,875 of 6,875 swap-source marks equal, as stated. |
| Tick mismatch SPCX 10-18 hour14 | `evidence_check.py` | Holds, and is now confirmed exactly: the mark's sqrtPriceX96 950424681735732891115952 equals TickMath at tick −226,630, so the price sits on the tick boundary (v3 labels it −226,631). |
| Repeat run2 | `evidence_check.py` | Holds. The redraw with seed 4663046 gives the PREREG subset; run2 equals run1 except 102 to 130 local block-hash fields. |
| Pool facts | `pool_facts.py`, `out/pool_facts.json` | QQQ pool: token0 USDG, token1 QQQ, fee 500, as stated. |

## README statements that are not exactly right

- **"What ran": "Repeat: `evidence/run2`, 05:16 to 05:25 UTC."** The run2 logs were created at 05:16:02Z and the
  last run2 file was written at 05:20:40Z; nothing of run2 is dated 05:25. Correct value: 05:16 to 05:21 UTC
  (source: file times of `evidence/run2/*/*.json` and of the builder's run2 logs).
- **"What ran": "the run was stopped and restarted three times ... (04:49: stopped; 04:55: 10 SPCX processes; 04:57:
  plus 5 NVDA; 05:20: 2 SPCX, 9 NVDA, 4 QQQ)".** At 04:49:28 a fourth configuration was started, 15 processes
  (7 SPCX, 5 NVDA, 3 QQQ), which completed 15 days before it was stopped at about 04:55. So there were four restarts,
  and 04:49 was a restart, not only a stop (source: the builder's log directories and their file times). No day result
  depends on this.
- **Headline: "The committed window's +24.04 was that one day."** Approximate: 11-23 contributes +22.27 of the +24.04
  committed NVDA mean; the other 29 committed days average +1.83.
- Rounding only: the longest day is 342.5 s (README 343 s); run1 is 19.2 MB (README 19 MB); the SPCX 10-18 mark is 280
  ticks from the strike edge measured from the local tick, 281 from the real tick.
- Not checked against an artifact: "Path reads: 04:37 to 04:55 UTC". The earliest artifact of the path run is
  04:38:01Z (its log and pid files; the log is empty).

## Not done

- The re-run used the builder's driver. The term setup (lot sizing, range ticks, auction, holder rule order) was
  reproduced, not built independently. Revert reasons `StrikeAboveMax()` and `FloorPending()` and the reverted-branch
  transactions (control claims, floor lapse) exist only in the driver's record; the captured final chain holds only
  the rational branch.
- The committed 2026-11-23 knock-out days (NVDA, SPCX) and the other 58 committed days were not re-run or re-fetched
  here; they were read from `research/stock-floor-everyday/evidence/run1`, which its own verifier checked.
- 249 of the 276 days here were checked only through the evidence files (recomputation, model comparison), not
  through raw archive data or a re-run.
- `rerun.py` reads the local Anvil node over its loopback HTTP address (127.0.0.1); no other URL is in this folder.

## Rerun

```sh
D=research/stock-floor-everyday-full/check
export CHAINSTACK_RPC_4663=<archive endpoint>      # never printed or written
python3 $D/prereg_check.py; python3 $D/readme_check.py; python3 $D/days_md_check.py; python3 $D/evidence_check.py
VCHECK_RAW=<scratch> python3 $D/archive_classify.py                 # about 20 minutes, about 2,500 requests
python3 $D/pool_facts.py
python3 $D/rerun_plan.py
cp -R research/stock-floor-everyday-full/cache <scratch>/cache
FOUNDRY_OUT=<build> VCHECK_PORT=18770 VCHECK_CACHE=<scratch>/cache python3 $D/rerun.py --token SPCX \
    --days 2026-08-04,2026-08-07,2026-08-12,2026-09-03,2026-10-02,2026-10-05,2026-10-20,2026-08-09,2026-10-28
FOUNDRY_OUT=<build> VCHECK_PORT=18771 VCHECK_CACHE=<scratch>/cache python3 $D/rerun.py --token NVDA --days 2026-08-07,2026-10-15
FOUNDRY_OUT=<build> VCHECK_PORT=18772 VCHECK_CACHE=<scratch>/cache python3 $D/rerun.py --token QQQ --days 2026-10-24
python3 $D/derive.py
```
