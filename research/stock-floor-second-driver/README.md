# A second, independently written fork driver for the RangeCall escrowed floor (15 token-days, 4663 forks)

The verifier of `research/stock-floor-everyday` and `research/stock-floor-everyday-full` objected that the fork driver,
the floor-curator model and the verifier's re-run all share one term setup (`run.py`, `path.py`, `forklib.py`), so an
error common to that setup would pass every check. This folder answers with a second driver written from the rule
text only, run on 15 token-days, and compared with the committed evidence afterwards.

**Result.** On all 15 token-days the outcome class, the boundaries (opening, 01:59 bid and 23:59 decision blocks), the
knock-out claim, the tokens delivered to the holder and the holder's net on both hooks agree with the committed
evidence within the pre-stated tolerance (max(0.01 USDG, 0.1 bp of the lot)). The only systematic holder-side
difference is a 2-second bid-time choice (0.03-0.04 bp of premium). **Writer vs plain LP does not agree on any of the 9
knock-out days**: replaying every real swap instead of ~26 marks gives the plain LP (which keeps its range after the
knock-out) far more fee income, so writer vs plain falls by 0.2 to 165.8 bp (mean -36.6 bp, -45.9 USDG per knock-out
day), and on SPCX 2026-08-04 and 2026-11-23 it changes sign. It agrees on all 6 non-knock-out days. Two small
defects of the committed driver were found (an approximate `sqrt_at`, and a background band that differs from the
PREREG prose); neither changes a result beyond 1 wei of claim or 1.4e-10 tokens.

## Timeline (`date -u`)

| Step | UTC 2026-12-04 |
|---|---|
| `PREREG.json` written (rule as understood from prose, day list, seed, tolerance, statement of what was read) | 06:03:46 (last edit of the file 06:04:29, before any archive read or fork) |
| Archive reads (`archive.py`, 15 token-days, 3 processes) | 06:06:38 to 06:12:46 by cache file times (the last reads overlapped the start of run1; `archive.py` was last edited at 06:06:31) |
| `evidence/run1` (15 forks, 3 parallel processes, ports 18790-18792) | 06:11:38 to 06:13:32 |
| Committed evidence of the two old folders first opened, then `compare.py` | 06:13:50 |
| `evidence/run2` (4 days, repeatability) | 06:16 to 06:16:59 |

The old drivers (`run.py`, `path.py`, `forklib.py` of `research/stock-floor-everyday`) were opened only after the
comparison table existed, to explain the differences (see "Reading the old driver"). No change was made to this
driver after the comparison; the four earlier fixes all happened before any old evidence was opened and are listed
under "Fixes made before the comparison".

## The rule as this driver implements it (from `PREREG.json`)

- **Days.** The 8 SPCX knock-out dates of the floor-curator model (2026-08-04, 08-07, 08-12, 09-03, 10-02, 10-05,
  10-20, 11-23), NVDA 2026-11-23, and 6 days drawn with seed 5402346 from the two PREREG lists: NVDA 2026-09-02,
  10-13; SPCX 2026-08-06, 11-05; QQQ 2026-10-07, 10-09. All 15 ran; nothing was cut.
- **Boundaries.** Opening = last block with timestamp < D 00:00:00 (the fork block); bid = first block >= D 01:59:00;
  decision = last block < D 23:59:00. Found by interpolated bisection on archive headers and checked against the
  neighbouring headers.
- **Range.** `u = tick` if the stock is currency0, else `-tick`; `center = ceil(u_open/10)*10`; strike edge
  `center+200`, cap `center+690`.
- **Pools.** Hook A (floorBps 2500), twin B (floorBps 0), hookless plain pool; fee 500; spacing = first of 10, 5, 2, 1
  whose hookless pool is uninitialized at the opening; all initialized at the real opening `sqrtPriceX96`. Hooks by
  CREATE2 to an address ending in `2040`. Background = the real pool's `liquidity()` at the opening, uniform over the
  replayed path's tick range +- 2000.
- **Lot.** Largest liquidity whose range base is at most 100 stock tokens (`LiquidityAmounts` on chain, exact
  `TickMath`); writer A pays the floor `ceil(base*2500/10000)` on top.
- **Schedule.** Auction 01:00-02:00, reserve 20 bp, expiry D+1 00:00, minLotQuote 1 USDG.
- **Path.** **Every real Swap event** of the real v3 pool in blocks (opening, decision], in (block, logIndex) order,
  replayed as one swap per pool to that swap's post-swap `sqrtPriceX96` (436,942 real swaps over the 15 days; every
  one moved the price except one on NVDA 2026-10-13). Swaps of blocks up to the bid block run before the bid.
- **Bid.** One holder per hook (two EOAs), `bid(id, max, holder)` in a local block whose timestamp is the real bid
  block's timestamp. AuctionVoid -> void, other reverts -> unsold.
- **Holder.** At the real decision block's timestamp: live and the decision price above the strike -> exercise with
  the lens calldata (`prepareExercise`, tolerance 0); live otherwise -> lapse; knock-out -> B `claim()`, A
  `exerciseWithMinBase` for the whole escrow (`prepareExerciseWithMinBase`) if above the strike, else `claim()`.
- **Exit.** No swap after the decision. Block at expiry; `close()` void or lapsed series; writers `claimPremium()`
  and `redeem()`; the plain LP removes its range; all at the decision price.
- **Metrics.** Valued at the real decision price: holder net = stock received x P + USDG received - USDG paid;
  writer vs plain = writer's token deltas valued at P minus the plain LP's (the floor writer A escrows is netted
  inside its own deltas, which equals "plain + held floor"). bp of 100 tokens at the opening price.

## Per-day results (`evidence/run1`, USDG unless stated)

| token | day | outcome | premium A | premium B | holder A | holder B | A-B | A-B bp | writer A vs plain | writer B vs plain | lens vs exec | sum of deltas |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| NVDA | 2026-09-02 | liveExercise | 58.3599 | 46.6879 | 270.3308 | 208.2246 | 62.1062 | 28.503 | -270.3308 | -208.2246 | equal | 0 |
| NVDA | 2026-10-13 | lapse | 60.1973 | 48.1578 | -60.1973 | -48.1578 | -12.0395 | -5.357 | 60.1973 | 48.1578 | - | 0 |
| NVDA | 2026-11-23 | knockOut | 36.2940 | 29.0352 | 982.0348 | 313.8750 | 668.1598 | 493.195 | -985.0491 | -316.8894 | equal | 0 |
| QQQ | 2026-10-07 | lapse | 203.6832 | 162.9465 | -203.6832 | -162.9465 | -40.7366 | -5.357 | 203.6832 | 162.9465 | - | 0 |
| QQQ | 2026-10-09 | lapse | 200.6509 | 160.5207 | -200.6509 | -160.5207 | -40.1302 | -5.361 | 200.6509 | 160.5207 | - | 0 |
| SPCX | 2026-08-04 | knockOut | 30.8353 | 24.6682 | 260.5006 | 266.6676 | -6.1671 | -5.360 | -29.5816 | -35.7487 | - | 0 |
| SPCX | 2026-08-06 | liveExercise | 29.4785 | 23.5828 | 192.7283 | 146.1533 | 46.5750 | 42.318 | -192.7283 | -146.1533 | equal | 0 |
| SPCX | 2026-08-07 | knockOut | 30.6509 | 24.5207 | 687.4706 | 265.0725 | 422.3982 | 369.236 | -689.5168 | -267.1187 | equal | 0 |
| SPCX | 2026-08-12 | knockOut | 35.6109 | 28.4888 | 575.8886 | 307.9680 | 267.9206 | 201.543 | -618.8769 | -350.9563 | equal | 0 |
| SPCX | 2026-09-03 | knockOut | 37.6996 | 30.1597 | 480.8869 | 326.0312 | 154.8557 | 110.040 | -562.3084 | -407.4527 | equal | 0 |
| SPCX | 2026-10-02 | knockOut | 39.8709 | 31.8967 | 518.6612 | 344.8088 | 173.8524 | 116.821 | -523.6269 | -349.7745 | equal | 0 |
| SPCX | 2026-10-05 | knockOut | 42.6763 | 34.1410 | 604.9861 | 369.0702 | 235.9159 | 148.139 | -605.3765 | -369.4606 | equal | 0 |
| SPCX | 2026-10-20 | knockOut | 39.8709 | 31.8967 | 524.4483 | 344.8088 | 179.6395 | 120.725 | -534.4433 | -354.8038 | equal | 0 |
| SPCX | 2026-11-05 | lapse | 36.0769 | 28.8615 | -36.0769 | -28.8615 | -7.2154 | -5.357 | 36.0769 | 28.8615 | - | 0 |
| SPCX | 2026-11-23 | knockOut | 35.1862 | 28.1489 | 297.2574 | 304.2946 | -7.0372 | -5.357 | -29.2755 | -36.3127 | - | 0 |

Holder actions: liveExercise days exercise on both hooks; knock-out days with the decision price above the strike
(NVDA 11-23, SPCX 08-07, 08-12, 09-03, 10-02, 10-05, 10-20) A exercises the floor and B claims; SPCX 08-04 and 11-23
(below the strike) both claim. Full table with real-swap counts: `evidence/table-run1.md`. SPCX 10-02 and 10-20 have
identical premiums and claims because both days opened in the same 10-tick bucket (center -226,290), so range, lot,
auction bounds and the fully filled claim are identical; the premium does not depend on spot.

### Checks on every day

- Bid-block and decision-block price: the last replayed swap equals the archive `slot0` there (15/15 each), and the
  local tick of hook A's pool equals the real tick at both marks. For twin B and the plain pool, price equality is recorded only at the decision mark; at the bid mark it is inferred from `offTarget` = 0, not recorded.
- `offTarget` = 0: after every replayed swap every pool sat exactly at the target price.
- Hook A and twin B returned identical `BalanceDelta`s on every one of the 436,941 replayed moves (`mismatchAB` 0);
  A and plain are identical until the knock-out (`mismatchAP` 0 on all non-knock-out days).
- Lens quote equals execution (stock bought and net USDG) on all 11 exercise transactions.
- Sum of token deltas over every account that held a token (PoolManager, both hooks, lens, trader, background LP,
  plain LP, both writers, both holders, deployer) is exactly 0 for both tokens on all 15 days; both hooks hold 0
  ERC-6909 claims at the end.
- Repeatability: `evidence/run2` re-ran SPCX 11-23, NVDA 11-23, SPCX 08-06, QQQ 10-09. `evidence/repeatability.json`:
  every field identical except the two hook addresses and transaction hashes, which depend on the CREATE2 salt that
  `cast create2` mines from a random start each run. `replayGas` can also differ with the salt (the verifier's re-run
  of SPCX 08-06 differed by 1,020 gas), because the replay calldata carries the mined hook addresses.
- Not done here: the floor-proof side branches of the old driver on knock-out days (only the rational branch runs).

## Comparison with the committed evidence (`evidence/comparison-run1.{md,json}`)

Old files: `research/stock-floor-everyday/evidence/run1` for 2026-11-23 and 11-05, `research/stock-floor-everyday-full/evidence/run1`
for the rest. Tolerance: max(0.01 USDG, 0.1 bp of the lot value) for USDG, 1e-4 tokens for stock.

| Field | Agreement | Size of the largest difference |
|---|---|---|
| Outcome class | 15/15 identical | - |
| Opening, bid, decision blocks | 15/15 identical | - |
| Decision price | 15/15 identical | - |
| Knock-out claim (`claimFunded`) | 9/9 within 1 wei (7 exact, SPCX 08-12 and 10-05 1 wei lower) | 1e-6 USDG |
| Premium A, B | 15/15 within tolerance; mine always higher | +0.3233 USDG (QQQ 10-07), 0.043 bp A; 0.034 bp B |
| Stock delivered to the holder, A and B | 15/15 within tolerance | -1.30e-10 tokens (NVDA 09-02) |
| USDG delivered excluding premium, A and B | 15/15 within tolerance | 1e-6 USDG |
| Holder net A, B | 15/15 within tolerance (difference = minus the premium difference) | -0.3233 USDG, 0.043 bp |
| Holder A - B | 15/15 within tolerance | -0.009 bp on every day |
| Writer A / B vs plain, non-knock-out days | 6/6 within tolerance | +0.04 bp (premium only) |
| **Writer A / B vs plain, knock-out days** | **0/9 within tolerance (smallest: SPCX 10-05, -0.20 bp); all 9 lower** | **-190.79 USDG, -165.8 bp (SPCX 08-04)** |

### Writer vs plain on knock-out days: replaying every swap vs 26 marks

| token-day | old writer A vs plain | this driver | difference (A) | difference (B) | writer A's own result, this - old | plain LP's own result, this - old |
|---|---|---|---|---|---|---|
| NVDA 11-23 | -982.0924 | -985.0491 | -2.9567 (-2.18 bp) | -2.9683 (-2.19 bp) | +20.749 | +23.706 |
| SPCX 08-04 | +161.2118 | -29.5816 | -190.7934 (-165.82 bp) | -190.8032 (-165.83 bp) | +127.868 | +318.662 |
| SPCX 08-07 | -687.5193 | -689.5168 | -1.9975 (-1.75 bp) | -2.0073 (-1.75 bp) | +104.588 | +106.585 |
| SPCX 08-12 | -577.8209 | -618.8769 | -41.0560 (-30.88 bp) | -41.0673 (-30.89 bp) | +137.558 | +178.614 |
| SPCX 09-03 | -479.6302 | -562.3084 | -82.6783 (-58.75 bp) | -82.6902 (-58.76 bp) | +96.060 | +178.738 |
| SPCX 10-02 | -518.9647 | -523.6269 | -4.6623 (-3.13 bp) | -4.6749 (-3.14 bp) | +63.492 | +68.155 |
| SPCX 10-05 | -605.0538 | -605.3765 | -0.3227 (-0.20 bp) | -0.3362 (-0.21 bp) | +58.082 | +58.405 |
| SPCX 10-20 | -524.5400 | -534.4433 | -9.9033 (-6.66 bp) | -9.9159 (-6.66 bp) | +102.591 | +112.495 |
| SPCX 11-23 | +49.4326 | -29.2755 | -78.7081 (-59.92 bp) | -78.7192 (-59.93 bp) | +44.254 | +122.962 |

Cause, from the token deltas: both drivers end every position at the same decision price, and the writers and the
plain LP hold the same range with liquidity equal within 1.4e-12, so their principal at the end is the same; what differs is swap-fee income. The sampled path moves the price ~26 times a day; the full replay moves it
1,191 to 121,427 times, each move paying the 0.05% fee on the background-plus-lot liquidity it crosses. Before the
knock-out the writer and the plain LP hold identical range liquidity and earn identical extra fees (+20.7 to +137.6
USDG here), which cancel in writer vs plain; that is why writer vs plain agrees on every non-knock-out day even though
each side's own result is up to 84 USDG higher (SPCX 08-06; NVDA 09-02 +68). After the knock-out the hooks remove the
writers' range and the plain LP keeps earning while the price trades through the range. The sampled path sees almost
none of that; the full replay sees all of it (plain LP up to 191 USDG more than the writers on SPCX 08-04). The
committed driver's writer-vs-plain on knock-out days therefore omits, under the same uniform-background model,
post-knock-out fee income of the plain LP worth 0.2 to 166 bp, which favours the writer; the size is model-dependent. The
holder results are not affected (the holder's value depends only on the latch price, the decision price and the
premium, all equal). Both drivers' fee numbers depend on the uniform background copy, so neither is a measured fee
income.

### Premium: 2 seconds of the Dutch price

This driver bids in a block stamped with the real bid block's timestamp (01:59:00 on every day). The committed
driver mines an empty block one second after the bid mark and the bid lands in the block after it, at 01:59:02
(`auction.transaction.timestamp`). The Dutch price falls during those 2 seconds by 0.047 to 0.323 USDG on A and 0.037 to 0.259 on B (0.034 bp of
the lot on B, 0.043 bp on A), so every premium here is higher and every holder net lower by exactly that amount.
Within tolerance. A side note on the old record: its `bidLocalTimestamp`/`bidUtc` field says 01:59:01, one second
earlier than the block the bid executed in (`quotedOneSecondEarlier` is the quote at 01:59:01, one second before
execution at 01:59:02).

### Reading the old driver (after the comparison)

1. **Approximate `sqrt_at` in `research/stock-floor-everyday/run.py` (line 102-103).** It computes
   `Decimal(10001 / 10000) ** (tick/2) * Q96`. `10001/10000` is a Python float, `1.0001 - 1.1e-17`, so at
   |tick| ~ 226,000 the square-root price is off by ~1.25e-12 relative. The lot liquidity is derived from it (line
   257-258): the old lot on SPCX 2026-11-23 is 47,839,435,804,217,529 and reproduces exactly from that formula, while
   the exact `TickMath` value (this driver's, and the same Python formula with `Decimal("1.0001")`) is
   47,839,435,804,152,441. Consequences: every old lot is 1.26e-12 to 1.37e-12 too large depending on the tick, its range base is 100.000000000136
   tokens on SPCX 08-04 instead of at most 100 (the rule says 100), delivered stock is ~1.3e-10 tokens higher, and two knock-out
   claims are 1 wei higher. The strike and cap prices the old driver prints, and its `markAboveStrike` test, use the
   same approximation; it decided no day in this sample wrongly (the closest decision price is 3.4e-4 from the
   strike, relative in sqrt price). This is an error, but its effect is below every reported digit.
2. **Background band (`run.py` line 254-255)** is `[min(path ticks + [tickLower]) - 2000, max(path ticks + [tickUpper]) + 2000]`,
   i.e. it includes the range edges; the PREREG prose says "min path tick - 2000, max path tick + 2000". Here the band
   comes from the full path, so the bands differ (for example NVDA 09-02: old lower edge 219,790 = tickLower - 2000,
   this driver 220,045). Liquidity beyond where the price ever trades is never crossed, so this changes no swap, fee
   or result; it is a mismatch between code and prose, not an effect.
3. Bid timing (above) and the `quotedOneSecondEarlier`/`bidUtc` labels.

Nothing else was found that differs in rule: tick spacing (5 on NVDA and SPCX August days, 2 on later SPCX and on QQQ),
range ticks and background liquidity are identical on all 15 days.

## Fixes made before the comparison (no old evidence had been opened)

1. `fee()` reverts on these pools; the fee is taken from PREREG (500) instead of read.
2. `anvil_dealERC20` (Anvil 1.3.5) failed for USDG at 1e21 wei, which is above the 64 bits USDG stores (item 3);
   the verifier showed it works on the stock tokens and on USDG up to 1e18 wei, so the comment in `run.py` and the
   evidence `funding` field ("found no slot") overstate it. Funding
   instead writes the balance slot found by tracing `balanceOf` (last `SLOAD`) and verifies it with `balanceOf`.
3. USDG keeps balances in 64 bits, so a 1e21-wei balance wrapped; the trader's and background LP's USDG funding was
   lowered to 1e18 wei.
4. The decision step first mined an empty block at the decision time and acted one second later; changed so the
   holder's transactions are in a block stamped with the real decision block's timestamp, as PREREG states. Batch
   timestamps of replayed swaps are interpolated between the opening, bid and decision headers (PREREG said "the real
   timestamp of the batch's last block"); the hook reads time on a swap only against the expiry, which no replayed
   swap reaches, so this changes nothing.

## What is independent and what is not

Independent of the committed driver: the code (archive reads, boundary search — though its `first_at_or_after`
interpolation and the range-centre line follow an idiom used across this repo's scripts, so that piece is not
independent in style — path construction, Solidity helper
`sol/SDActor.sol` in place of PoolSwapTest/PoolModifyLiquidityTest, funding, deployment, holder flow without a Safe,
metrics); the swap source (every swap read here from the archive with `eth_getLogs`; the `research/stock-replay` cache
and the `research/stock-floor-ant` boundaries were not used); the path (every real swap instead of ~26 marks); the lot
arithmetic (on-chain `LiquidityAmounts` instead of Python); the price valuation (exact fractions).

Shared, so an error there would pass both: the hook, lens and math source in `src/rangecall` (one build of the same
code); the rule text (both PREREGs; this driver implements the prose, so a wrong rule is reproduced); the archive
endpoint and the real v3 pools' events; Anvil and the official PoolManager on the fork; the uniform background copy
of the opening liquidity; one bidder at the hook's own Dutch price; and the choice of days, of which 9 were the
model's known knock-out dates. The PoolManager address was read from an old evidence file's address fields.

## Rerun

Foundry (`anvil`, `forge`, `cast`) and Python 3 (standard library). Set `CHAINSTACK_RPC_4663` to an archive endpoint
for chain 4663 (or name another variable in `SD_RPC_VAR`); the URL is never printed or written (Anvil's output goes
to `/dev/null` because it prints its fork URL). From the repo root:

```sh
D=research/stock-floor-second-driver
export FOUNDRY_OUT=<scratch>/out FOUNDRY_CACHE_PATH=<scratch>/cache
forge build $D/sol/SDActor.sol src/rangecall/RangeCallHook.sol src/rangecall/RangeCallExerciseLens.sol
python3 $D/archive.py SPCX:2026-11-23 NVDA:2026-11-23 ...        # boundaries + every swap, cached in $D/cache (gitignored)
python3 $D/run.py SPCX:2026-11-23 NVDA:2026-11-23 --port 18790 --out $D/evidence/run3   # one Anvil per day, stopped after it
python3 $D/report.py $D/evidence/run3                             # per-day table
python3 $D/repeat.py $D/evidence/run1 $D/evidence/run3 $D/evidence/repeatability-run3.json
python3 $D/compare.py $D/evidence/run1 $D/evidence/comparison-run1.json   # against the committed evidence, no RPC
```

Wall time here: archive reads about 6 minutes for 15 token-days (3 processes, ~82 `eth_getLogs` of 10,000 blocks
per day plus ~40 headers and 10 calls), forks 8 to 29 s per day (2.8e10 gas of replayed swaps in all).

## Caveats

- Local chain id 31337, local timestamps and gas, one bidder per hook, no competing demand, uniform background
  liquidity copied from the opening (fee income in both drivers depends on it).
- The 9 knock-out token-days are the model's known knock-out dates; this is a cross-check of the driver, not a new
  sample.
- 15 token-days, not the 336 of the two folders; agreement here says nothing directly about the other days, except
  that the same mechanism (fee volume after a knock-out) applies to every knock-out day the old evidence holds.

## Verifier's notes

An independent verifier re-ran four days on its own forks (SPCX 2026-08-04, SPCX 2026-11-23, NVDA 2026-11-23,
SPCX 2026-08-06), checked conservation and lens quote = execution from raw receipts, re-read every real swap of the
three knock-out days from the archive, and recomputed every table value from the evidence. The outcomes, knock-out
blocks and claims, holder results and the writer-vs-plain gap on knock-out days all reproduced. It found eleven
README statements that were wrong or stronger than the evidence (the `anvil_dealERC20` claim, a fee range, the lot
error stated for every day, a premium range that left out twin B, the timeline, a check stated for three pools but
recorded for one, a repeatability exception, a garbled note, the writer bias stated without its model dependence, and
the independence of the boundary search); they are corrected above. Its outputs are in `check/`.
