# My order was cancelled. What can the Safe receive in QUOTE?

A Safe that already owns a RangeCall can submit the holder CLI's cash-only plan or exercise for the full remaining inventory and immediately sell it into a specified ordinary v4 pool. Both choices end with zero additional BASE. We signed the exact transaction digest displayed for each choice and measured what reached the Safe. The new CLI supplies an alternative to manually encoding the guarded exercise, the exact BASE transfer and the Universal Router sale. [Holder CLI and usage](../../../tools/rangecall-holder/README.md) · [Earlier hand-built cancellation control](README.md)

| Ethereum-fork WETH holder | Closing wallet WETH | Closing wallet USDC | Net USDC received at this decision | Owner gas |
| --- | ---: | ---: | ---: | ---: |
| Before choosing | 0 | 1,996.239915 | — | — |
| Current CLI cash-only Safe batch | 0 | 2,000.648883 | 4.408968 | 401,554 |
| Current CLI exercise and sell | 0 | 2,017.254295 | 21.014380 | 534,841 |
| Direct cash exercise in the same Safe | 0 | 2,000.648883 | 4.408968 | 396,990 |
| Sale with minimum output one USDC atom too high | 0 | 1,996.239915 | 0 | 591,352 |

All four signed local branches started at the same parent and nonce. On the sale branch, the hook delivered 0.683634796190046459 WETH and collected 1,230.430520 USDC after crediting the 4.408968 USDC cash claim against the 1,234.839488 USDC gross strike. The ordinary pool paid 1,251.444900 USDC for that WETH, exactly the pinned Quoter output. The 21.014380 USDC ending credit includes the cash claim. The original 3.760085 USDC auction premium was common and had already been paid at this decision.

Against the direct cash alternative the holder collected **16.605412 USDC more before gas**. The extra 137,851 gas cost 0.252855 USDC at the private fork's 1 gwei and the common closing mark of 1,834.265489 USDC per ETH. The sale's advantage was **16.352557 USDC after gas**. Wrapping the stand-alone cash exercise in MultiSend to generate the CLI's standard Safe batch cost another 4,564 gas. Positive cash revenue on this selected rising path does not establish a customer's advance bid or a writer's willingness to sell. [Signed WETH example](planned-weth.json)

For the sale the Safe started with zero WETH, zero WETH allowance to Permit2 and zero Permit2 allowance for the router to spend its WETH. After the guarded exercise, a second call sent exactly the delivered WETH to the router. A third call executed an exact-input swap from that router balance with a minimum USDC output and directed the QUOTE to the Safe. Both BASE allowances and the router's two token balances stayed unchanged at settlement. Existing QUOTE funding and allowance for the net exercise cost were required.

A separate signed sibling raised the swap and the take minimum by one USDC atom. The trace showed that the exercise completed inside the call and the router rejected the minimum. The outer Safe transaction reverted. The Safe retained its right, wallet balances and nonce. Both pools, the router wallet and the token allowances retained their prior state. The owner's outer nonce incremented and it paid the recorded gas.

With BASE as currency0, the same code exercised and sold the remaining inventory of a local 18-decimal test-token series through the deployed Ethereum contracts. The CLI cash batch delivered **4.853393356173407050 QUOTE** for 382,825 gas. Exercising and selling delivered **17.941939671630726742 QUOTE** for 526,460 gas. The Safe kept all its pre-existing 2.000000000000000007 BASE, and the router kept its pre-existing 3.000000000000000011 BASE and 5.000000000000000013 QUOTE on each branch. Both acquired zero net BASE. A one-QUOTE-atom higher sale minimum also reverted and preserved the right. The separate direct cash call cost 378,261 gas. The two local token units have no assumed ETH exchange rate. [Opposite order and failure receipts](planned-base0.json)

After revoking its QUOTE allowances to the hook and Permit2 and its Permit2 grant to the router, this Safe also executed cash-only with an uninitialized ordinary pool. It received the same 4.853393356173407050 QUOTE. The direct BASE transfer and sale are unnecessary on that route. A separate local integration check collects the funded cap claim after its original expiry, when the range has no physical inventory. [Both token-order lifecycle checks](../../../tools/rangecall-holder/check.py).

## Reproduce

Both successful routes and the failed control run only on private Anvil chain 31337, with Ethereum contracts read at block 26,423,850. Pricing, wallets, transactions and bid are local. The offline verifier recovers each outer signer and inner Safe owner, checks the encoded guards and swap direction, reconciles ERC-20 transfers and pool events, and verifies both token allowances and the zero-log failed receipt against the measured states. Native fee conversions and gas can vary with the signer bytes and execution settings.

```sh
python3 research/rangecall-fork/order/planned.py --verify research/rangecall-fork/order/planned-weth.json
python3 research/rangecall-fork/order/planned.py --verify research/rangecall-fork/order/planned-base0.json

forge build
python3 research/rangecall-fork/order/planned.py --base-order 1 /tmp/new-weth.json
python3 research/rangecall-fork/order/planned.py --base-order 0 /tmp/new-base0.json
```
