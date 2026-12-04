# Were ordinary LPs reducing liquidity while a RangeCall seller would be committed?

**Yes across the pool, with no directly comparable seller range in the observations.** There were 15 genuine liquidity reductions on 9 of 28 daily sale-to-close intervals in the same Ethereum v4 USDC/WETH 0.05% pool used in the RangeCall replay. None of the 15 used the daily experimental range, and none even had a width accepted by the production hook. The data establish that some ordinary LP positions exercised withdrawal flexibility during these hours. They do not show how a prospective RangeCall seller would value giving up that flexibility.

RangeCall LPs can withdraw only during the early part of the opening phase. The cutoff is 30 minutes before the auction starts. Following a sale, an LP can collect its premium while the position remains dedicated to the option until a holder exercises, the cap latches, or an expired right is closed. This check counts only the interval from simulated sale through the matched closing mark, leaving the earlier locked interval outside the comparison. A late close after lapse could extend the actual commitment. [Pinned withdrawal and redemption implementation](https://github.com/vexi-v1/uhi11-hooks/blob/00b2209/src/rangecall/RangeCallHook.sol) · [Original RangeCall replay](https://github.com/vexi-v1/uhi11-hooks/blob/00b2209/research/rangecall-v4/PROTOCOL.md)

| UTC opening dates in 2026 | Simulated sales | Dates with a reduction | Negative liquidity deltas | Zero-delta updates | Positive deltas | Distinct reduced core positions |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Nov 5–18 | 14 | 5 | 11 | 13 | 6 | 8 |
| Nov 19–Dec 2 | 14 | 4 | 4 | 3 | 2 | 4 |
| Both cohorts | 28 | **9** | **15** | **16** | **8** | **11** |

The prespecified 01:59 and 01:30 UTC sales include **the same 39 modification events**, down to the transaction hash and log index. Each of the 15 reductions came from a distinct transaction. The full two archive windows include 19 negative, 22 zero, and 10 positive deltas, including modifications outside the simulated holding periods. No modification occurred in any bid or closing block. The earliest cap crossing on November 12 is identified by the exact swap log in block 26,398,978. [Original holdout dates](https://github.com/vexi-v1/uhi11-hooks/blob/cfc8927/research/v4-holdout/manifest.json) · [November 12 cap block](https://etherscan.io/block/26398978)

### How similar were the positions?

| Relationship to the modeled WETH sell range on that date | Observed reductions |
| --- | ---: |
| Identical daily lower and upper ticks | 0 |
| Each endpoint within one tick spacing (10 ticks) | 0 |
| Same 490-tick width, one-sided WETH seller geometry and 50-tick sale buffer | 0 |
| Any range width permitted by the hook, 480–960 ticks inclusive | 0 |
| WETH-only at the sale, no earlier observed entry since opening, 50-tick sale buffer, any width | 7 across 4 keys and 3 dates |
| Any positive-length overlap with the day’s range | 9 across 8 keys and 7 dates |

The seven geometrically one-sided reductions used widths of 60, 1,000, 1,010 or 1,430 ticks. Four were reductions of a single 60-tick position on November 13. The closest removal on either cohort under the maximum of the two endpoint distances was `[199150, 200160]` that day. The model required `[199530, 200020]`, so the larger endpoint error was 380 ticks. Six removal intervals encompassed the entire modeled range. Wider intervals carry different inventory exposure. The dataset contains actions, so quiet positions without an event are absent from these counts. [November 13 removal with the closest bounds](https://etherscan.io/tx/0x1e2398e87492415feeb972044b3caa4fda1ec8a7057be943d66e47d88ea8a593)

### What can be identified

The onchain event identifies the pool, indexed `sender`, ticks, signed liquidity delta and `salt`. The core identifies a position by sender, range and salt within its pool. A negative delta proves that liquidity units were withdrawn. A zero delta changes no liquidity and can collect fees. The event alone does not distinguish a partial withdrawal from winding down all liquidity or burning the associated position NFT. All 39 events came through Ethereum’s official Uniswap v4 PositionManager. The PositionManager salts positions by token ID and can burn the NFT through a separate periphery action. These PoolManager logs identify 11 reduced keys and do not establish the number of people or their intentions. [Official deployment](https://developers.uniswap.org/docs/protocols/v4/deployments) · [Event definition](https://github.com/Uniswap/v4-core/blob/59d3ecf53afa9264a16bba0e38f4c5d2231f80bc/src/interfaces/IPoolManager.sol#L72-L80) · [Core position key](https://github.com/Uniswap/v4-core/blob/59d3ecf53afa9264a16bba0e38f4c5d2231f80bc/src/libraries/Position.sol#L48-L61) · [PositionManager actions](https://github.com/Uniswap/v4-periphery/blob/c6e4754dab11bd38c6f08ac51c3c868569e93d64/src/PositionManager.sol#L337-L349)

- **14 reductions required pre-sale liquidity**, on 10 keys across 8 days. No preceding post-sale addition to those keys could fund their debits. On November 19 one other key added 6,025,550,567,500,152,832 liquidity units and removed exactly that amount in a different transaction in the same block. The event sequence can be explained entirely by liquidity added after the simulated bid. It does not establish that its prior balance was zero. [November 19 reduction](https://etherscan.io/tx/0x22cab54aea5e6f77a80ba4efb9f5111e3ec2af3c865e1e0721f2b3a91c3d4995)
- **One reduced key spans both windows.** PositionManager salt 513791 with ticks `[200500, 202520]` was reduced on November 15 and 21. Counting it once gives 11 distinct reduced keys pooled. [November 15 reduction](https://etherscan.io/tx/0xec7f2b769ab38cdabe00689e2abd718e8b71e144fec8a3f11e18585e43b8b1a0) · [November 21 reduction](https://etherscan.io/tx/0x8b8d9d873c8889ef1179729205c1e017d1f48d0329c9d55e0c40e06b89ac58bb)
- **Five reduction transactions also added liquidity in a different range.** That is evidence of a range change within the transaction at the manager level. Attribution to one beneficial owner or an economic motive would require other evidence. The sample contains no RangeCall bids, lock acceptance, refused quotes or realized value of rebalancing.

### Reproduce

Run the script from this directory with a checkout containing the two published replays. It uses the original 1,000-block log ranges, reconciles both complete ordered digests and resolves intra-block ordering from retained logs. Its additional digest covers all raw topics, transaction hash and block/log identities. No new market observations were downloaded for this check. An archive-capable RPC may be supplied with `--rpc` to repopulate missing cache entries. [Protocol](PROTOCOL.md) · [Replay](replay_lp.py) · [Detailed results](results.json)

```sh
python3 replay_lp.py --rpc "$ETH_ARCHIVE_RPC"
python3 replay_lp.py --json
```
