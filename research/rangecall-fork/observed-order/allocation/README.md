# Would taking only part of the available inventory buy more WETH?

On the real order's settlement parent, taking **0.750033424240748084 WETH** instead of the entire **0.750033424724760461 WETH** saved one USDC atom of gross strike. Putting that atom into the best ordinary pool increased total delivery by **62,777,528 WETH wei** (about **0.000000115 USDC**). For any inventory amount and any one-way split over the five ordinary pools, the additional WETH above the existing inventory-first route was worth **at most 0.000180 USDC** at that block. We kept the two simpler choices in the demo. The order budget is 1,400 USDC including the morning premium. The signed inventory-first purchase, the signed ordinary purchase and the best quote at each sampled inventory quantity meet its 0.757276858299182323 WETH minimum. [Signed fixed-budget purchase](../SELL-BUDGET.md) · [Selection fixed before quoting](PROTOCOL.md)

| Available spot liquidity | Confirmed block | Existing full-inventory endpoint, WETH | Largest sampled improvement, WETH wei | Upper bound on any improvement, USDC |
| --- | ---: | ---: | ---: | ---: |
| Best of five, any split allowed in the bound | 26,419,988 | 0.774206646672683047 | 62,777,528 | 0.000180 |
| Best of five, any split allowed in the bound | 26,419,989 | 0.774198141209287498 | 62,585,138 | 0.004650 |
| Only ordinary v4/500 | Both blocks | 0.774193274381332125 | 62,596,715 | 0.013548 |

The two endpoints consume the funded right. Taking no inventory leaves the cash claim available for a full spot purchase. On the parent this delivers 0.764784164430570017 WETH via v3/100, compared with 0.774206646672683047 when using all inventory. Buying ordinary spot **without ever purchasing this right** delivers 0.765337356017555703 WETH at the same 1,400-USDC full-day budget. Each comparison uses its own available funds. The actual CoW user bought 0.765171137863897650 WETH. [All intermediate sizes, minimum checks and bounds](results.json) · [Block-pinned quotes and fees](markets.json)

## Why the bound includes untested fractions and splits

Write `q` for WETH wei taken from inventory and `X` for the full inventory. The series' twice-rounded gross strike is at least `q × g`, where `g = 2¹⁹² / upperSqrt²` in USDC atoms per WETH wei. The holder has `C = 1,398.987940 USDC` available for strike and spot after premium and claim. For an ordinary pool with starting square-root price `s` and swap fee `f` in millionths, its initial WETH wei per USDC atom is `m = (s² / 2¹⁹²) × (1 − f / 1,000,000)`. Buying WETH with token0 pushes this rate down. The swap charges input rounding up and delivers output rounding down. Even when ticks change, spending `t` USDC atoms in this direction can therefore deliver at most `t × m` WETH wei. The v4 pool's directional protocol fee was 125 and its LP fee 500, giving 625 pips in total. In the v3 pools the protocol's share comes out of the already charged swap fee. [v4 fee calculation](https://github.com/Uniswap/v4-core/blob/59d3ecf53afa9264a16bba0e38f4c5d2231f80bc/src/libraries/ProtocolFeeLibrary.sol) · [v4 swap rounding](https://github.com/Uniswap/v4-core/blob/59d3ecf53afa9264a16bba0e38f4c5d2231f80bc/src/libraries/SwapMath.sol) · [v3 swap calculation](https://github.com/Uniswap/v3-core/blob/v1.0.0/contracts/UniswapV3Pool.sol#L654-L686)

Pick the largest initial rate among the available pools. Even a perfect split cannot exceed `q + (C − q × g) × m` total WETH wei when C is in USDC atoms. This is linear in q, so its maximum on the whole interval [0, X] occurs at an endpoint. The code evaluates both with rational arithmetic, rounds the upper bound down to WETH wei, and subtracts the best exact endpoint. The resulting USDC bound is rounded up to the next atom. It applies to the same fixed market state, native tokens, same-direction swaps, eligible pools and funded claim. Other liquidity, including future market states or private inventory, is outside the estimate. [Exact calculation](compare.py)

The existing full-day signed close used 570,094 gas. Changing the inventory quantity could keep both calls in one transaction. The tiny interior increment is additional WETH for a fixed USDC input, quoted by the official Quoter, and we measured no gas saving from it. A new routing contract solely for this configuration has no demonstrated economic advantage. On November 12 there was zero physical inventory by the customer's fill. On November 20 buying the observed order physically exceeded the standing customer's limit. [Both separate orders](../STANDING.md)

## Reproduce

The first command recomputes the bounds from the stored quotes. The second refreshes every quote and the initial rates through the official v4 and v3 Quoters, using canonical block hashes. Run from the repository root with Python and Foundry.

```sh
p=research/rangecall-fork/observed-order/allocation
python3 "$p/compare.py" > /tmp/uhi-allocation-results.json
cmp "$p/results.json" /tmp/uhi-allocation-results.json
python3 "$p/compare.py" --refresh /tmp/uhi-allocation-markets.json --cache /tmp/uhi-allocation-cache > /tmp/uhi-allocation-refreshed.json
cmp "$p/markets.json" /tmp/uhi-allocation-markets.json
cmp "$p/results.json" /tmp/uhi-allocation-refreshed.json
```
