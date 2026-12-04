# Was an ordinary position already funding either rescue range?

**Neither original tick pair had any deposited liquidity in the historical ordinary pool.** On September 23, both boundaries had zero gross liquidity. On September 27 the lower boundary had liquidity belonging to other ranges and the upper boundary had zero. The same readings held at the opening, bid and cap block. An ordinary position with these exact two endpoints therefore had zero available liquidity to move into either modeled one-WETH offer. [Block hashes, raw StateView returns and position counts](observations.json)

| UTC day | Original lower / upper tick | Opening / bid / cap block | Gross liquidity at lower / upper on each block | Modeled writer liquidity |
|---|---:|---|---:|---:|
| Sep 23 | 196420 / 196910 | 26,036,463 / 26,037,056 / 26,040,051 | 0 / 0 | 2,190,443,555,907,348 |
| Sep 27 | 196640 / 197130 | 26,065,069 / 26,065,663 / 26,067,459 | 1,102,004,122,720 / 0 | 2,166,481,905,532,720 |

A v4 position contributes its liquidity to the gross liquidity of *both* boundary ticks. The smaller of the two gross readings is an upper bound on all liquidity pairing them. We checked the official Ethereum StateView using canonical block hashes. Separately, the published ordinary-pool history starts with a zero PoolManager slot before initialization at block 21,695,956. Its 3,240 position modifications and 1,058 distinct core keys through block 26,545,881 contain no position with either exact pair. The replay compares all twelve boundary readings to the event-derived gross and net liquidity. It also checks the cap's precise position in the log sequence, independent of later events in its block. [StateView implementation](https://github.com/Uniswap/v4-periphery/blob/c6e4754dab11bd38c6f08ac51c3c868569e93d64/src/lens/StateView.sol#L42-L48) · [Uniswap v4 tick accounting](https://github.com/Uniswap/v4-core/blob/59d3ecf53afa9264a16bba0e38f4c5d2231f80bc/src/libraries/Pool.sol#L513-L541) · [Original history and digest](../../../rangecall-existing-ranges/results.json)

An LP could separately fund a new position, retick an old position, or commit other assets. At each bid two other positive core positions were already entirely in WETH. The larger held 0.148103030756180006 WETH, and neither used the required pair. This count excludes mixed-asset positions and capital outside the ordinary pool. A separate hook-bearing PoolKey must attract its own liquidity and swap flow. The funding comparison cannot tell us whether the same cap would have fired after the additional deposit. [Five cap events and other markets](../../cap-marks/README.md)

## If the original cap payment did not arrive

Hold the morning premium and the public evening markets fixed. On both dates the original last-minute signal and fill WETH marks were below strike, so a still-active right would lapse under the registered exercise rule. The buyer having already paid the premium would have to source all 0.75 WETH at ordinary spot. The two ordinary spot controls and the 2,000-USDC lifetime limit are unchanged. Each missing-claim shortfall is the actual auction payment plus the cheapest closing spot ask less 2,000 USDC. Gas is separate. [Original auction, signal and fill records](../../market.json.gz) · [Five-venue purchases and auction payments](../../results.json.gz)

| UTC day | Ordinary late purchase (USDC) | Premium, 10 / 20 bp | Buyer shortfall without a claim, 10 / 20 bp |
|---|---:|---:|---:|
| Sep 23 | 2,013.725813 | 2.924936 / 5.849870 | 16.650749 / 19.575683 |
| Sep 27 | 2,015.673997 | 2.861293 / 5.722584 | 18.535290 / 21.396581 |

This conditional funding sensitivity was computed after the two cash-rescue dates were known. It leaves the other 26 dates outside its scope. A funded cash claim can meet the observed shortfall, as the private September 23 receipt demonstrates. Neither the historical inventory nor those receipts establish that a writer would supply the original lot, or that the ordinary order would reach the separate pool. [Signed conditional purchase](../README.md)

## Reproduce

The first command uses only Python and the checked-in evidence. It validates the twelve raw StateView readings, the before/after initialization values, the published history fingerprint, selected dates, evening strike test and both cash shortfalls. Recomputing the complete position history requires an archive or the original cached RPC pages. Tenderly served the pinned state reads. The public Alchemy endpoint independently returned the same bytes for all twelve calls. PublicNode reported pruned state for this interval. The public history digest and direct boundary checks give two ways to inspect the result.

```sh
p=research/v4-september/budget-cap/supply
python3 -B "$p/check.py"
python3 -B "$p/check.py" --check-state https://eth-mainnet.g.alchemy.com/public
python3 -B "$p/check.py" --capture /tmp/uhi-supply-latest.json \
  --cache /tmp/uhi-supply-state --history-cache /tmp/uhi-position-history
```

The refresh uses Foundry's `cast` for hashing and reads public Ethereum state. No signing key or transaction is required.
