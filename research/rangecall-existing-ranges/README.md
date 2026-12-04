# Could existing ordinary LP ranges supply the 0.75 WETH order?

In this Ethereum USDC/WETH v4 pool, **one existing range** met RangeCall's opening, auction-distance and 480–960 tick-width rules. It qualified on 27 of 28 daily bids and held **0.021485377564724506 WETH**, or **2.86%** of the 0.75 WETH order. Its LP left the liquidity in place throughout the observation window. The strike stood **7.48% to 48.78% above** the bid-time WETH price. One swap crossed both the near and far boundaries on November 12. [First deposit](https://etherscan.io/tx/0xc196e2bb0fe2c7ced8f551dbfd4a468aa48e917ecd6e7befe363a4ca0821515e) · [Crossing swap](https://etherscan.io/tx/0xcc9819654cab1f16d54e3134b0290e67662878c4c05fbc029d50e2dffd31ae0f)

The fixed 1,010-tick sensitivity adds two positions above the finalist's 1 USDC minimum notional. Even adding balances across **different strikes and caps**, the maximum same-day eligible inventory is **0.040844096144929118 WETH**, 5.45% of the order. A RangeCall series uses a single tick pair. Widening the maximum would add no day on which even this optimistic sum covers 0.75 WETH. We would retain the 960-tick maximum. A larger demonstration lot or an LP willing to create a new position is a separate supply hypothesis. [Prespecified comparison](PROTOCOL.md) · [Daily balances, distances, and first touches](results.json)

| 01:59 UTC bid observations | Current width 480–960 | Sensitivity 480–1,010 |
| --- | ---: | ---: |
| Price- and width-compatible distinct core positions | 1 | 5 |
| Compatible position-days | 27 | 84 |
| Positions / position-days also meeting the finalist's minimum notional | 1 / 27 | 3 / 30 |
| Distinct dates with at least one such funded position | 27 / 28 | 27 / 28 |
| Funded position-days remaining positive through the last pre-expiry block | 27 | 29 |
| Funded position-days entering the range / crossing the cap | 1 / 1 | 3 / 1 |
| Days with one position large enough for 0.75 WETH | 0 | 0 |

**What if the buyer wanted only the cash claim from the real-size position?** Assume the same range
is enrolled afresh each eligible day, the historical swaps reach the same prices, and the buyer
acquires every right at the reserve with zero gas. On 26 dates the range was never touched. On
November 12 the first entering swap crossed the cap, leaving 53.070932 USDC of principal against
51.812455 USDC of strike notional. The gross cash claim would be **1.258477 USDC** across all
27 rights. At the original 20 bp reserve the combined minimum premia were 2.797875 USDC.
Even at the hook's minimum permitted 10 bp they were 1.398951 USDC, leaving a **0.140474 USDC
shortfall before gas**. A later-block Dutch fill can cost more than its reserve. This bound
applies to buying every eligible right for cash on this one position. A selective buyer or one
with a separate need for WETH has a different decision. No options were written on this LP.
Run `python3 research/rangecall-existing-ranges/cash_returns.py` to reproduce the integer amounts
from the archived observations. [Cap and reserve formulae](../../src/rangecall/RangeCallMath.sol).

All five rows below have the same core owner, Uniswap's Ethereum PositionManager. Each uses a separate salt, shown in decimal. No ownership or willingness to sell an option was established for an underlying account. The minimum notional is the 1,000,000 USDC-atom `minLotQuote` in the finalist fork's hook constructor. The 20 bp reserve is applied to strike notional, rounded up to a USDC atom. A Dutch fill can charge more. An ordinary concentrated-liquidity position can exist below the hook's minimum. [Finalist setup](../rangecall-fork/run.py) · [Uniswap deployments](https://developers.uniswap.org/docs/protocols/v4/deployments)

| Position salt | Actual ticks | Qualifying bids | WETH at bid | Strike notional / 20 bp reserve in USDC | Bid-to-strike distance, ticks | WETH price increase to strike |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 406821 | 197960–198440 | 27 | 0.021485377564724506 | 51.812455 / 0.103625 | 721–3,973 | 7.4765–48.7824% |
| 482144 | 198360–199360 | 1 | 0.017424688270279482 | 38.326848 / 0.076654 | 270 | 2.7389% |
| 513830 | 201130–202140 | 2 | 0.019358718580204612 | 32.246818 / 0.064494 | 150–273 | 1.5161–2.7710% |
| 405635 | 198020–199030 | 27 | 0.000417867381804996 | 0.949965 / 0.001900 | 131–3,383 | 1.3191–40.2586% |
| 383227 | 197610–198620 | 27 | 0.000000000000001011 | 0.000001 / 0.000001 | 541–3,793 | 5.5593–46.1284% |

Position 482144 withdrew fully before the end of its only eligible day, November 9. The ordinary LP exercised its exit choice on the observed path. Selling a live option would lock that range. Position 513830 remained funded during both of its qualifying days and crossed the near boundary on November 21 and 29 without reaching the cap. Positions 406821, 405635 and 383227 had no nonzero liquidity modification anywhere in the 28-day window. An event count limited to recent additions and withdrawals misses all three. [November 9 withdrawal](https://etherscan.io/tx/0x9528d3bb9d7c4c5676ae524bbcc5b73aef88d455d52616784258c11793681bfc) · [November 21 entry](https://etherscan.io/tx/0x1750bada6f929c507b0f9d6b7eddd5c9bb02a31dce1975de62c231806e9702f8) · [November 29 entry](https://etherscan.io/tx/0x5167c5a5b2e4058b99d3e60d92d2293a61f6c7cff5f7f1b96af8beca2ebc4603)

## Reconstruct the denominator

The pool's Initialize event is in block **21,695,956**. Its core storage slot was zero one block earlier. From initialization through block **26,545,881**, 243 contiguous log queries returned **3,240** modifications across **1,058** distinct core positions. Of these, 34 positions had positive liquidity at one or more of the 28 bid blocks from November 5 through December 2, 2026. That gives **639 outstanding position-days**, 20–26 per bid. Of those, **638** were continuously funded since the opening observation. A position-day counts the same position again on another date. [Initialize transaction](https://etherscan.io/tx/0x4e63fcc0dd42a2b317e77d17e236cadf77464a08ccece33a354bd8648b5f7419) · [Pool](https://app.uniswap.org/explore/pools/ethereum/0x4f88f7c99022eace4740c6898f59ce6a2e798a1e64ce54589720b7153eb224a7)

The replay reconciles all **84 candidate position-days** to the official StateView's `getPositionLiquidity` at the bid block hash. The sum of all active core positions at the bid tick matches the pool's reported active liquidity on all 28 dates. It also matches every in-window modification against the two previously archived event streams and recomputes their digests, covering **15,615 swaps**. A WETH seller's range is entered at `tick < upper`, and its cap is crossed at `tick < lower`. Each range uses its own crossing time. A touch inside an individual swap says nothing about an executable purchase after that block. Positions, quantities and swaps are historical. The option, 20 bp reserve and deposit choices are counterfactual. [Existing withdrawal study](../rangecall-lp-exits/README.md) · [Hook implementation](../../src/rangecall/RangeCallHook.sol)

Run from the repository root with Python 3.9+, Foundry's `cast`, and an Ethereum archive RPC supporting old logs, state queries and EIP-1898 block hashes. The default public RPC is also the source of the archived results. The script caches all requests. Optional `--early-cache` and `--late-cache` point to the original windows' request caches.

```sh
python3 research/rangecall-existing-ranges/replay.py --cache /tmp/uhi-standing-private-cache > /tmp/uhi-standing-replay.json
cmp research/rangecall-existing-ranges/results.json /tmp/uhi-standing-replay.json
```
