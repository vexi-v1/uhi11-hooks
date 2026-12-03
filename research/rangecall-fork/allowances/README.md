# Buying a first RangeCall with zero standing approvals

A first-time WETH/USDC buyer can authorize a maximum 10 USDC premium and buy the right in one Safe decision. At close the buyer authorizes a second batch for exactly 0.75 WETH. With the same Safe, target, contracts, auction time, closing price, range inventory and matched ordinary pool on the November 15 path, both payment methods end with **0.75 WETH and 643.999172 USDC**. The bid paid 3.760085 USDC. Both closes spent a net 1,352.240743 USDC. [Signed plans, receipts, wallets and allowances](example.json)

| First-purchase cost | Standing approvals | Scoped to the transaction |
| --- | ---: | ---: |
| Approval setup gas | 165,650 | 0 |
| Bid gas | 324,097 | 353,306 |
| Exercise and spot gas | 569,807 | 571,505 |
| Total buyer gas | 1,059,554 | 924,811 |
| Safe transactions | 3 | 2 |
| Closing QUOTE allowance to hook | 765.809395 USDC | 0 |
| Closing QUOTE allowance to Permit2 | 1,878.189777 USDC | 0 |
| Closing Permit2 grant to Universal Router | 1,878.189777 USDC | 0 |

The existing authorization flow granted 2,000 USDC to the hook, 2,000 USDC to Permit2 and a 2,000 USDC router allowance within Permit2. The latter two cover the same token-spending path. The scoped flow started at zero in all three slots and finished both transactions at zero. On the single-owner Safe, each transaction used one Safe authorization and one outer Ethereum signature by the same local owner. The total fell from three of each to two. Both methods shared the already-funded Safe and identical prior setup.

**First purchase:** the buyer saved 134,743 gas, worth **0.247154 USDC** at the measured 1 gwei and closing mark of 1,834.265489 USDC/ETH. With adequate standing approvals already in place, the original bid and close used **30,907 less gas**, or 0.056692 USDC. For a repeat buyer, the trade-off is continuing authority versus the incremental payment cost. These receipts measure the cost of starting from zero. Market demand for the right remains an open question.

## What the buyer signs

At bid the Safe approves at most the buyer's stated maximum for the hook, calls `bid` and clears the unused amount. At close the Safe approves up to the guarded gross strike minus the minimum cash claim, exercises, clears the residual hook allowance and transfers exactly the maximum spot payment to the official Universal Router. The router requests the exact BASE shortfall, settles the prefund from its own balance and returns both the BASE and any QUOTE credit from this unlock to the Safe. The spending cap, deadline and all calls are bound into the Safe digest. The normal CLI uses the Quoter's pinned price as its cap. [Read-only buyer commands](../../../tools/rangecall-holder/README.md#first-purchase-from-a-safe-with-zero-allowances)

The WETH/USDC replay signs the read-only CLI's bid and close, recovers both Safe and Ethereum signatures, and checks logs against balances and the submitted calls. A control with the spot ceiling 13 USDC atoms above the price recovers all 13 atoms. The reverse-order replay uses 18-decimal fixture tokens with BASE as currency0. It buys 800 BASE, returns 17 excess QUOTE atoms and preserves the router's prior 11 BASE and 13 QUOTE atoms. Both orders reject a spot cap one atom too low or a closing wallet one QUOTE atom short. On failure the local owner pays gas, while the Safe keeps its right, nonce, token balances and zero allowances. The WETH/USDC bid also rejects a premium ceiling one USDC atom below the clearing price. [Signed reverse-order controls](base0-example.json)

## Reproduce

The live runs require Foundry, initialized dependencies and access to Ethereum archive block 26,423,850. Each signs transactions only on private Anvil chain 31337. The verifier needs Foundry and the saved file. A fresh signer can change calldata gas by a few units.

```sh
python3 research/rangecall-fork/allowances/replay.py fresh-usdc.json
python3 research/rangecall-fork/allowances/replay.py --verify research/rangecall-fork/allowances/example.json
python3 research/rangecall-fork/allowances/reverse.py fresh-base0.json
python3 research/rangecall-fork/allowances/reverse.py --verify research/rangecall-fork/allowances/base0-example.json
```

## An order covered entirely by the range

For a 0.5 WETH order with 0.683634796190046459 WETH available, the WETH/USDC Safe filled the whole order from the range. It spent **898.733686 USDC** after its cash claim and used **536,960 gas**. The owner signed the read-only CLI's exact transaction. The Safe cleared its hook allowance in that batch, with no router funding or spot swap. The signed controls lowered the gross strike ceiling by one USDC atom or left available funding one atom short. Both reverted and preserved the right, nonce, balances and all three allowances. [Signed WETH/USDC fills and controls](range-only-weth.json)

The reverse-order fixture signs two alternatives from the same parent. Taking the entire inventory delivers 715.107539176110524758 BASE. Taking only 0.75 BASE lets the buyer receive a net 4.088243116252956446 QUOTE, since the claim exceeds the gross strike. This second batch contains a single guarded exercise and emits zero approvals. These amounts use mock tokens on the private fork. [Both BASE0 transactions and failures](range-only-base0-example.json)

A holder can exercise a right only once. Choosing a smaller BASE target still consumes that whole right. The terminal `KnockedOut` state has a funded cash claim and no remaining range inventory. The existing holder tool prepares that cash claim with `--liquidate --safe-route cashOnly`. Buying BASE afterward requires a fresh spot quote. Combining that claim and purchase would test a separate cash-and-spot decision.

```sh
python3 research/rangecall-fork/allowances/range_only.py fresh-range.json
python3 research/rangecall-fork/allowances/range_only.py --verify research/rangecall-fork/allowances/range-only-weth.json
python3 research/rangecall-fork/allowances/range_only_reverse.py fresh-range-base0.json
python3 research/rangecall-fork/allowances/range_only_reverse.py --verify research/rangecall-fork/allowances/range-only-base0-example.json
```
