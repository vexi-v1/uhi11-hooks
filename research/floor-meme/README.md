# RangeCall escrowed floor on the top credible memecoin pool, every day for 14 days, on forks

This folder applies the `research/stock-floor-ant` method to memecoins, the last class in the owner's asset order.
It covers every one of the last 14 complete UTC days (2026-11-19 to 2026-12-02).

- **Primary:** the highest-volume credible memecoin pool on Robinhood Chain (4663): **CASHCAT/WETH, Uniswap v3, 0.3%**.
- **Cross-check:** the top PEPE/SHIB pool on Ethereum: **PEPE/WETH, Uniswap v3, 0.3%**.

Rules were written before any memecoin data was fetched (`PREREG.json`, with one erratum and two amendments). Every
fork is a private Anvil fork (chain id 31337) using the chain's official v4 PoolManager and the real token contracts.
No transaction was sent to any public network.

## Headline

| | CASHCAT/WETH (4663, primary) | PEPE/WETH (Ethereum, cross-check) |
|---|---|---|
| Days by outcome | 6 void, 5 lapse, **3 knock-out** | 10 lapse, 2 live exercise, 1 void, 1 unsold |
| Days the floor delivered tokens to the holder | 1 (11-27, knock-out) | 2 (11-27, 11-29, live exercise) |
| Mean holder, all 14 days, with / without floor | **+0.029513 / +0.026851 WETH** (+46.84 / +42.01 bp; $48.57 / $44.16) | **−0.004551 / −0.003883 WETH** (−8.22 / −7.03 bp; −$7.76 / −$6.61) |
| Mean writer vs plain LP, with / without floor | **+0.073116 / +0.075779 WETH** (+89.76 / +94.59 bp; $121.37 / $125.78) | **+0.004551 / +0.003883 WETH** (+8.22 / +7.03 bp) |
| Floor proof on every knock-out day | holds on all 3 (11-20, 11-27, 12-01) | no knock-out day |
| Run twice | identical except local block hashes | identical except local block hashes |

bp are basis points of the range lot's value at the opening price. USD uses the ETH/USD reference pool at each day's
decision block.

- **The floor is a pure transfer.**
  - On both chains, holder A − holder B equals −(writer A − writer B) on every day and in the means.
  - CASHCAT: +0.002662 WETH a day (+4.83 bp).
  - PEPE: −0.000668 WETH a day (−1.19 bp). The higher premium for the floor was paid on 12 sold days and returned
    on only 2.
- **CASHCAT, 11-27, the one knock-out day the floor paid.**
  - The real path knocked the series out at 03:08:55 UTC and closed at +6.45%, above the strike.
  - Hook A's holder took the escrowed **55,000 CASHCAT** at the strike through `exerciseWithMinBase`.
  - Twin B's `claim()` paid the same 0.142424 WETH and 0 CASHCAT.
  - Holder A − B after premiums: **+0.059138 WETH**.
- **CASHCAT, 11-20 and 12-01: knock-outs where the floor stayed with writer A.**
  - Each day closed below the strike (+1.09% on 11-20; −11.47% on 12-01, after a knock-out at 02:10:57).
  - So the rational holder claimed cash on both hooks, and the floor went back to writer A.
  - On that rational branch holder A is worse than B by the extra premium only: 0.002770 and 0.004267 WETH.
  - The focal proof transaction on those days still exercises the floor below the strike, to prove the path works.
    That irrational branch costs 0.015925 and 0.273327 WETH; it is in the detail table as "(focal)" and is not in
    the means.
- **On this memecoin, voids are the main outcome: 6 of 14 days.**
  - On those days the price entered the range (+2% from the open) before the 01:59 bid, so no right was sold.
  - On 5 of those 6 days the real path later also went past the cap (+7.2%). The days that would have knocked out
    mostly had no right.
- **PEPE never reached the cap.** The largest intraday rise after a bid stayed below +7.2% on every day. The floor
    mattered only through live exercise.

These are small, trending samples (14 days each), so treat the means as descriptive.

## 1. Ranking (`results/`)

**Pinned head:** the last block before 2026-12-03T00:00:00Z.

- 4663: block 128,552,762.
- Ethereum: block 26,545,881, the same pin as `research/floor-btc`.

**Window:** the 30 days [2026-11-03, 2026-12-03).

- 4663: blocks 104,623,300–128,552,762.
- Ethereum: blocks 26,330,541–26,545,881.

### Robinhood Chain 4663

`rank4663.py` writes `results/universe-4663.json` and `results/volume-4663.json`. The latter holds the top 300
pools. The full table (97,236 pools, about 90 MB) stays in `cache/`; its SHA-256 is recorded in the results file.

- **Discovery:** every v3 PoolCreated of factory `0x1f7d…2efa` and every v4 Initialize of PoolManager `0x8366…0951`
  since deployment.
  - That is 453,020 v3 pools and 1,190,051 v4 pools.
  - 1,441,399 of them pair USDG, WETH or native ETH with 1,016,239 distinct tokens.
- **Volume (amendment 2):** every v3 Swap log and every v4 PoolManager Swap log in the window, aggregated per pool.
  - About 13,000 Swap logs per 10,000 blocks; 4,788 `eth_getLogs` windows.
  - 111,847 pools traded. 98,908 of them are quote-paired. 97,236 are non-stock (30,965 v3, 66,271 v4).
  - The stock exclusion removed 200 tokens: the `research/stock-pools` list plus the official-beacon check.
  - USD conversion: USDG = 1. WETH/ETH is priced from the v3 WETH/USDG 0.01% pool per window
    ($2,248.53 at the window start, $1,645.13 at the head).

**Top of the table.** All of these are memecoins under the PREREG rule; the classification is in `select.py`.

| # | Pool | 30-day volume | Swaps | Txs | Note |
|---|---|---|---|---|---|
| 1 | MOW (MowCat) / native ETH, v4 dynamic fee, hook `0xb3ca29cf…e8cc` | $227,556,715 | 28,768 | 28,758 | not eligible: native ETH |
| **2** | **CASHCAT (Cash Cat) / WETH, v3 0.3%, `0xd42a491087a15e5afd51feb3606066cc152d2b09`** | **$67,249,231** | 247,522 | 246,443 | **selected** |
| 3 | HPHONE (Hood Phone) / native ETH, v4 fee 0 | $51,804,253 | 10,562 | 10,562 | not eligible: native ETH |
| 4 | "Anthropic" (not the official ANT) / USDG, v4 fee 1 | $51,541,853 | 5,283 | 5,283 | below CASHCAT, not reached |
| 5–192 | copies named PONS / "Artificial Inu" (AI) / "Cash Cat" against USDG, v4 fee 0, 1 or 2 | $49,554,614–$50,019,825 each | 10–122 (all but 3 within 10–80) | | fake: a few dozen swaps each at absurd prices |
| 193–300 | more such copies, plus about 40 pools with thousands of swaps: cbBTC/WETH v3 0.05% (87,964), ANT / native ETH (112,230), FIONA / native ETH (37,401), and "Claude", "Anthropic", "OpenAI" and "NVIDIA 3x Long" copies against USDG (1,776 to 13,503 swaps) | $19,370,817–$48,622,011 | 8–112,230 | | not reached |

The table is full of wash and fake pools. Copies of CASHCAT and AI with 20 swaps each show $50M of "volume".
The credibility tests exist for this reason. The walk (`results/ranking-4663.json`) stopped at the first eligible
pool:

**Why CASHCAT/WETH is credible:**

| Test | Result |
|---|---|
| Distinct tx senders (PREREG sample: first 3 txs of every 10,000-block window) | **1,790** distinct senders among 7,168 sampled txs of 246,443; the top sender has 4.34% of the sample. This is a lower bound. |
| Second pool | v4 CASHCAT/USDG, fee 0.269%, no hook, `0xa92a3df2…818b`: 111,241 swaps, $15,574,675. At 15 checkpoints (14 openings + head) the median deviation is **0.040%**, the maximum 0.38%. |
| Token checks (fork at the 11-19 opening, block 117,797,234) | `decimals()` 18, `symbol()` CASHCAT, totalSupply 1,000,000,000. `anvil_dealERC20` gives the exact balance. `transfer` and `transferFrom` are exact and leave totalSupply unchanged, so there is **no transfer tax**. Balances are unchanged after 1 day, so there is **no rebasing**. |
| Lot | 220,000 CASHCAT = $9,716.23 at $0.0441647 (11-19 opening), the same on every day. The floor is 55,000 CASHCAT. |

### Ethereum cross-check

`rank_eth.py` writes `results/volume-1.json`; `select.py 1` writes `results/ranking-1.json`.

**Candidates:**

- v3 pools of PEPE and SHIB against USDC or WETH, from `getPool` at 4 fees.
- 78 v4 Initialize logs for PEPE or SHIB since deployment.

| # | Pool | 30-day volume | Swaps |
|---|---|---|---|
| **1** | **PEPE/WETH v3 0.3% `0x11950d141ecb863f01007add7d1a342041227b58`** | **$1,800,210** | 10,628 |
| 2 | SHIB/WETH v3 0.3% | $335,735 | 2,944 |
| 3 | PEPE/native ETH v4 0.25% (reference only) | $132,041 | 3,289 |
| 4 | PEPE/USDC v4 0.25% | $63,756 | 4,657 |

**Selection of PEPE/WETH:**

- **Senders:** the PREREG sample found 115 distinct senders among 324 txs, a **fail as pre-registered**. Ethereum's
  window has only 108 windows of 2,000 blocks, and one MEV sender (`0x5b43…efd1`) has 31% of the sample.
  - Under amendment 1 the exact count over all 10,617 transactions is **1,471**, a pass. The top sender has 28.8%.
- **Second pool:** v4 PEPE/ETH 0.25%. Median deviation 0.020%, maximum 0.46%, 15 checkpoints.
- **Token checks:** pass. 18 decimals, no tax, no rebase.
- **Lot:** 2,600,000,000 PEPE = $9,769.19. The floor is 650,000,000 PEPE.

## 2. Pre-registration

`PREREG.json` was first written on 2026-12-03 at about 23:00Z (the `writtenUtc` labels in the file are approximate; see the note below). At that point this folder had fetched no memecoin data. Later
changes, each recorded in the file with its reason and what was known when it was made:

- **Erratum:** the Ethereum WETH address was mistyped. The correct one, `0xc02a…6cc2`, was read on chain
  as token1 of the USDC/WETH pool. No rule changed.
- **Amendment 1:** if the sender sample fails and does not hold every transaction, count senders exactly.
  - Prompted by the Ethereum walk.
  - Ethereum volumes and sampled counts were known, and the exact Ethereum sender count may already have been
    known (see Timestamps below). No 4663 credibility result, no price path, no outcome.
- **Amendment 2:** a full scan of every Swap on 4663 replaces the liquidity screen.
  - Reading a million tokens' metadata was slower than reading every Swap once.
  - Only pool and token counts were known.
- **Timestamps.** The verifier found the times stated in `PREREG.json` for the erratum and both amendments are
  wrong: before the `writtenUtcNote` was added (2026-12-04T02:35:20Z), the file was last modified at
  2026-12-03T23:31:35Z. The per-item `writtenUtc` values in the file are still the wrong ones; the note flags them.
  Amendment 1 was written after the pre-registered sender
  sample had failed for PEPE, and the exact count may already have been computed by then, so the Ethereum cross-check is not
  pre-registered in that respect. The order against the fork outcomes holds.

Unchanged: the days, geometry, holder rule, proof, metrics and selection order.

## 3. Every day

**Geometry, from `research/stock-floor-ant`:**

- Strike edge 200 ticks and cap 690 ticks above the range center, which is the opening tick rounded up to the tick
  spacing. So the strike edge is 200–209 ticks above the opening tick (+2.0% to +2.1%) and the cap 690–699 ticks
  (+7.14% to +7.24%) across the 28 days. Width 490.
- Hook A (floorBps 2500), twin B (floorBps 0) and a hookless plain pool, each on the official PoolManager at the real
  opening price. Fee 500, tick spacing 10.
- Background liquidity is the real pool's active liquidity at the opening.

**Schedule and path:**

- Auction 01:00–02:00 UTC with a 20 bp reserve. One Safe 1.4.1 bids for both rights right after the real 01:59 mark.
- Real sampled path: 26–28 marks a day, including `entrySwap` and `capSwap`. The local tick equals the real tick at
  every replayed mark on every day of both chains.

### CASHCAT/WETH on 4663 (`evidence/4663-run1`; amounts in WETH)

| Day | Outcome | Open | Mark (vs open) | Premium A / B | Floor to holder | Holder A / B | Writer A / B vs plain LP |
|---|---|---|---|---|---|---|---|
| 11-19 | void | 2.48836e-05 | 2.35285e-05 (−5.45%) | no sale | 0 | 0 / 0 | 0 / 0 |
| 11-20 | knock-out, mark below strike | 2.35285e-05 | 2.37846e-05 (+1.09%) | 0.013852 / 0.011081 | 0 | 0.117229 / 0.119999 | 0.055627 / 0.052857 |
| 11-21 | lapse | 2.36952e-05 | 2.33451e-05 (−1.48%) | 0.013949 / 0.011159 | 0 | −0.013949 / −0.011159 | 0.013949 / 0.011159 |
| 11-22 | void | 2.33451e-05 | 2.56939e-05 (+10.06%) | no sale | 0 | 0 / 0 | 0 / 0 |
| 11-23 | lapse | 2.57003e-05 | 2.39303e-05 (−6.89%) | 0.015126 / 0.012101 | 0 | −0.015126 / −0.012101 | 0.015126 / 0.012101 |
| 11-24 | lapse | 2.39303e-05 | 2.26395e-05 (−5.39%) | 0.014089 / 0.011271 | 0 | −0.014089 / −0.011271 | 0.014089 / 0.011271 |
| 11-25 | void | 2.26395e-05 | 2.54259e-05 (+12.31%) | no sale | 0 | 0 / 0 | 0 / 0 |
| 11-26 | lapse | 2.53873e-05 | 2.55819e-05 (+0.77%) | 0.014945 / 0.011956 | 0 | −0.014945 / −0.011956 | 0.014945 / 0.011956 |
| **11-27** | **knock-out, mark above strike** | 2.55819e-05 | 2.72327e-05 (+6.45%) | 0.015050 / 0.012040 | **55,000 CASHCAT** | **0.189522 / 0.130384** | −0.200175 / −0.141037 |
| 11-28 | lapse | 2.72327e-05 | 2.57243e-05 (−5.54%) | 0.016029 / 0.012823 | 0 | −0.016029 / −0.012823 | 0.016029 / 0.012823 |
| 11-29 | void | 2.57245e-05 | 2.97381e-05 (+15.60%) | no sale | 0 | 0 / 0 | 0 / 0 |
| 11-30 | void | 2.96094e-05 | 3.62716e-05 (+22.50%) | no sale | 0 | 0 / 0 | 0 / 0 |
| 12-01 | knock-out, mark below strike | 3.62716e-05 | 3.21118e-05 (−11.47%) | 0.021336 / 0.017069 | 0 | 0.180568 / 0.184835 | 1.094039 / 1.089772 |
| 12-02 | void | 3.21118e-05 | 3.61541e-05 (+12.59%) | no sale | 0 | 0 / 0 | 0 / 0 |

**Premiums** are 26.2 bp (A) and 21.0 bp (B) of notional. A's start and reserve include the floor.

**Means** (`summary.json`):

| | n | Holder A / B (WETH) | Holder A / B (bp) | Writer A / B vs plain LP (WETH) | Writer A / B (bp) |
|---|---|---|---|---|---|
| All days | 14 | 0.029513 / 0.026851 | 46.84 / 42.01 | 0.073116 / 0.075779 | 89.76 / 94.59 |
| Sold days | 8 | 0.051648 / 0.046988 | 81.96 / 73.51 | 0.127954 / 0.132613 | 157.07 / 165.53 |
| Knock-out days | 3 | 0.162440 / 0.145073 | 263.17 / 231.71 | 0.316497 / 0.333864 | 374.27 / 405.73 |

**Holders gain on knock-outs even without the floor.** The cash claim funded at the cap, 0.13 to 0.20 WETH, is about
ten times the premium.

**"Writer vs plain LP" is not the writer's P&L.** It compares the writer with a plain LP on the same ticks. After a
knock-out the plain LP keeps its range through the later moves. On 12-01 the price fell about 17% from the cap, where the
series latched (+7.16% over the open at the cap swap; the cap price itself is +7.14%), to the 23:59 mark (−11.47% from the open), so the plain LP lost much more than
the writer, whose range was closed at the cap.

### Knock-out proof on 4663 (all three days; every check is enforced in `run.py`, the run stops on a failure)

| | 11-20 | 11-27 | 12-01 |
|---|---|---|---|
| Real latching swap | block 118,794,777 log 17, 04:56:52, tx `0x482947e2…7db4` | block 123,946,088 log 16, 03:08:55, tx `0xf8d61292…08bc` | block 126,993,206 log 3, 02:10:57, tx `0x7e12a077…40aa` |
| Local knock-out swap (hook A), gas | `0xaf32a09a…857d`, 338,997 | `0x5223e9a5…73a7`, 338,860 | `0x89049140…6e3214`, 338,847 |
| Claim funded (both hooks, WETH) | 0.131080567710724511 | 0.142423926084821847 | 0.201903640485075566 |
| **Focal** `exerciseWithMinBase(1, e, e, claimFunded, strikeQuote(e))`, Safe tx, gas | `0x0ec1d2d61ccda249fab73f5c45895596c40f7628125de76f926dafd57e7c35e9`, 249,575 | `0x075ba920b2439824d223fc2845af3dc5a7e57afe568d53951a285bcbbf985720`, 249,559 | `0x9f6d79c6d66bbadcfc2d0b8c7edb709b6a47e99a5d99916a9a3d3dbe287de872`, 249,559 |
| CASHCAT to the Safe / strike paid (WETH) | 55,000 / 1.321305520829140617 | 55,000 / 1.435647732693180399 | 55,000 / 2.035209333523551004 |
| Lens quote = execution (raw) | yes | yes | yes |
| `FloorSettled(1, e, 0)`, status stays KnockedOut, escrow 0 | yes | yes | yes |
| Conservation, focal tx (CASHCAT, WETH) | holds | holds | holds |
| **Control** `claim()` on twin B | `0x30da103c…1d7a`: 0 CASHCAT, same claim | `0xd814630a…187f`: 0 CASHCAT, same claim | `0xa33db9fd…3364ee`: 0 CASHCAT, same claim |
| Failing: maxStrike one atom low | `0xb2335bd4…96ef`, `StrikeAboveMax()`, state unchanged | `0x31c0c94c…358c`, same | `0xa96607a6…1a`, same |
| Failing: writer A redeem while floor pending | `0xe9c3b559…aa7`, `FloorPending()`, unchanged | `0x9ad6844c…5465`, same | `0x59368f54…6900`, same |
| Holder A (focal) − B, at mark / after premiums (WETH) | −0.013155 / −0.015925 | **+0.062148 / +0.059138** | −0.269059 / −0.273327 |
| Lifecycle conservation (174 Transfer logs) | holds | holds | holds |
| Rational branch (PREREG holder rule) | claim on both (mark below strike) | **focal** | claim on both (mark below strike) |

On 11-20 and 12-01 the focal exercise runs as a proof branch. Paying the strike above the mark is irrational, so
the summary uses the claim-on-both branch, where the floor returns to writer A.

### PEPE/WETH on Ethereum (`evidence/1-run1`; amounts in WETH)

| Day | Outcome | Mark vs open | Premium A / B | Floor to holder | Holder A / B | Writer A / B vs plain LP |
|---|---|---|---|---|---|---|
| 11-19 | lapse | +0.04% | 0.014592 / 0.011674 | 0 | −0.014592 / −0.011674 | 0.014592 / 0.011674 |
| 11-20 | lapse | +0.97% | 0.014607 / 0.011685 | 0 | −0.014607 / −0.011685 | 0.014607 / 0.011685 |
| 11-21 | lapse | −5.22% | 0.014754 / 0.011803 | 0 | −0.014754 / −0.011803 | 0.014754 / 0.011803 |
| 11-22 | lapse | −3.03% | 0.013978 / 0.011182 | 0 | −0.013978 / −0.011182 | 0.013978 / 0.011182 |
| 11-23 | lapse | +1.61% | 0.013551 / 0.010841 | 0 | −0.013551 / −0.010841 | 0.013551 / 0.010841 |
| 11-24 | void | +2.89% | no sale | 0 | 0 / 0 | 0 / 0 |
| 11-25 | lapse | −0.20% | 0.014175 / 0.011340 | 0 | −0.014175 / −0.011340 | 0.014175 / 0.011340 |
| 11-26 | lapse | −0.11% | 0.014147 / 0.011317 | 0 | −0.014147 / −0.011317 | 0.014147 / 0.011317 |
| **11-27** | live exercise | +3.80% | 0.014133 / 0.011306 | **650,000,000 PEPE** | 0.087424 / 0.066558 | −0.087424 / −0.066558 |
| 11-28 | lapse | −3.77% | 0.014680 / 0.011744 | 0 | −0.014680 / −0.011744 | 0.014680 / 0.011744 |
| **11-29** | live exercise | +2.13% | 0.014119 / 0.011295 | **650,000,000 PEPE** | −0.007378 / −0.005914 | 0.007378 / 0.005914 |
| 11-30 | unsold (`TooCloseToStrike`, 39 ticks at the bid) | +3.40% | no sale | 0 | 0 / 0 | 0 / 0 |
| 12-01 | lapse | −3.75% | 0.014917 / 0.011933 | 0 | −0.014917 / −0.011933 | 0.014917 / 0.011933 |
| 12-02 | lapse | −2.13% | 0.014361 / 0.011488 | 0 | −0.014361 / −0.011488 | 0.014361 / 0.011488 |

**Live exercise days.**

- **11-27:** hook A tx `0x884c1038b1446717cfb27aa131f6dee104bea16859e58ec1e69834a2b5912ac1`, 441,157 gas.
  - Delivered 2,326,229,515.6 PEPE: the remainder plus the floor of 650,000,000 − 129 wei.
  - Twin B delivered 1,676,229,515.6.
  - Lens quote = execution on both. A − B at the mark: +0.020867 WETH after premiums (+0.023693 before premiums, the basis the CASHCAT table uses for "at mark").
- **11-29:** the mark was only 9 ticks above the strike edge (10 by exact price ratio, +0.10%).
  - Exercise was rational, since the mark was above the strike, but A − B was −0.001464 WETH after the premiums.

**Means over all 14 days:** holder A −0.004551, B −0.003883 WETH (−8.22 / −7.03 bp). Writer vs plain LP is the
exact mirror. On a lapse day the writer and the plain LP see the same swaps, so they differ only by the premium.

## 4. Repeatability

Both chains were run twice. `compare.py` writes `evidence/repeatability-4663.json` and
`evidence/repeatability-1.json`, and exits 0 on both.

- `fork.json`, `sample.json` and `summary.json` are byte-identical.
- Each per-day file differs only in 99–130 local Anvil block-hash fields.
- Every transaction hash, amount, gas figure and address is the same in both runs.

`select.py` re-run from the cache reproduces `target-*.json` byte for byte. The `ranking-*.json` files differ only in
their `rpcRequests` counter.

## Rerun

You need Foundry (`anvil`, `forge`, `cast`) and Python 3 (standard library only).

- **Endpoints:** set `CHAINSTACK_RPC_4663` and `CHAINSTACK_RPC_1` to archive endpoints. `UHI_<chainId>_RPC_VAR` can
  name another variable. URLs are never printed or written; `write_json` refuses a file that contains one.
- **Fork runs:** Anvil binds `127.0.0.1:18651`, or the port in `UHI_MEME_ANVIL_PORT`, and refuses a busy port.
- **Build output:** use scratch directories for `FOUNDRY_OUT` and `FOUNDRY_CACHE_PATH`. The hook runtime is 23,576 B.

From the repo root:

```sh
# 1. Ranking and selection (archive reads; cached in research/floor-meme/cache, gitignored)
python3 research/floor-meme/rank4663.py        # about 80 min uncached: 12,856 discovery + 4,788 Swap windows
python3 research/floor-meme/rank_eth.py
python3 research/floor-meme/select.py 4663     # credibility + token checks on a fork -> results/target-4663.json
python3 research/floor-meme/select.py 1
# 2. Real sampled paths (about 7,000 archive reads for 4663, 3,100 for Ethereum)
UHI_MEME_CHAIN=4663 python3 research/floor-meme/path.py
UHI_MEME_CHAIN=1 python3 research/floor-meme/path.py
# 3. Fork runs (4 to 6 min each once the cache exists) and the comparison
export FOUNDRY_OUT=<scratch>/forge-out FOUNDRY_CACHE_PATH=<scratch>/forge-cache
UHI_MEME_CHAIN=4663 python3 research/floor-meme/run.py --out research/floor-meme/evidence/4663-run3
python3 research/floor-meme/compare.py research/floor-meme/evidence/4663-run1 \
  research/floor-meme/evidence/4663-run3 research/floor-meme/evidence/repeatability-4663-run3.json
UHI_MEME_CHAIN=1 python3 research/floor-meme/run.py --out research/floor-meme/evidence/1-run3
python3 research/floor-meme/compare.py research/floor-meme/evidence/1-run1 \
  research/floor-meme/evidence/1-run3 research/floor-meme/evidence/repeatability-1-run3.json
# 4. Tables for this README
python3 research/floor-meme/report.py research/floor-meme/evidence/4663-run1
```

`run.py --days 2026-11-27` runs a subset.

## Files

| File | Role |
|---|---|
| `PREREG.json` | Rules, erratum, amendments |
| `rpc.py` | Read-only JSON-RPC, log windows, Multicall3, secret and path guard |
| `rank4663.py`, `rank_eth.py` | Discovery and 30-day volume |
| `select.py` | Memecoin classification, sender sample or exact count, second-pool consistency, token checks, lot, `target-<chain>.json` |
| `path.py` | Day boundaries, end-of-block marks (v3 `slot0` or v4 `StateView`), `entrySwap` / `capSwap` |
| `forklib.py` | Anvil fork over IPC, chain-parametric, chain-id guard on writes (copied from `stock-floor-ant`) |
| `run.py` | The per-day lifecycle and the floor proof. Copied from `stock-floor-ant`, generalised to any token order and decimals (from `floor-btc`), WETH quotes and v4 price sources |
| `compare.py`, `report.py` | Repeatability check; README tables |

## What is real and what is local

**Real:**

- Chain state at each opening block: the PoolManager, StateView, Safe 1.4.1 contracts, and the CASHCAT, PEPE and
  WETH contracts.
- Each real pool's price and active liquidity.
- Every price mark, and the Swap events that place the swap marks.

**Local:**

- Chain id 31337 and accounts from a fixed seed.
- Funding through `anvil_dealERC20`; nobody is impersonated.
- The hooks, lens, routers and the three pools.
- The uniform background liquidity shape.
- Every trade and every timestamp.

## Caveats and open problems

- **The path is sampled:** 26–28 marks a day. Only entry and latch are swap-exact. Memecoin paths move a lot between
  marks, so the plain LP's fees and intraday moves are not replayed.
- **The local pools differ from the real ones.** They use fee 500, while the real pools use 3000. Their background
  is the real active liquidity spread uniformly over the path band.
- **Demand is not observed.** There is one bidder at the 01:59 Dutch price.
- **The amounts are small.** The lot is about $9.7k. At the 23:59 marks, CASHCAT was priced from 2.26e-5 to
  3.63e-5 WETH, and WETH from about $1,600 to $1,760.
- **The 4663 volume table is unreliable at the top.** Hundreds of fake pools, with tens of swaps at absurd prices,
  each show about $50M. The ranking is only as good as the two credibility tests.
- **Some pools are not eligible by rule.** MOW, the largest memecoin by volume, trades against native ETH through a
  dynamic-fee hook, and RangeCallHook cannot take a native currency. It was ranked but not eligible. A WETH-wrapped
  MOW route was not tested.
- **The PREREG sender sample is weak on Ethereum.** It has 324 txs. Amendment 1, the exact count, was needed; see
  §2.
- **The 4663 sender sample is a lower bound.** Only CASHCAT's sample was resolved: 7,168 txs, after
  re-reading 6,047 lookups that the first batch answered with errors.
- **The floor's downside for the holder (paying the strike above the market) is not in the means.** It arises when
  the price falls below the strike after a knock-out, as on CASHCAT 12-01: about 17% from the cap to the 23:59 mark,
  with a real-path low of −11.77% from the open and the mark at −11.47%. The rational holder then claims cash, so the
  downside appears only as the irrational focal branch (holder A − B −0.273327 WETH after premiums on 12-01).
- **Gas** is local Anvil gas at 0.1 gwei. L1 data fees are not modelled.
