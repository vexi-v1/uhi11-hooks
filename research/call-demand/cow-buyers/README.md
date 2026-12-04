# Did an identifiable CoW buyer have the premium before needing WETH?

**One CoW order in the two fixed windows delivered 0.70–0.80 WETH against native USDC. Its owner actually paid 1,400 USDC and received 0.765171137863897650 WETH. At the RangeCall bid the same wallet held zero USDC and zero WETH.** It held 0.093905011123129752 native ETH, worth about 163.04 USDC at the contemporaneous v4 pool mark. Conversion could have funded a premium. The order provides evidence for the purchase size and later USDC inflows. Demand for a 01:59 insurance purchase or a 23:59 delivery remains unobserved. [Ethereum settlement](https://etherscan.io/tx/0xbabef634fab6d7daacef674b4c616d905545b07dd5b28abecfcffd377a19e3b9) · [Original signed order](https://api.cow.fi/mainnet/api/v1/orders/0xf475b9d43b058818e8e672868361b8f419379386ba444bc34de0e8c5b7bf1d3e2fcbd7ae7f2e84e7b69618d069625c957309daa16af998d3)

## Denominator

On the official Ethereum GPv2Settlement contract, count every Trade event strictly after the 01:59:11 bid block and up to the 23:59:11 close block, inclusive. Screen the amount the order bought, including both ends of the size band. The distinct order count uses the 56-byte UID, which includes owner and validity. One order can have several fills. This sample covers one settlement venue. [Selection fixed before reading logs](PROTOCOL.md) · [Canonical contract deployment](https://github.com/cowprotocol/contracts/blob/53cc6b74d455d09d73dd8ae57e06d2a557d8000b/deployments/mainnet/GPv2Settlement.json)

| Date, 2026 UTC | All Trade events / distinct orders | USDC sold for WETH, fills / distinct orders | 0.70–0.80 WETH fills / orders / owners | Exactly 0.75 WETH | Confirmed same-wallet purchasers |
| --- | ---: | ---: | ---: | ---: | ---: |
| Nov 6 | 5,402 / 4,872 | 90 / 87 | 0 / 0 / 0 | 0 | 0 |
| Nov 15 | 6,569 / 6,156 | 210 / 112 | 1 / 1 / 1 | 0 | 1 |

Across the two windows, the one confirmed owner was below the 3.760085 USDC premium in wallet USDC. Zero owners were in the 3.760085–10 band, above 10 but below their eventual bill, or already able to pay their bill from that USDC balance. The two amounts represent the existing finalist premium and its bidding ceiling. Zero observed direct buyers in a band is a sample count; it cannot measure latent demand. The matched purchase had no swap in the canonical v3/500 pool screened in the separate spot study. [Both event digests, counts and balances](results.json) · [Earlier ordinary spot screen](../ordinary-buyers/PROTOCOL.md)

## Who paid, how much, and when?

The solver submitted a wrapper transaction. Its embedded `settle` call contained one signed **sell-kind, fill-or-kill limit order** for 1,400 USDC, with a minimum receipt of 0.757276858299182323 WETH. The EIP-712 digest, signature, recovered owner and receiver match the CoW API and the onchain order UID. The settlement flags select ERC-20 wallet balances for both legs. The receipt shows exactly one native USDC transfer from owner to settlement and one WETH transfer from settlement to the same owner. Their gross ratio was 1,829.656048 USDC/WETH. Solver trades and clearing-price differences are separate. [Event and settlement accounting](https://github.com/cowprotocol/contracts/blob/53cc6b74d455d09d73dd8ae57e06d2a557d8000b/src/contracts/GPv2Settlement.sol) · [Signed data and transfer indices](results.json)

The signed fee and Trade fee fields were zero. Separately, the order book reports an executed fee of 0.304056 USDC and a settlement gas-cost estimate. The owner's **total** USDC debit was exactly 1,400. The solver's gas and the reported fee are not added to that debit. The received WETH exceeded the signed minimum by 0.007894279564715327 WETH. That difference is measured against this order's limit; it does not identify total solver surplus.

| November 15 UTC | Confirmed observation |
| --- | --- |
| 01:59:11, RangeCall bid | Wallet USDC 0, WETH 0, native ETH 0.093905011123129752. The linked Balancer Vault also reported 0 internal USDC and 0 internal WETH. The settlement had no recorded presign or prior fill for this UID. |
| 04:49:59 | The wallet first crossed the 1,400 USDC bill on a 1,931.766727 USDC transfer. It later spent down to zero by 06:25:23. |
| 11:04:23 | The wallet received 3,190.469722 USDC in another transaction. |
| 11:04:56.340051 | CoW recorded order creation, over nine hours after the auction. The signature authenticates the order and its 11:34:43 deadline; it contains no signing-time field. The order was known to CoW by its creation timestamp. |
| 11:04:59 | Immediately preceding Ethereum block: wallet held 3,190.469722 USDC and 0.253945613413358074 WETH. |
| 11:05:11 | The settled order left 1,790.469722 USDC and 1.019116751277255724 WETH in the wallet. The native ETH balance was unchanged across the settlement. |
| 23:59:11, demo decision | Wallet held 0 USDC and 0.348839603981294310 WETH. The actual purchase had settled 12 h 54 min earlier, and its signed order had long expired. |

The owner had WETH before the purchase and used its wallet again before the scheduled close. Public balances and transfers do not reveal its full portfolio, other addresses, credit, willingness to convert ETH, motive, or when it first contemplated buying WETH. No public signature timestamp ties this order to the 01:59 decision. [First USDC inflow](https://etherscan.io/tx/0x7dde23b75664db2dd7c1873033ceac214e314de3d41d44b1895342f8fcbabc1c) · [Later USDC funding](https://etherscan.io/tx/0x630c1576348622522f98827ec28b9c28e664cb7530b8ca5393309172bb3cd7a4) · [CoW signing implementation](https://github.com/cowprotocol/contracts/blob/53cc6b74d455d09d73dd8ae57e06d2a557d8000b/src/contracts/mixins/GPv2Signing.sol)

## Replay

Python 3.11+, Foundry's `cast`, an Ethereum archive with EIP-1898 state calls, and public order metadata are sufficient. The program reconstructs the exact signed order hash, recovers the signer via the Ethereum ecrecover precompile, reconciles wallet and internal balances, and records every ordinary USDC transfer involving the owner during the window. The stored metadata is historical and public. All requests are reads. A second run with another log page size must produce the identical capture.

```sh
study=research/call-demand/cow-buyers
python3 "$study/capture.py" --cache /tmp/cow-order-rpc > /tmp/cow-results.json
cmp "$study/results.json" /tmp/cow-results.json
python3 "$study/capture.py" --page-blocks 97 --cache /tmp/cow-order-rpc > /tmp/cow-results-97.json
cmp /tmp/cow-results.json /tmp/cow-results-97.json
```

Across the full 28-date study, two selected fills came from price-limited orders already registered at the morning bid. Both order owners had approved USDC, and the November 20 fill was the final slice of a larger order. [Registration times, original signed limits and funding evidence](bid-window/README.md)
