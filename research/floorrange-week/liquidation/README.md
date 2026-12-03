# What could the weekly underwriter actually sell its WETH for?

The November 5 term was the first of the eight fixed weekly terms to qualify for exercise. A modeled writer at the 26.5916% Dutch fee share received 0.421226607162727441 WETH of principal and 0.000056644062692582 WETH of fees under the lower fixed-depth fee estimate. We sold their sum, **0.421283251225420023 WETH**, on two private Ethereum forks. The best direct sale got **0.868448 USDC less** one block later, even though the reference v4 mark increased by 3.127504 USDC. [Frozen weekly terms](../PROTOCOL.md) · [Sale protocol](PROTOCOL.md) · [Ethereum exercise state](https://etherscan.io/block/26349662) · [Next state](https://etherscan.io/block/26349663)

| November 5 term, posted fee | Exercise block close | Next block close |
|---|---:|---:|
| Reference v4 value if the writer kept its WETH | 938.986851 USDC | 942.114355 USDC |
| Actual USDC received from SwapRouter02, v3 100 pips | 945.483388 | 944.614940 |
| Swap gas, seller already holding USDC | 111,211 | 126,614 |
| Swap gas at the historical effective rate, in USDC | 2.630631 | 2.549350 |
| Sale proceeds after swap gas | **942.852757** | **942.065590** |
| Wallet before sale | 0.421283251225420023 WETH + 0.076081 USDC | Same |
| Wallet after sale | 0 WETH + 945.559469 USDC | 0 WETH + 944.691021 USDC |
| Swap gas with zero initial USDC | 128,311 | 143,714 |

The initial 0.076081 USDC reproduces the wallet state after receiving 0.076080 USDC of modeled fees and one atom of returned escrow. A separate local sponsor bought the seed on v2. With the same raw signed sale on sibling states, a seller with zero USDC paid 17,100 extra gas on each branch. The historical source blocks supply pool state, base fee, gas-weighted median tip and WETH mark. The private sale transactions follow setup at those prices. These are counterfactual sale proceeds from modeled underwriting. Holding the WETH would avoid the sale and keep its subsequent price risk. [Signed receipts and all venue quotes](sales.json.gz) · [Underwriter asset allocation](../../../src/floorrange/FloorRangeHook.sol#L504-L524) · [Uniswap v3 router](https://github.com/Uniswap/swap-router-contracts/blob/main/contracts/V3SwapRouter.sol)

## Does the four-week November window survive a sale?

At the posted Dutch fee, the other two exercised terms delivered 0.497494963224960145 and 0.574605829998396725 WETH under the same lower fixed-depth fee assumption. The best gross direct quote selected v3 500 pips on their exercise blocks and v3 100 pips one block later. On November 12 the seller received 939.107325 or 940.272811 USDC respectively, paying 0.068699 or 0.117425 USDC worth of gas. On November 19 it received 934.132977 or 936.602991 USDC and paid 3.412831 or 4.394066 USDC worth of gas. No underlying was delivered in the fourth week. Its WETH fee stays marked in the comparison. All writer margins below retain weekly funding, settlement gas and lost Aave income. Each spot sale is an additional transaction. [Four-week calculation](report.py) · [Weekly LP comparisons](../README.md)

| Four-week mean writer margin, next block at 50% of eligible fees | Lower fee estimate | Upper fee estimate |
|---|---:|---:|
| Marginal liquidity, holding WETH at the reference mark | +0.157212 | +0.244639 |
| Best direct sale proceeds, before incremental swap gas | +0.944738 | +1.032210 |
| Sale proceeds after gas, existing USDC and standing allowance | **−0.820473** | **−0.733000** |
| First use, including one standing WETH approval | −1.053855 | −0.966383 |
| Sale gas with zero initial USDC, standing allowance | −1.036505 | −0.949032 |
| Added liquidity with fixed flow, existing USDC and standing allowance | −1.086616 | −1.009891 |

Units are USDC per week on the modeled 1,000-USDC LP position. At the actual Dutch share of **26.5916%**, the same next-block sale policy with marginal liquidity loses **1.893459–1.939980 USDC per week** after gas. At 50%, the most favorable marginal-fee case would need sale costs to fall to **58.48%** of those measured to break even. A different venue can offer different gas as well as a different quote. This test selects the best gross direct sale.

On the **exercise block** the most favorable gross margin at 50% was +0.204825 USDC per week. Charging only the intrinsic 21,000 gas per separate sale gives a four-week mean upper bound of **−0.083190 USDC per week**. Lower fee shares give the writer less WETH and USDC, and every tested pool's gross USDC output is nondecreasing with the WETH sold. The upper bound rules out all 0–50% shares for immediate liquidation under this policy.

**One block later**, the same lower gas bound and the next larger archived WETH amount exclude every marginal share through **31.1280%** and every fixed-depth share through **35.3469%**, even under the favorable fee estimate. The measured 50% share also loses money. Untested intermediate shares above the proven exclusions remain unresolved. This leaves the original study's WETH-holding valuation as a separate outcome for an underwriter willing to keep price exposure. [Prespecified comparisons](PROTOCOL.md) · [All quote sizes and signed transactions](sales.json.gz)

## Reproduce

The quote capture authenticates canonical block hashes, reference price, manager, factory and the four expected pairs. It compares one exact-input order at each v4 and v3 venue. The fork wraps precisely the required WETH from the new disposable seller's native ETH, grants a reusable WETH allowance and executes the best gross quote with that amount as its minimum USDC. Native ETH used by the seller for gas is separate. The sponsor receipt and test wrap are excluded from the writer's economic costs. The three exercise dates have eight distinct WETH amounts apiece across fee shares and fee bounds. The 48 sale sizes at the two states each have sibling receipts for the zero-USDC and funded-USDC seller.

```sh
study=research/floorrange-week/liquidation
python3 "$study/replay.py" --verify "$study/sales.json.gz"
python3 "$study/report.py" "$study/sales.json.gz"
python3 "$study/replay.py" --quotes /tmp/floor-week-quotes.json.gz
python3 "$study/replay.py" --mine /tmp/floor-week-quotes.json.gz --output /tmp/floor-week-sales.json.gz
```

Offline verification uses Python and Foundry `cast`. Fresh capture and execution also use `anvil` and a read-only archive, selected through `UHI_ARCHIVE_RPC`. The private nodes use chain 31337 and randomized accounts. A one-atom tighter minimum reverts in the two primary historic states. [QuoterV2](https://github.com/Uniswap/v3-periphery/blob/main/contracts/lens/QuoterV2.sol) · [Ethereum v4 deployments](https://developers.uniswap.org/docs/protocols/v4/deployments#ethereum-1)
