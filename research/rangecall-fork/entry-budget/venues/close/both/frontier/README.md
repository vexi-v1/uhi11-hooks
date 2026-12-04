# Could another premium have made the 25-USDC deal work?

**Changing the premium alone cannot give this buyer and this LP a mutual gain in tokens.** On November 15 the buyer could spend 25 USDC in the morning and needed exactly 0.75 WETH by the evening. Its ordinary strategy spent 1,375.585419 USDC before gas. If the writer must match an ordinary LP holding the same liquidity, the right costs its buyer at least **0.137492 USDC more**, across every affordable integer auction reserve, every permitted delivery quantity and any division of the early change between WETH and cash. Even a separately negotiated premium anywhere from zero to 25 USDC leaves at least a **0.117592-USDC deficit** under the same direct-market assumptions. These are conservative lower bounds on the shortfall. [Signed ordinary and option outcomes](../README.md) · [Frozen comparison](PROTOCOL.md) · [All bounds](results.json)

The ordinary buyer used its full 25 USDC at the better morning quote and bought the remaining 0.735572391604705666 WETH at night. Each dollar of premium takes a dollar away from that early purchase. At this close the writer also gives up more marked WETH value than it receives at strike. Both effects apply to partial delivery. A seller and buyer who already agreed on a price still have a valuable settlement choice. This calculation concerns the decision *before* they enter that agreement.

| Assumptions at the same two market states | Best possible buyer gain if the writer breaks even, full inventory | Best possible buyer gain if the writer breaks even, any physical quantity including cash only |
| --- | ---: | ---: |
| Token balances only, 127 affordable reserves | ≤ −0.197237 USDC | ≤ −0.137492 USDC |
| Ordinary parties pay their dated gas, option parties pay only 21,000 gas on each of two transactions | ≤ +0.195177 | ≤ +0.327893 |
| Ordinary parties pay their dated gas, option parties use the cheapest separately measured bid, close, deposit and withdrawal legs for this wallet | ≤ −0.459003 | ≤ −0.376700 |
| Any real premium up to 25 USDC, tokens only | Included in the right column | ≤ −0.117592 |

A separate first-term gas proof replays all 127 writer deposits and counts the minimum fresh storage writes in a successful bid and exercise. Even allowing any partial quantity and free early spot execution, the closest buyer saving is at most **−0.002880 USDC** when the writer breaks even. This is a bound specific to these dated gas rates and this funded wallet. [Signed deposits, storage changes and conservative refund bounds](gas/README.md)

The positive upper bounds in the intrinsic-gas case leave some reserves unresolved. The measured case gives the option parties favorable measured gas on every amount, waives a separate early purchase transaction and omits curator cost. It is a sensitivity for the other reserves. The separately signed 20- and 134-bp cases use each wallet's actual gas. [Signed gas and end balances](../README.md) · [Dated gas marks](../../../../../fees/README.md)

## How the bound works

1. The contract accepts reserves from 10 to 200 basis points. At the specified auction clock, 10 through 136 satisfy both the displayed-ask and signed-next-block 25-USDC cap. The other 64 cannot enter. Morning and evening spot markets each include the canonical v4 pool and the four direct v3 tiers. The v4 pool charged 500 pips in LP fees and 125 pips in directional protocol fees for an effective swap fee of 625 pips. [Auction curve](../../../../../joint/assess.py) · [Market states](../../market.json) · [v4 fee calculation](https://github.com/Uniswap/v4-core/blob/59d3ecf53afa9264a16bba0e38f4c5d2231f80bc/src/libraries/ProtocolFeeLibrary.sol)
2. Give each early dollar the best initial fee-inclusive marginal price, with no slippage. For each evening venue, use its observed active liquidity until the closest possible lower tick-spacing boundary. Beyond that boundary allow unlimited liquidity at the boundary price. Actual purchases move prices in one direction, so this lower-bounds the cost of each outright single-pool purchase, including if liquidity changes farther along the path. Removing integer input rounding makes the bound more favorable to the buyer. The script checks it against all 90 archived closing quotes and the morning bounds against every archived input. [Concentrated-liquidity math](https://app.uniswap.org/whitepaper-v3.pdf) · [Rounded amount calculations](https://github.com/Uniswap/v4-core/blob/59d3ecf53afa9264a16bba0e38f4c5d2231f80bc/src/libraries/SqrtPriceMath.sol)
3. For a premium P and a delivered quantity q the writer gets the premium plus the strike payment, gives up q WETH and pays the fixed 4.408968-USDC claim. Compare its actual withdrawals to the ordinary LP at the same closing mark. The twice-rounded strike payment lies between the unrounded strike K × q and that value plus two micro-USDC. The writer's break-even condition therefore supplies a conservative upper bound on q. Even spending all 25 USDC at the best possible early price leaves a WETH need larger than the available inventory. [Hook strike and cash claim](../../../../../../../src/rangecall/RangeCallMath.sol) · [Matched withdrawal data](../quotes.json)
4. Every evening venue starts above both the best morning marginal price and the strike. For an optimistic buyer bound at a fixed premium, assign all remaining early money to the best imaginable morning purchase and take the largest q consistent with the writer's break-even. Both choices can only lower the buyer's terminal cost under the relaxed curves. This covers interior early allocations and partial exercise without sampling individual wei.
5. For the continuous-price check, divide the entire inventory into 1,024 closed intervals. On each, let the writer sell the smaller endpoint to compute the lowest possible premium, then give the buyer the larger endpoint at that premium. The resulting cost understates what the buyer can achieve throughout the interval. Even the most favorable of these 1,024 costs exceeds ordinary spot.

Each ordinary spot leg uses one direct venue. Split routing, alternative order flow, different release times, risk preferences, sellers who value a predetermined disposal price and repeated auctions are separate commercial questions. This calculation changes neither the demo's 20-bp term nor its signed holder saving.

From the repository root, recompute the results offline with Python 3.10 or later.

```sh
p=research/rangecall-fork/entry-budget/venues/close/both/frontier
python3 "$p/bound.py" > /tmp/rangecall-25-frontier.json
cmp /tmp/rangecall-25-frontier.json "$p/results.json"
```
