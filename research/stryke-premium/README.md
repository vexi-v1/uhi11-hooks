# Did someone pay an upfront premium to use existing concentrated liquidity?

On July 1, 2024 at 00:27:15 UTC, an Arbitrum wallet paid **0.003625659626501967 WETH** of upfront premium and **0.001232724273010668 WETH** of protocol fees for a 24-hour Stryke call. Its collateral drew **1.810845229924418185 WETH** from five existing liquidity positions. The caller received option NFT **17158**, and five matching position keys received liquidity bought with the premium. The transaction succeeded. [Selected purchase and receipt](https://arbiscan.io/tx/0x79da90779ee273ea54fc26efc569258d584772f3dd490398cf5093aa5a6ef00a) · [Stryke's deployment record](https://github.com/stryke-xyz/clamm/blob/5c270f88cfc94e8ab126eaba80464053921873cc/broadcast/DeployOptionMarketV2.s.sol/42161/run-1707840449.json) · [Real deployment transaction](https://arbiscan.io/tx/0x58fd7f75e868f7b277a7c537be8664e304b8dbb24b07f12bd669210c027e3ad9)

## What the complete day contains

The observation window and market were selected before retrieving any event. One Arbitrum One DopexV2OptionMarketV2 in the official deployment directory used WETH and native USDC. The check includes every LogMintOption emitted by that address on July 1, 00:00–24:00 UTC, blocks 227457166 through 227802137 inclusive. The verification rule selected the first positive-premium **call**, with no change of date or venue. [Selection protocol](PROTOCOL.md) · [Daily observations](observations.json)

| Option | Mints | Distinct transactions | Immediate mint recipients | Positive premia | Total contractual premium | Total underlying collateral taken |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Calls | 150 | 52 | 3 | 150 | 0.369745695061607794 WETH | 237.071946598748617313 WETH |
| Puts | 95 | 49 | 3 | 95 | 286.720061 USDC | 186,264.794163 USDC |

There were 245 mints in 101 transactions across three immediate recipients. A router can receive several NFTs and transfer them to end holders. A wallet can send several transactions. Only the selected first call's transfers and position use have been individually reconciled. The sample does not count distinct beneficial buyers or writers. [Daily summary and selected keys](results.json)

## Who paid and what happened to the LP positions?

1. The transaction signer sent 0.005199051684838068 WETH to the router and received 0.000340667785325433 WETH back. The wallet's **net WETH debit was 0.004858383899512635**, before native gas. The router paid the market its premium and paid a separate transfer to the market's configured fee recipient. The market minted one NFT to the router, which transferred it to the signer. The signer still held it at the end of the block. This receipt contains one market open, no market exercise, and no option NFT burn. [Raw transaction receipt](receipt.json)
2. The Uniswap and Pancake liquidity handlers first withdrew assets from five concentrated positions across two pools. Five position use events matched the pool burns, receipts into the position manager, and onward WETH transfers to the market. All five keys already had sufficient available liquidity in the **previous block**. Each had one more raw liquidity unit than this purchase drew. The preceding two transactions in the purchase block emitted no events from either handler. Both the signer and router had zero direct LP-share balances on all five keys in the parent block. Beneficial owners behind custodians and other addresses remain unknown. [Parent state and ownership](positions.json) · [Liquidity handler implementation](https://github.com/stryke-xyz/clamm/blob/5c270f88cfc94e8ab126eaba80464053921873cc/src/handlers/UniswapV3SingleTickLiquidityHandlerV2.sol#L697-L762) · [Pancake handler deployment](https://github.com/stryke-xyz/clamm/blob/5c270f88cfc94e8ab126eaba80464053921873cc/broadcast/DeployPancakeV3SingleTickLiquidityHandlerV2.s.sol/42161/run-1707842317.json)
3. After the router's premium transfer, the position manager paid WETH back into the pools and five positive donation events matched the same five position keys. Together the five pool mint events used **0.003625659626501897 WETH**, 70 wei less than the premium paid. These five new liquidity additions returned premium to existing LP positions after the collateral had been drawn. There was no preceding liquidity mint in this transaction. The premium mechanism itself adds liquidity, so choosing an example with no LP mint would exclude properly evidenced premium distributions. [Stryke option purchase and donation](https://github.com/stryke-xyz/clamm/blob/5c270f88cfc94e8ab126eaba80464053921873cc/src/DopexV2OptionMarketV2.sol#L275-L367)
4. The observed purchase establishes an onchain precedent for a WETH buyer paying upfront to use LP-backed option liquidity. Stryke withdraws the relevant liquidity from the pools on sale. RangeCall leaves the enrolled range trading and physical delivery depends on its remaining inventory. The Stryke payment gives neither a clearing price nor buyer or seller commitments for RangeCall.

## Reproduce

Run from this directory with Python 3.9+ and Foundry's `cast`. `probe.py` reads the default public Tenderly Arbitrum endpoint, or an archive-capable Arbitrum One RPC specified with `UHI_ARBITRUM_RPC`. It checks the creator transaction, finds both UTC boundaries, enumerates a single-address/single-topic log filter in 10,000-block pages and retrieves the selected receipt. `position_state.py` reads the pinned parent state, intervening transactions and end-of-block owner. `verify.py` reconciles the saved observations and selected receipt offline.

```sh
python3 verify.py
python3 probe.py
python3 position_state.py > /tmp/stryke-position-check.json
python3 verify.py > /tmp/stryke-call-check.json
```
