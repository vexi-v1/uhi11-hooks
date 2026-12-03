# Does the solver need a Safe to use RangeCall inventory?

A single-operator contract saved **25,768 gas on the bid** and **24,366 gas on the matched customer settlement**. Paying the LP its ordinary-position opportunity cost, opening the series and executing both trades still left a **0.460347 USDC deficit** at the historical stage-specific rates. Relative to settling the same CoW order with ordinary spot, the deficit was **0.125509 USDC**. Changing custody and execution did not turn this order into an economic reason to sponsor the pool. [Fixed comparison](PROTOCOL.md) · [LP, curator, gas anchors and competition](../results.json)

| One solver action | 1-of-1 Safe | Operator | Gas saved |
| --- | ---: | ---: | ---: |
| Bid before the customer's order | 324,109 | 298,341 | 25,768 |
| Settle with ordinary spot | 310,769 | 285,456 | 25,313 |
| Exercise, top up and settle | 692,016 | 667,650 | 24,366 |
| Exercise and sell immediately without the order | 551,582 | 522,915 | 28,667 |

Ordinary settlement saved 947 more gas than the inventory-backed settlement. Against an ordinary settlement on the same operator contract, most of the improvement came from the earlier bid.

The customer spent 1,400 USDC and received 0.765171137863897650 WETH in both local settlements. Each cleared at the historical prices and left the 0.000166219238342326 WETH protocol fee in GPv2. Before gas, the inventory-backed order cost 1,380.017664 USDC. Liquidating the right independently would already recover 19.356184 USDC above exercise cost. Serving the customer instead added 0.626152 USDC before gas, or **0.456380 USDC** after the difference between the two close transactions. This comparison starts with ownership of the right. At entry, the premium must also compensate the LP relative to ordinary v4 liquidity. [Solver study and exact receipt amounts](../README.md) · [New signed transactions](receipts.json.gz)

At historical open and bid block base fees plus median tips, the actual public settlement gas price and each corresponding ETH/USDC mark, the LP and curator require **19.352972 USDC**. The operator could pay at most **18.892625 USDC** while covering entry and settlement. The zero-gas joint margin is **+0.693030 USDC**. At a uniform 1 gwei and the common settlement mark, it is **-1.243892 USDC**. Gross trading spreads exclude CoW solver rewards, scoring and slashing. The archived competition contains 21 candidate solutions from 16 solver addresses referencing this order, including filtered solutions. A matching output leaves the auction outcome unknown. [Competing solutions and gas](../results.json)

## Who signs and who pays

The newly deployed test authenticator admits one disposable solver contract. A fresh operating EOA alone can start its bid or solver transaction. GPv2 runs a pre-interaction that calls the operator contract back, before collecting the customer's funds. The callback exercises the solver's right, buys the exact top-up with its independently funded USDC and transfers WETH to GPv2. GPv2 then validates the customer's fresh chain-31337 signature, collects the customer's USDC, repays the solver via its intra-interaction and delivers WETH. Both routes take one outer transaction at settlement. The bid is an earlier transaction. An ordinary EOA that owns the right cannot exercise via a direct GPv2 interaction because the hook sees GPv2 as the caller. The operator contract keeps the right within the operator's own custody. [GPv2 clearing sequence](https://github.com/cowprotocol/contracts/blob/53cc6b74d455d09d73dd8ae57e06d2a557d8000b/src/contracts/GPv2Settlement.sol) · [Interaction sender](https://github.com/cowprotocol/contracts/blob/53cc6b74d455d09d73dd8ae57e06d2a557d8000b/src/contracts/libraries/GPv2Interaction.sol) · [Research fixture](Operator.sol)

The fresh contract had **1,135 bytes** of runtime code. Its deployment used **298,074 gas**, funding it with 1,400.000003 USDC used **62,260 gas**, and three bounded token approvals in one transaction used **119,999 gas**. At a constant gas price, the deployment alone consumes almost six bid-plus-successful-fill savings of 50,134 gas relative to an existing Safe. Future wins would be needed to amortize it. These amounts are measured separately from recurring per-order gas. A solver that already runs an approved contract would need compatible code and authority. New code at a fresh address requires authorization. The test uses a single operating key and makes no claim about multisignature or production controls.

An allowance one USDC atom below 1,400 caused a signed transaction to revert after the pre-interaction had supplied the entire output. The buyer, solver, settlement, hook and v3 pool retained their starting token balances, the pool retained its price, the customer order remained unfilled and the solver retained the right. The sender incurred **689,839 gas**. The successful execution consumed the whole right once. Replaying it failed at the holder check. The experiment measures one order and one series. [Signed revert, successful fills and authority checks](receipts.json.gz)

## Reproduce

Python 3 and Foundry can verify the stored signatures and wallet deltas offline. The live replay requires the pinned project submodules, Solidity 0.8.26, an Ethereum archive and the pinned upstream GPv2 creation bytecode. Historical pool, token and router code runs on a private Anvil fork. All new solver and customer signatures, the test authenticator, GPv2 deployment, and hook demo belong to chain 31337.

```sh
study=research/rangecall-fork/observed-order/solver/operator
python3 "$study/direct.py" --verify "$study/receipts.json.gz"
git submodule update --init --recursive
FOUNDRY_PROFILE=default forge build
python3 "$study/direct.py" --out /tmp/rangecall-operator.json.gz
```
