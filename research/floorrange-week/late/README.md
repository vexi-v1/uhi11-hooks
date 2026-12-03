# Can a weekly FloorRange writer wait for the last auction minute?

**At the original auction's 39.5916% offer, the eight-week writer earned a modeled 0.42 USDC per funded week, up from a loss of 0.60 USDC at 01:33.** The covered LP also came out ahead when its alternative was to keep ordinary liquidity until week end. At the same exit time, ordinary liquidity beat the covered LP by 1.88 USDC per week. Neither four-week period cleared both parties' hurdles independently. A writer might value waiting for a larger fee share, but doing so exposes it to an earlier bidder taking the offer. [Frozen terms](PROTOCOL.md) · [All results](results.json.gz)

Both rules attempted every original weekly 1,000-USDC offer. Each late attempt landed at 01:59:11 UTC, before the 02:00 cutoff, and would fund if the offer remained available. The earlier attempts were at 01:33:11 UTC for 26.5916%. Each funded lot, floor and escrow amount had been set by the supplied opening liquidity and ticks. The writer's USDC remained locked for 166.02 hours on five expiries and for 13.93, 48.52 and 38.08 hours on the three exercises. All eight prices cleared the contractual floor when used as an entry minimum. Only Oct 8, Nov 5 and Nov 26 cleared an entry minimum equal to the opening price. The published time-only rule uses a positive, nonselective minimum of one raw Q96 unit. These are modeled offers at observed pool states.

| Week | Late funding block | WETH price (USDC) | Escrow (USDC) | Release block | Writer net (USDC) | Covered LP minus ordinary at week end (USDC) |
|---|---:|---:|---:|---:|---:|---:|
| Oct 8 | 26144546 | 2,579.92 | 939.404559 | 26194189 expiry | +2.84 | −3.86 |
| Oct 15 | 26194783 | 2,411.52 | 939.541577 | 26244425 expiry | +2.82 | −3.65 |
| Oct 22 | 26245020 | 2,452.45 | 939.520774 | 26294680 expiry | +2.56 | −3.41 |
| Oct 29 | 26295267 | 2,316.23 | 939.589290 | 26344899 expiry | +4.68 | −5.64 |
| Nov 5 | 26345493 | 2,430.92 | 939.579861 | 26349662 exercise | −3.45 | +72.85 |
| Nov 12 | 26395727 | 2,047.34 | 939.429758 | 26410242 exercise | −1.18 | +54.80 |
| Nov 19 | 26445993 | 1,776.70 | 939.508159 | 26457380 exercise | −7.94 | −39.54 |
| Nov 26 | 26496236 | 1,701.55 | 939.230390 | 26545882 expiry | +3.01 | −3.65 |

The first eligible post-funding decision minute moved to 02:00. Reconstructing the before/after-minute blocks from all swaps produced the same three exercise blocks. The LP kept all fees through the late activation block and retained the remainder after awarding the writer 39.5916% of subsequent fees. The figures use the lower matched fee-growth endpoints and the historical marginal liquidity exposure. Per-token pre-activation fees, post-activation fees, both parties' allocations, opening and release block hashes, and dated costs are in the files. [Observations](observations.json.gz) · [Token and wealth calculations](compare.py)

| Mean USDC per scheduled week, 01:33 → 01:59 | Oct 8–Nov 4 | Nov 5–Dec 2 | All eight |
|---|---:|---:|---:|
| Writer fee income at release | 2.79 → 4.14 | 1.27 → 1.88 | 2.03 → 3.01 |
| Writer net after physical delivery, gas and Aave | +1.81 → +3.23 | −3.01 → −2.39 | −0.60 → **+0.42** |
| Same writer net under fixed-depth dilution | +1.60 → +2.91 | −3.15 → −2.60 | −0.78 → **+0.16** |
| Covered LP minus ordinary, both marked at release | −2.79 → −4.14 | +1.00 → +0.38 | −0.90 → **−1.88** |
| Covered LP minus ordinary held to week end | −2.79 → −4.14 | +21.73 → +21.11 | +9.47 → **+8.49** |
| Covered LP minus ordinary with fixed 3.414368% cash sleeve, week end | −2.86 → −4.20 | +19.42 → +18.81 | +8.28 → **+7.30** |

Averaged over eight late entries, the writer earned 3.0113 USDC in fees, paid 1.1341 above the release-block mark for WETH delivered on exercise, spent 0.9478 on funding, settlement and approval, and gave up 0.5105 of indexed Aave V3 USDC income. Its gross before gas and carry was 1.8772. The two November declines after exercise drove the covered LP's gain against continuing ordinary exposure. The third exercise preceded a rebound. The writer's USDC figures mark the tokens at release. The study measures neither an immediate WETH sale nor its proceeds. The quoted LP figures use the [original weekly study's](../README.md) expense scope, which excludes LP transactions, curator overhead and the writer's Aave deposit/withdraw transactions.

Under adverse crossed fee bounds (low covered fees against high control fees), the pooled **common-date** LP still gained 7.99 USDC in mean wealth and 72.60 comparing the two worst wealth levels to full ordinary. Against the cash sleeve those gains were 6.82 and 68.08. With fixed-depth dilution they were 8.45 and 72.71 against full ordinary, and 7.25 and 68.18 against the sleeve. At the **same exit**, even favorable crossed bounds did not clear both parties' hurdles across all eight. October protection was unused, while November underwriting lost money. No observed underwriter bid or committed trading flow establishes how often this eight-offer schedule could be filled. [All paired and crossed checks](results.json.gz)

### Signed first-week funding

A disposable writer on private chain 31337 sent `underwriteWithMinPrice(1, auctionEnd-1, 1)` at the registered Oct 8 timestamp. Its wallet held and approved exactly **939.404559 USDC**. The transfer exhausted that balance, and the `TermActivated` log recorded **395,916 pips**, liquidity **239,590,586,382,283** and tick **197764**. The contract used the official Ethereum v4 PoolManager and real USDC/WETH on its historical fork. The fresh local pool received 496.893275 USDC and 0.195406239233970289 WETH from the LP. One controlled swap moved it to the archive funding mark before the writer acted. Two signed sibling transactions failed, one with a minimum price one unit above the mark and one at the auction cutoff. Both left the writer's escrow intact. This fixture reproduces funding only. The eight-week fee and exit histories come from the observed ordinary Ethereum pool. [Signed envelopes and receipts](receipt.json.gz) · [Fork verifier](signed.py)

The funding transaction used **230,358 gas**. The main comparison uses the earlier receipt's 167,485 units to keep the funding clocks comparable, along with the measured settlement units (124,857 for full exercise or 401,704 for expiry) and one 46,487-unit approval per four-week program. Repricing the new receipt's funding gas at each late date reduces the pooled writer mean by 0.0202 USDC to **+0.3987 marginal / +0.1371 fixed-depth**. It leaves the failed October LP and November writer checks intact. Approval uses the block immediately preceding the first funded entry of each half. Every other action uses its actual block's base fee plus median tip and WETH mark. [Dated gas and index captures](observations.json.gz)

### Reproduce

Run these commands from the repository root in Bash or Zsh. Offline economics needs Python 3.10+. Verifying the stored signatures also needs Foundry's `cast`.

```sh
late=research/floorrange-week/late
python3 "$late/compare.py" | cmp - <(gzip -dc "$late/results.json.gz")
python3 "$late/signed.py" --verify "$late/receipt.json.gz"
```

To recollect from a read-only Ethereum archive with historical calls, logs and fee history, or sign fresh local transactions with the pinned submodules and Foundry, use new output filenames. Set `UHI_ARCHIVE_RPC` to choose your archive. New disposable keys change the local transaction hashes.

```sh
python3 "$late/capture.py" /tmp/new-floorrange-late.json.gz --cache /tmp/uhi-weekly-archive
cmp /tmp/new-floorrange-late.json.gz "$late/observations.json.gz"
git submodule update --init --recursive
FOUNDRY_PROFILE=default forge build
python3 "$late/signed.py" --mine /tmp/new-floorrange-late-signed.json.gz
```
