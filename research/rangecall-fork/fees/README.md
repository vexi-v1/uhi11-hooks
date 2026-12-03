# Would historical Ethereum gas change the November 15 decision?

At the observed gas-weighted median priority fee in each relevant block, taking physical WETH saved the existing holder **2.488111 USDC** over collecting cash and buying on ordinary v4. Buying the right and exercising it saved **2.680443 USDC** against the matched ordinary pool. The covered writer finished **2.977433 USDC behind** the ordinary writer. The fills and participant gas came from the signed local fork. The Ethereum transactions provide fee observations. [Fork evidence](https://github.com/vexi-v1/uhi11-hooks/blob/00b2209755d17d492fb930fef889e0d306bb6a5a/research/rangecall-fork/example.json)

## Fees where each actor had to act

Each tip is the gas-weighted effective priority fee of included Ethereum transactions. Rates below are gwei. For each charge the USDC conversion uses the deployed pool's end-of-block WETH mark. The closing child had the same square-root price as its parent on a separate hash-pinned StateView read.

| Ethereum block (UTC) | Transactions | Base fee | P25 tip | P50 tip | P75 tip | USDC/WETH |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Opening, Nov 14 23:59:59](https://etherscan.io/block/26416669) | 114 | 0.372473514 | 0.050000000 | 0.141742103 | 0.379737812 | 1770.035495 |
| [Bid, Nov 15 01:59:11](https://etherscan.io/block/26417262) | 330 | 0.441831705 | 0.010000000 | 0.150000000 | 1.000000000 | 1736.263153 |
| [Exercise, Nov 15 23:59:11](https://etherscan.io/block/26423850) | 150 | 0.170223016 | 0.001871160 | 0.005000001 | 0.829776984 | 1834.265489 |
| [Next block, 23:59:23](https://etherscan.io/block/26423851) | 160 | 0.157680703 | 0.001871160 | 0.148791023 | 0.572149702 | 1834.265489 |

## Net advantage by participant

Positive values favor the RangeCall route. Amounts are USDC after execution gas. “Fixed 1” reproduces the published assumption of 1 gwei for every transaction and the closing conversion mark throughout. The base-only column is a zero-tip sensitivity. Each P column adds that percentile of observed tips to the corresponding block's base fee. The selected blocks and all leg assignments are in the [protocol](PROTOCOL.md).

| RangeCall route compared with ordinary alternative | Before gas | Fixed 1 | Base only | P25 | P50 | P75 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Existing holder takes delivery vs. cash plus ordinary spot | 2.440490 | 2.495465 | 2.446218 | 2.446321 | 2.488111 | 2.417267 |
| Buyer bids and exercises vs. matched ordinary spot | 3.089373 | 1.936187 | 2.759816 | 2.753577 | 2.680443 | 1.740171 |
| Buyer bids and exercises vs. historical ordinary spot | 3.250176 | 2.107245 | 2.922364 | 2.916145 | 2.843043 | 1.911230 |
| Writer vs. matched ordinary LP, both exit one block after close | −2.984426 | −2.931190 | −2.985945 | −2.988124 | −2.977433 | −2.945378 |
| Scripted external trader moves hooked vs. ordinary twin at bid and close | 0 | −0.025384 | −0.006679 | −0.006798 | −0.008108 | −0.028853 |

At P50 the holder's physical call used **0.158629 USDC** of gas. Cash-only at close followed by spot in the child used **0.206250 USDC**. At P75 physical used **0.905296 USDC**, versus **0.882074 USDC** for cash plus spot. The holder used 29,971 fewer units of gas on the physical route, but paid the higher modeled fee because a larger share was charged in the more expensive block.

At P50, the writer spent **0.270908 USDC** on deposit and redemption, the ordinary LP **0.277900 USDC**. Pricing both exits in the closing block instead leaves the covered LP **2.990869 USDC behind**. The curator paid **0.134556 USDC** to open the series. A first-use buyer who approves the hook at bid time versus the router at decision time incurs another **0.039479 USDC** of relative approval cost at P50. The example measured 55,906 gas for each buyer approval. Existing allowances are assumed in the table. The direct holder already approved the hook before bidding. Spot authorization, optional batching and additional first-use actions depend on the wallet.

The fork path uses open, bid and close prices from a day selected for physical exercise. The observed percentiles describe the transactions included in these four Ethereum blocks. They do not establish that the hypothetical orders could have entered those blocks, that other dates would be similar, or that either side would accept this premium. The output excludes out-of-band builder payments, blob fees, capital cost and any changes to hypothetical spot depth or price between legs.

## Reproduce

Run from the repository root with Python 3.9+ and the published fork example. The fetch option reads Ethereum RPC and validates full ordered block receipts, cumulative gas and all header totals. Recalculation from those receipts matched all **12** observed priority-fee percentiles from `eth_feeHistory`. The saved observations contain compact transaction hash, gas used and effective gas price tuples. Replaying offline yields identical figures. [Results](results.json) · [Compact Ethereum receipts](observations.json) · [Geth gas-weighted percentile implementation](https://github.com/ethereum/go-ethereum/blob/v1.15.11/eth/gasprice/feehistory.go#L124-L143)

```sh
python3 research/rangecall-fork/fees/fees.py
python3 research/rangecall-fork/fees/fees.py --fetch /tmp/uhi11-fee-observations.json
```

The default upstream is Tenderly's public mainnet gateway. To reproduce by live RPC, set UHI_ARCHIVE_RPC to an endpoint serving historical state, block receipts and reward percentiles for these heights.
