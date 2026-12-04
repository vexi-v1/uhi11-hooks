# Floor hook on a 4663 fork: the premium against the curator's reserve, on a rising and a falling path

**Headline.** With floorBps 2500 and one bidder at the committed bid time, raising the curator's reserve from 20 bp to
70 bp raises the premium 3.5 times (NVDA 92.31 → 323.08 USDG, SPCX 82.45 → 288.56). That is about the rough option
value for NVDA (309.1); for SPCX the 50 bp premium (206.12) is the one near its rough value (207.5), and 288.56 is 39%
above it. On the hindsight-chosen rising (UP) path, the writer is still behind a plain LP holding the same floor at every
reserve in the grid (NVDA −663.20, SPCX −519.48 USDG at 70 bp). The holder still nets +258.95 / +242.83 USDG after
its premium, measured against cash settlement of the same right (against not buying the right at all it is about
716.17 / 549.25; the DOWN figures use a plain spot buy as the baseline, so the two paths use different baselines).
The 200 bp cell was also executed by the verifier: premiums 638.49 / 570.27, writer still −347.79 / −237.77. By arithmetic, no reserve the hook allows (at most 200 bp) closes the writer's UP gap at this bid time.
On the falling (DOWN) path, which ends below the strike, the holder does not exercise and loses exactly its premium.
The writer is ahead of the comparator by exactly that premium. Exercising everything offered there (100 range + 25 floor tokens) would have cost the holder
1,833.47 (NVDA) and 795.71 USDG (SPCX) more than spot; the 25 floor tokens alone are about 374.0 and 170.2 at the
mid mark. An earlier bid pays more than a later one: a bid 600 s into
the auction paid 129.23 USDG (3.5 × the 36.92 reserve), and a later bid at the committed time reverted.

This folder answers two objections to `research/stock-fork-floorhook`:

- **O1.** One bidder pays a price set by the reserve rule, several times below a rough option value. The holder's gain
  could then be only a pricing transfer.
- **O2.** No path that ends below the strike was run.

The rules (grid, DOWN window, holder rule, comparator, two-bid cell) are in `PREREG.json`. They were written before
`run.py` was adapted and before any fork run of this folder.

## Setup

Everything below is executed on a local Anvil fork of Robinhood Chain 4663 at block 129,185,073. It uses real NVDA and
SPCX against USDG, the official v4 PoolManager, Universal Router 2.1.2 and a Safe 1.4.1 holder. Each `(path, reserve,
run)` uses one fork, and NVDA and SPCX run on the same fork.

The runner is `research/stock-fork-floorhook/run.py`, copied with these changes:

- reserveBps, path and floorBps come from the command line;
- DOWN-path rule;
- below-strike branch;
- optional second bidder.

At UP, reserve 20 bp, it reproduces the floorhook floorBps 2500 run, including the focal transaction hash
`0x16bc2ae4…a3517` (NVDA) and `0x429a68ef…c90f` (SPCX). The token files differ only in local block hashes and the
`pricePath.rule` text (`check/out/vs-floorhook-floor2500.txt`).

### Paths

The DOWN rule mirrors the UP rule. Both use the same cached hourly archive marks, the largest move within 96 h of the
7 days before the pin, and no fork outcome was used to pick either window.

| | UP window (stock price) | DOWN window (stock price) |
|---|---|---|
| NVDA | h20→h111, 145.93 → 159.39 | h111→h162, 159.39 → 146.40 |
| SPCX | h88→h154, 130.22 → 140.91 | h114→h131, 139.88 → 134.95 |

Each window places its own range: the strike edge is 120 ticks above the window's first mark, and the range is 960
ticks wide.

| Decision mark and strike K1 | NVDA | SPCX |
|---|---|---|
| UP | mark 159.39, K1 147.70 | mark 140.91, K1 131.92 |
| DOWN | mark 146.40, K1 161.36 | mark 134.95, K1 141.76 |

The DOWN paths never enter their ranges.

### Reserve grid

The hook allows reserveBps from 10 to 200 (`MIN_RESERVE_BPS` / `MAX_RESERVE_BPS`, `RangeCallHook.sol` lines 66-68,
checked at line 317). reserveBps is a per-series argument of `openSeries`.

The grid is 20 (the committed value), 35, 50 and 70 bp. `valuation.py` gives a rough European value. The knock-out
latch and early exercise are ignored, and sigma is the realized volatility of the 7-day hourly marks (NVDA 0.705,
SPCX 0.507).

| Rough value (USDG) | Floor call | Range right | Total | Reserve whose premium matches the total |
|---|---|---|---|---|
| NVDA | 99.7 | 209.4 | 309.1 | 67 bp |
| SPCX | 58.2 | 149.3 | 207.5 | 50 bp |

The floor-call values match the verifiers' rough 100 / 58. `PREREG.json` lists SPCX as 58.1 / 149.2 / 207.3. The cause
is the volatility input: `valuation.py` builds returns from integer ticks (SPCX sigma 0.50749) and exact prices give
0.50717. With exact prices the floor and range values are 58.12 and 149.24, which match the PREREG figures; the total
is 207.358, which rounds to 207.4, while PREREG's 207.3 is the sum of the two rounded parts
(`check/out/prereg_vs_valuation_cause.txt`). Both are rough.

### How the price is set

The auction is a descending (Dutch) linear price. The first bid wins at the price of its block.

- **Reserve** R = ceil((notional + strikeQuote(escrow)) × reserveBps / 10000).
- **Start** S = max(R, min(capQuote(base0 + escrow), 4R)).
- **Price at time t** = S − (S − R) × (t − start) / (end − start), from `RangeCallMath.auctionBounds` / `auctionPrice`
  and `RangeCallHook._auctionPrice` lines 834-841.
- **`bid`** (lines 379-403) reverts if the price is above `maxPrice`. Otherwise it sells at once, and the series leaves
  PreSale.

The committed single bid is half-way through the auction (T0+1860), so it pays about 2.5R = 62.5 bp × reserveBps / 20
of the range notional. A patient lone bidder could wait and pay about R.

### Holder rule

The holder wants the lot's range base `base0`, which is 100 tokens.

- **Mark above K1:** the holder exercises everything offered (range remainder + floor) and tops up the rest on the
  hookless twin, in one Safe transaction. The alternative is a cash-only exercise plus an all-spot buy.
- **Mark below K1:** the holder does not exercise. It buys 100 tokens on the twin. At expiry anyone calls `close`, and
  the writer redeems. The claim is 0, so the cash-only alternative reverts (`NothingToExercise`; executed, status 0).
  The alternative is therefore the same all-spot buy.

### Writer comparator

The comparator is a plain LP. It holds the same range liquidity in the twin, plus the floor amount of stock
(25.000000000034 tokens) in its wallet, valued at the decision mark.

## Results

Each cell ran twice. The grid numbers come from `evidence/summary.json`, which is built from run1; run2 is identical
(see Repeatability). Three sets of numbers come from the verifier's `check/out/` instead: the 200 bp cell (premiums,
writer gap, start caps; `check/out/up-r200`), the holder against no right at 70 bp (716.17 / 549.25,
`check/out/derived.json`) and the floor alone below the strike (374.0 / 170.2, 25 tokens times strike minus mark from
`check/out/derived.json`, stated in `check/out/verdict.json`).

- **Holder vs alternative** = alternative net USDG − holder net USDG. Both buy exactly `base0`.
- **After own premium** = the same minus the premium.
- **Writer − comparator** is in USDG at the decision mark.

### UP path (mark above the strike: exercise)

| Asset | Reserve | Premium (bp of range notional) | Holder vs cash+spot | After own premium | Writer − comparator |
|---|---|---|---|---|---|
| NVDA | 20 | 92.309705 (62.5) | 582.036259 | 489.726554 | −893.972995 |
| NVDA | 35 | 161.541983 (109.4) | 582.036259 | 420.494276 | −824.740717 |
| NVDA | 50 | 230.774260 (156.3) | 582.036259 | 351.261999 | −755.508440 |
| NVDA | 70 | 323.083963 (218.8) | 582.036259 | 258.952296 | −663.198737 |
| SPCX | 20 | 82.446940 (62.5) | 531.397015 | 448.950075 | −725.597141 |
| SPCX | 35 | 144.282143 (109.4) | 531.397015 | 387.114872 | −663.761938 |
| SPCX | 50 | 206.117348 (156.3) | 531.397015 | 325.279667 | −601.926733 |
| SPCX | 70 | 288.564285 (218.8) | 531.397015 | 242.832730 | −519.479796 |

Focal Safe transaction for every UP reserve:

| Asset | Gas | Transaction |
|---|---|---|
| NVDA | 576,626 | `0x16bc2ae44bc5708ccc5804354e81155a5c82ca1d748cda766e0cb4b6b91a3517` |
| SPCX | 585,593 | `0x429a68efdcaa78e77957cfce58a187aa3d5010936dab45004f6d79e92d69c90f` |

The hash does not change with the reserve: the exercise transaction's calldata and nonce are the same, and so is
everything else it depends on.

**Where the writer stops being behind on UP.** Writer − comparator − premium is the same at all four reserves, exactly
in 6-dp units:

| | NVDA | SPCX |
|---|---|---|
| Writer − comparator − premium | −986.282700 | −808.044081 |
| Breakeven premium | 986.28 | 808.04 |
| Writer behind at every grid reserve | yes | yes |
| Rate below the start-price cap | 2.5R ≈ 4.62 USDG per bp | 2.5R ≈ 4.12 USDG per bp |
| Linear breakeven reserve | 213.7 bp (above the 200 bp maximum) | 196.0 bp |
| Largest price at the committed bid time | 638.49 (R = 200 bp, start capped) | 570.27 (R = 200 bp, start capped) |
| Start-price cap capQuote(base0 + escrow) | 907.74 | 810.75 |
| Holder after premium at the breakeven premium | −404.25 | −276.65 |

So on this UP path and at the committed bid time, **no reserve the hook allows makes the writer whole**. The linear
breakeven only holds while the start is below the cap. With the cap, the largest price at the committed bid time is
the value in the table. The 200 bp price and the start caps were executed by the verifier (`check/out/up-r200`). The
linear breakeven reserve (213.7 / 196.0 bp), and the holder figure at the breakeven premium, are arithmetic from
executed numbers; no cell was run at the breakeven reserve.

Even the start price itself is below the NVDA breakeven. For SPCX it is 2.7 USDG above it, so only a bid in about the
first 16 to 20 seconds of the auction, at a reserve of at least about 123 bp, could pay it.

At the top of the grid (70 bp), the holder still nets +258.95 (NVDA) and +242.83 (SPCX) after its premium. The holder's
saving does not depend on the reserve. Holder gain and writer shortfall are not mirror images: they are measured
against different alternatives, and the twin's background LP is outside both.

### DOWN path (mark below the strike: no exercise, lapse)

| Asset | Reserve | Premium (bp of range notional) | Holder vs alternative | After own premium | Writer − comparator |
|---|---|---|---|---|---|
| NVDA | 20 | 100.851068 (62.5) | 0 | −100.851068 | +100.851068 |
| NVDA | 35 | 176.489368 (109.4) | 0 | −176.489368 | +176.489368 |
| NVDA | 50 | 252.127668 (156.3) | 0 | −252.127668 | +252.127668 |
| NVDA | 70 | 352.978733 (218.8) | 0 | −352.978733 | +352.978733 |
| SPCX | 20 | 88.601725 (62.5) | 0 | −88.601725 | +88.601725 |
| SPCX | 35 | 155.053018 (109.4) | 0 | −155.053018 | +155.053018 |
| SPCX | 50 | 221.504310 (156.3) | 0 | −221.504310 | +221.504310 |
| SPCX | 70 | 310.106035 (218.8) | 0 | −310.106035 | +310.106035 |

The DOWN ranges sit higher than the UP ranges (the windows start higher), so the same reserve gives a larger premium.

Focal Safe transaction (the all-spot buy) for every DOWN reserve:

| Asset | Gas | Transaction |
|---|---|---|
| NVDA | 238,322 | `0x23e4484a30b6568fecb79aa1260f733d3b2eb7a560942a3ec62356729012e071` |
| SPCX | 241,584 | `0xd147717a4c6f99544366e348e158645a93f5f58fae51fb3f925e1b520f6ffe47` |

- **Writer identity** (checked): writer redemption = (plain withdrawal stock + floor, plain withdrawal USDG +
  premium). On a path that never touches the range, the writer's whole result against the comparator is the premium.
- **The floor below the strike.** Exercising everything offered (100 range + 25 floor tokens) was executed from the
  same parent and then reverted.

| Range and floor (125 tokens) exercised below the strike | NVDA | SPCX |
|---|---|---|
| Strike paid for 125 tokens | 20,170.213241 | 17,720.344720 |
| V4Quoter amount on the twin for the same quantity | 18,336.745208 | 16,924.639341 |
| Cost against spot | 1,833.468033 | 795.705379 |
| Lens quote equals execution | yes | yes |
| Safe tx gas | 354,904 | 361,632 |

  The spot side is a quote, not an executed swap.
- **Other transactions.** The reverting cash-only + spot batch used 200,145 / 195,264 gas. `close` at expiry used
  145,295 / 145,268, and the writer's `redeem` used 151,537 / 153,556.

### Two competing bids (NVDA, UP, reserve 20; `evidence/twobids-up-r20-nvda-run{1,2}`)

| | Time | maxPrice | Result |
|---|---|---|---|
| Bidder A (the Safe) | auction start + 600 s | quote 1 s earlier | **pays 129.233587 USDG (87.5 bp)**, gas 290,661, tx `0x013130b9…d794f` |
| Bidder B (sixth local account) | T0+1860 (the committed bid time) | 92.309705 (the single-bid price) | **status 0**, gas 30,131, no logs, balances unchanged, no right minted; revert selector `0x96fe8cdd` = `WrongPhase(uint8)` |

The quotes the hook gave in the same auction:

| Auction start | Committed bid time | Last second |
|---|---|---|
| 147.695528 | 92.309705 | 36.954652 (≈ R) |

The earlier bidder clears at 3.5R, 36.92 USDG above the committed single-bid price. In the same lifecycle, the holder
nets 582.036259 against cash + spot and 452.802672 after its premium. Writer − comparator is −857.049113, which is
−893.972995 + 36.923882.

The clearing price is never set by the second bid. In this auction the first bid takes the series at the price of its
block, so competition can only raise the premium by making a bidder act earlier.

### Checks (every cell, both runs)

- **Lens quote equals execution:**
  - UP: `baseBought`, claim and strike;
  - DOWN: the below-strike exercise;
  - both paths: V4Quoter equals the executed twin input for every top-up or all-spot buy.
- **Conservation.** Every party's per-token deltas sum to 0, every delta equals the net of its Transfer logs, and no
  address outside the parties appears. This holds for:
  - the focal transaction;
  - the alternative transaction (UP), or the below-strike exercise and the `close` transaction (DOWN);
  - the whole lifecycle.

| Lifecycle blocks and Transfer logs | NVDA | SPCX |
|---|---|---|
| UP | 129,185,080–129,185,277, 377 logs | 129,185,284–129,185,431, 277 logs |
| DOWN | 129,185,080–129,185,198, 215 logs | 129,185,205–129,185,255, 79 logs |

- **UP failing batches.** The three one-atom-off batches have status 0, no logs and unchanged state, as in floorhook.

### Repeatability

`compare.py` walks run1 against run2 of each of the nine cells (eight grid cells plus the two-bid cell) and writes
`evidence/repeatability.json`. Result: `allCellsClean` is true.

- `fork.json` is byte-identical in every cell.
- The token files differ only in local block-hash fields: UP 206 (NVDA) and 156 (SPCX), DOWN 128 and 60, two-bid
  cell 209.
- Nothing else differs, including transaction hashes, amounts and gas.

## Caveats

- **Two paths are not an expectation.** Each window is the most extreme 96-hour move of one week, chosen by a rule. No
  probability weight is attached to them. The rough option value is the only forward-looking number here, and it is
  only a scale for the grid.
- **Constructed fills.** Each real hourly mark is replayed by one constructed swap per hour on both local pools.
  Fills, fees and price impact inside the range are constructed, not the real order flow. The DOWN paths never touch
  their ranges, so there the writer's result is the premium by construction.
- **One bid time.** Single-bid cells bid half-way through the auction, as the committed run did. A patient lone
  bidder pays about R (about 40% of the premiums above). A competing bidder pays more, depending on when it acts.
- **The writer comparison is at the decision mark.** On DOWN the writer redeems at expiry, with no swap on the hooked
  pool in between.
- **Gas** is local Anvil gas at 0.1 gwei. Robinhood Chain L1 data fees are not modelled.
- **Arithmetic values.** The linear breakeven reserve (213.7 / 196.0 bp), the holder figure at the breakeven premium
  and the 16 to 20 s window are arithmetic from executed numbers. They were not executed. The 200 bp cell (premiums
  638.49 / 570.27, start caps 907.74 / 810.75) was executed by the verifier.

## Rerun

You need Foundry (`anvil`, `forge`, `cast`) and Python 3 (standard library only). Set `CHAINSTACK_RPC_4663` to an
archive endpoint for chain 4663, in the environment only. Never write it into a file.

`cache/` is gitignored. It holds the 7-day marks, copied from `research/stock-fork-floorhook/cache/`; without it,
`path.py` fetches them again with read-only calls. One fork run (both tokens) takes about 40 s. From the repo root:

```sh
export FOUNDRY_OUT=<scratch>/out FOUNDRY_CACHE_PATH=<scratch>/cache UHI_FLOOR_ANVIL_PORT=18671
python3 research/stock-fork-reserve/valuation.py            # the grid's rough value (no network)
E=research/stock-fork-reserve/evidence   # committed run1/run2 of every cell
S=<scratch>/reserve                      # fresh runs go here; the committed directories already exist
for p in up down; do for r in 20 35 50 70; do
  python3 research/stock-fork-reserve/run.py --path $p --reserve-bps $r --out $S/$p-r$r
  python3 research/stock-fork-reserve/compare.py $E/$p-r$r-run1 $S/$p-r$r $S/$p-r$r.compare.json
done; done
python3 research/stock-fork-reserve/run.py --path up --reserve-bps 20 --two-bids --tokens NVDA \
  --out $S/twobids-up-r20-nvda
python3 research/stock-fork-reserve/compare.py $E/twobids-up-r20-nvda-run1 $S/twobids-up-r20-nvda \
  $S/twobids-up-r20-nvda.compare.json
python3 research/stock-fork-reserve/compare.py   # committed run1 vs run2; rewrites evidence/repeatability.json
python3 research/stock-fork-reserve/summary.py   # tables from the committed run1 directories; rewrites evidence/summary.json
git diff --exit-code -- $E                       # the two rewritten files should be unchanged
```

Each three-argument `compare.py` exits 0 when the fresh run differs from the committed run1 only in local block
hashes. With no arguments, `compare.py` and `summary.py` read only the committed `evidence/*-run1` and `*-run2`
directories, so they check the committed evidence, not the fresh runs. Each `--out` must be a new directory, which
is why the fresh runs do not write into `evidence/`. Anvil binds `127.0.0.1:18671`, or the port in
`UHI_FLOOR_ANVIL_PORT`, and every write goes to the local fork (chain id 31337).

## Verifier's notes

- An independent rerun (`check/`) reproduced every evidence number. The README statements it found wrong or imprecise
  are listed in `check/out/verdict.json` (`readme_statements_wrong_or_imprecise`) and are corrected in the text above;
  a second check corrected the SPCX value against no right (549.25) and which values were executed.
- `PREREG.json` says `writtenUtc` 02:58Z; the file was created at 02:41:01Z, before the first evidence cell
  (02:47:07Z). `run.py` was last written 29 s after that first cell and `valuation.py` was created after it; run2
  reproduces run1, so no outcome changed. The single bid executes at T0+1860 (the quote is read at T0+1859).
- Strongest objection: both windows are the week's most extreme 96 h moves. On UP any call writer loses whatever the
  premium, and at 67-70 bp the NVDA premium already equals the rough value, so this folder shows payoffs on two
  chosen paths and that the curator's reserve and bid timing move the premium. It does not show whether the reserve
  rule underprices the right on average; `research/floor-curator` is the many-day evidence for that question.
