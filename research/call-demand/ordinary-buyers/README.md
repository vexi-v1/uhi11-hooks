# Did an ordinary WETH buyer face the finalist Safe's entry budget?

The two selected days produced **55 WETH purchases at the pool** within 0.05 WETH of the finalist's 0.75 WETH order. Only one receipt identified a transaction sender that both spent exactly the swap's USDC and received exactly its WETH. That wallet already held **70,608.210581 USDC and 21.206253995169879474 WETH** at auction time. These observations give no measured customer for the 3.760085–10 USDC entry budget. Attribution for the other 54 orders is unresolved. [Rules published before capture](PROTOCOL.md) · [Every candidate transaction and funding classification](results.json)

| Ordinary v3 USDC/WETH 0.05% pool | Nov 6 | Nov 15 |
| --- | ---: | ---: |
| All swaps after the 01:59:11 bid through the 23:59:11 close, UTC | 4,054 | 5,857 |
| USDC in, WETH out | 2,123 | 3,094 |
| Output of 0.70–0.80 WETH inclusive | 26 | 29 |
| Exactly 0.75 WETH | 0 | 0 |
| Sender or verified Safe directly paid and received the matched tokens | 0 | 1 |
| Exact net payer/recipient was a different contract without a Safe execution event | 14 | 3 |
| Remaining receipts without a unique match on both net flows | 12 | 25 |

The directly attributable buyer on Nov 15 paid **1,384.316094 USDC** for **0.7796312 WETH** at 07:49:35 UTC. Its two balances at the bid and immediately preceding block were identical. It ended the purchase block with 69,223.894487 USDC and 21.985885195169879474 WETH. Both block changes match the transaction's token movements exactly. An existing customer could have separate mandates for each order, but the visible wallet could pay the entire spot bill and already owned more WETH than the target. This transaction establishes a directly funded purchase. Its purpose and the time the order became known are private. [Actual spot transaction](https://etherscan.io/tx/0x5840080fa4ab4a3faad15aa886814c147d8a9e32a4b071b80820752c0fce875d) · [November 15 bid block](https://etherscan.io/block/26417262)

All 17 other exact payer/recipient addresses in those transactions had contract code. The transaction's sender directly called the matching address in 12 of those cases. Token movements do not tell us whether the contract traded for a customer, for itself or as one part of a larger strategy. We counted none of their balances as users' budgets. Another 37 transactions lacked a unique address whose net changes equaled both pool amounts. Receipts include WETH wrapping, unwrapping and forwarding. A routed order can be sized differently from any individual pool leg. This two-day, single-venue screen cannot estimate the prevalence of constrained customers.

A separate CoW order-level study identified a buyer whose wallet had zero USDC and WETH at the bid, plus 0.093905 ETH. Nine hours later its signed order spent 1,400 USDC for 0.765171 WETH. The order appeared in the CoW book 15 seconds before settlement. [Order signature, receiver and funding timeline](../cow-buyers/README.md)

## Reproduce

Run the capture from the repository root with Python 3 and Foundry's `cast`. The source validates the factory's pool mapping, reads canonical block hashes, hashes the ordered pool swaps, checks each matching receipt and queries token balances at the relevant blocks. Supply a populated cache to repeat without network access.

```sh
study=research/call-demand/ordinary-buyers
python3 "$study/capture.py" --cache /tmp/uhi-weth-spot-buyers > /tmp/uhi-weth-spot-buyers.json
cmp "$study/results.json" /tmp/uhi-weth-spot-buyers.json
```

Pool input and output follow Uniswap's signed pool-balance deltas. For attribution, ordinary ERC-20 transfers are netted per address. WETH9 Deposit and Withdrawal events also change the wallet's WETH balance. Both decision blocks, all candidate transaction hashes and the block hashes used for the balance checks are available in the output. [Uniswap v3 Swap event](https://github.com/Uniswap/v3-core/blob/v1.0.0/contracts/interfaces/pool/IUniswapV3PoolEvents.sol) · [WETH9 deposit and withdrawal](https://github.com/gnosis/canonical-weth/blob/master/contracts/WETH9.sol)
