# Would an existing LP have kept enough liquidity for seven days?

At the eight weekly openings, no ordinary LP used the fixed ±840 ticks from the historical protection study. Each opening did have at least one ordinary position with 1,000 USDC of principal in its own eligible range. At each opening we selected the largest eligible position without using later data. **All eight selected positions kept the required liquidity through the 01:33 funding block. Five kept it through expiry.** Looking back across all eligible positions, six weeks had at least one that kept enough liquidity throughout. [Selection rule](PROTOCOL.md) · [Full observations](results.json)

| Week starting UTC | Selected ticks | Opening principal (USDC) | Required writer escrow on a 1,000-USDC lot | Eligible positions at opening / retained through expiry | Selected lot retained? |
| --- | --- | ---: | ---: | ---: | --- |
| Oct 8 | 196950–198970 | 5,134.35 | 919.96 | 2 / 2 | Yes |
| Oct 15 | 196950–198970 | 4,952.87 | 953.67 | 1 / 1 | Yes |
| Oct 22 | 196950–198970 | 5,026.39 | 939.72 | 1 / 1 | Yes |
| Oct 29 | 196950–198970 | 4,856.33 | 972.63 | 1 / 0 | [Withdrawn](https://etherscan.io/tx/0xf0cbc6f6dc78eb48226450d699246c17f5479fa786c660321f7ad4d57777b841) |
| Nov 5 | 197980–200380 | 8,721.13 | 890.15 | 2 / 1 | [Withdrawn](https://etherscan.io/tx/0xc97550a7e12b009772b15f5fec50e1863b0bf216f03477c3d91f4c81074e0217) |
| Nov 12 | 197720–201270 | 8,717.05 | 904.39 | 3 / 1 | Yes |
| Nov 19 | 200500–202520 | 3,142.90 | 926.32 | 1 / 0 | [Withdrawn](https://etherscan.io/tx/0x8b8d9d873c8889ef1179729205c1e017d1f48d0329c9d55e0c40e06b89ac58bb) |
| Nov 26 | 200750–202770 | 2,833.76 | 938.79 | 1 / 1 | Yes |

The same October position qualified four times. In total eight distinct core positions met the size test across the eight dates. Each position was counted by owner, ticks and salt. On October 29 and November 19, every candidate withdrew enough liquidity to fall below the lot. On November 5 a smaller candidate stayed but the one selected at the opening withdrew. Each of those three selected positions went to zero. The dates above are term openings; the linked withdrawals occurred during the term. Historical swaps and withdrawals came from the ordinary pool. The hypothetical LP would have to move both tokens to a separate hooked pool, find a funded writer and accept the term's withdrawal restrictions. Its native ticks give a different floor, fee stream and exercise date from the [fixed-range weekly calculation](../README.md).

## Reproduce

Use Python 3, Foundry's `cast` and an Ethereum archive endpoint. The same command works against a populated cache with an unreachable RPC. It reconstructs all 3,240 liquidity modifications through the final expiry from pool initialization, checks 76 distinct position balances against hash-pinned StateView reads and decodes the five distinct shortfall logs from successful transaction receipts. Liquidity retention follows every event, including multiple changes within one block.

```sh
p=research/floorrange-week/standing
python3 "$p/replay.py" --cache /tmp/uhi-week-standing > /tmp/uhi-week-standing.json
cmp /tmp/uhi-week-standing.json "$p/results.json"
```
