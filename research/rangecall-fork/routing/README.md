# Would an ordinary spot trader pay the RangeCall hook's gas?

A trader seeking exactly 0.75 WETH paid **1,378.679790 USDC** in the live RangeCall pool. The same deposit in an ordinary v4 pool produced exactly the same fill and saved 8,656 gas. When the ordinary alternative contained only background liquidity, it cost **1,378.909458 USDC**. At the signed 1 gwei gas price, the trade through RangeCall saved **0.213732 USDC** after gas in that comparison. The result depends on whether selling the option attracted liquidity the trader would otherwise lack.

The separate trader owned no right, started with 50,000 USDC and zero WETH, and used the same authorized core swap router for every order. At the common starting price of 1,834.265489 USDC/WETH, each pool charged a 0.05% LP fee and zero protocol fee. The hook and primary ordinary pool had 19,317,479,938,800,637 active liquidity units. With the writer-equivalent position removed, the ordinary pool had 17,561,345,398,909,670. The added position increased active liquidity by 10% relative to background. Its opening deposit was about one WETH.

| Exact WETH received | USDC paid, hook and equal-depth ordinary | USDC paid, background only | Gas used, hook / equal depth / background |
|---|---:|---:|---:|
| 0.066365203809953541 | 121.810223 | 121.812016 | 166,435 / 157,779 / 157,779 |
| 0.75 | 1,378.679790 | 1,378.909458 | 166,459 / 157,803 / 157,771 |
| 3 | 5,542.413100 | 5,546.126656 | 166,395 / 157,739 / 157,703 |
| 10 | 18,770.593241 | 18,810.580203 | 404,332 / 218,403 / 163,330 |

Against equal depth the quote gain was zero in all four trades. The first three cost an extra 8,656 gas and the last cost an extra 185,929. Against background-only liquidity the price improvement has to pay the following gas bill.

| WETH | Quote improvement USDC | Extra gas | Net USDC at 1 gwei | Net USDC at historical P50 | Break-even gwei |
|---:|---:|---:|---:|---:|---:|
| 0.066365203809953541 | 0.001793 | 8,656 | −0.014084 | −0.000989 | 0.112928 |
| 0.75 | 0.229668 | 8,688 | +0.213732 | +0.226876 | 14.411808 |
| 3 | 3.713556 | 8,692 | +3.697613 | +3.710762 | 232.920688 |
| 10 | 39.986962 | 241,002 | +39.544900 | +39.909503 | 90.455623 |

The 10 WETH trade ended at raw tick 200716, beyond the cap at 200840. The trader's signed transaction also closed the covered position and funded **44.798287 USDC** for the right holder. This helps explain the jump in gas. The ordinary equal-depth trade crossed the same range boundary and removed its active liquidity at that price through the pool's tick accounting. The three smaller trades kept the option live. The largest trade reached a different pool state, so its cost cannot predict the next trade's route.

Net gain equals ordinary USDC debit minus hooked debit minus extra gas times the fee in ETH and the common ETH mark. The [historical block](../fees/README.md) had 0.170223016 gwei base plus 0.005000001 gwei gas-weighted median effective tip. This rate reprices measured gas. Each local receipt paid 1 gwei, independently checked against the trader's native balance. Starting approvals, capital costs and the LP's counterfactual withdrawal are outside the trader's bill. A public router could split its order or use any other venue. Its ability and willingness to discover, simulate and route to this hook, sustainable order flow and incremental writer deposits remain unmeasured.

## Reproduce the private fork

The [protocol](PROTOCOL.md) fixed all quantities and alternatives in advance. The [archived block](../README.md) supplies the common close mark. The new pools, positions, funded trader and trades were created on local chain 31337. The swaps execute one local second after the separate Safe demo's transaction time so the background-only withdrawal can precede its spot receipt at the same comparison second. All twelve counterfactuals begin with the same live, unexercised series, and use the same EOA, recipient, PoolSwapTest entry point and exact-output parameters. Official Quoter debits agree with the manager Swap event, ERC-20 transfers and wallet changes. Quoter internal gas estimates are recorded separately.

The two ordinary alternatives sign identical transaction bytes at a given size. The parent state differs after the ordinary writer withdraws, so verify the transaction **and block hashes** in each receipt. The four sizes produce twelve executed branch receipts from eight distinct signed spot envelopes. The recorded finite-depth outcomes do not establish mainnet execution or public routing demand.

From the repository root with Foundry and the pinned submodules installed, verify the archived sample offline or generate a new sample with disposable local signers. Fresh addresses can affect calldata gas.

```sh
python3 research/rangecall-fork/routing/replay.py --verify research/rangecall-fork/routing/example.json
forge build --quiet
python3 research/rangecall-fork/routing/replay.py --save /tmp/rangecall-routing-new.json
```
