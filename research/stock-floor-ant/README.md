# RangeCall escrowed floor on every ANT/USDG day, replayed on Robinhood Chain forks

`research/stock-floor` proved the floor on one selected day for NVDA and SPCX. This folder applies the same method to
**every** complete UTC day of ANT/USDG, the highest-volume and most volatile stock-token pool on Robinhood Chain
(4663), with a selection rule written before any ANT path was fetched (`PREREG.json`).

- Pool: Uniswap v3 ANT/USDG 0.05% `0x75ae79fd767a7cc410ab4eed13f8d3498e878d6a`. ANT
  `0xbbb6c29bcc3a1028a2b54310df73f4f7a3bcb373` is currency1 (USDG is currency0).
- Sample: 13 days, 2026-11-20 to 2026-12-02. The pool's first Swap is in block 118,384,794 (2026-11-19T17:13:31Z),
  so 2026-11-20 is the first full day. 2026-12-02 was the last complete day when the rule was written.
- One private Anvil fork per day, pinned at that day's opening block, chain id 31337. No transaction was sent to any
  public network.

## Headline

| Outcome on the fork | Days |
|---|---|
| Lapse (live at 23:59, mark at or below the strike) | 8 |
| Void (the range was entered before the 01:59 bid, so the hook refuses the sale) | 2 (11-23, 11-27) |
| Live exercise (mark above the strike, no knock-out) | 1 (11-25) |
| Knock-out | 2 (11-30, 12-01) |

- **The floor mattered on 3 of 13 days** (3 of 11 sold days): it delivered about 25 ANT at the strike on 11-25
  (live exercise) and on both knock-out days. On the 8 lapse days it went back to writer A at close.
- **On both knock-out days the floor proof holds**. After the knock-out, hook A's holder took the escrowed
  25.0000000000344… ANT at the strike through `exerciseWithMinBase`. Twin B's `claim()` paid the same cash and 0 ANT.
  The lens quote equalled the execution exactly. Both failing transactions left the state unchanged. Conservation
  held for every holder transaction and for the whole lifecycle.

**Means over all 13 days** (USDG per day, lot of about 100 ANT; bp of the lot's value at the open):

| | With floor (hook A, 2500 bp) | Without floor (twin B) | A − B |
|---|---|---|---|
| Holder (value at the 23:59 mark − premium) | **+56.585245** (+60.41 bp) | **+33.918304** (+35.74 bp) | +22.666941 |
| Writer vs plain LP at identical ticks | **−46.106402** (−50.50 bp) | **−23.439461** (−25.83 bp) | −22.666941 |

Over the 11 sold days only: holder A +66.873472, B +40.085269; writer A −54.489384, B −27.701181.

- **The floor is a pure transfer.** Writer A − writer B is the exact mirror of holder A − holder B.
- **Over this window the writer side lost with or without the floor.** The premium (about 20 to 29 bp of notional)
  covered 8 lapse days but not the 3 days that ran through the strike. The floor roughly doubled both the holder's
  gain and the writer's loss.
- **13 days is a small, trending, volatile sample.** ANT went from 94.03 to about 110.6 over the window, with an
  80.6 low on 11-24/25.

## Every day (run1; amounts in USDG unless stated)

| Day (UTC) | Outcome | Open | Strike | Cap | 23:59 mark | Premium A / B | Floor to holder (ANT) | Holder A / B | Writer A / B vs plain LP |
|---|---|---|---|---|---|---|---|---|---|
| 2026-11-20 | lapse | 94.03 | 95.98 | 100.80 | 88.84 (−5.52%) | 25.155630 / 20.124504 | 0 | −25.155630 / −20.124504 | 25.155630 / 20.124504 |
| 2026-11-21 | lapse | 88.82 | 90.67 | 95.22 | 90.48 (+1.86%) | 23.761926 / 19.009541 | 0 | −23.761926 / −19.009541 | 23.761926 / 19.009541 |
| 2026-11-22 | lapse | 90.52 | 92.40 | 97.04 | 90.45 (−0.08%) | 24.217697 / 19.374158 | 0 | −24.217697 / −19.374158 | 24.217697 / 19.374158 |
| 2026-11-23 | void | 90.49 | 92.40 | 97.04 | 87.07 (−3.78%) | no sale | 0 | 0 / 0 | 0 / 0 |
| 2026-11-24 | lapse | 87.10 | 88.87 | 93.33 | 80.59 (−7.47%) | 23.291432 / 18.633146 | 0 | −23.291432 / −18.633146 | 23.291432 / 18.633146 |
| 2026-11-25 | live exercise | 80.57 | 82.20 | 86.33 | 84.32 (+4.65%) | 21.543830 / 17.235065 | 25.000000000034686455 | 187.407325 / 138.814292 | −187.407325 / −138.814292 |
| 2026-11-26 | lapse | 84.29 | 86.07 | 90.39 | 83.14 (−1.36%) | 22.557942 / 18.046353 | 0 | −22.557942 / −18.046353 | 22.557942 / 18.046353 |
| 2026-11-27 | void | 83.16 | 84.88 | 89.14 | 91.13 (+9.58%) | no sale | 0 | 0 / 0 | 0 / 0 |
| 2026-11-28 | lapse | 91.13 | 93.05 | 97.73 | 91.72 (+0.65%) | 24.387807 / 19.510245 | 0 | −24.387807 / −19.510245 | 24.387807 / 19.510245 |
| 2026-11-29 | lapse | 91.72 | 93.61 | 98.31 | 93.08 (+1.49%) | 24.534566 / 19.627653 | 0 | −24.534566 / −19.627653 | 24.534566 / 19.627653 |
| 2026-11-30 | knock-out | 92.99 | 94.93 | 99.70 | 105.35 (+13.29%) | 24.880448 / 19.904359 | 25.000000000034488518 | 471.073641 / 215.543012 | −474.269228 / −218.738598 |
| 2026-12-01 | knock-out | 105.40 | 107.57 | 112.97 | 109.00 (+3.41%) | 28.193065 / 22.554452 | 25.000000000034316297 | 274.202282 / 244.240703 | −134.781729 / −104.820149 |
| 2026-12-02 | lapse | 109.08 | 111.29 | 116.88 | 110.63 (+1.42%) | 29.168061 / 23.334450 | 0 | −29.168061 / −23.334450 | 29.168061 / 23.334450 |

Notes on the table:

- **Lapse days.** Writer vs plain LP equals the premium exactly. The writer's and the plain LP's ranges see the same
  swaps, so fees cancel, and the floor returns to writer A at close.
- **Void days.** Writer and plain LP are identical (0). The unsold position stays in the hooked pool and trades like
  the plain one.
- **Both voids were narrow.**
  - 11-23: a real swap at 01:07:23 ended 1 tick inside the strike edge (tick 231,059 against 231,060).
  - 11-27: a swap at 01:27:55 ended 3 ticks inside (231,907 against 231,910). The bid mark was then also only 48
    ticks from the strike, under the hook's 50-tick minimum.
  - On 11-27 the real path later passed the cap (06:43:34 UTC, tick 231,419 against cap 231,420). It was one of the
    3 days with an intraday high above +7.14%, and no right existed on it.
- **Writer vs the plain LP after a knock-out also includes the plain LP's own path.** On 12-01 the plain LP had
  bought back about 73 ANT by 23:59. So writer vs plain LP is not the mirror of the holder. Writer A − writer B is.

## Knock-out days: the floor proof

The knock-out happens in the trader's swap to the `capSwap` mark. That is the post-swap price of the first real Swap
event after the bid that ended beyond the cap. On both days the knock-out swap's `BalanceDelta` on the hooked pools
equals the plain pool's.

| | 2026-11-30 | 2026-12-01 |
|---|---|---|
| Real latching swap | block 126,591,197 log 154, 14:35:39 UTC, tx `0x00792ed5…2ec2` | block 127,574,088 log 7, 19:11:22 UTC, tx `0x7f136583…1570` |
| Local knock-out swap (hook A) | `0x7dba94eb…b83b`, 423,915 gas | `0x6572bf2a…36de1`, 407,221 gas |
| Claim funded (both hooks) | 235.447371 | 266.795155 |
| **Focal** `exerciseWithMinBase(1, e, e, claimFunded, strikeQuote(e), "")`, Safe tx at the 23:59 mark | `0x1d8ae5fc162f27812a64ec1232aca69a6135760b9ed41ba4cb55ee004216543e`, 300,926 gas | `0x6cb7be59537848ceccfc44285fefb2e59765aa5b374f99d1b68f6afed6926b4f`, 287,246 gas |
| ANT delivered to the Safe | 25.000000000034488518 | 25.000000000034316297 |
| Strike paid / claim received | 2,373.333567 / 235.447371 | 2,689.322453 / 266.795155 |
| Lens quote = execution (raw units) | yes | yes |
| Events | `FloorSettled(1, e, 0)`; status stays `KnockedOut`; escrow 0 | same |
| Conservation (ANT, USDG) | sum 0, deltas = Transfer logs, no outside address | same |
| **Control** `claim()` on twin B | `0xbacfeddb…04a6`: 0 ANT, 235.447371 | `0x89159fb3…d2d5`: 0 ANT, 266.795155 |
| `claim()` on hook A | same cash; `FloorSettled(1, 0, e)` | same |
| Failing: focal with `maxStrike` one atom low | `0x5a6e0bc8…0a55`, status 0, inner `StrikeAboveMax()`, state unchanged | `0xe04e4914…b606`, same |
| Failing: writer A `redeem` before expiry | `0x92265edf…a496`, `FloorPending()`, state unchanged | `0xae0a0c34…4da0`, same |
| Holder A − twin B at the mark | +260.506718 (mark 105.35 vs strike 94.93) | +35.600192 (mark 109.00 vs strike 107.57) |
| After premiums | **+255.530629** | **+29.961579** |
| Writer A − (plain LP + held floor) / writer B − plain LP | −474.269228 / −218.738598 | −134.781729 / −104.820149 |
| Writer A − writer B | −255.530629 (mirror of the holder) | −29.961579 |
| Lifecycle conservation (fork Transfer logs, funding to last redeem) | 176 logs, ANT and USDG sum 0 | 176 logs, sum 0 |

- On both days the mark was above the strike, so the rational branch is the focal one.
- The `claim()`-on-both branch would apply only if the mark were at or below the strike. That did not occur.
- The pending-redeem transaction and the later floor-lapse `redeem` have the same hash. It is the same signed
  transaction mined on sibling branches; the `receipts` labels tell them apart.

## Live exercise day (2026-11-25)

From one parent at the 23:59 mark ($84.32, above the strike $82.20, below the cap):

| | ANT | Strike paid | Claim |
|---|---|---|---|
| Hook A | 72.821199698803633024 = remainder 47.821199698768946569 + floor 25.000000000034686455 | 5,986.063558 | 0.054856259 |
| Twin B | 47.821199698768946569 | 3,931.008305 | same |

- Hook A tx `0x49f3f54c…2e17`, 480,237 gas. Twin B tx `0xe8340029…9b32`, 477,224 gas.
- Lens quote = execution on both, and conservation holds.
- Holder A − B at the mark: +48.593033.

## Method (as in research/stock-floor, rules in PREREG.json)

| Item | Value |
|---|---|
| Forks | One per day at its opening block (the last block before 00:00 UTC). The official PoolManager `0x8366a39c…0951`, StateView, Safe 1.4.1 contracts and the real ANT and USDG contracts, all from 4663 state. |
| Range | `u = −tick`, `center = ceil(u_open/10)·10`, strike edge center+200, cap center+690 (width 490). |
| Pools and lot | Hook A (floorBps 2500), twin hook B (floorBps 0) and a hookless plain pool, all at the real opening price, fee 500. Tick spacing is the first free hookless spacing: 10 on 11-20, 2 on later days. Background liquidity is the real pool's active liquidity at the opening, uniform over the path band ± 2000 ticks. Lot: liquidity for 100 ANT of range base. Writer A also escrows `ceil(base × 2500 / 10000)`, about 25 ANT. |
| Schedule | Auction 01:00 to 02:00 UTC, reserve 20 bp. One Safe bids for both rights in one MultiSendCallOnly transaction, in the block after the real 01:59 mark. Expiry at 00:00 the next day. |
| Path | **Real sampled path.** Marks: end-of-block `slot0` at the opening, every whole hour, the 01:59 bid block and the 23:59 decision block. Plus two marks taken from the post-swap state of a real Swap event: `entrySwap`, the first swap before the bid that entered the range, and `capSwap`, the first swap after the bid that ended beyond the cap. Each mark is one trader swap per pool with `sqrtPriceLimitX96` = the real price. The local tick equals the real tick at every replayed mark on every day. |
| Holder rule | Live: exercise everything if the mark is above the strike, otherwise lapse. Knock-out: A exercises the floor if the mark is above the strike, otherwise `claim()`; B always calls `claim()`. |
| Exits | One empty block at expiry. Void or lapsed series are closed, writers redeem and the plain LP withdraws the identical range, all at the 23:59 price. |

### Checks

- **Swap events.** `evidence/path-crosscheck.json` compares the Swap events fetched here, 415,404 swaps over the 13
  terms, with the independent fetch in `research/stock-replay/cache`. They are identical event by event.
- **Day boundaries.** The opening, bid and decision blocks equal `research/stock-replay/results/01-days.json` on
  every day.
- **Repeatability.** `run1` and `run2` differ only in local Anvil block hashes (`evidence/repeatability.json`, exit
  0). `fork.json`, `sample.json` and `summary.json` are byte-identical. Every per-day file differs in 105 to 123
  block-hash fields and nothing else.

## Rerun

You need Foundry (`anvil`, `forge`, `cast`) and Python 3 (standard library only). Set `CHAINSTACK_RPC_4663` to an
archive endpoint for chain 4663, or name another variable in `UHI_4663_RPC_VAR`. The URL is never printed or
written. From the repo root:

```sh
python3 research/stock-floor-ant/path.py                       # archive reads (Swap logs, headers, slot0), cached
python3 research/stock-floor-ant/run.py --out research/stock-floor-ant/evidence/run3
python3 research/stock-floor-ant/compare.py research/stock-floor-ant/evidence/run1 \
  research/stock-floor-ant/evidence/run3 research/stock-floor-ant/evidence/repeatability-run3.json
python3 research/stock-floor-ant/crosscheck.py research/stock-floor-ant/evidence/path-crosscheck.json  # needs the stock-replay cache
```

- **Port.** Anvil binds `127.0.0.1:18611`, or the port in `UHI_ANT_ANVIL_PORT`. The script refuses a busy port.
- **Build output.** Set `FOUNDRY_OUT` and `FOUNDRY_CACHE_PATH` to a scratch directory. The evidence runs did; the
  hook runtime is 23,576 B.
- **`--days`.** Takes a comma-separated subset of days.
- **Timing.** `path.py` makes about 6,500 archive requests (about 21 min the first time, cached in `cache/`, which is
  gitignored). `run.py` takes about 3.5 min for all 13 days once the cache exists.

## What is real and what is local

- **Real:** 4663 state at each opening block (code, tokens, the real pool's price and active liquidity), every price
  mark, and the Swap events that place the two swap marks.
- **Local:** chain id 31337, accounts from `--mnemonic-seed-unsafe 4663023`, funding through `anvil_dealERC20`
  (nobody is impersonated), hooks, lens, routers, the three pools, the uniform background shape, every trade and
  every timestamp.

## Caveats

- **The path is sampled.** It replays 25 to 27 marks a day. Moves between marks are not replayed, and the plain LP's
  fees are only those of the replayed swaps.
- **The swap marks catch entry and latch exactly, but nothing else intraday.**
  - `entrySwap` and `capSwap` make the void and knock-out decisions match the real swap sequence.
  - The 23:59 exercise decision uses one end-of-block price.
- **One bidder at the 01:59 Dutch price.** Demand is not observed. Hook A's start and reserve include the floor, so
  its premium is about 25% higher than B's.
- **Writer economics.** Writer vs plain LP after a knock-out depends on the plain LP's path afterwards. The
  holder–writer mirror is exact only as writer A − writer B.
- **Gas.** Local Anvil gas at the fork's base fee. L1 data fees are not modelled.
- **Small sample.** 13 days of one young, trending pool.
