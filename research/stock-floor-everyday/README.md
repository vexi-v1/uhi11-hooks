# RangeCall escrowed floor on every NVDA/USDG and SPCX/USDG day of a 30-day window, replayed on 4663 forks

`research/stock-floor` and `research/stock-fork` showed the floor on hand-picked windows (2026-11-23 and one week).
This folder applies the `research/stock-floor-ant` method to **every** complete UTC day from 2026-11-04 to 2026-12-03
for both tokens, under one rule written before any path of this folder was fetched (`PREREG.json`, written
2026-12-04T03:35:20Z by `date -u`). No day was dropped: 30 NVDA days and 30 SPCX days ran, 60 forks in all.

- Pools: Uniswap v3 NVDA/USDG 0.05% `0xd4eb21209c4d6093f80b5b84f5c45cc093ea14a3` (NVDA
  `0xd0601ce157db5bdc3162bbac2a2c8af5320d9eec` is currency1) and SPCX/USDG 0.05%
  `0xc61284332117c3fb23a2a56cceffd07f7af60029` (SPCX `0x4a0e65a3eccec6dbe60ae065f2e7bb85fae35eea` is currency0).
  These are the pools of `research/stock-floor` and `research/stock-fork`.
- One private Anvil fork per token and day, pinned at that day's opening block, chain id 31337, real NVDA, SPCX and
  USDG contracts, the official v4 PoolManager. No transaction was sent to any public network.
- Hook A is the current RangeCall hook at floorBps 2500. Twin B is the same hook at floorBps 0. A hookless plain pool
  holds the same range as the writer benchmark.

## Headline

| Outcome on the fork | NVDA days | SPCX days |
|---|---|---|
| Lapse (live at 23:59, mark at or below the strike) | 21 | 22 |
| Void (range entered before the 01:59 bid; the hook refuses the sale) | 2 (11-06, 11-24) | 1 (11-06) |
| Unsold (bid refused for another reason) | 0 | 1 (11-09, `TooCloseToStrike`) |
| Live exercise (mark above the strike, no knock-out) | 6 | 5 |
| Knock-out | 1 (11-23) | 1 (11-23) |
| **Floor delivered to the holder** | **7** (6 live exercises + the knock-out) | **5** (the live exercises) |

Means over all 30 days (no-sale days count 0), USDG per day for a lot of about 100 stock tokens, and bp of the lot's
value at the open:

| | NVDA hook A (floor) | NVDA twin B | SPCX hook A (floor) | SPCX twin B |
|---|---|---|---|---|
| Premium, mean over the 28 sold days | 43.02 | 34.42 | 36.34 | 29.08 |
| Holder net after premium, mean | **+34.36** (+26.52 bp) | **+10.33** (+8.69 bp) | **+5.37** (+4.24 bp) | **+5.78** (+4.55 bp) |
| Holder net after premium, median | −40.41 | −32.33 | −35.91 | −28.73 |
| Share of the holder mean from the single largest day | 95.3% (11-23) | 101.3% (11-23) | 184.7% (11-23) | 175.5% (11-23) |
| Holder mean without that day | +1.68 | −0.14 | −4.70 | −4.52 |
| Writer vs plain LP, mean | −34.36 (−26.52 bp) | −10.33 (−8.69 bp) | +6.19 (+4.56 bp) | +5.78 (+4.25 bp) |
| Writer vs plain LP, median | +40.41 | +32.33 | +36.06 | +28.84 |

- **One day carries the mean.** On a typical day the holder loses the premium (the medians). The positive holder
  means come from 2026-11-23, the one knock-out day in the window for both tokens. Without it, the holder mean is
  about zero for NVDA and negative for SPCX.
- **2026-11-23 is the day `research/stock-floor` hand-picked.** Run under the fixed daily rule, its latching swaps are
  the same blocks that `research/stock-replay` recorded (NVDA 121,457,952, SPCX 121,479,555). The other 29 days per
  token show what that window left out: 21 to 22 lapses, 5 to 6 live exercises, 2 void or unsold days per token.
- **The floor is a transfer from writer A to the holder.** On every day, writer A − writer B is the exact mirror of
  holder A − holder B. Over the window, holder A − holder B has mean +24.04 for NVDA (92.7% of it from 11-23) and
  −0.41 for SPCX. On SPCX's knock-out day the mark was below the strike, so the rational holder did not take the floor
  and paid hook A's higher premium for nothing.
- **The premium is set by the hook's clock, not by demand.** With one bidder at 01:59, every sale cleared at
  26.208 bp of notional on hook A and 20.967 bp on twin B. Hook A's premium is 25% higher because its Dutch start and
  reserve include the floor.
- **Every check held.** Lens quote = execution on all 13 exercise and knock-out days. Token conservation held for
  every holder transaction and every lifecycle (60 of 60 days). The 10-day repeat matched run1 in every field except
  local block hashes.

## Knock-out day 2026-11-23: the floor proof

| | NVDA | SPCX |
|---|---|---|
| Real latching swap (capSwap mark) | block 121,457,952 log 116, 13:56:03 UTC, tx `0x8a384bcb…c177` | block 121,479,555 log 114, 14:32:15 UTC, tx `0x33ae45bb…1d25` |
| Local knock-out swap (hook A pool), gas | `0x15507629…980c`, 378,720 | `0xc4a3153a…23ea`, 355,970 |
| Knock-out swap `BalanceDelta`: hooked = plain | yes | yes |
| Claim funded (both hooks) | 342.910202 | 332.443579 |
| Escrow after the knock-out (hook A) | 25.000000000033971108 NVDA | 25.000000000034013623 SPCX |
| 23:59 mark vs strike | 165.28 > 138.26 | 133.82 ≤ 134.04 |
| Rational branch (PREREG) | focal: A exercises the floor, B claims | claim on both; the floor goes to writer A |
| Focal `exerciseWithMinBase(1, e, e, claimFunded, strikeQuote(e))` | `0xa6c561069995cf51d3150c304b197bee28dda4228ed00e0c8977b75e3e6a4dfd`, 280,473 gas, strike 3,456.569891 | `0x0de8ac687fcd21c4cf9ba32a1413aa91708895bd48e9330197601d2859785530`, 282,382 gas, strike 3,351.065270 (proof branch only) |
| Lens quote = execution | yes | yes |
| Control `claim()` on twin B | `0xdcf78934…6af0`, 0 stock, 342.910202 | `0xfe2e5d3d…2812`, 0 stock, 332.443579 |
| Failing: focal with `maxStrike` one atom low | `0x7eb4e977…3eed`, `StrikeAboveMax()`, state unchanged | `0x4dcb38c1…884c`, same |
| Failing: writer A `redeem` while the floor is pending | `0x37dfe823…596d`, `FloorPending()`, state unchanged | `0x797046c5…2df7`, same |
| Focal minus control at the mark / after premiums | +675.42 / **+668.17** | −5.47 / −12.50 (so the rational holder claims) |
| Holder A / B after premiums (rational branch) | 982.09 / 313.92 | 297.31 / 304.34 |
| Writer A / B vs plain LP | −982.09 / −313.92 | +49.43 / +42.41 |
| Lifecycle conservation (focal branch, fork Transfer logs) | 173 logs, both tokens sum 0 | 174 logs, both tokens sum 0 |

- The pending-redeem transaction and the later floor-lapse `redeem` share a hash. They are the same signed
  transaction mined on sibling branches; the `receipts` labels tell them apart. The same holds for SPCX's `claim()`
  on hook A in the proof and in the rational branch.
- On SPCX, writer vs plain LP is positive on the knock-out day. After the knock-out the plain LP kept its range and
  ended the day holding stock bought back on the way down from the cap. So it is not the mirror of the holder there.
  Writer A − writer B (+7.03) is the mirror of holder A − holder B (−7.03).

## Void and unsold days

| Token, day | Why no right was sold |
|---|---|
| NVDA 11-06 | A swap at 00:28:02 ended 1 tick inside the strike edge (224,149 against 224,150). |
| NVDA 11-24 | A swap at 01:08:22 ended 4 ticks inside (225,036 against 225,040). |
| SPCX 11-06 | A swap at 00:12:34 ended exactly on the strike edge (−228,040), which the hook counts as entered. |
| SPCX 11-09 | Not entered, but the bid mark was 47 ticks from the strike, under the hook's 50-tick minimum (`TooCloseToStrike`). |

On 11-06 both real paths later went past the cap (NVDA 14:40:48, SPCX 14:30:11 UTC). No right existed on those days.

## NVDA: every day (run1; USDG unless stated)

| Day (UTC) | Outcome | Open | Strike | Cap | 23:59 mark (vs open) | Premium A / B | Holder A / B | Writer A / B vs plain LP | Lens = exec | Conservation |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-11-04 | lapse | 208.20 | 212.54 | 223.21 | 201.34 (-3.29%) | 55.70 / 44.56 | -55.70 / -44.56 | 55.70 / 44.56 | n/a | holds |
| 2026-11-05 | lapse | 201.34 | 205.44 | 215.75 | 180.61 (-10.30%) | 53.84 / 43.07 | -53.84 / -43.07 | 53.84 / 43.07 | n/a | holds |
| 2026-11-06 | void | 180.75 | 184.41 | 193.67 | 188.17 (+4.10%) | no sale | 0.00 / 0.00 | 0.00 / 0.00 | n/a | holds |
| 2026-11-07 | lapse | 188.17 | 192.12 | 201.77 | 187.45 (-0.38%) | 50.35 / 40.28 | -50.35 / -40.28 | 50.35 / 40.28 | n/a | holds |
| 2026-11-08 | lapse | 187.45 | 191.36 | 200.97 | 179.57 (-4.20%) | 50.15 / 40.12 | -50.15 / -40.12 | 50.15 / 40.12 | n/a | holds |
| 2026-11-09 | lapse | 179.67 | 183.30 | 192.51 | 179.97 (+0.17%) | 48.04 / 38.43 | -48.04 / -38.43 | 48.04 / 38.43 | n/a | holds |
| 2026-11-10 | lapse | 180.16 | 183.85 | 193.09 | 170.21 (-5.52%) | 48.19 / 38.55 | -48.19 / -38.55 | 48.19 / 38.55 | n/a | holds |
| 2026-11-11 | lapse | 170.19 | 173.67 | 182.39 | 160.45 (-5.73%) | 45.52 / 36.41 | -45.52 / -36.41 | 45.52 / 36.41 | n/a | holds |
| 2026-11-12 | live exercise | 160.56 | 163.88 | 172.11 | 168.24 (+4.78%) | 42.95 / 34.36 | 383.43 / 283.15 | -383.43 / -283.15 | yes | holds |
| 2026-11-13 | lapse | 168.22 | 171.77 | 180.39 | 160.93 (-4.33%) | 45.02 / 36.01 | -45.02 / -36.01 | 45.02 / 36.01 | n/a | holds |
| 2026-11-14 | lapse | 160.94 | 164.21 | 172.46 | 159.82 (-0.70%) | 43.04 / 34.43 | -43.04 / -34.43 | 43.04 / 34.43 | n/a | holds |
| 2026-11-15 | live exercise | 159.82 | 163.06 | 171.25 | 165.59 (+3.61%) | 42.74 / 34.19 | 233.20 / 178.52 | -233.20 / -178.52 | yes | holds |
| 2026-11-16 | lapse | 165.51 | 168.87 | 177.35 | 156.19 (-5.63%) | 44.26 / 35.41 | -44.26 / -35.41 | 44.26 / 35.41 | n/a | holds |
| 2026-11-17 | live exercise | 156.19 | 159.36 | 167.36 | 161.69 (+3.53%) | 41.76 / 33.41 | 215.27 / 165.18 | -215.27 / -165.18 | yes | holds |
| 2026-11-18 | lapse | 161.58 | 164.87 | 173.15 | 152.03 (-5.91%) | 43.21 / 34.57 | -43.21 / -34.57 | 43.21 / 34.57 | n/a | holds |
| 2026-11-19 | lapse | 152.01 | 155.11 | 162.90 | 145.83 (-4.06%) | 40.65 / 32.52 | -40.65 / -32.52 | 40.65 / 32.52 | n/a | holds |
| 2026-11-20 | lapse | 145.92 | 148.88 | 156.36 | 129.57 (-11.20%) | 39.02 / 31.22 | -39.02 / -31.22 | 39.02 / 31.22 | n/a | holds |
| 2026-11-21 | lapse | 129.54 | 132.18 | 138.82 | 130.77 (+0.95%) | 34.64 / 27.71 | -34.64 / -27.71 | 34.64 / 27.71 | n/a | holds |
| 2026-11-22 | live exercise | 130.77 | 133.51 | 140.21 | 135.18 (+3.37%) | 34.99 / 27.99 | 152.48 / 117.69 | -152.48 / -117.69 | yes | holds |
| 2026-11-23 | knock-out | 135.48 | 138.26 | 145.21 | 165.28 (+22.00%) | 36.24 / 28.99 | 982.09 / 313.92 | -982.09 / -313.92 | yes | holds |
| 2026-11-24 | void | 165.28 | 168.70 | 177.18 | 152.89 (-7.50%) | no sale | 0.00 / 0.00 | 0.00 / 0.00 | n/a | holds |
| 2026-11-25 | lapse | 152.86 | 156.05 | 163.88 | 150.55 (-1.51%) | 40.90 / 32.72 | -40.90 / -32.72 | 40.90 / 32.72 | n/a | holds |
| 2026-11-26 | lapse | 150.58 | 153.72 | 161.44 | 150.64 (+0.04%) | 40.29 / 32.23 | -40.29 / -32.23 | 40.29 / 32.23 | n/a | holds |
| 2026-11-27 | lapse | 150.64 | 153.72 | 161.44 | 149.06 (-1.05%) | 40.29 / 32.23 | -40.29 / -32.23 | 40.29 / 32.23 | n/a | holds |
| 2026-11-28 | lapse | 149.06 | 152.19 | 159.84 | 148.14 (-0.62%) | 39.89 / 31.91 | -39.89 / -31.91 | 39.89 / 31.91 | n/a | holds |
| 2026-11-29 | live exercise | 148.14 | 151.28 | 158.88 | 151.56 (+2.31%) | 39.65 / 31.72 | -5.17 / -4.24 | 5.17 / 4.24 | yes | holds |
| 2026-11-30 | lapse | 151.55 | 154.65 | 162.41 | 152.63 (+0.71%) | 40.53 / 32.42 | -40.53 / -32.42 | 40.53 / 32.42 | n/a | holds |
| 2026-12-01 | live exercise | 152.72 | 155.89 | 163.72 | 156.18 (+2.27%) | 40.86 / 32.68 | -4.92 / -4.05 | 4.92 / 4.05 | yes | holds |
| 2026-12-02 | lapse | 156.18 | 159.36 | 167.36 | 150.22 (-3.82%) | 41.76 / 33.41 | -41.76 / -33.41 | 41.76 / 33.41 | n/a | holds |
| 2026-12-03 | lapse | 150.22 | 153.26 | 160.96 | 149.99 (-0.15%) | 40.17 / 32.13 | -40.17 / -32.13 | 40.17 / 32.13 | n/a | holds |

## SPCX: every day (run1; USDG unless stated)

| Day (UTC) | Outcome | Open | Strike | Cap | 23:59 mark (vs open) | Premium A / B | Holder A / B | Writer A / B vs plain LP | Lens = exec | Conservation |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-11-04 | lapse | 140.98 | 143.91 | 151.13 | 134.71 (-4.45%) | 37.72 / 30.17 | -37.72 / -30.17 | 37.72 / 30.17 | n/a | holds |
| 2026-11-05 | lapse | 134.70 | 137.44 | 144.34 | 122.56 (-9.01%) | 36.02 / 28.82 | -36.02 / -28.82 | 36.02 / 28.82 | n/a | holds |
| 2026-11-06 | void | 122.44 | 124.98 | 131.26 | 135.19 (+10.41%) | no sale | 0.00 / 0.00 | 0.00 / 0.00 | n/a | holds |
| 2026-11-07 | lapse | 135.19 | 137.99 | 144.92 | 134.88 (-0.23%) | 36.16 / 28.93 | -36.16 / -28.93 | 36.16 / 28.93 | n/a | holds |
| 2026-11-08 | lapse | 134.88 | 137.71 | 144.63 | 134.80 (-0.06%) | 36.09 / 28.87 | -36.09 / -28.87 | 36.09 / 28.87 | n/a | holds |
| 2026-11-09 | unsold | 134.82 | 137.57 | 144.48 | 142.38 (+5.61%) | no sale | 0.00 / 0.00 | 0.00 / 0.00 | n/a | holds |
| 2026-11-10 | lapse | 142.38 | 145.35 | 152.65 | 143.68 (+0.92%) | 38.09 / 30.48 | -38.09 / -30.48 | 38.09 / 30.48 | n/a | holds |
| 2026-11-11 | lapse | 143.68 | 146.67 | 154.03 | 137.58 (-4.25%) | 38.44 / 30.75 | -38.44 / -30.75 | 38.44 / 30.75 | n/a | holds |
| 2026-11-12 | live exercise | 137.57 | 140.35 | 147.40 | 141.68 (+2.99%) | 36.78 / 29.43 | 116.73 / 90.79 | -116.73 / -90.79 | yes | holds |
| 2026-11-13 | lapse | 141.68 | 144.63 | 151.89 | 136.68 (-3.53%) | 37.90 / 30.32 | -37.90 / -30.32 | 37.90 / 30.32 | n/a | holds |
| 2026-11-14 | lapse | 136.68 | 139.51 | 146.52 | 135.15 (-1.12%) | 36.56 / 29.25 | -36.56 / -29.25 | 36.56 / 29.25 | n/a | holds |
| 2026-11-15 | live exercise | 135.15 | 137.99 | 144.92 | 139.98 (+3.57%) | 36.16 / 28.93 | 183.51 / 140.90 | -183.51 / -140.90 | yes | holds |
| 2026-11-16 | lapse | 140.03 | 142.90 | 150.08 | 137.74 (-1.64%) | 37.45 / 29.96 | -37.45 / -29.96 | 37.45 / 29.96 | n/a | holds |
| 2026-11-17 | live exercise | 137.72 | 140.49 | 147.55 | 143.28 (+4.04%) | 36.82 / 29.46 | 255.32 / 192.91 | -255.32 / -192.91 | yes | holds |
| 2026-11-18 | lapse | 143.28 | 146.23 | 153.57 | 144.60 (+0.92%) | 38.32 / 30.66 | -38.32 / -30.66 | 38.32 / 30.66 | n/a | holds |
| 2026-11-19 | lapse | 144.60 | 147.55 | 154.96 | 136.81 (-5.39%) | 38.67 / 30.94 | -38.67 / -30.94 | 38.67 / 30.94 | n/a | holds |
| 2026-11-20 | lapse | 137.10 | 139.93 | 146.96 | 129.45 (-5.58%) | 36.67 / 29.34 | -36.67 / -29.34 | 36.67 / 29.34 | n/a | holds |
| 2026-11-21 | lapse | 129.45 | 132.18 | 138.82 | 130.72 (+0.98%) | 34.64 / 27.71 | -34.64 / -27.71 | 34.64 / 27.71 | n/a | holds |
| 2026-11-22 | lapse | 130.72 | 133.37 | 140.07 | 131.35 (+0.48%) | 34.96 / 27.96 | -34.96 / -27.96 | 34.96 / 27.96 | n/a | holds |
| 2026-11-23 | knock-out | 131.36 | 134.04 | 140.77 | 133.82 (+1.88%) | 35.13 / 28.10 | 297.31 / 304.34 | 49.43 / 42.41 | yes | holds |
| 2026-11-24 | lapse | 133.86 | 136.61 | 143.47 | 126.19 (-5.73%) | 35.80 / 28.64 | -35.80 / -28.64 | 35.80 / 28.64 | n/a | holds |
| 2026-11-25 | lapse | 126.19 | 128.79 | 135.25 | 127.79 (+1.27%) | 33.75 / 27.00 | -33.75 / -27.00 | 33.75 / 27.00 | n/a | holds |
| 2026-11-26 | lapse | 127.87 | 130.47 | 137.02 | 129.27 (+1.10%) | 34.19 / 27.36 | -34.19 / -27.36 | 34.19 / 27.36 | n/a | holds |
| 2026-11-27 | live exercise | 129.31 | 131.92 | 138.54 | 132.38 (+2.38%) | 34.57 / 27.66 | 22.00 / 17.26 | -22.00 / -17.26 | yes | holds |
| 2026-11-28 | lapse | 132.39 | 135.12 | 141.90 | 132.44 (+0.04%) | 35.41 / 28.33 | -35.41 / -28.33 | 35.41 / 28.33 | n/a | holds |
| 2026-11-29 | lapse | 132.49 | 135.25 | 142.05 | 133.39 (+0.68%) | 35.45 / 28.36 | -35.45 / -28.36 | 35.45 / 28.36 | n/a | holds |
| 2026-11-30 | live exercise | 133.41 | 136.20 | 143.04 | 137.27 (+2.89%) | 35.70 / 28.56 | 88.61 / 69.18 | -88.61 / -69.18 | yes | holds |
| 2026-12-01 | lapse | 137.27 | 140.07 | 147.11 | 136.21 (-0.77%) | 36.71 / 29.37 | -36.71 / -29.37 | 36.71 / 29.37 | n/a | holds |
| 2026-12-02 | lapse | 136.23 | 139.09 | 146.08 | 138.30 (+1.52%) | 36.45 / 29.16 | -36.45 / -29.16 | 36.45 / 29.16 | n/a | holds |
| 2026-12-03 | lapse | 138.30 | 141.20 | 148.29 | 138.80 (+0.36%) | 37.01 / 29.60 | -37.01 / -29.60 | 37.01 / 29.60 | n/a | holds |

## Focal transactions on exercise and knock-out days (local fork, run1)

| Token | Day | Outcome | Transaction | Hash | Gas |
|---|---|---|---|---|---|
| NVDA | 2026-11-12 | live exercise | live exercise, hook A | `0xfb23b27af412892a54eef142fdf42310b653d7053b980a307205cd53e524d9a2` | 464,572 |
| NVDA | 2026-11-12 | live exercise | live exercise, twin B | `0xec7ef45b946b161a0fd2bca0db33d9a297f49af50ca0e0aad300b5a0eebecc73` | 461,583 |
| NVDA | 2026-11-15 | live exercise | live exercise, hook A | `0xdd28c911eda06cd35d80c1d1327bc3f671a9d8b645880887cb61ccd186490966` | 464,764 |
| NVDA | 2026-11-15 | live exercise | live exercise, twin B | `0x93f5907c6afd3d1b69340ff65ba1329fdad6c472c9801cbc5e3f7e0b0848c43f` | 461,775 |
| NVDA | 2026-11-17 | live exercise | live exercise, hook A | `0x086faac51aa3269c2478051c50fdd9fb991fd4075472cb51b227c2ba4610cc81` | 464,716 |
| NVDA | 2026-11-17 | live exercise | live exercise, twin B | `0x1ce9344d178bab9b8e09c22903e2a452d5410cc96cc84531569479e138491dae` | 461,703 |
| NVDA | 2026-11-22 | live exercise | live exercise, hook A | `0x2333a19f4e09b24c5e690fe49202beb2db7bdae13a78906c9f4718883df2a07c` | 415,712 |
| NVDA | 2026-11-22 | live exercise | live exercise, twin B | `0x42004ddf1270a3377062851f551ac0998fbd52f8c74388f09ab1fa06c2dc0a10` | 395,611 |
| NVDA | 2026-11-23 | knock-out | knock-out swap, hook A pool | `0x15507629f4b249eb167a6399763f60b36f36907236ca8d77f0b00842328c980c` | 378,720 |
| NVDA | 2026-11-23 | knock-out | focal exerciseWithMinBase, hook A | `0xa6c561069995cf51d3150c304b197bee28dda4228ed00e0c8977b75e3e6a4dfd` | 280,473 |
| NVDA | 2026-11-29 | live exercise | live exercise, hook A | `0x777dac220caad9f80debef13f4d06aa3c0d67f3257d0ca5c074b653a8b8b90bb` | 478,079 |
| NVDA | 2026-11-29 | live exercise | live exercise, twin B | `0x27b6a79f9d86be47e2e311fe8fff2b4811f1129b3ea13f7b38ad505d6446ff55` | 475,090 |
| NVDA | 2026-12-01 | live exercise | live exercise, hook A | `0x73bdf3a5954e761389c5a437b67c0836f0d9d47873fc3bc9b22918944f631e66` | 464,401 |
| NVDA | 2026-12-01 | live exercise | live exercise, twin B | `0x3dce3ca7ad4354f7fe542afa69abbbc31605f089e8ad0cee6b8b2a2c16018f5e` | 461,400 |
| SPCX | 2026-11-12 | live exercise | live exercise, hook A | `0x0a79eb7fcf75b8f753c9ef2adaa0e1069f771d8eaf25f6652372044b2dfe37ff` | 466,142 |
| SPCX | 2026-11-12 | live exercise | live exercise, twin B | `0xe22b4ba9e9cc1fadbf1ccf415c274298ebd42d8edfe324477dce556f30897f75` | 463,141 |
| SPCX | 2026-11-15 | live exercise | live exercise, hook A | `0x0796a4cc45012fee4411cedd75d244eb771639127249d1582ae011ffe8288583` | 466,202 |
| SPCX | 2026-11-15 | live exercise | live exercise, twin B | `0x8bb62b95e6adf34bfb04f9e34d960ee4a0195f8a385470e65602790c1e324193` | 463,213 |
| SPCX | 2026-11-17 | live exercise | live exercise, hook A | `0x3c64c962ed943517fbcda98d30c8919702ef397731a6742ff25cbb670575db59` | 466,274 |
| SPCX | 2026-11-17 | live exercise | live exercise, twin B | `0x778dc6c830c4de1750a2b085c01444990c924515758707856433999b3c8a4897` | 463,249 |
| SPCX | 2026-11-23 | knock-out | knock-out swap, hook A pool | `0xc4a3153a7418b2fad1073d5aea17892a15f2748e4be861c95889a013214223ea` | 355,970 |
| SPCX | 2026-11-23 | knock-out | focal exerciseWithMinBase, hook A | `0x0de8ac687fcd21c4cf9ba32a1413aa91708895bd48e9330197601d2859785530` | 282,382 |
| SPCX | 2026-11-23 | knock-out | rational claim(), hook A | `0x70bdbd13923117fc52773c6e8d43f4cdd6d6e8297ff85b4cd6bcb88a85b55b27` | 154,544 |
| SPCX | 2026-11-27 | live exercise | live exercise, hook A | `0xca5b44148f91dfb6cd3c0313c1abead5186996cb24ca740b0e831cea55fc74f8` | 479,892 |
| SPCX | 2026-11-27 | live exercise | live exercise, twin B | `0x9c5dcee933a96c0cd50999b61a4c0af54227d483f27f5ee6e1a36912ba0f78c6` | 476,891 |
| SPCX | 2026-11-30 | live exercise | live exercise, hook A | `0xfd16fab83a5e5c7bcffb6dab2a38cfe9cc5e7075e086581a442a1326105eacfc` | 480,030 |
| SPCX | 2026-11-30 | live exercise | live exercise, twin B | `0xe955c5c1c1785cf74e37ff3975311e5965d2c0b272833fbc8d75834652f8561e` | 477,005 |

## Statistics over all days (USDG)

| Token | Series | n | Mean | Median | Largest day | Its value | Share of the mean | Mean without it |
|---|---|---|---|---|---|---|---|---|
| NVDA | premiumA_USDG | 30 | 40.15 | 41.33 | 2026-11-04 | 55.70 | 4.6% | 39.62 |
| NVDA | premiumB_USDG | 30 | 32.12 | 33.06 | 2026-11-04 | 44.56 | 4.6% | 31.69 |
| NVDA | holderA_USDG | 30 | 34.36 | -40.41 | 2026-11-23 | 982.09 | 95.3% | 1.68 |
| NVDA | holderB_USDG | 30 | 10.33 | -32.33 | 2026-11-23 | 313.92 | 101.3% | -0.14 |
| NVDA | writerA_vsPlain_USDG | 30 | -34.36 | 40.41 | 2026-11-23 | -982.09 | 95.3% | -1.68 |
| NVDA | writerB_vsPlain_USDG | 30 | -10.33 | 32.33 | 2026-11-23 | -313.92 | 101.3% | 0.14 |
| NVDA | holderAMinusB_USDG | 30 | 24.04 | -8.08 | 2026-11-23 | 668.17 | 92.7% | 1.83 |
| SPCX | premiumA_USDG | 30 | 33.92 | 36.16 | 2026-11-19 | 38.67 | 3.8% | 33.76 |
| SPCX | premiumB_USDG | 30 | 27.14 | 28.93 | 2026-11-19 | 30.94 | 3.8% | 27.01 |
| SPCX | holderA_USDG | 30 | 5.37 | -35.91 | 2026-11-23 | 297.31 | 184.7% | -4.70 |
| SPCX | holderB_USDG | 30 | 5.78 | -28.73 | 2026-11-23 | 304.34 | 175.5% | -4.52 |
| SPCX | writerA_vsPlain_USDG | 30 | 6.19 | 36.06 | 2026-11-17 | -255.32 | -137.5% | 15.21 |
| SPCX | writerB_vsPlain_USDG | 30 | 5.78 | 28.84 | 2026-11-17 | -192.91 | -111.3% | 12.63 |
| SPCX | holderAMinusB_USDG | 30 | -0.41 | -7.18 | 2026-11-17 | 62.40 | -503.6% | -2.58 |

- All 30 days count, so the premium rows include 0 on the no-sale days (sold-day means are in the headline).
- "Largest day" is the day with the largest absolute value. Its share is its value divided by the sum over all days,
  so it exceeds 100% when the other days sum to less than zero, and is negative when it has the opposite sign of the
  sum (SPCX writer rows: the largest day is the 11-17 live exercise, a loss, while the sum is a gain).
- The same statistics over sold days only, the bp versions and the min and max are in `evidence/summary.json`.

## Method (as in research/stock-floor-ant, rules in PREREG.json)

| Item | Value |
|---|---|
| Days | Every complete UTC day of the 30 days before `PREREG.json` was written: 2026-11-04 to 2026-12-03. |
| Forks | One per token and day at its opening block (the last block before 00:00 UTC). Official PoolManager `0x8366a39c…0951`, StateView, Safe 1.4.1 contracts and the real stock and USDG contracts, all from 4663 state. |
| Range | `u = tick` if the stock is currency0 (SPCX), else `u = −tick` (NVDA). `center = ceil(u_open/10)·10`, strike edge center+200, cap center+690 (width 490). |
| Pools and lot | Hook A (floorBps 2500), twin hook B (floorBps 0) and a hookless plain pool at the real opening price, fee 500. Tick spacing is the first free hookless spacing: 5 on every NVDA day, 2 on every SPCX day. Background liquidity is the real pool's active liquidity at the opening, uniform over the path band ± 2000 ticks. Lot: liquidity for 100 stock tokens of range base. Writer A also escrows `ceil(base × 2500 / 10000)`, about 25 tokens. |
| Schedule | Auction 01:00 to 02:00 UTC, reserve 20 bp. One Safe bids for both rights in one MultiSendCallOnly transaction, in the block after the real 01:59 mark. Expiry at 00:00 the next day. |
| Path | **Real sampled path, replayed by constructed swaps.** Marks: end-of-block `slot0` at the opening, every whole hour, the 01:59 bid block and the 23:59 decision block, plus `entrySwap` (first real swap before the bid that entered the range) and `capSwap` (first real swap after the bid that ended beyond the cap). Each mark is one trader swap per pool with `sqrtPriceLimitX96` = the real price. |
| Holder rule | Rational at the 23:59 mark. Live: exercise everything if the mark is above the strike, otherwise lapse. Knock-out: A exercises the floor if the mark is above the strike, otherwise `claim()`; B always calls `claim()`. |
| Exits | One empty block at expiry. Void or lapsed series are closed, writers redeem and the plain LP withdraws the identical range, all at the 23:59 price. |
| Metrics | Holder = value at the 23:59 mark of what the right delivered − premium. Writer = writer A − (plain LP + held floor), writer B − plain LP, at the 23:59 mark after expiry. Share of the mean from the largest day = value of the day with the largest absolute value / sum over the days. |

## Checks

- **Day boundaries.** The opening and bid blocks equal `research/stock-replay/results/01-days.json` on 30 of 30 days.
  The decision block equals it on 29 of 29 days where that file has one; it has none for 2026-12-03, because its
  head is earlier than that day's 23:59. Every boundary (opening, 23 hours, bid, decision) was re-checked against the
  block headers on either side, and the verifier's header check confirms the 12-03 decision block on its own.
  13 days (11-20 to 12-02) reuse the boundaries of `research/stock-floor-ant` (same definition); 17 were found here.
- **Swap source.** The 30 terms hold 597,233 NVDA and 349,766 SPCX swaps in all. Those up to block 129,185,073
  (592,758 NVDA and 347,702 SPCX) come from `research/stock-replay/cache/swaps-<SYMBOL>.json.gz`; the rest, on 12-03
  after that block, were read here with `eth_getLogs`.
  At all 750 end-of-block marks per token, the last cached swap at or before the mark's block has exactly the
  archive's `slot0` price.
- **Path replay.** The local tick equals the real tick at every replayed mark except one: SPCX 2026-11-16 hour19
  (real −227,071, local −227,070). That price is exactly the price of tick −227,070. The real pool reached it from
  above, the local pools from below, so the tick differs by the boundary convention, not by price. It was 370 ticks
  from that day's range measured from the local tick (371 from the real tick) and changed no hook state.
- **Hooked vs plain.** Hook A and twin B swaps have equal `BalanceDelta`s at every mark, and equal the plain pool's
  until the knock-out, on every day.
- **Repeatability.** `evidence/run2` re-ran the 10 days pre-stated in `PREREG.json` (seed 20261204): NVDA 11-04,
  11-06, 11-15, 11-19, 11-27 and SPCX 11-07, 11-09, 11-10, 11-20, 11-28. `evidence/repeatability.json` passes: each
  day file differs from run1 only in 102 to 109 local block-hash fields. The draw covered lapse, void, unsold and
  live-exercise days but no knock-out day.

## What ran, and how long it took

- All 60 token-days ran. The 80-minute fallback in `PREREG.json` (NVDA first, then SPCX back from 12-03) was not
  needed. NVDA ran in calendar order and SPCX latest first, in two parallel processes on ports 18700 and 18701.
- Path reads (`path.py` plus two parallel boundary searches): about 11 minutes, 9,119 archive requests.
- Forks, run1: 03:46:12 to 03:59:38 UTC on 2026-12-04, 13.4 minutes for both tokens (about 25 s per day).
- Forks, run2: 03:59:49 to 04:01:12 UTC, 1.4 minutes.

## Rerun

You need Foundry (`anvil`, `forge`, `cast`) and Python 3 (standard library only). Set `CHAINSTACK_RPC_4663` to an
archive endpoint for chain 4663, or name another variable in `UHI_4663_RPC_VAR`. The URL is never printed or
written. Set `FOUNDRY_OUT` and `FOUNDRY_CACHE_PATH` to a scratch directory. From the repo root:

```sh
D=research/stock-floor-everyday
python3 $D/path.py NVDA SPCX                         # archive reads, cached in $D/cache (gitignored)
UHI_EVERYDAY_ANVIL_PORT=18700 python3 $D/run.py --token NVDA --out $D/evidence/run3/NVDA
UHI_EVERYDAY_ANVIL_PORT=18701 python3 $D/run.py --token SPCX --out $D/evidence/run3/SPCX --no-build
python3 $D/compare.py $D/evidence/run1 $D/evidence/run3 $D/evidence/repeatability-run3.json
python3 $D/report.py $D/evidence/run3 $D/evidence/summary-run3.json   # tables and statistics, no RPC
```

- `--days` takes a comma-separated subset, for example the run2 draw. `run.py` refuses an existing `--out`.
- `compare.py` compares every day file of the second directory with the same day of the first.
- `report.py` regenerates `evidence/summary.json` and the tables in this README from a run directory.
- The port must be in 18700 to 18719. The script refuses a busy port.
- Without the `research/stock-replay` and `research/stock-floor-ant` caches, `path.py` reads every swap and boundary
  from the archive itself. That takes longer and should give the same path; the boundary `source` field and the
  `swapSources` list in each day file then name this folder instead, so `compare.py` reports those fields.

## What is real and what is local

- **Real:** 4663 state at each opening block (code, tokens, the real pool's price and active liquidity), every price
  mark, and the Swap events that place the two swap marks.
- **Local:** chain id 31337, accounts from `--mnemonic-seed-unsafe 4663023`, funding through `anvil_dealERC20`
  (nobody is impersonated), hooks, lens, routers, the three pools, the uniform background shape, every trade and
  every timestamp.

## Caveats

- **One bidder.** One Safe bids at 01:59, so the premium is the hook's Dutch price at that second (26.208 bp of
  notional on A, 20.967 bp on B, every sold day). Demand is not observed.
- **Sampled path.** 26 to 28 marks a day. Moves between marks are not replayed. The plain LP's fees are only those of
  the replayed swaps.
- **Constructed hourly swaps.** Each mark is reached by one local trader swap to the real price against a uniform
  copy of the real active liquidity, not by the real swaps. Only `entrySwap` and `capSwap` come from individual real
  swaps; they make the void and knock-out decisions follow the real swap sequence. The 23:59 exercise decision uses
  one end-of-block price.
- **Local gas.** Gas figures are local Anvil gas at the fork's base fee. L1 data fees are not modelled.
- **Writer vs plain LP after a knock-out** depends on the plain LP's path afterwards. The holder–writer mirror is
  exact only as writer A − writer B.
- **One knock-out day per token, on the same date.** The means depend on 2026-11-23 (see the largest-day shares).
  30 days is a short window. NVDA fell from 208.20 to 149.99 over it (−28%); SPCX went from 140.98 to 138.80.
- **Repeat coverage.** The repeated subset contains no knock-out day.


**Writer vs plain LP on knock-out days (added 2026-12-04).** `research/stock-floor-second-driver` replayed every real swap on 15 of these token-days instead of the sampled marks used here. Holder results agree. Writer vs plain LP agrees on days without a knock-out, but on all 9 knock-out days the sampled path here omits fee income the plain LP earns after the knock-out (0.2 to 166 bp under the same uniform-liquidity model), so the writer figures in this folder favour the writer on knock-out days; on SPCX 2026-08-04 and 2026-11-23 the sign changes from writer ahead to writer behind. Writer means that include knock-out days should be read with that in mind.

## Verifier's notes

A separate verifier checked this folder (`check/`, see `check/README.md`).

- Every outcome class was re-derived from archive data (a fresh `eth_getLogs` read of every Swap in each term, and
  `slot0` at every mark) with the hook's own reach and distance rules, and matches run1 on 60 of 60 days.
- All 13 live-exercise and knock-out days and 3 lapse days (NVDA 11-04, SPCX 11-11, SPCX 11-29, drawn with seed
  20261205) were re-run on the verifier's own forks. Every labelled transaction has the same hash and gas as run1,
  including both knock-out proofs. Premium, holder and writer figures re-derived from the raw receipt logs of these
  16 days equal run1 to 6 decimals. The other 44 days were not re-run on a fork; they were checked through the archive
  classification and a recomputation of this README from the evidence JSON.
- Strongest objection: the conclusion rests on one market date. Both tokens' only knock-out, and nearly all of each
  positive holder mean, fall on 2026-11-23 (95.3% of the NVDA hook A mean, 184.7% of the SPCX one), so a different
  30-day window could flip the sign. The premium is not market data: it is the hook's own Dutch price at 01:59 with
  one bidder. And the verifier's fork re-run reused a copy of this folder's `run.py` as its transaction driver, so an
  error in how a term is set up (lot sizing, the plain-LP benchmark, fees only on the constructed swaps, the order of
  the holder's actions) would be reproduced, not caught. The independent parts are the archive classification, the
  arithmetic on raw logs and the README recomputation.
