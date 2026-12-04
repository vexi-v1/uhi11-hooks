# Did a buyer purchase a right and later use it to acquire actual ETH?

Use the eleven contracts labeled **oETHc Call** in the Mainnet section of Opyn's published
v1 address directory, pinned at c75649ee8c8571581a05f92f6f4e87f1785c9ef0. These are the
physical ETH calls, payable in USDC, expiring May 2020 through January 1, 2021. The scope
is the listed Ethereum series only. Verify the settlement assets onchain. Enumerate Exercise
and option-token Transfer logs from a block preceding the first series deployment until a
block after the last expiration. Preserve zero-exercise series. Use official Uniswap v1 and v2
factory lookups for each series, with WETH as v2 counterasset. [Directory](https://github.com/opynfinance/Opyn-GitBooks-Docs/blob/c75649ee8c8571581a05f92f6f4e87f1785c9ef0/abis-smart-contract-addresses.md)
· [Documented purchase and exercise](https://github.com/opynfinance/Opyn-GitBooks-Docs/blob/c75649ee8c8571581a05f92f6f4e87f1785c9ef0/faq.md)
· [Market event ABI](https://github.com/opynfinance/Convexity-Subgraph/blob/436f7436a53ba755f8635689a00afbfed52f140c/abis/OptionsContract.json).

Count each successful exercise transaction once, alongside its individual writer-vault events.
For the primary example, take the first positive USDC-for-ETH exercise in block/log order
with evidence that the same wallet previously received at least the exercised quantity of
this series in paid ordinary Uniswap purchases. Require positive payment and option transfer
in the purchase receipt; trace the token balance through the option burn. Give priority to the
earliest qualifying exercise, not the cheapest or most profitable. Where mixed or subsequently
transferred option holdings make exact cost attribution impossible, disclose that or bound the
amount. Distinguish native ETH delivery from WETH. Check the actual USDC transfers, option
burn, ETH payment to the exerciser, and any immediately onward ETH movement where observable.
If no paid exercise can be identified, report that limit. Price speculation, arbitrage,
insurance and procurement can produce similar transfers. Observed exercise demonstrates
delivery and past expenditure; it does not identify why that ETH was needed or establish a
bid for the inventory-dependent RangeCall terms.
