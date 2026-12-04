# Would the preceding 28 FloorRange offers pay both parties?

**None of the 28 fixed ±840-tick positions exercised.** Four days touched the downside boundary during a swap and recovered within the same block. At the original auction times, the writer made **0.06969–0.07616 USDC per term** in the first fortnight after measured gas and foregone Aave interest, then lost **0.39191–0.42136** in the second. The protected LP gave up fees on all 28 dates and received zero floor payments. No fee share from 0% to 50% met both parties' original criteria in either fortnight or the pooled window. [Predeclared October cohort](../PROTOCOL.md) · [Daily cash flows, bounds and economic thresholds](results.json)

Each row gives USDC per modeled 1,000-USDC opening position. Each date has equal weight. Lower and upper fee estimates follow the same pool path. The LP downside measure uses the three worst closes in each fortnight and the six worst when pooled, ranked separately for each portfolio.

| At the historical funding-block auction share | Oct 8–21 | Oct 22–Nov 4 | All 28 |
| --- | ---: | ---: | ---: |
| Hypothetical funded offers / exercises | 14 / 0 | 14 / 0 | 28 / 0 |
| Writer fee before expenses | 0.33093–0.33740 | 0.39821–0.42767 | 0.36457–0.38254 |
| Writer gas / Aave carry | 0.16247 / 0.09877 | 0.71343 / 0.10615 | 0.43795 / 0.10246 |
| Writer net, Aave carry and gas | **+0.06969 to +0.07616** | **−0.42136 to −0.39191** | **−0.17584 to −0.15787** |
| Writer net, 5% carry and gas | +0.04810 to +0.05458 | −0.43558 to −0.40612 | −0.19374 to −0.17577 |
| Protected LP mean minus plain LP | −0.33740 to −0.33093 | −0.42767 to −0.39821 | −0.38254 to −0.36457 |
| Protected LP downside mean minus plain LP | −0.58793 to −0.55772 | −0.79773 to −0.71842 | −0.69283 to −0.63807 |
| Protected LP downside mean minus plain LP with 3.414368% cash | −1.26158 to −1.23524 | −1.29812 to −1.22900 | −1.27985 to −1.23212 |
| Writer break-even fee share at Aave carry and measured gas | 20.5937%–20.9967% | 50.96%–54.73%, exceeds cap | 37.5697%–39.4213% |
| Fee share acceptable to both | None | None | None |

A writer made a positive daily net on 19 of 28 dates under both fee bounds. Two expensive dates, October 29 and 30, cost 5.62571 and 3.40528 USDC for funding and settling. At the highest fee bound and a 50% share the writer would still lose 0.015434 USDC per term in the second half. Across the whole period the writer could cover costs at roughly 38–39% of fees, but the LP never received a payout. At a zero share the protected LP trailed the matched plain LP by about 1–2 USDC atoms in its downside mean due to fee collection rounding. The cash comparison is economically larger. Even granting both hook participants the upper fee estimates, the cash-comparator LP the lower estimates, and the writer free gas and capital, *free* protection fell short of the cash comparator's downside mean by **0.56389, 0.21233 and 0.38811 USDC** in the respective windows. A positive share reduces the protected LP's wealth further. [Original acceptance rule and cash allocation](../../floorrange-share/PROTOCOL.md) · [Thresholds including the favorable crossed-fee comparison](results.json)

### What the chain establishes

- **Four temporary floor touches.** The price crossed the floor on October 12, October 28, October 29 and November 2. On each day all below-floor observations reversed before that same block ended. An independent scan of every post-funding intra-block swap and block-end price found zero completed blocks below the floor, hence zero prior-minute signals. The capture also verifies that this agrees with the original confirmed-exercise policy. Someone allowed to act inside already-mined transactions would have different information and timing. [October 12](https://etherscan.io/block/26179251) · [October 28](https://etherscan.io/block/26292771) · [October 29](https://etherscan.io/block/26301303) · [November 2](https://etherscan.io/block/26327842)
- **Funding and inventory.** Both LPs open with the same ±840 ticks around the opening tick rounded down to spacing 10. The capture chooses the maximum integer liquidity affordable with the rounded-up mint amounts and keeps the sub-two-atom marked remainder for both portfolios. It applies the original 10%–40% linear fee schedule at the first block at or after 01:33 UTC, following any ordinary swaps in the block. Twenty-seven offers reached 26.5916% at 01:33:11. On October 16 the first available block was 01:33:23, giving 26.6916%. The original nominal 26.5% comparison is reported separately. Escrow was **939.165934–939.606450 USDC**. These ranges and funded offers are hypothetical. This experiment does not establish that an ordinary LP at those precise ticks could or would migrate the lot, or that a writer submitted a bid. [Hook auction math](../../../src/floorrange/libraries/FloorMath.sol) · [Per-date inputs](observations.json.gz)
- **Fee attribution.** The older replay reconciles the ending tick and active liquidity, uses global fee growth over fully active blocks and bounds crossing blocks with checked neighboring initialized ticks. From opening to funding there were 1,196 swaps and one crossing block. After funding there were 14,535 swaps and 24 crossing blocks. No observed donation, zero active liquidity or unbounded whole-block crossing occurred in those intervals. Bounds coincide throughout 22 dates. Every token-level upper bound was also below a separate ceiling that gives one LP all the pool's LP and protocol swap fees, rounding allowance and donations. Actual routing and fees for a new hooked pool remain unmeasured. The cash-sleeve control assumes another LP supplies its missing depth. All LP comparisons omit individual LP transaction expenses. [Original range fee algorithm](../../v4-term-replay/replay.py) · [Canonical market events and anchors](../market.json.gz)
- **Financing and transaction costs.** Writer gas uses signed local units for guarded funding and atomic settlement at each action block's Ethereum base fee plus median tip. The first funded offer of each fortnight pays one approval at the preceding block. The 5% case accrues from actual funding to contractual expiry. The Aave alternative compounds an existing aUSDC holder's same escrow from the funding-block income index to the first block that allows expiry settlement. Its interval-simple annualized returns ranged from **3.89849% to 7.04469%**. Supply and balances reconcile to the expected aToken implementation at every anchor. Available reserve cash at funding was at least 69.48 million USDC. The reserve was frozen at the October 29 exit and October 30 funding. Existing supplied balances still accrue during a freeze, while a new deposit is restricted. A fresh supply at that October 29 exit, account-specific withdrawal eligibility, immediate redeposit and Aave round-trip gas are outside the comparison. Idle USDC and the dated 5% sensitivity are separate results. [Gas receipts](../../v4-term-replay/atomic-writer-gas.json) · [Aave reserve and token math](../../floorrange-native-share/aave/README.md) · [Aave validation logic](https://github.com/aave-dao/aave-v3-origin/blob/8305565ae342f1773c42cd2e4593f175fe5968a0/src/contracts/protocol/libraries/logic/ValidationLogic.sol)

### Reproduce

The included compressed observations contain every opening, funding, exit and approval block used for valuation, the two token fee bounds, event counts, used marks, original gas inputs and both indexed reserve snapshots. With Python 3.11+, recompute offline and reconcile all 28 dates to the separately collected October event digest and boundaries.

```sh
study=research/v4-october/floor
python3 "$study/compare.py" --market research/v4-october/market.json.gz | cmp "$study/results.json" -
```

To recollect through an Ethereum archive, install Foundry's `cast` for the ABI reads. The following uses a fresh cache; a populated cache can be used offline with the same arguments. The optional `UHI_ARCHIVE_RPC` overrides the public read-only default.

```sh
study=research/v4-october/floor
python3 "$study/capture.py" --cache "$(mktemp -d)" > /tmp/uhi-oct-floor.json
gzip -dc "$study/observations.json.gz" | cmp /tmp/uhi-oct-floor.json -
python3 "$study/compare.py" /tmp/uhi-oct-floor.json --market research/v4-october/market.json.gz | cmp "$study/results.json" -
```
