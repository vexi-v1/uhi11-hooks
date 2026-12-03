# What if nobody buys my right?

The Safe writer posted 0.999999999999999644 WETH. No buyer arrived by auction end. The Safe could close the series and recover its funds in one signed transaction using **247,391 gas**, compared with **331,130 gas** over two Safe transactions. It recovered **0.999999999999999643 WETH and zero USDC** in either case. An equally funded ordinary v4 LP withdrew exactly the same amounts using 167,653 gas. One wei was lost to mint and burn rounding in all three cases. The sole writer received zero premium and earned zero in-range fees on this path. [Signed receipts and wallet states](receipts.json.gz) · [Prepare an unsigned recovery from a current series](../../../tools/rangecall-holder/README.md) · [Break-even under each date’s observed gas prices](dated/README.md) · [Who pays to settle a sold right](sold/README.md)

| Action from the same unfilled parent | Owner signatures | Gas | Safe WETH received |
| --- | ---: | ---: | ---: |
| Close, then redeem in a second transaction | 2 | 209,105 + 122,025 | 0.999999999999999643 |
| Close and redeem in one Safe batch | 1 | 247,391 | 0.999999999999999643 |
| Withdraw the matched ordinary v4 position | 1 | 167,653 | 0.999999999999999643 |

A buyer-facing demo says little about an LP's cost of showing up when nobody bids. The new preparation command reads the current series, the Safe's shares and nonce, and the two currencies. It estimates token receipts and simulates the exact batch before the owner signs. In this run the pre-close simulation predicted both token amounts to the atom. Once the shares were redeemed it reported zero remaining shares. It also declined to prepare a recovery while the auction was open.

Closing is permissionless. In another branch an independent account closed the series first. The **same raw signed transaction**, hash `0x66cedc6ca486c3ba35677f0aaf424e62ec4819baf9a8c2d6fb6109b3ae8a11b1`, succeeded on the untouched branch and reverted on the already-closed branch. The failed transaction used 64,363 gas, and the Safe kept its shares, tokens and nonce. Reading the new block produced a one-call redeem plan and the owner successfully recovered the same WETH. Relayer gas on a failed attempt is a real cost on that branch. The ordinary comparison uses the unfilled parent, before the independent close.

The historical reference is the November 15 Ethereum pricing path and canonical v4 PoolManager, Safe 1.4.1 and WETH/USDC. The test creates a hooked pool and an equally deep ordinary pool on a private Anvil fork at block 26,423,850. A single Safe funds one matched lot in each pool. Both follow the original bid-time price. From auction end onward the test holds prices fixed and branches from the same parent to compare recovery choices. A genuinely unfilled listing could move into the range and have different principal, fees and gas. The Safe funded both 1-WETH lots separately. The Safe approval for the covered lot happened at nonce zero and used 17,100 more gas than the subsequent ordinary approval. Entry approvals and Safe creation are shown separately from the withdrawal and listing economics. [Fixed comparison](PROTOCOL.md)

Verify offline with Python and Foundry, or mine a new private sample. The second command requires an Ethereum archive endpoint and initialized submodules. Set `UHI_ARCHIVE_RPC` to override the public default. The runner uses disposable local signers; the resulting transaction hashes can differ across runs.

```sh
p=research/rangecall-fork/unsold
python3 "$p/replay.py" --verify "$p/receipts.json.gz"
forge build --quiet
python3 "$p/replay.py" --mine /tmp/new-unsold-receipts.json.gz
python3 "$p/replay.py" --verify /tmp/new-unsold-receipts.json.gz
```
