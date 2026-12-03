# What BackStop had already demonstrated

UHI9 Uniswap Prize recipient **BackStop** demonstrated deposits into a shared insurance reserve and funded that reserve from swaps. In the Sepolia range checked here, eight deposits by two addresses transferred mock tokens into the hook. Each of the 182 premium accrual events had a corresponding token transfer from the official v4 PoolManager. Three underwriter withdrawals paid mock tokens back to the participant. No `ILClaimPaid` event occurred at these addresses in this block range. BackStop's source implements a removal-time payout based on an LP's entry and exit prices. [Organizer's recipient entry](https://github.com/AtriumAcademy/UHI-Hook-Data/blob/9c2faeb267778f07de8430ea0ca98b29134df630/hook_directory.md#L2887-L2916) · [BackStop's payout implementation](https://github.com/youssef-jeddi/backStop/blob/77c0120047a08790def43d31ec8c6c9da56b62cb/contracts/src/BackstopHook.sol#L566-L620)

| Address from the team's files | Deposits | Funded premium events | Withdrawals | IL claim events |
| --- | ---: | ---: | ---: | ---: |
| May broadcast, `0x5361…4dc4` | 2 | 9 | 0 | 0 |
| June README address, `0xec05…05c4` | 0 | 9 | 0 | 0 |
| Latest June broadcast, `0x842d…85c4` | 6 | 164 | 3 | 0 |

The four dated Foundry files include an earlier planned hook address with no recorded deployment transaction and no runtime code at the cutoff. The latest manifest aliases the last dated run. The README points to a different, also deployed, June hook. All three mined pool initializations identify the expected hook, official PoolManager and token pair. [Team's Sepolia addresses](https://github.com/youssef-jeddi/backStop/blob/77c0120047a08790def43d31ec8c6c9da56b62cb/README.md#-live-on-sepolia) · [Published Foundry runs](https://github.com/youssef-jeddi/backStop/tree/77c0120047a08790def43d31ec8c6c9da56b62cb/contracts/broadcast/DeployBackstop.s.sol/11155111)

On the latest deployment one address transferred 500 mock USDC and received 500 underwriter shares. It later burned 500 shares and received 520.000000622639941637 mock USDC. The mock USDC has 18 decimals. The same deployment recorded 0.000329251041754780 mock USDC and 0.000360418705891714 mock WETH in funded swap premia. The team used mock tokens and yield vaults. Those testnet receipts establish the mechanism's execution. Production capital, demand and sustainable returns would require separate evidence. [500-share deposit](https://sepolia.etherscan.io/tx/0xc84eee1e47ed5fc401fb62f8fc50893ac9bd647ca719f114dde5088745b2910c) · [500-share withdrawal](https://sepolia.etherscan.io/tx/0x709bec9e16e11c2e17da968794f02ce6c296f20f7285c9602ffedf8228e67790) · [Funded swap premium](https://sepolia.etherscan.io/tx/0xfdd2b8eaa75f49805b8ea9e25d2bb6db1ca9e6b7a4f5c9e3ce0c9ded2c1400c1)

**What FloorRange adds.** An LP gives up a term-specific share of its earned fees. One counterparty accepts that fee share in an auction and posts the maximum quote collateral for that term. On exercise the LP sells its actual remaining base into the escrow. The evidence for that difference is the WETH transferred to the underwriter and the quote paid to the LP, reconciled against the same range traded through an ordinary v4 pool. Fee-funded protection itself already had a working precedent. [FloorRange's signed settlement and ordinary LP controls](../floorrange-standing-bid/local/README.md) · [Eight terms at original LP ticks](../floorrange-week/standing/economics/late/README.md)

## Reproduce

The witness covers Sepolia blocks 10,873,364 through 12,263,933 in 31 contiguous requests. PublicNode returned the hook logs. Tenderly returned the transaction receipts independently and agreed on the finalized cutoff's block hash. Across the three deployments, receipts include 196 hook events, of which three are vault sweeps. The scan includes the undeployed candidate address. It does not cover other contracts or dates after the cutoff. [Frozen scope](PROTOCOL.md) · [Compressed observations](observations.json.gz) · [Finalized cutoff](https://sepolia.etherscan.io/block/12263933)

From the repository root, verify the included receipt data with Python 3.10+ and Foundry's cast. The second invocation reads both Sepolia endpoints and the team's source manifests; compare its decoded results to the offline run. Both commands are read-only.

```sh
p=research/floorrange-backstop
python3 "$p/study.py" > /tmp/backstop-observed.json
python3 "$p/study.py" --capture /tmp/backstop-repeated.json.gz > /tmp/backstop-repeated.json
cmp /tmp/backstop-observed.json /tmp/backstop-repeated.json
```
