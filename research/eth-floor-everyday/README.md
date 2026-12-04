# RangeCall escrowed floor on every ETH day, executed on Ethereum mainnet forks (90 days)

**Headline.** The current hook (A: `floorBps` 2500, twin B: `floorBps` 0, plus a hookless plain pool) was run on an
Anvil fork of Ethereum mainnet for each of the 90 ETH days of the floor-curator model (2026-09-04 to 2026-12-02),
on the official v4 PoolManager with real USDC and real WETH, replaying **every one of the 593,542 real swaps** of the
USDC/WETH 0.05% pool in each day's term (opening block to the decision block at 23:58:59; swaps in the last minute of the day are outside the term by design). **All 90 days ran. The outcome class agrees with the model on 90/90 days (79
lapse, 5 knock-out, 4 live exercise, 2 void), and holder A minus B agrees on 90/90 days; the largest difference from
the model in any holder or premium field is 2.0e-6 bp of the lot.** Token conservation holds exactly on every day,
the lens quote equals execution on all 11 exercise transactions, and a re-run of 6 pre-drawn days is identical
except for CREATE2-salt-dependent fields.

What the floor did for the holder on ETH over these 90 days, per 10-WETH lot (16,193 to 27,763 USDC at the open):

| per day, all 90 days | mean | median |
|---|---:|---:|
| holder A (with floor) net | -12.23 USDC (-4.55 bp) | -63.73 USDC (-26.56 bp) |
| holder B (no floor) net | -8.90 USDC (-3.29 bp) | -50.98 USDC (-21.25 bp) |
| **holder A minus B (what the floor added)** | **-3.34 USDC (-1.27 bp)** | **-12.75 USDC (-5.31 bp)** |

The floor costs its 25% extra premium on every sold day and paid off on 5 days (the three knock-out days that ended
above the strike, and the two exercise days that ended well above it). Its mean is set by those few days: the largest single day (2026-09-18,
+274.45 USDC) has a size equal to 91% of the net 90-day sum, with the opposite sign (it offsets 48% of the other 89 days' negative total), and without it the mean is -6.46
USDC; without the largest three days (09-18, 11-04, 11-21) it is -10.23 USDC. **This is an executed confirmation of a
model whose outcomes were already known, not a blind test** (see `PREREG.json`, `whatThisIs`).

## What was fixed in advance (`PREREG.json`, timestamp 2026-12-04T07:15:57Z by `date -u`, file created 07:16:37Z and unchanged since, both before any fork or archive read)

- **Rule.** The every-day rule of `research/stock-floor-everyday/PREREG.json` is copied verbatim
  (`everydayRuleVerbatim`), with only these changes (`adaptations`): asset (stock -> WETH, USDG -> USDC), chain and
  pool (Ethereum mainnet, Uniswap v3 USDC/WETH 0.05% `0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640`, the floor-curator
  model's ETH pool), lot (10 WETH of range base instead of 100 stock tokens: 100 NVDA was about 18,000-20,000 USDG,
  10 WETH is 16,193-27,763 USDC here), maxBase 100 WETH, and the path (every real swap instead of ~26 marks, as in
  `research/stock-floor-second-driver`).
- **Token order.** USDC (`0xa0b8...`) < WETH (`0xc02a...`) by address, so USDC is currency0 and the base WETH is
  currency1 on the real pool and on all three local pools (`baseIsCurrency0 = false`, `u = -tick`). USDC has 6
  decimals, WETH 18. The range is `[-(center+690), -(center+200)]` in pool ticks; the strike is the upper tick.
- **Days.** All 90 ETH rows of `research/floor-curator/results/terms.csv`, none dropped.
- **Tolerance vs the model.** Outcome class identical; a bp field agrees if `|fork - model| <= max(0.10 bp, 0.2% of
  |fork|)` (the model's own `tol()`).
- **Repeatability.** Seed 20261204: knock-out days 2026-09-11, 2026-10-31; other days 2026-09-15, 09-28, 10-02, 10-21.
- **Known before writing.** The model's outcome for every day (and its holder and premium columns were in the same
  file). The fork can only confirm or contradict a known answer.

## Method (`archive.py`, `run.py`, `sol/SDActor.sol`, adapted from `research/stock-floor-second-driver`)

- **Boundaries.** Opening = last block before D 00:00:00 UTC (the fork block); bid = first block at or after
  01:59:00 (on mainnet's 12-second slots that is 01:59:11 on 89 days and 01:59:23 on 2026-10-31, an empty slot); decision = last block before 23:59:00 (23:58:59, except 23:58:47 on 2026-09-04). Found
  by interpolated bisection on archive headers and checked against both neighbouring headers. **90/90 equal to the
  model's opening, bid and decision blocks.**
- **Path.** Every Swap event of the real v3 pool in blocks (opening, decision], read with `eth_getLogs` in 2,000-block
  windows (cached in `cache/`, gitignored; the floor-curator swap cache was not used). Each swap whose post-swap
  `sqrtPriceX96` differs from the previous one becomes one price target, reached on each of the three pools by an
  exact-input swap with `sqrtPriceLimitX96` = the target. 593,542 real swaps (2,698 to 13,945 a day), 593,537 price
  moves (5 swaps left the price unchanged). Targets are sent in batches of 250 per transaction (one PoolManager
  unlock per batch); **nothing was dropped or merged**. Swaps of blocks up to the bid block run before the bid.
- **Pools.** Hook A (`floorBps` 2500) and twin B (`floorBps` 0) are deployed by CREATE2 to addresses ending in
  `2040`; the hookless plain pool is initialised on the PoolManager; all at the real opening `sqrtPriceX96`, fee
  500. Tick spacing = the first of 10, 5, 2, 1 whose hookless (USDC, WETH, 500) pool is not initialised on mainnet's
  PoolManager at the opening: spacing 10 is taken on mainnet, so **spacing 5 on all 90 days**.
- **Background.** Every pool gets the real pool's `liquidity()` at the opening, uniform over [min path tick - 2000,
  max path tick + 2000].
- **Lot.** Largest liquidity whose range base is at most 10 WETH (`LiquidityAmounts.getLiquidityForAmount1` on
  chain); writer A pays the floor `ceil(base x 2500 / 10000)` on top (exact on 90/90 days). Series: auction 01:00 to
  02:00, reserve 20 bp, expiry D+1 00:00, minLotQuote 1 USDC.
- **Funding.** Balance slots written directly (found by tracing `balanceOf`, verified by `balanceOf`), for WETH and
  for the USDC proxy (whose balance word keeps a blacklist flag in the top bit; all amounts are far below it).
- **Bid.** One bidder per hook (holder A, holder B) at `maxPrice = uint256 max`, in a local block stamped with the
  real bid block's timestamp, so it pays the hook's own Dutch price at that second. AuctionVoid -> void.
- **Holder at the decision block's timestamp.** Live and above the strike -> exercise everything with the lens
  calldata; live otherwise -> lapse; knock-out -> B `claim()`, A `exerciseWithMinBase` for the whole escrow if above
  the strike, else `claim()`. Then expiry, `close()`, `claimPremium()`, `redeem()`, plain LP exit, all at the
  decision price. Holder net and writer vs plain are valued at the real decision price.

## Per-class results (`evidence/run1`; every day in `DAYS.md`)

| class | days | premium A | premium B | holder A | holder B | holder A-B | A-B bp | writer A vs plain | writer B vs plain |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| lapse | 79 | 61.63 | 49.30 | -61.63 | -49.30 | -12.33 | -5.31 | 61.63 | 49.30 |
| knockOut | 5 | 62.34 | 49.87 | 656.48 | 545.37 | 111.11 | 46.85 | -54.19 | 56.92 |
| liveExercise | 4 | 49.91 | 39.93 | 121.26 | 91.76 | 29.50 | 17.84 | -121.26 | -91.76 |
| void | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

USDC per day, class means. Knock-out and exercise days:

| day | class | real swaps | lot at open | premium A | premium B | holder actions A/B | WETH to holder A | WETH to holder B | holder A | holder B | holder A-B | writer A vs plain | writer B vs plain | decision price |
|---|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---|---:|---:|---:|
| 2026-09-11 | knockOut | 7877 | 24373 | 64.73 | 51.78 | exerciseFloor/claim | 2.500000 | 0 | 622.56 | 565.14 | 57.42 (23.56 bp) | -393.75 | -336.33 | 2515.59 |
| 2026-09-18 | knockOut | 8757 | 24466 | 64.98 | 51.99 | exerciseFloor/claim | 2.500000 | 0 | 841.86 | 567.40 | 274.45 (112.18 bp) | -853.63 | -579.18 | 2612.39 |
| 2026-10-29 | knockOut | 7743 | 23571 | 62.62 | 50.10 | claim/claim | 0 | 0 | 534.27 | 546.80 | -12.52 (-5.31 bp) | 1493.89 | 1481.36 | 2252.99 |
| 2026-10-31 | knockOut | 5229 | 22423 | 59.00 | 47.20 | claim/claim | 0 | 0 | 508.79 | 520.59 | -11.80 (-5.26 bp) | 374.91 | 363.11 | 2252.63 |
| 2026-11-04 | knockOut | 6140 | 22729 | 60.35 | 48.28 | exerciseFloor/claim | 2.500000 | 0 | 774.92 | 526.93 | 247.98 (109.10 bp) | -892.37 | -644.39 | 2423.31 |
| 2026-10-13 | liveExercise | 5555 | 24443 | 64.92 | 51.94 | exercise/exercise | 12.334945 | 9.834945 | -40.15 | -32.16 | -8.00 (-3.27 bp) | 40.15 | 32.16 | 2496.91 |
| 2026-11-15 | liveExercise | 7036 | 17696 | 47.00 | 37.60 | exercise/exercise | 9.235229 | 6.735229 | 266.73 | 203.91 | 62.81 (35.49 bp) | -266.73 | -203.91 | 1835.17 |
| 2026-11-21 | liveExercise | 8313 | 16193 | 43.00 | 34.40 | exercise/exercise | 8.747849 | 6.247849 | 279.97 | 212.51 | 67.46 (41.66 bp) | -279.97 | -212.51 | 1682.90 |
| 2026-11-22 | liveExercise | 5212 | 16829 | 44.71 | 35.77 | exercise/exercise | 12.274882 | 9.774882 | -21.50 | -17.24 | -4.26 (-2.53 bp) | 21.50 | 17.24 | 1720.07 |

On 10-29 and 10-31 the decision price was below the strike after the knock-out, so holder A rationally claimed instead
of taking the floor, and A - B is minus the extra premium. On exercise days A's holder receives 2.5 WETH less 93 wei (the floor escrow) more
(the floor), paid for at the strike.

### Statistics (`evidence/stats-run1.json`; all 90 days, no-sale days count 0 for the holder)

Share of the mean = that day's (or those three days') value / the 90-day sum; a negative share means the day has the
opposite sign to the total.

| series | mean | median | largest day (value) | its share | mean without it | largest three days | their share | mean without them | sold-day mean (88) | sold-day median |
|---|---:|---:|---|---:|---:|---|---:|---:|---:|---:|
| holder A, USDC | -12.23 | -63.73 | 09-18 (841.86) | -0.765 | -21.83 | 09-18, 11-04, 09-11 | -2.034 | -38.40 | -12.51 | -63.83 |
| holder B, USDC | -8.90 | -50.98 | 09-18 (567.40) | -0.708 | -15.37 | 09-18, 09-11, 10-29 | -2.097 | -28.51 | -9.10 | -51.06 |
| holder A - B, USDC | -3.34 | -12.75 | 09-18 (274.45) | -0.914 | -6.46 | 09-18, 11-04, 11-21 | -1.965 | -10.23 | -3.41 | -12.77 |
| writer A vs plain, USDC | 45.70 | 63.92 | 10-29 (1493.89) | 0.363 | 29.42 | 10-29, 11-04, 09-18 | -0.061 | 50.17 | 46.73 | 64.08 |
| writer B vs plain, USDC | 42.36 | 51.14 | 10-29 (1481.36) | 0.389 | 26.19 | 10-29, 11-04, 09-18 | 0.068 | 40.86 | 43.32 | 51.27 |
| premium A, USDC | 59.78 | 64.08 | 09-22 (73.71) | 0.014 | 59.62 | 09-22, 09-23, 10-05 | 0.041 | 59.32 | 61.13 | 64.21 |
| premium B, USDC | 47.82 | 51.27 | 09-22 (58.97) | 0.014 | 47.70 | 09-22, 09-23, 10-05 | 0.041 | 47.45 | 48.91 | 51.37 |
| holder A, bp | -4.55 | -26.56 | 09-18 (344.09) | -0.840 | -8.47 | 09-18, 11-04, 09-11 | -2.296 | -15.52 | -4.66 | -26.56 |
| holder B, bp | -3.29 | -21.25 | 10-31 (232.17) | -0.785 | -5.93 | 10-31, 10-29, 09-18 | -2.354 | -11.40 | -3.36 | -21.25 |
| holder A - B, bp | -1.27 | -5.31 | 09-18 (112.18) | -0.984 | -2.54 | 09-18, 11-04, 11-21 | -2.306 | -4.33 | -1.30 | -5.31 |
| writer A vs plain, bp | 18.91 | 26.56 | 10-29 (633.78) | 0.372 | 12.00 | 10-29, 11-04, 09-18 | -0.063 | 20.80 | 19.34 | 26.56 |
| writer B vs plain, bp | 17.64 | 21.25 | 10-29 (628.47) | 0.396 | 10.78 | 10-29, 11-04, 09-18 | 0.068 | 17.00 | 18.04 | 21.25 |
| premium A, bp | 25.97 | 26.56 | 09-19 (26.57) | 0.011 | 25.96 | 09-19, 11-14, 11-29 | 0.034 | 25.94 | 26.56 | 26.56 |
| premium B, bp | 20.77 | 21.25 | 09-19 (21.26) | 0.011 | 20.77 | 09-19, 11-14, 11-29 | 0.034 | 20.76 | 21.24 | 21.25 |

The holder means are tail statistics: on every holder series the largest three days carry about twice the whole
90-day sum, with the opposite sign. The premium is the only series not set by a few days: about 21.25 bp on B on every
sold day (the 20 bp reserve, taken on the strike value, plus the last minute of the Dutch decline at 01:59) and 1.25
times that, 26.56 bp, on A.

## Comparison with the model (`evidence/comparison-run1.json`)

| field | agreement | largest |fork - model| |
|---|---|---:|
| outcome class | **90/90** | - |
| holder A - B (bp) | **90/90** | 8.6e-7 bp |
| holder A (bp), holder B (bp) | 90/90, 90/90 | 1.8e-6 bp, 2.0e-6 bp |
| premium A (bp), premium B (bp) | 90/90, 90/90 | 9.5e-7 bp, 1.1e-6 bp |
| opening, bid, decision blocks | 90/90 equal | - |

**No disagreement.** The residual (about 1e-6 bp) is the model's float arithmetic (`math.sqrt`, `TICK ** u`) against
the hook's integer `TickMath` and rounding. Unlike the stock forks, the bid here lands at exactly the real bid block's
timestamp, the same clock the model uses, so there is no 1-2 second Dutch-price offset.

**Writer vs plain is not compared** (pre-stated). On the 85 non-knock-out days the fork's writer vs plain is exactly
minus the holder (writer vs plain + holder = 0.0 bp on every one: before a knock-out the writer and the plain LP hold
identical range liquidity, earn identical fees, and every swap's `BalanceDelta` is equal on A, B and plain). On the 5
knock-out days it is not zero-sum, because the plain LP keeps its range after the hook removes the writers' range:

| knock-out day | writer + holder, A and B (bp) | model `heldPlainAdj` (fee-free, bp) | remainder = plain LP's fees after the knock-out (bp) |
|---|---:|---:|---:|
| 2026-09-11 | 93.88 | 151.05 | -57.18 |
| 2026-09-18 | -4.81 | 1.71 | -6.53 |
| 2026-10-29 | 860.44 | 905.37 | -44.93 |
| 2026-10-31 | 394.11 | 416.90 | -22.79 |
| 2026-11-04 | -51.67 | 2.83 | -54.50 |

`heldPlainAdj` (the model's column) is the writer's cap-time cash minus a plain LP held to 23:59, without fees; it
explains most of the gap (on 10-29 the price fell back far below the cap, so the plain LP holding WETH lost and the
knocked-out writer, paid out in USDC at the cap, did much better). The remainder, -6.5 to -57.2 bp, is the swap-fee
income the plain LP earned after the knock-out on the uniform background copy. It is a modelled fee, not a measured one.

## Checks on every day (90/90 unless stated)

- Archive: last cached swap at the bid and decision blocks equals the archive `slot0` there; boundaries equal the
  model's blocks.
- Replay: after every price target every pool sat exactly at the target (`offTarget` = 0); local price and tick of
  hook A's pool equal the real ones at the bid and decision marks, and twin B's and the plain pool's at the decision
  mark; hook A and twin B returned identical `BalanceDelta`s on every one of the 593,537 moves (`mismatchAB` = 0); A
  and plain identical on all 85 non-knock-out days (`mismatchAP` = 0). On the 5 knock-out days the first A-vs-plain
  difference is at or after the model's cap-swap block (same block on 10-31 and 11-04; 1, 2 and 52 blocks later on
  10-29, 09-18 and 09-11: the first later swap that trades inside the range the hook removed).
- Floor escrow `ceil(base x 2500 / 10000)` exact. Both hooks hold 0 ERC-6909 claims after redeem.
- Lens quote equals execution (WETH bought and net USDC) on all 11 exercise transactions (4 live exercise days x 2
  hooks + 3 floor exercises).
- **Conservation**: the sum of token deltas over every account that held WETH or USDC (PoolManager, both hooks, lens,
  trader, background LP, plain LP, both writers, both holders, deployer) is exactly 0 for both tokens on all 90 days.
- **Failed-path state** (`failedPath` in each day file):
  - void days (09-21, 10-30): both bids revert `AuctionVoid`; both series are `Void` after it; the reverted bid moved
    0 wei of either token for the holder or the hook; `close()` succeeds and writer vs plain is 0.
  - knock-out days: an `exercise(id, 1 wei, ...)` call by the holder at the decision mark reverts on twin B with
    `WrongPhase(KnockedOut)`, and succeeds as a call on hook A (the escrowed floor stays exercisable after the
    knock-out, which is the floor's purpose).
  - lapse days: the same call succeeds at the decision mark (the right is live; exercising is merely irrational, so
    it is not sent) and reverts with `WrongPhase(Lapsed)` at expiry, on both hooks.
  - live exercise days: after the full exercise a further exercise reverts with `NotHolder` (the right is spent).
- Repeatability (`evidence/repeatability.json`, `evidence/run2`): the 6 pre-drawn days re-ran with every field
  identical except the hook addresses and the transaction hashes, which depend on the CREATE2 salt that `cast create2`
  mines from a random start, and, on 2026-09-11, the replay gas (the replay calldata carries the mined hook addresses).
- Timestamps: the bid block carries the real bid block's timestamp on 90/90 days; the holder block carries the real
  decision block's timestamp on 89/90. On 2026-09-27 (lapse, no holder transaction) the decision block is stamped
  23:58:59 and the replay batches' 1-second monotonic bump pushed the empty holder block to 23:59:00; nothing was sent
  in it and the lapse does not depend on time.

## What is and is not shown

Shown: the current hook source, executed against Ethereum mainnet state (official v4 PoolManager, real WETH and USDC
contracts) on every one of the model's 90 ETH days, driven by every real price move of the highest-USDC-volume USDC/WETH pool (chosen by volume; the 0.3% pool had more in-range liquidity at most blocks the verifier sampled),
gives the model's outcome and the model's holder results to about 1e-6 bp, conserves tokens exactly, and repeats.

Not shown:

- **Not a blind test.** The outcomes were known from the model before `PREREG.json` was written.
- **Fees are modelled.** Background liquidity is a uniform copy of the real pool's active liquidity at the opening,
  not the real tick map, and the replay reproduces the real prices, not the real swap sizes. Every fee-bearing number
  (writer vs plain on knock-out days, each party's own fee income) depends on that copy.
- **Demand is not modelled.** One bidder per hook, bidding once at 01:59 at the hook's own falling Dutch price; no
  competing bids, no reserve choice, no evidence that anyone would buy at that price.
- Local chain id 31337, local timestamps and gas; Anvil's EVM, not mainnet's block builder; no MEV or in-block
  ordering beyond the real `(block, logIndex)` order of the replayed prices.
- The floor-proof side branches of the stock rule on knock-out days are not run (only the rational branch; the
  failed-path probes take their place).
- 90 in-sample days of one pool; the knock-out count depends on the venue's depth (floor-curator README, ETH pool).

## Timeline (`date -u`, 2026-12-04)

| step | UTC |
|---|---|
| `PREREG.json` written (timestamp 07:15:57, file created 07:16:37) | 07:16:37 |
| archive reads (3 processes, ~4 `eth_getLogs` + ~40 headers + 10 calls per day) | 07:17:38 to 07:24:18 |
| `evidence/run1`, 90 forks (3 at a time, ports 18890-18892, 6-15 s per day; one test fork of 09-11 ran 07:19:03 to 07:19:15 before it, output not used) | 07:19:29 to 07:25:20 |
| `evidence/run2`, 6 forks | 07:25:35 to 07:25:49 |

Every Anvil was stopped by the driver (SIGTERM to the recorded PID, `anvilPid` in each day file); none was left running.

## Rerun

Foundry (`anvil`, `forge`, `cast`; Anvil 1.3.5 here) and Python 3 (standard library). Set `CHAINSTACK_RPC_1` to an
Ethereum mainnet archive endpoint (or name another variable in `EF_RPC_VAR`); the URL is never printed or written
(Anvil runs with `--silent`, output to `/dev/null`). From the repo root:

```sh
D=research/eth-floor-everyday
export FOUNDRY_OUT=<scratch>/out FOUNDRY_CACHE_PATH=<scratch>/cache
forge build $D/sol/SDActor.sol src/rangecall/RangeCallHook.sol src/rangecall/RangeCallExerciseLens.sol
python3 $D/archive.py 2026-09-11 2026-10-29 ...            # boundaries + every swap, cached in $D/cache (gitignored)
python3 $D/run.py 2026-09-11 2026-10-29 --port 18890 --out $D/evidence/run3 --build <scratch>/out   # one Anvil per day
python3 $D/report.py $D/evidence/run3                       # DAYS.md, comparison-run3.json, stats-run3.json
python3 $D/repeat.py $D/evidence/run1 $D/evidence/run3 $D/evidence/repeatability-run3.json
```

`run.py` skips a day whose file already exists in `--out` (set `EF_FORCE=1` to redo it) and retries a failed day
twice. Run at most 3 processes at once (the endpoint rate-limits). `report.py evidence/run1` overwrites `DAYS.md`.

## Files

- `PREREG.json` - rule, days, tolerance, seed, written before any fork.
- `archive.py`, `run.py`, `sol/SDActor.sol`, `repeat.py` - adapted copies of `research/stock-floor-second-driver`
  (the originals are unchanged); `report.py` - per-day table, model comparison, statistics.
- `evidence/run1/ETH-<day>.json` (90), `evidence/run2/` (6), `evidence/comparison-run1.json`,
  `evidence/stats-run1.json`, `evidence/repeatability.json`; `DAYS.md` - one row per day.

## Verifier's notes

An independent verifier recomputed every count, mean, median and share and all 90 `DAYS.md` rows from the evidence
with its own code, classified 20 days from raw archive logs (10 drawn at random, all 5 knock-out days, 2 void days
and 3 more exercise days), and re-ran 6 days on its own forks with its own archive data, 3 of them knock-out days.
Every number held, and conservation and lens quote = execution held on the raw receipts. It corrected eight
descriptive statements in this README (the bid-block time, "deepest pool", three timeline entries, the scope of the
swap count, one concentration sentence, and "exactly 2.5 WETH"); they are fixed above. Its scripts and outputs are in
`check/`.
