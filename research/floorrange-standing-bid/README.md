# Would a WETH buyer prefer underwriting a floor to posting a funded v4 buy range?

**On one of 28 dates the underwriter received 0.529607 WETH when the standing bid withdrew entirely in USDC.** The buyer could still buy that quantity on an existing v3 pool at midnight with its remaining cash. Across all dates a fully funded FloorRange writer finished an estimated **0.120–0.147 USDC per term behind** the funded ordinary bid after repricing both investors' measured gas at the historical block fees. The ordinary bid led in the first fortnight, and the writer led in the second. A buyer with an actual WETH delivery deadline must consider when the protected LP exercises, which pools it can access and whether it can trade again. [Fixed comparison rules](PROTOCOL.md) · [Signed comparisons on the official v4 PoolManager](local/README.md)

Both investors begin each term with the quote collateral required to underwrite the same 1,000 USDC LP. The ordinary buyer supplies that cash in one tick spacing immediately below the floor price. Traders convert its USDC continuously as ETH falls and can convert the position back if ETH rises. Once a confirmed block ends fully in WETH, the buyer withdraws after the next block's swaps. The underwriter receives WETH when the protected LP exercises under the existing first-confirmed-minute rule. We retain all acquired WETH and fees until the common midnight mark. Each date starts a new portfolio. [All 28 paths, fee inputs and terminal states](observations.json)

| Quantity or mean USDC per offer | Nov 5–18 | Nov 19–Dec 2 | All 28 |
| --- | ---: | ---: | ---: |
| Average initial collateral, USDC | 939.37 | 939.38 | 939.37 |
| Dates paying WETH principal, writer / ordinary | 2 / 1 | 1 / 1 | 3 / 2 |
| Total WETH principal bought, writer / ordinary | 0.950834 / 0.421437 | 0.581663 / 0.581953 | 1.532496 / 1.003391 |
| Writer minus ordinary, principal at midnight | −0.186041 | −0.033651 | −0.109846 |
| Writer fees marked at midnight | 0.404266–0.424265 | 0.486134–0.510519 | 0.445200–0.467392 |
| Ordinary bid fees at matched prices, modeled | 0.289565 | 0.314194 | 0.301879 |
| Writer minus ordinary, including fees | −0.071340 to −0.051341 | +0.138288 to +0.162673 | +0.033474 to +0.055666 |
| Writer minus ordinary, including historical gas sensitivity | **−0.365659 to −0.339371** | **+0.071730 to +0.099688** | **−0.146965 to −0.119842** |
| Writer minus ordinary at 1 gwei | −0.622222 to −0.584782 | −0.360976 to −0.306305 | −0.491599 to −0.445544 |

The narrow order traded inside its range on eight dates. A full conversion survived through the next-block removal on November 5 and 20. November 14 also finished a block fully converted, but at the next block the range was back in USDC. The other five visits ended in USDC with no confirmed full-fill signal. In both persistent fills the ordinary investor bought marginally more WETH principal than the underwriter because its curve executes at or below the floor.

**What if the buyer needs the missing WETH?** On November 14 the ordinary bid ended block 26,415,751 in WETH. Its withdrawal in block 26,415,752 returned 939.557226 USDC of principal. The modeled LP exercised at block 26,415,846 and delivered 0.529607099066283729 WETH to the writer. At the shared terminal mark the writer trailed by 3.110402–3.226701 USDC including modeled fees before gas. As a follow-up we priced the entire missing quantity at the common terminal block on all five venues used in the other WETH studies. The direct historical v4 pool quoted 947.705855 USDC, exceeding the ordinary buyer's principal by 8.148629. The v3 0.01% pool quoted 936.813802, leaving **2.743424 USDC** before either investor's fees and the cost of the additional swap. This follow-up uses static historical quotes. It provides no guarantee of an earlier fill or actual customer participation. [Block-pinned quantity and venue quotes](top-up.json)

## Four transaction scenarios on local v4

A separate base-as-currency0 fixture gave the two wallets exactly 77.251393 QUOTE each. On the drop to 0.75 the ordinary buy range withdrew 84.104566 BASE, while the underwriter claimed 84.028154 BASE and 0.002003 QUOTE. On a separate branch the market rebounded to the middle of the bid range before the next-block withdrawal. The ordinary buyer then received 42.068055 BASE and 38.640189 QUOTE, while the LP still delivered almost the full lot to its writer. On the flat path the underwriter's 0.007954 QUOTE fee advantage required 319,330 more gas to fund and settle its own position. All four branches include the funding transactions, actual wallet debits, both investor exits and the matched underlying LP. [Signed transactions, funding costs and reversal](local/README.md)

## Fee and capital assumptions

The historical underlying LP has identical capital, ticks and assumed price path in both alternatives. The additional ordinary bidder supplies a separate narrow position in the ordinary branch. Maintaining the same quotes can require considerably more input. On November 20 the added order alone required approximately **943.13 USDC** of additional gross input at the common mark on the affected swaps; those swaps actually had only **300.35 USDC** of total gross input. A fixed-flow trade with that new position could stop at an entirely different price and never trigger the modeled purchase or the LP's exercise. The signed synthetic drawdown similarly required an additional 84.104566 BASE to reach the same marked price.

For the fixed price path the broad LP receives its liquidity times the original pool's estimated fee-growth endpoints. The writer earns its 26.5% share. Repricing the broad fee in each original token incorporates WETH moves between exercise and midnight. For the narrow position, intersect each ordered swap's price movement with the band, apply the canonical v4 principal formulas for its exact liquidity, and estimate the input fee on the required flow. All affected swaps emitted a combined 625 ppm fee, including 125 protocol pips. The narrow estimate uses continuous fee allocation before per-step and per-wallet rounding. Holding prices fixed does not imply the same trader orders. Applying the previous study's depth-dilution discount only to the underlying fee produces a pooled gross writer difference of **−0.019542 to +0.000069 USDC**. The token-principal results and execution timing are the same.

Both investors reserve the same starting capital until midnight in this desk-budget comparison. At 5% simple annual financing the common opportunity cost averages 0.120371 USDC per term and cancels in the difference. A buyer that can redeploy assets early faces a different capital cost. The writer actively settles and collects its claim. We use the BASE0 local signed gas units, including one approval per investor per fortnight, as proxies for historical BASE1 WETH/USDC calls. The ordinary order uses its actual observed removal block; expired orders use the first midnight block and the last pre-midnight price. For a bid that traded and returned to USDC, we price both the measured all-quote removal and the measured mixed removal because that exact fee state was not signed in the local fixture. These two values are sensitivity examples. Funding timing, other callers paying settlement, gas prices, actual calldata and wallet type can change the result. [Original writer gas marks](../v4-term-replay/gas-marks.json) · [Additional withdrawal blocks](withdrawal-rates.json)

## Reproduce

The first three commands use committed evidence. The fourth checks all 15,615 original swaps from the two archive caches using the published event digests. The last two optionally refresh three withdrawal fee observations and the missing-quantity spot quotes from an Ethereum archive. Python 3 and Foundry are required for the signed and Quoter checks.

```sh
python3 research/floorrange-standing-bid/study.py
python3 research/floorrange-standing-bid/top_up.py
python3 research/floorrange-standing-bid/local/replay.py --verify research/floorrange-standing-bid/local/receipts.json
python3 research/floorrange-standing-bid/capture.py --first-cache "$FIRST_CACHE" --second-cache "$SECOND_CACHE"
python3 research/floorrange-standing-bid/rates.py /tmp/new-standing-bid-rates.json
python3 research/floorrange-standing-bid/top_up.py --refresh /tmp/new-standing-bid-top-up.json
```

Use `study.py --json` to obtain the 28 portfolios, gas sensitivities and gross input by date. Local replay and hypothetical portfolios do not establish a willing underwriter or a clearing fee share on a live FloorRange market.
