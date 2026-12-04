# What happened to the 150 paid Stryke calls?

All **150 calls** minted on July 1, 2024 in the preselected Arbitrum WETH/USDC market reached a post-expiry settlement. **Zero were exercised and zero split.** The same contract emitted 806 exercise events for other options during the observation window. The cohort paid 0.369745695061607794 WETH in purchase premia and a further 0.125713536320946575 WETH in protocol fees to access 237.071946598748617313 WETH of collateral. Gross realized USDC exercise payments for this cohort totaled zero. [Selection rules](../lifecycle-protocol.md) · [Daily purchases](../README.md) · [Lifecycle results](results.json)

| Cohort observation | Result |
| --- | ---: |
| Paid original call NFTs | 150 |
| Holder- or delegate-authorized exercise events, including zero-profit exercises | 0 |
| Split events / descendants | 0 / 0 |
| Distinct original NFTs settled / settlement transactions | 150 / 150 |
| Remaining positive option liquidity legs at cutoff | 0 of 491 |
| Additional NFT transfers inside the original mint transactions | 131 |
| NFT transfers in later transactions / distinct final owner addresses | 0 / 10 |

The options expired from July 1 at 14:14:51 UTC to July 8 at 13:11:47 UTC. We followed every NFT through July 15 at 13:11:47 UTC, seven days after the latest expiry. The market's NFT can remain in the owner's wallet after its option liquidity is exhausted. A settlement event identifies the owner but allows the approved settler to restore liquidity in parts. We therefore read `ownerOf` for every tracked NFT and `opTickMap` for all 491 option legs at the terminal block hash. Every ID reconciled and every remaining liquidity balance was zero. The 131 additional NFT transfers occurred inside the original purchases. Ten final addresses cannot establish ten independent buyers. [Market implementation](https://github.com/stryke-xyz/clamm/blob/5c270f88cfc94e8ab126eaba80464053921873cc/src/DopexV2OptionMarketV2.sol#L385-L487) · [Settlement and splitting](https://github.com/stryke-xyz/clamm/blob/5c270f88cfc94e8ab126eaba80464053921873cc/src/DopexV2OptionMarketV2.sol#L487-L695)

## NFT 17158

The preselected buyer paid **0.003625659626501967 WETH** in premium and **0.001232724273010668 WETH** in fees. The right expired on July 2 at 00:27:15 UTC. At 00:28:01 UTC, 46 seconds later, an address enabled in the market's settler registry called the market directly. The original NFT holder received **0 WETH and 0 USDC** in this settlement. The exercised-payoff sample specified in the protocol has no qualifying transaction. [Purchase receipt](https://arbiscan.io/tx/0x79da90779ee273ea54fc26efc569258d584772f3dd490398cf5093aa5a6ef00a) · [Settlement receipt](https://arbiscan.io/tx/0x38b282508ac0566d9f0eefb1f86023042e28d1e195c18b0fa45981a493d25a2b)

| Settlement transfer | WETH |
| --- | ---: |
| Market to the Stryke position manager | 1.810845229924418185 |
| Position manager to the two underlying pools | 1.810845229924418147 |
| Net WETH retained by the position manager in this transaction | 0.000000000000000038 |

The five pool mints and five handler liquidity-return events match the same position keys, pools, handlers, and tick ranges used in the purchase. Each option leg went from its original outstanding liquidity to zero in the settlement block. Each handler reported restoring one liquidity unit less than the corresponding original option leg. The token transfers above use WETH wei, a separate unit. [Five-leg reconciliation](results.json) · [Handler accounting](https://github.com/stryke-xyz/clamm/blob/5c270f88cfc94e8ab126eaba80464053921873cc/src/handlers/UniswapV3SingleTickLiquidityHandlerV2.sol#L765-L839)

**Implication for RangeCall.** This cohort establishes that counterparties paid for concentrated-liquidity optionality. Its outcomes give no example of a buyer paying to source physical WETH later. A Stryke call's exercise swaps WETH to USDC, restores the LP positions, and sends surplus USDC to the exercising caller, which can be an authorized delegate. RangeCall's finalist transaction delivers the remaining WETH inventory against a net strike to fill a procurement order. Whether buyers will pay the offered premium for that delivery, and how they value protection on paths ending without exercise, remain open. [Stryke exercise and recipient selection](https://github.com/stryke-xyz/clamm/blob/5c270f88cfc94e8ab126eaba80464053921873cc/src/DopexV2OptionMarketV2.sol#L385-L481) · [RangeCall transaction](../../rangecall-fork/SAFE.md)

## Reproduce

The compressed JSON contains all 8,583 market logs for exercise, settlement, split and NFT transfer in the fixed interval, contract-state responses, settlement block headers, and the complete selected settlement receipt. Offline verification requires Python 3 and Foundry's `cast`. The second pair of commands rebuilds the full history from the archive; set `UHI_ARBITRUM_RPC` to an Arbitrum One archive RPC supporting EIP-1898 when needed.

```sh
python3 research/stryke-premium/lifecycle/verify.py > /tmp/stryke-lifecycle-verified.json
cmp research/stryke-premium/lifecycle/results.json /tmp/stryke-lifecycle-verified.json
python3 research/stryke-premium/lifecycle/collect.py /tmp/stryke-lifecycle.json.gz
python3 research/stryke-premium/lifecycle/verify.py /tmp/stryke-lifecycle.json.gz
```
