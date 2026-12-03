# Could one premium improve both wallets?

**Yes on this selected November 15 fork, at a different premium.** The finalist's actual **3.760085 USDC** premium left the covered writer behind an ordinary LP. Even its opening auction ask of 14.450284 was below the writer's break-even. A new local series using the unchanged production contract and a 134 bp reserve actually sold for **24.484533 USDC** at the same 01:59:11 UTC offset. The Safe bought 0.75 WETH and the writer redeemed. Against both executable ordinary-pool orderings, each party did better after its own gas. The new terms were derived after observing this path. [Original signed branches](original.json) · [Repriced signed branches](repriced.json)

## From before the bid

We retained 20 bps in the demo. On the surrounding 27 dates, a fixed 134 bp reserve left a
scheduled 0.75 WETH buyer 22.958104 USDC behind late spot on average, before gas, in a
historical marginal-price comparison. [Outcomes away from the fitting date](../../rangecall-reserve/README.md).

The disposable Safe started each decision with 2,000 USDC before any premium and ended with exactly 0.75 WETH. On the option route it spent **1,352.240743 USDC** at exercise (1,234.839488 gross strike − 4.408968 cash + 121.810223 spot top-up), in addition to the premium. On the no-bid route it kept its whole 2,000 USDC until close, never held an option and bought the 0.75 WETH directly through Universal Router. Both no-bid orders share one pre-close parent. Its first transaction occurs at the physical decision second and the other party executes in the child. The two strategies share the canonical fork and pre-bid local parent within each run. Splitting before the bid produces different branch histories at close.

| Executed no-bid order | Safe spot debit | Ordinary LP withdrawal, WETH + USDC | Seller minimum / buyer maximum, zero gas | Same interval at 1 gwei | Same interval at historical P50 |
| --- | ---: | --- | ---: | ---: | ---: |
| Safe buys, then LP withdraws | 1,378.679790 | 0.615452978 + 701.477385 | 23.808164–26.439047 | 23.708336–25.142889 | 23.786892–25.983054 |
| LP withdraws, then Safe buys | 1,378.909458 | 0.683634796 + 576.142859 | 23.537194–26.668715 | 23.437366–25.372498 | 23.558774–26.257797 |

The buyer ceiling is its no-bid debit minus its option-route close debit. The seller floor is its ordinary withdrawal value minus its covered redemption after removing the premium. Both use the same predecision mark, 1,834.265489 USDC/WETH. The option writer receives 0 WETH and 1,810.333464 USDC at the original premium, or **1,831.057912 USDC** in the new series. The writer’s wallet stays unchanged at the Safe decision; its signed redemption delivers the entitlement one block later.

A separate ordinary LP supplies the twin used for the option buyer's 0.066365204 WETH top-up. After that fill this LP withdrew 0.677601596 WETH and 587.216516 USDC, **0.007166 USDC more** at the common mark than withdrawing beforehand. These proceeds belong to the independent LP. In the no-bid control its mirror position stands in for the option writer's ordinary alternative. In an additional executed option branch the external LP first removed its whole lot, leaving only the common background. The top-up price increased by **0.001793 USDC**. Future depth, fees and fill prices can change.

## Which auction could reach the interval?

The three initial comparisons (zero gas, 1 gwei, and historical P50) overlap across both orderings at **23.808164–25.142889 USDC**. At 20 bps, the Dutch ask fell from 14.450284 to 3.615582 in the final legal second; the reserve was 3.612571. At 134 bps, the cap sets the opening ask to 44.798288, the reserve is 24.204224 and the last legal second asks 24.209945. This curve meets the common price interval for its final 164 seconds. Ethereum produced 14 blocks in that window. The private fork executed one bid at the same 3,551-second auction offset as the 01:59:11 UTC historical block. [Block timestamps and one-atom controls](SLOTS.md). The script chose the allowed integer reserve giving the closest price to the interval midpoint at that same bid second. The new Safe capped its bid at exactly 24.484533. [Selection rule](PROTOCOL.md)

| Gains at 24.484533 USDC versus no bid | Buyer, 1 gwei | Writer, 1 gwei | Buyer, historical P50 | Writer, historical P50 |
| --- | ---: | ---: | ---: | ---: |
| Buyer first | +0.6583 | +0.7762 | +1.4985 | +0.6976 |
| Writer first | +0.8879 | +1.0472 | +1.7732 | +0.9258 |

These numbers assume existing approvals. A newly funded Safe's two spot-only approvals used 138,502 gas in the repriced run, versus 165,674 for spot plus hook approval. Including these at 1 gwei still leaves the buyer ahead **0.6085 / 0.8381 USDC**, respectively; each writer's initial WETH approval used equal gas. Safe creation and funding are shared costs. Buyer gas includes the bid and exercise/top-up versus its direct ordinary swap; writer gas includes deposit and redemption versus ordinary deposit and withdrawal. The fee study prices open, bid, close and child separately. Curator, market-making, carrying capital, outside liquidity provision, setup labor and inclusion risk are outside this two-party comparison. A willing local buyer on a selected physical-exercise date supplies no evidence of external demand or sustainable returns across terms. [Historical fees and percentiles](../fees/README.md)

## Reproduce

The first command verifies all 18 signed transaction envelopes in each sample, including all 13 gas-cost labels. It compares each signed gas limit and gas price with the recorded limit, mined gas use and effective gas price. It also reconstructs all seven Safe EIP-712 authorizations from the outer calldata and branch nonce, recovers the owner in an isolated EVM, and checks the matching Safe success event. The verifier uses the recorded token transfers, paired block order and paid premium. It requires no archive RPC. Repeat with `repriced.json` for the new terms. To repeat the fork experiment, build the pinned artifacts and run each terms setting. Each replay uses a new local signer and chain 31337. Gas may vary slightly with signatures and addresses; both recovered USDC/WETH amounts remain directly checkable.

```sh
python3 research/rangecall-fork/joint/assess.py research/rangecall-fork/joint/original.json --verify
forge build
python3 research/rangecall-fork/joint/replay.py --terms original > /tmp/joint-original.json
python3 research/rangecall-fork/joint/replay.py --terms repriced > /tmp/joint-repriced.json
```
