# Would a range order and a covered call do the same job?

A RangeCall holder can buy the base still in the range at the strike and collect the improvement the range earned on base it already sold. A conventional fixed-quantity call promises its stated quantity. If a writer commits the same base to a range order, that order may convert inventory needed to deliver the call. [Uniswap range orders](https://developers.uniswap.org/docs/get-started/concepts/liquidity-providers/range-orders)

In the signed example, the range began with 1,198.016133 BASE. At a mark of 1.0404 QUOTE/BASE, 715.107539 BASE remained. The buyer exercised for 100, paid 102.020032 QUOTE at strike and received 4.853393 QUOTE from the already-converted inventory. Including its 6.111082 premium, the buyer spent 103.277721 QUOTE. The writer kept the trading fees. [Signed receipt](../../demo/rangecall/example-receipt.json)

| Decision at the same mark | BASE delivered | Gross buyer value, QUOTE |
| --- | ---: | ---: |
| Fixed 100 BASE call | 100 | 2.019968 |
| Signed RangeCall exercise | 100 | 6.873361 |
| RangeCall buying all remaining inventory | 715.107539 | 19.298337 |
| Fixed call on the whole original lot | 1,198.016133 | 24.199543 |

The table marks every row before premium and gas. Only the 100 BASE RangeCall row was executed. No OTC premium was observed. The holder lens reads current inventory and prepares bounds for an exercise. The bid fixes the premium for the offered lot. [Bid and exercise](../../src/rangecall/RangeCallHook.sol) · [Holder lens](../../src/rangecall/RangeCallExerciseLens.sol)

Let `B` be original base, `K` the strike, `S` the mark, and `(x, y)` the remaining base and converted quote principal. Inside the live range, ignoring rounding, full exercise gives the holder `xS + y − KB`. The seller receives `KB` principal, just as if it held `B` base outright and wrote a call fully exercised at that moment. A fixed `B`-unit call pays the buyer `B(S−K)`, more by `(B−x)S−y`. In this fixture, exact contract rounding leaves the fully exercised seller one quote atom above the whole-lot strike. [Integer formulas](../../src/rangecall/RangeCallMath.sol)

Two paths can finish below strike. A live range that first reaches its cap has already locked 30.312600 QUOTE in this fixture. A right that never touched the cap and went unexercised lapses at zero. A vanilla call held to expiry pays zero on both paths, even if its writer withdrew the ordinary range at its first fill. Bespoke OTC terms could reproduce the inventory, fee allocation, exercise choices and cap timing. [Cap tests](../../test/rangecall/RangeCallLatch.t.sol) · [Expiry tests](../../test/rangecall/RangeCallExpiry.t.sol)

Run `python3 research/rangecall-sizing/compare_vanilla.py` from the repository root, or invoke the script by absolute path from elsewhere. [Receipt check](compare_vanilla.py)
