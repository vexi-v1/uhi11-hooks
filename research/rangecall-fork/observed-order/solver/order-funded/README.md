# Can the customer’s collected USDC fund this order?

**Yes.** An authorized test solver paid **3.760085 USDC** for the RangeCall in the morning. At settlement its token balances were zero. Fresh GPv2 collected the customer’s signed 1,400 USDC, and the solver used that payment within the same transaction to exercise and buy the shortfall. The customer received **0.765171137863897650 WETH** and GPv2 kept the full **0.000166219238342326 WETH** protocol fee. The transaction ended with **19.982336 USDC** at the solver before charging its earlier premium and gas. [Prespecified experiment](PROTOCOL.md) · [Private signed receipts](receipts.json.gz)

| Solver-owned USDC requirement | Inventory-backed fill | Matched ordinary spot fill |
| --- | ---: | ---: |
| Prior prefunded implementation, immediately before settlement | 1,396.239918 | 1,400.000003 |
| Customer-funded implementation, immediately before settlement | 0 | 0.000003 |
| Customer sell amount collected atomically | 1,400 | 1,400 |
| USDC used to source the full output including fee | 1,380.017664 | 1,400.000003 |
| Solver USDC immediately after the fill | 19.982336 | 0 |

For the inventory route, the full-day initial funding fell from **1,400.000003 to 3.760085 USDC**, a reduction of **1,396.239918 USDC**. To keep exactly the same signed customer order across fork branches, both start with the premium amount. The ordinary branch returns the unused 3.760082 USDC to its funder before the decision and starts the actual fill with three atoms. Signed controls verify that those final three atoms matter. Native ETH for gas is separate. [Prefunded operator benchmark](../operator/README.md) · [Transfer-by-transfer checks](funded.py)

## Where the money went

One new customer approved its new vault relayer for exactly 1,400 USDC and signed a fill-or-kill ordinary sell order. The same single-operator contract and one-call authorization used in the prefunded comparison execute this case. The new test settlement started with zero USDC and zero WETH. GPv2 verified and collected this order before running its two intra-settlement interactions. First it paid exactly the collected 1,400 USDC to the admitted solver. Then the solver supplied WETH from the right and an external v3 exact-output purchase, or through ordinary spot. The receipt reconstructs every GPv2 transfer in both tokens. [GPv2 execution order](https://github.com/cowprotocol/contracts/blob/53cc6b74d455d09d73dd8ae57e06d2a557d8000b/src/contracts/GPv2Settlement.sol) · [Freshly signed transactions](receipts.json.gz)

| Receipt order | Asset movement |
| --- | --- |
| 1 | Customer → GPv2, 1,400 USDC |
| 2 | GPv2 → solver, 1,400 USDC |
| 3 | Solver → GPv2, 0.765337357102239976 WETH |
| 4 | GPv2 → customer, 0.765171137863897650 WETH |

The difference between the last two rows is the protocol fee. The inventory route paid a net **1,352.026330 USDC** for **0.750033424724760461 WETH** from the hook, then spent **27.991334 USDC** to acquire the remaining **0.015303932377479515 WETH**. The balance history through the entire outer transaction requires zero solver-owned USDC for this fill and exactly three USDC atoms for the ordinary fill.

Both negative controls used real signatures on chain 31337. With zero solver-owned USDC, the ordinary route failed inside the token transfer and used **282,748 gas**. Tightening the right route’s external top-up spending cap by one USDC atom failed after both the customer transfer and the inner exercise had completed, using **685,368 gas**. In both cases the outer receipt had zero logs, the customer retained 1,400 USDC and its original relayer allowance, and the new GPv2 settlement retained zero tokens and zero recorded fill. The holder’s right, hook receipt, pool state and all measured token balances returned to their starting values. The outer signer paid gas. [Guarded controls and raw envelopes](receipts.json.gz)

## Does the lower capital requirement pay the LP?

At the actual date’s trading marks, opening and bidding fee estimates, and the actual settlement transaction’s gas price, the LP and curator require **19.352972 USDC**. The solver could pay a maximum **18.877391 USDC** from the customer’s 1,400, leaving a **0.475581 USDC shortfall**. Relative to running the same customer-funded ordinary fill, the joint shortfall is **0.146293 USDC**. The zero-gas margin on the absolute budget remains **+0.693030 USDC**. The actual auction had 21 candidate solutions referencing this order. No public customer or solver used this hook. [Opportunity cost, prices and competition](../results.json)

| Private gas measured | With prefunded operator | With inbound customer funds |
| --- | ---: | ---: |
| Earlier bid | 298,341 | 293,541 |
| Inventory-backed settlement | 667,650 | 684,842 |
| Ordinary settlement | 285,456 | 280,724 |

The extra historical gas cost on the successful bid-and-fill path was **0.015234 USDC** compared with the prefunded operator. That measures the cost of replacing the observed fixture’s working capital on this path. The capital had no observed financing rate or minimum holding time. If the solver does not win an order, no customer funds arrive. The published no-order sale uses separate solver funds. Its measured recovery is conditional on that funding. One-use rights and the morning premium remain unchanged. [Separately funded sale and gas sensitivity](../operator/README.md)

## Reproduce

The first command verifies the retained proof offline with Python 3, Foundry `cast` and `anvil`. A fresh private replay requires the repository’s pinned submodules, Solidity 0.8.26, the pinned GPv2 creation bytecode and an Ethereum archive. The test deploys fresh GPv2 settlement and authorization contracts, solver and hook. The historical token and swap contracts execute inside the local fork. No historical account signs.

```sh
study=research/rangecall-fork/observed-order/solver/order-funded
python3 "$study/funded.py" --verify "$study/receipts.json.gz"
git submodule update --init --recursive
FOUNDRY_PROFILE=default forge build
python3 "$study/funded.py" --out /tmp/rangecall-order-funded.json.gz
```
