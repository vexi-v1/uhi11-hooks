# Independent check of research/stock-floor-everyday

Written by a separate verifier on 2026-12-04. Its scripts do not import any of the builder's code (`path.py`, `run.py`,
`stats.py`, `report.py`, `compare.py`). The only exception is `rerun/`: a copy of the builder's fork driver, used to
produce transactions on the verifier's own Anvil forks. All numbers below come from the verifier's own arithmetic on
archive data or raw receipts.

Note: the repository's root `.gitignore` ignores every `out/` directory, so `check/out/` is not seen by git unless it
is added with `git add -f`.

## What was checked, and the result

| Check | Script, output | Result |
|---|---|---|
| `PREREG.json` written before any path was fetched | `prereg_check.py`, `out/prereg_check.json` | Holds. Birth time 2026-12-04T03:35:20Z, never modified, equal to `writtenUtc` within 0.15 s. The first cache file was born at 03:37:52Z and the first evidence file at 03:46:12Z; no cache or evidence file is older than `PREREG.json`. The builder's session log shows the time came from `date -u` and that, before writing, it saw only what the `writtenBefore` field lists. |
| Window and coverage | `prereg_check.py` | Holds. The list is the 30 complete UTC days before 2026-12-04 (11-04 to 12-03). run1 has 30 day files per token and none is missing. The repeat draw (seed 20261204) is the one the file says. |
| Day boundaries | `archive.py` | Holds. For each of the 30 days, all 26 boundary blocks (opening, 23 hours, bid, decision) pass the header check ts(b−1) < target ≤ ts(b). Because timestamps never decrease, that makes each block the only correct answer. |
| Path data | `archive.py`, `classify.py`, `out/classify.json` | Holds. Every v3 Swap event of both pools in (opening, decision] was fetched again with `eth_getLogs`: 597,233 NVDA and 349,766 SPCX. slot0 was read at all 26 boundary blocks per day. At all 750 marks per token, the last fetched swap at or before the block equals the archive slot0, and every mark (block, sqrtPriceX96, tick) equals run1. |
| Outcome of every day | `classify.py` | Holds on 60 of 60 days. The classes were recomputed from the hook's `_reached`, `_distance` and `MIN_BID_DISTANCE_TICKS = 50`: NVDA 21 lapse, 2 void, 6 live exercise, 1 knock-out; SPCX 22 lapse, 1 void, 1 unsold, 5 live exercise, 1 knock-out. The entrySwap and capSwap marks (block, log index, tick, transaction) are the same as run1's. The tick rule and the exact-price rule for "mark above strike" agree on every day. |
| Swap times and ticks named in the README | `swap_times.py`, `out/swap_times.json` | All 8 statements hold (void entries, SPCX 11-09 at 47 ticks, the 11-06 cap crossings, the 11-23 latching swaps). |
| Fork re-run | `rerun/`, `out/rerun/` | Ran on ports 18720 and 18721: all 13 knock-out and live-exercise days, plus 3 lapse days drawn with `random.Random(20261205).sample` from the 43 run1 lapse days (NVDA 11-04, SPCX 11-11, SPCX 11-29). Every labelled transaction has the same hash and gas as run1, including the knock-out proof, which so far had only run once. |
| Numbers from raw receipts | `derive.py`, `out/derive.json` | Hold on all 16 days. Premium comes from the `Sold` logs and equals the Safe's USDG outflow. Holder net and writer vs plain LP come from ERC20 `Transfer` logs, valued at the archive's 23:59 slot0 price. Each equals run1 to 6 decimals. Writer A − writer B mirrors holder A − holder B exactly in token units. For every transaction, the balance changes equal the logs, and over the whole lifecycle every party's balance change equals its logs. Lens quote = the `Exercised` log on all 13 exercise and knock-out days. |
| Knock-out day details | `ko_check.py`, `out/ko_check.json` | Hold: claim funded, escrow, focal strike, focal minus control (+675.42 / +668.17 NVDA, −5.47 / −12.50 SPCX), failing transactions (status 0, no logs, balances unchanged), and the shared redeem hash. |
| Every number and statement in `../README.md` | `readme_check.py`, `out/readme_check.json` | 228 checks against the evidence JSON, recomputed independently (means, medians, largest-day shares, every per-day cell, the focal transaction table, the knock-out table, text statements). All match. |

## README statements that are not exactly right

- **Checks, "Day boundaries":** it says the opening, bid and decision blocks equal `research/stock-replay/results/01-days.json`
  on all 30 days. `01-days.json` has no decision block for 2026-12-03, because its head is earlier than that day's
  23:59. So the decision block was compared on 29 days; for 12-03 only the opening and bid were. The header check
  above confirms the 12-03 decision block on its own.
- **Checks, "Path replay":** "370 ticks away from that day's range" is the distance from the local tick −227,070,
  which is the mark's price. Measured from the real tick −227,071, it is 371. This is a matter of wording, not an error.
- **Checks, "Swap source":** the counts 597,233 and 349,766 are all swaps in the 30 terms. The cached part, up to block
  129,185,073, is 592,758 and 347,702.

## Not done

- The fork re-run reused the builder's transaction driver (a copy of `run.py`). The term setup it builds (lot
  size, range ticks, auction schedule, the order of the holder's actions) was therefore reproduced, not built
  independently. Only the archive classification, the arithmetic on logs and the README recomputation are independent.
- The revert reasons `StrikeAboveMax()` and `FloorPending()` come from `eth_call` inside the re-run driver. The raw
  receipts only show status 0, no logs and unchanged balances.
- The 44 days not re-run on a fork (the void, unsold and remaining lapse days) were checked only through their
  archive classification and the README recomputation.

## Rerun

```sh
D=research/stock-floor-everyday/check
export VCHECK_DIR=<scratch directory outside the repo>   # raw archive data and the copy of the builder cache
python3 $D/prereg_check.py
python3 $D/readme_check.py
CHAINSTACK_RPC_4663=<archive endpoint> python3 $D/archive.py        # about 10 minutes, about 8,000 JSON-RPC items
python3 $D/classify.py
cp -R research/stock-floor-everyday/cache "$VCHECK_DIR/rerun-cache"
FOUNDRY_OUT=... FOUNDRY_CACHE_PATH=... UHI_VCHECK_ANVIL_PORT=18720 python3 $D/rerun/run.py --token NVDA \
    --out $D/out/rerun/NVDA --days 2026-11-04,2026-11-12,2026-11-15,2026-11-17,2026-11-22,2026-11-23,2026-11-29,2026-12-01
FOUNDRY_OUT=... FOUNDRY_CACHE_PATH=... UHI_VCHECK_ANVIL_PORT=18721 python3 $D/rerun/run.py --token SPCX --no-build \
    --out $D/out/rerun/SPCX --days 2026-11-11,2026-11-12,2026-11-15,2026-11-17,2026-11-23,2026-11-27,2026-11-29,2026-11-30
python3 $D/derive.py
python3 $D/ko_check.py
python3 $D/swap_times.py
```
