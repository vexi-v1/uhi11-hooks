# Curator table: floor share and reserve per asset, from real swap paths

The RangeCall curator sets strike distance, width, reserve and, since the escrowed floor, the floor share
(`floorBps`) per hook. This folder builds the table a curator would read to set the floor share and the reserve per
asset. It uses a model replay of every eligible daily term on each pool's full swap path. The model is first checked
against the committed fork evidence. Rules were written before any outcome was computed: [`PREREG.json`](PREREG.json).

- **Assets:** NVDA, SPCX, ANT and QQQ on Robinhood Chain (4663), from the cached swap paths in
  `research/stock-replay/cache`, plus ETH.
- **ETH data:** the repo's ETH studies keep only per-day anchors, so `fetch_eth.mjs` fetched the full 90-day swap
  path of the highest-volume WETH/USDC pool on Ethereum (see [ETH pool](#eth-pool)).
- **Grid:** `floorBps` ∈ {0, 1000, 2500, 5000, 10000}, reserve 20 bp, and the break-even reserve for each floor share.
- **Units:** bp of the range lot's opening value (range base × opening price), before gas.

## Headline

**1. The model reproduces the fork. 98/98 comparisons are within tolerance and 15/15 outcome classes match.**
- Sample: NVDA and SPCX on 2026-11-23, and all 13 ANT days.
- The largest difference is **0.0425 bp** of lot value. It comes from the auction clock: the model bids at the real
  01:59 block time, while the fork bid 1 to 2 s later in local time. With the fork's own bid clock, the largest
  difference is 0.0213 bp.

**2. The floor is a European call on φ units at the strike, sold for φ × the base premium.**
- Its realised value to the holder on any sold day is φ × max(0, P_23:59 − strike).
- The 20 bp rule charges the same bp per floor unit on every asset. The floor's realised value differs by asset:

| Asset | Premium per floor unit (bp) | Realised value per floor unit (bp) | 20 bp rule |
|---|---:|---:|---|
| QQQ | 21.44 | 2.85 | overpriced |
| ETH | 21.24 | 16.06 | overpriced |
| NVDA | 21.43 | 27.64 | underpriced |
| SPCX | 21.43 | 48.44 | underpriced |
| ANT | 21.43 | 138.03 | underpriced |

**3. Buyer + writer = 0 in this model.** On every row and floor share, max |holder + writer| = 0.0.
- The writer is compared with a plain LP that has the same ticks and liquidity and is removed at the same moment.
  That plain LP also holds the floor amount of stock.
- The floor moves value between holder and writer. It creates none. Exception: with a different comparator, a plain
  LP held to 23:59 on knock-out days, the comparison is not zero-sum (see [Caveats](#caveats)).

**4. The first-half break-even reserve left the writer whole in the second half on SPCX only.**
- QQQ was also whole, but only after clipping the reserve up to the hook's 10 bp minimum.
- On NVDA, ANT and ETH the second half needed a higher reserve than the first half.

## How far to trust the per-asset verdicts (verifier's finding)

- The break-even reserves in this file are in-sample. They are not recommendations.
- The floor's realised value is a tail statistic set by single days: NVDA 11-23 supplies 55% of all NVDA floor
  value (without it the value is 12.63 bp, below the 21.43 bp charged), one ANT day supplies 74%, one QQQ day 68%.
- Day-bootstrap 90% intervals for the break-even reserve (400 draws, `check/stats.py`) include the 20 bp default on
  SPCX, ETH and ANT, and on NVDA with a floor (at `floorBps = 0` the NVDA interval is 6.29 to 17.55 bp, below 20). "NVDA underpriced 0.775" and "ETH overpriced 1.32" cannot be told apart from 1.0.
- The first-half reserve failed out of sample on NVDA, ANT and ETH.
- What does hold: QQQ's floor is almost never used; ANT cannot be priced from 13 days; the floor share moves the
  writer's exposure to a close above the strike; buyer + writer = 0 by construction; the model matches the fork.
- `PREREG.json` says 23:05Z; the file was created at 22:59:36Z, before the first results at 23:02:56Z.

## Validation against the fork (run first)

`results/validation.json`. Tolerance: |model − fork| ≤ max(0.10 bp of the fork lot's value, 0.2% of |fork|). The
outcome class must be identical. Lot and floor follow the fork: range base from the evidence, hook A at 2500 bp,
twin B at 0.

| Sample | Outcome classes | Quantities checked (primary) | Result |
|---|---|---|---|
| ANT, 13 days (8 lapse, 2 void, 1 live exercise, 2 knock-out) | 13/13 | Premium A and B, holder A and B, holder A − B, writer A − B on every sold day. Holder and writer 0 on void days. Writer A and B absolute on non-knock-out days. | all pass; largest difference 0.0425 bp (premium A on lapse days, auction clock) |
| NVDA 2026-11-23 (knock-out, mark above strike) | 1/1 | Premium A and B, holder A and B, A − B, writer A − B (the executed focal branch) | all pass; holder A − B model 668.159754 vs fork 668.171276 USDG |
| SPCX 2026-11-23 (knock-out, mark below strike) | 1/1 | Same quantities. Also the rational branch, `claim()` on hook A. | all pass; focal A − B −12.507598 vs −12.496428; rational A − B −7.037237 vs −7.026066 |

- **Mismatches:** none, in either the primary run or the fork-bid-clock run.
- **Knock-out timing:** the fork knocked NVDA out at its `hour14` mark, because that fork's path is sampled. The model
  knocks out at the first real swap beyond the cap, block 121,457,952. The claim is the cap cash either way, so the
  money matches.

**Diagnostic, no tolerance: the writer on the two ANT knock-out days.**
- The fork compares the writer with a plain LP held to 23:59.
- The model reproduces that comparator, but without fees. It is 3.2 to 4.4 USDG (3.5 to 4.1 bp) above the fork:

| Day | Writer A, model | Writer A, fork | Writer B, model | Writer B, fork |
|---|---:|---:|---:|---:|
| 11-30 | −471.03 | −474.27 | −215.51 | −218.74 |
| 12-01 | −130.42 | −134.78 | −100.47 | −104.82 |

- The gap is the plain LP's fees on the fork's replayed swaps. The model has no fees.

## The curator table

All results below are from `results/table.md`, `table.json` and `terms.csv`. Columns:

- **Floor-only fair reserve:** the reserve at which φ × premium(0) equals the floor's mean realised value. φ cancels,
  so it is the same for every floor share.
- **r\*:** the break-even reserveBps, at which the writer's mean is 0. The hook allows 10 to 200 bp.

### Outcomes and the floor's price

| Asset | Days | Sold | Void / too close | Lapse | Live exercise | Knock-out | Floor delivered stock | Premium (bp per floor unit) | Floor value (bp per floor unit) | Premium / value at 20 bp | Floor-only fair reserve (bp) |
|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| NVDA (07-22 to 12-02) | 134 | 132 | 2 / 0 | 114 | 17 | 1 | 18 (13.6%) | 21.43 | 27.64 | 0.775 (under) | 25.79 |
| SPCX (07-24 to 12-02) | 132 | 129 | 1 / 2 | 107 | 14 | 8 | 20 (15.5%) | 21.43 | 48.44 | 0.442 (under) | 45.20 |
| ANT (11-20 to 12-02) | 13 | 11 | 2 / 0 | 8 | 1 | 2 | 3 (27.3%) | 21.43 | 138.03 | 0.155 (under) | 133.31 |
| QQQ (08-28 to 12-02) | 97 | 97 | 0 / 0 | 93 | 4 | 0 | 4 (4.1%) | 21.44 | 2.85 | 7.520 (over) | 2.66 |
| ETH (09-04 to 12-02) | 90 | 88 | 2 / 0 | 79 | 4 | 5 | 7 (8.0%) | 21.24 | 16.06 | 1.323 (over) | 15.12 |

- **SPCX and ETH:** on 2 knock-out days each, the 23:59 mark was below the strike, so the floor went back to the LPs.
- **Auctions:** no day had an ended auction. No sold day had a cap crossing between 23:59 and expiry.

### Holder, writer and break-even reserve per floor share (reserve 20 bp unless stated)

Holder and writer columns show mean / median in bp. "Writer at 20 bp" gives the first half / second half.

| Asset | floorBps | Holder | Writer | Premium uplift | Floor value | r\* (bp) | Writer at 200 bp | First-half r\* | Second half at first-half r\* | Second-half r\* | Writer at 20 bp |
|---|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| NVDA | 0 | −8.97 / −21.43 | +8.97 / +21.43 | 0.00 | 0.00 | 11.63 | +192.49 | 10.87 | −1.66 | 12.42 | +9.79 / +8.12 |
| NVDA | 1000 | −8.35 / −23.58 | +8.35 / +23.58 | 2.14 | 2.76 | 12.92 | +210.22 | 11.03 | −4.54 | 14.87 | +10.58 / +6.04 |
| NVDA | 2500 | −7.42 / −26.79 | +7.42 / +26.79 | 5.36 | 6.91 | 14.46 | +236.82 | 11.21 | −8.85 | 17.82 | +11.77 / +2.93 |
| NVDA | 5000 | −5.86 / −32.15 | +5.86 / +32.15 | 10.72 | 13.82 | 16.35 | +281.14 | 11.44 | −16.03 | 21.41 | +13.76 / −2.27 |
| NVDA | 10000 | −2.76 / −42.87 | +2.76 / +42.87 | 21.43 | 27.64 | 18.71 | +369.80 | 11.73 | −30.40 | 25.91 | +17.73 / −12.67 |
| SPCX | 0 | +5.07 / −21.43 | −5.07 / +21.43 | 0.00 | 0.00 | 24.73 | +178.44 | 26.37 | +3.55 | 23.07 | −6.83 / −3.28 |
| SPCX | 1000 | +7.77 / −23.57 | −7.77 / +23.57 | 2.14 | 4.84 | 26.59 | +194.09 | 29.18 | +6.15 | 23.97 | −10.82 / −4.68 |
| SPCX | 2500 | +11.82 / −26.79 | −11.82 / +26.79 | 5.36 | 12.11 | 28.83 | +217.57 | 32.55 | +10.05 | 25.05 | −16.81 / −6.76 |
| SPCX | 5000 | +18.58 / −32.15 | −18.58 / +32.15 | 10.72 | 24.22 | 31.56 | +256.69 | 36.66 | +16.55 | 26.37 | −26.79 / −10.24 |
| SPCX | 10000 | +32.08 / −42.86 | −32.08 / +42.86 | 21.43 | 48.44 | 34.97 | +334.94 | 41.81 | +29.56 | 28.02 | −46.74 / −17.19 |
| ANT | 0 | +42.20 / −21.43 | −42.20 / +21.43 | 0.00 | 0.00 | 59.38 | +141.32 | 36.15 | −45.64 | 79.86 | −17.30 / −62.95 |
| ANT | 1000 | +53.86 / −23.58 | −53.86 / +23.58 | 2.14 | 13.80 | 65.94 | +148.01 | 37.32 | −61.32 | 91.18 | −20.41 / −81.73 |
| ANT | 2500 | +71.35 / −26.79 | −71.35 / +26.79 | 5.36 | 34.51 | 74.02 | +158.05 | 38.72 | −84.83 | 104.75 | −25.08 / −109.91 |
| ANT | 5000 | +100.50 / −32.15 | −100.50 / +32.15 | 10.72 | 69.01 | 83.90 | +174.79 | 40.44 | −124.01 | 121.34 | −32.85 / −156.87 |
| ANT | 10000 | +158.79 / −42.87 | −158.79 / +42.87 | 21.43 | 138.03 | 96.26 | +208.25 | 42.58 | −202.38 | 142.07 | −48.40 / −250.79 |
| QQQ | 0 | −19.00 / −21.43 | +19.00 / +21.43 | 0.00 | 0.00 | 2.28 (below 10) | +202.52 | 1.22 | −2.24 (at 10 bp: +7.17) | 3.31 | +20.13 / +17.89 |
| QQQ | 1000 | −20.85 / −23.58 | +20.85 / +23.58 | 2.14 | 0.29 | 2.31 (below 10) | +222.73 | 1.23 | −2.52 (+7.82) | 3.37 | +22.13 / +19.60 |
| QQQ | 2500 | −23.64 / −26.79 | +23.64 / +26.79 | 5.36 | 0.71 | 2.35 (below 10) | +253.05 | 1.24 | −2.95 (+8.78) | 3.44 | +25.13 / +22.18 |
| QQQ | 5000 | −28.29 / −32.15 | +28.29 / +32.15 | 10.72 | 1.43 | 2.40 (below 10) | +303.58 | 1.25 | −3.67 (+10.40) | 3.53 | +30.14 / +26.47 |
| QQQ | 10000 | −37.58 / −42.87 | +37.58 / +42.87 | 21.44 | 2.85 | 2.47 (below 10) | +404.63 | 1.27 | −5.10 (+13.62) | 3.64 | +40.16 / +35.06 |
| ETH | 0 | −3.36 / −21.25 | +3.36 / +21.25 | 0.00 | 0.00 | 16.84 | +186.91 | 11.00 | −12.39 | 22.67 | +9.56 / −2.84 |
| ETH | 1000 | −3.88 / −23.37 | +3.88 / +23.37 | 2.12 | 1.61 | 16.68 | +205.79 | 11.16 | −12.91 | 22.20 | +10.33 / −2.58 |
| ETH | 2500 | −4.66 / −26.56 | +4.66 / +26.56 | 5.31 | 4.02 | 16.49 | +234.10 | 11.34 | −13.68 | 21.65 | +11.50 / −2.18 |
| ETH | 5000 | −5.95 / −31.87 | +5.95 / +31.87 | 10.62 | 8.03 | 16.27 | +281.28 | 11.57 | −14.96 | 20.96 | +13.43 / −1.53 |
| ETH | 10000 | −8.54 / −42.49 | +8.54 / +42.49 | 21.24 | 16.06 | 15.98 | +375.65 | 11.85 | −17.54 | 20.11 | +17.31 / −0.23 |

**Half splits:** the first floor(N/2) offered days by date against the rest.

| Asset | First half | Second half |
|---|---|---|
| NVDA | 07-22 to 09-26 | 09-27 to 12-02 |
| SPCX | 07-24 to 09-27 | 09-28 to 12-02 |
| ANT | 11-20 to 11-25 | 11-26 to 12-02 |
| QQQ | 08-28 to 10-14 | 10-15 to 12-02 |
| ETH | 09-04 to 10-18 | 10-19 to 12-02 |

- **Floor-share invariants:** the number of days the holder came out ahead does not change with the floor share:
  NVDA 14, SPCX 19, ANT 3, QQQ 2, ETH 7. The median is always a lapse day: holder = −premium.

## What a curator should conclude (model result, reserve as the only lever)

- **NVDA.**
  - The floor delivered stock on 13.6% of sold days. The 20 bp rule underprices it: 21.4 bp charged against 27.6 bp
    realised per floor unit.
  - In sample, 20 bp leaves the writer whole at every floor share (r\* 11.6 to 18.7).
  - Out of sample, the first-half r\* (about 11 bp) was too low. At 20 bp the writer stayed whole in the second half
    for floorBps ≤ 2500 (+8.1, +6.0, +2.9 bp), but not at 5000 (−2.3) or 10000 (−12.7).
  - Reading: floorBps ≤ 2500 at reserve 20. A larger floor needs about 22 to 26 bp (second-half r\* 21.4 at 5000,
    25.9 at 10000).
- **SPCX.**
  - 20 bp under-reserves at every floor share, in both halves.
  - r\* rises from 24.7 bp with no floor to 28.8 at 2500 and 35.0 at 10000. The floor is the most underpriced of the
    long samples: 21.4 charged against 48.4 realised.
  - The out-of-sample check passed: the first-half r\* (26 to 42 bp) left the writer whole in the second half
    (+3.6 to +29.6 bp).
  - Reading: about 25 bp with no floor, about 29 bp at floorBps 2500, about 35 bp at 10000.
- **ANT.** 13 days, 11 sold, in a trending, volatile window.
  - r\* is 59 bp with no floor and 66 to 96 bp with a floor. The floor's realised value is 6.4 times what the 20 bp
    rule charges.
  - The out-of-sample check failed badly. The first-half r\* (36 to 43 bp) left the writer 46 to 202 bp short in the
    second half, and the second half alone needs 80 to 142 bp.
  - Reading: no reserve can be set from this sample. If ANT is offered, the curator should not add a floor.
- **QQQ.**
  - No knock-out in 97 days. The floor delivered stock on 4 days (4.1%) and is worth 2.85 bp per unit against
    21.4 bp charged, so it is 7.5 times overpriced.
  - r\* is 2.3 to 2.5 bp, below the hook's 10 bp minimum. The writer is whole at any feasible reserve and every floor
    share, and the floor only adds to the writer's mean (+19.0 bp with no floor, +37.6 at 10000).
  - Out of sample, the unclipped first-half r\* (1.2 bp) was 2 to 5 bp short. At the hook's 10 bp minimum it was whole.
  - Reading: QQQ is the one asset where the floor is almost never used. It is a premium transfer to the writer, and a
    buyer loses on it at every floor share. Whether anyone would buy it is a demand question this model does not answer.
- **ETH** (Uniswap v3 WETH/USDC 0.05%, 90 days).
  - The floor delivered stock on 8.0% of sold days. It is mildly overpriced: 21.2 bp charged against 16.1 bp realised.
  - r\* falls slightly as the floor grows, from 16.8 to 16.0 bp. In sample, 20 bp leaves the writer whole at every
    floor share.
  - Out of sample, the first-half r\* (about 11 bp) was 12 to 18 bp short. At 20 bp the second half was just short:
    −2.8 bp with no floor, −0.2 at 10000. The second-half r\* is 20.1 to 22.7.
  - Reading: the floor share barely matters on ETH. The reserve needs to be above 20 bp, about 23 bp, to cover the
    second half.
- **Across assets.**
  - With one reserve rule for every floor share, the floor share sets the writer's exposure to the 23:59 close above
    the strike. That exposure is priced correctly only where the floor-only fair reserve is near 20 bp. Measured
    here: ETH 15 bp, NVDA 26, SPCX 45, ANT 133, QQQ 3.
  - In the hook, the reserve applies to notional + strikeQuote(escrow), so a curator cannot price the floor apart from
    the range. A per-asset reserve has to cover the more expensive of the two.
  - **No asset in the sample never used the floor.** QQQ is the closest: 4 deliveries in 97 days, no knock-out.

## ETH pool

The pool rule was fixed in `PREREG.json` before any fetch: largest summed |USDC| Swap volume, 2026-09-04 to
2026-12-02, among the WETH/USDC pools. Results are in `results/eth-provenance.json`.

| Pool | Swaps | USDC volume |
|---|---:|---:|
| **v3 0.05% `0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640` (selected)** | 593,801 | 6,541,218,921 |
| v3 0.01% `0xe0554a476a092703abdb3ef35c80e0d76d32939f` | 1,766,137 | 4,726,474,797 |
| v3 0.30% `0x8ad599c3a0ff1de082011efddc58f1908eb6e6d8` | 62,129 | 889,467,538 |
| v4 0.05% hookless `0x4f88f7c9…24a7` (the repo's v4 studies) | 53,146 | 5,601,714 |
| v3 1% `0x7bea39867e4169dbe237d55c8242a8f2fcdcc387` | 2,798 | 1,427,650 |

- **Blocks:** 25,900,226 (opening of 09-04) to 26,545,881 (last block before 12-03 00:00 UTC). Swaps from block
  25,898,426 seed the opening price. The head was pinned at 26,552,746.
- **Day boundaries:** each one is checked against block headers on both sides.
- **Price check:** `slot0().sqrtPriceX96` at every opening, bid and decision block equals the last cached swap's
  post-swap price. 270/270 exact.
- **Comparison with the repo's v4-pool study** (`research/rangecall-reserve/wallet-holdout`, 10-08 to 12-02). The two
  agree on 5 of the v4 study's 11 non-lapse dates: 10-13 exercise, 10-29 and 11-04 knock-out, 11-21 and 11-22
  exercise. They disagree on the rest:

| Date | v4 study | This v3 replay |
|---|---|---|
| 10-08, 10-12, 11-12 | latch | lapse |
| 10-30 | latch | void |
| 10-20, 10-24 | void | lapse |
| 10-31 | lapse | knock-out |
| 11-15 | excluded from the v4 study | exercise |

  The v4 pool is about 1,000 times thinner by volume, and its own swaps cross the cap or the strike on dates when the
  deep pool does not. **The knock-out count depends on the venue's depth, not only on ETH's price.**

## Caveats

- **Marginal-size model.**
  - One bidder at the real 01:59 block. No competing bids, no demand model.
  - The exercise has no price impact. No gas, no swap fees, no carry.
  - A different reserve does not change which days sell.
- **Basis of the bp figures.**
  - All bp are of the range lot. The writer also escrows φ of the base, so per bp of the writer's total deposit,
    divide the writer figures by (1 + φ).
- **Writer comparator.** The zero-sum writer is compared with a plain LP removed at the same moment.
  - The fork compares with a plain LP held to 23:59. On knock-out days that adds the plain LP's own path after the
    knock-out, so it is not zero-sum.
  - Mean writer under that comparator, no floor: NVDA +8.97 (unchanged), SPCX −0.08 (vs −5.07), ANT −29.80
    (vs −42.20), QQQ +19.00 (unchanged), ETH +20.15 (vs +3.36). It is in `table.json` as
    `meanWriterHeldPlainOnKnockOutBp`.
- **Paths.**
  - Knock-out uses swaps in (bid, 23:59 block], as the fork does. The holder decides on the 23:59 end-of-block price.
- **Samples.**
  - ANT has 13 days. NVDA and SPCX cover July to December 2026, including the 11-23 NVDA move.
  - The split is one chronological cut. It is not a forecast.

## Rerun

From the repo root. The stock inputs are `research/stock-replay/cache` and `research/stock-replay/results/01-days.json`.

```sh
# ETH path: read-only archive calls; the endpoint URL comes from the environment only and is never printed or written.
# Needs Node >= 20 and logkit.mjs from the onchain-event-logs skill (path in LOGKIT, default under ~/.claude/skills).
node --max-old-space-size=8192 --env-file=<file defining CHAINSTACK_RPC_1> research/floor-curator/fetch_eth.mjs
python3 research/floor-curator/curator.py   # validation first, then the table; about 4 s
```

- **`fetch_eth.mjs`:**
  - Caches logs in 36,000-block segments under `cache/onchain/1`, which is gitignored and about 1.3 GB.
  - Writes `cache/eth/swaps-ETH.json.gz` and `cache/eth/days-ETH.json`, and `results/eth-provenance.json`.
  - A rerun on a full cache makes no `eth_getLogs` calls.
- **`curator.py`:** standard library only. It writes `results/validation.json`, `table.json`, `table.md` and
  `terms.csv` (one row per asset-day, with per-floor premium and holder).
- **Determinism:** two consecutive runs gave byte-identical results.
