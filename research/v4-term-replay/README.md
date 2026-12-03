# Would a writer fund the floor on this pool?

Across 14 daily terms on Ethereum's unhooked USDC/WETH 0.05% v4 pool, a hypothetical FloorRange writer receiving 26.5% of range fees **gained 2.97–3.22 bp per term before costs**. The LP buying cover gave up the same average amount against exiting a plain range at the same time. Cover paid on November 20, when it improved the LP's outcome by 19.11–19.17 bp after its fee payments. The following results use actual pool states, prices and fee accrual. The auction, counterparties and trades are hypothetical. [Pool on Uniswap](https://app.uniswap.org/explore/pools/ethereum/0x4f88f7c99022eace4740c6898f59ce6a2e798a1e64ce54589720b7153eb224a7) · [Protocol fixed before aggregation](PROTOCOL.md)

**Sizing changes the decision.** At an illustrative 5% funding cost, using each day's observed starting liquidity to model fee dilution, the best affordable **all-in gas bill per filled term** was **0.1150–0.1445 USDC**. The lower fee estimate peaks at a 1,471 USDC opening LP deposit and the upper estimate at 1,650 USDC. Pricing signed demo transactions at those blocks’ base fees and median priority fees left **0.0280–0.0575 USDC per term** at the respective optimal sizes if another party settled. An underwriter paying for two separate closing transactions lost **0.0042–0.0337 USDC** in the original measurement. With the new single-transaction close priced at the first eligible settlement block, its result was **−0.0220 to +0.0075 USDC per term** at the same respective sizes. This narrow historical margin depends on who pays, inclusion costs and the assumed fills.

## Matched outcomes

All basis points below use opening LP value, with equal dollars per term. Opening, funding and exercise or expiry all refer to this pool's own chain state. On every day we weigh a plain LP, a covered LP and its underwriter at the same exit price. Every modeled term is included. There were **6,724 swaps** from funding through those exits, no donations and no observed zero active liquidity in the sampled states after funding, swaps or liquidity changes. None of the 14 days was trade-free. Nine terms have exact range fee growth and five have crossing-block bounds.

| Mean per daily term | Result |
| --- | ---: |
| Gross fees earned after funding | 18.34–19.26 bp |
| Writer's share of those fees | 4.86–5.10 bp |
| Extra principal paid to covered LP at matched mark | 1.89 bp |
| Writer profit before funding and gas | +2.97 to +3.22 bp |
| Covered LP versus plain LP before expenses | −3.22 to −2.97 bp |
| Plain LP ending value per 1,000 USDC opening value | 996.81–996.91 USDC |
| Covered LP ending value per 1,000 USDC opening value | 996.52–996.58 USDC |

Ending values include principal and post-funding fees. They omit pre-funding fees common to both LPs. On November 20, a 1,000 USDC starting position ended at 939.43–939.45 USDC plain and 941.34–941.36 USDC covered. The price was 1,610.37 USDC/WETH when the second price check passed at 18:48:11 UTC. The floor limited damage on that path while leaving the covered LP below its opening value. A second public archive endpoint reproduced the block hashes, slot0 and global fee growth at opening, funding, confirmation, exercise and day-end for this term. [Exercise block 26,458,196](https://etherscan.io/block/26458196)

| UTC opening | Swaps to exit | Gross fees, bp | Gross protection, bp | Writer P&L, bp |
| --- | ---: | ---: | ---: | ---: |
| 2026-11-19 | 585 | 25.42 to 27.72 | 0.00 | 6.74 to 7.35 |
| 2026-11-20 | 558 | 27.38 to 27.61 | 26.42 | -19.17 to -19.11 |
| 2026-11-21 | 648 | 32.98 | 0.00 | 8.74 |
| 2026-11-22 | 455 | 14.16 to 19.89 | 0.00 | 3.75 to 5.27 |
| 2026-11-23 | 538 | 21.98 | 0.00 | 5.83 |
| 2026-11-24 | 510 | 19.41 | 0.00 | 5.14 |
| 2026-11-25 | 599 | 25.68 | 0.00 | 6.80 |
| 2026-11-26 | 346 | 7.21 | 0.00 | 1.91 |
| 2026-11-27 | 416 | 16.95 | 0.00 | 4.49 |
| 2026-11-28 | 368 | 6.12 | 0.00 | 1.62 |
| 2026-11-29 | 562 | 20.31 to 23.12 | 0.00 | 5.38 to 6.13 |
| 2026-11-30 | 336 | 12.59 | 0.00 | 3.34 |
| 2026-12-01 | 458 | 12.65 | 0.00 | 3.35 |
| 2026-12-02 | 345 | 13.90 to 15.72 | 0.00 | 3.68 to 4.17 |

## What a bid can afford

The minimum mean fee share for a marginal writer to cover marked floor payments alone is **9.80–10.29%**. With 5% simple annual funding on the actual escrow for its funded hours, the mean financing bill is **1.18 bp** of deposit and the required share increases to **15.95–16.75%**. At a 10,000 USDC deposit with a 1 USDC gas bill, the required marginal share is **21.14–22.20%**. At 1,000 USDC the corresponding share is **67.87–71.28%**, above the fixture rate and the hook's 50% limit. These are historical equal-size break-evens, conditional on a fill in each term. An unfilled term transfers nothing. Selective fills could give a different result.

| Conditional sensitivity | Mean writer result, bp of opening deposit |
| --- | ---: |
| 25% fewer fees available, before funding and gas | +1.76 to +1.94 |
| 50% fewer fees available, before funding and gas | +0.54 to +0.66 |
| 5% funding and 1 USDC gas at 1,000 USDC, marginal fees | −8.21 to −7.97 |
| Same costs at 10,000 USDC, marginal fees | +0.79 to +1.03 |
| Same costs at 1,000 USDC, dilution at observed activation depth | −8.95 to −8.74 |
| Same costs at 10,000 USDC, dilution at observed activation depth | −2.28 to −2.19 |

**Capacity sensitivity, added after the initial run.** Translate each day's actual active liquidity at 01:33 UTC into the amount of opening capital that would supply that much liquidity at the chosen width. It ranged from 2,433 to 6,878 USDC, with a median of 6,189 USDC. This quantity measures active depth at that tick and time. It differs from the pool's total value and from its active depth at other ticks.

For an entrant of size S and equivalent active depth A, keep each day's gross flow fixed and multiply the marginal writer's fee income per dollar by A/(A+S). Keep the floor transfer and financing cost per dollar unchanged. This scenario holds depth at its activation value throughout each term. Adding a real LP would affect swaps, routing, prices and fee generation. A new hooked pool could attract a different flow altogether.

Under that scenario, the best mean **percentage** outcome with 5% funding and 1 USDC gas per term is still −2.17 bp, even on the upper fee bound, at about 8,214 USDC. For the **dollar** gas budget, maximize position size times mean pre-gas return after funding. Both objective functions have a monotone derivative after positive rescaling. Bisection located the separate gas-budget maxima, and a 1-USDC size grid from 1 to 30,000 reproduced both optima to the nearest dollar. Mean all-in gas below 0.1150 USDC would leave at least one positive-sized candidate in this specific cost model. Above 0.1445 USDC every tested economic size is unprofitable even using the upper fee bound. Local capital availability, uptake, risk aversion, tail losses, market movement between mark and liquidation, and actual transaction costs remain open.

## How the chain comparison works

- Before each UTC midnight, read the last block's slot0 and round its tick down to spacing 10. Deposit between −840 and +840 ticks from that center. USDC is currency0 and WETH currency1, so the higher raw tick is the WETH price floor. Set modeled funding to 01:33 UTC and escrow the floor price times maximum deliverable WETH (about 94% of opening LP value).
- Starting at 01:34 UTC, observe confirmed state strictly before each minute. Only a below-floor minute qualifies. Mark full exercise at the end of the first block on or after that minute if WETH is still below the floor. This common price is a mark. Historical exercise and executable liquidation at that mark have not been observed. Absent exercise, use the last block before midnight. The code searches persistent runs of below-floor block-end state rather than making a separate RPC request for every minute. A same-block drop and reversal gives no signal under this rule.
- Accumulate global fee growth only over fully in-range intervals. Fully out-of-range blocks earn zero. For a block that crosses a hypothetical boundary, use a narrower and a wider range bounded by initialized ticks in the previous block. Verify that no liquidity update in the block touched the ticks used for those counters. If a safe bound is unavailable, widen the affected end to zero or the full block's fee growth. Keep both token quantities until the common exit mark. For one crossing on November 20 the entire block span remains in the bracket. Swaps reconcile to terminal slot0 and active liquidity reconciles to the historical state after applying changes. [Uniswap v4 deployments](https://developers.uniswap.org/docs/protocols/v4/deployments) · [Uniswap v4 pool fee accounting](https://github.com/Uniswap/v4-core/blob/59d3ecf53afa9264a16bba0e38f4c5d2231f80bc/src/libraries/Pool.sol) · [December 2 single-day independent check](../v4-fees/README.md)
- Multiply gross fees by the hypothetical fee share and deduct the marked protection payment to get writer P&L. The covered LP receives the opposite transfer relative to removing the identical plain range. Funding and gas are added separately. A writer who keeps WETH after exercise remains exposed beyond the common mark. Funding sensitivity here stops at the matched exit and assumes timely recovery or financing of released assets. Historical prices do not show that a project-specific bidder would accept the fee share.
- The earlier exchange-price sample linked price paths to a modeled fee hurdle. Directly matching fees and exercise on this pool produces positive **marginal** writer P&L before costs, while the capacity check makes a 1-USDC lifecycle cost uneconomic. Both hypotheses can be tested against actual bids, chain-specific execution costs and depth in a purpose-built pool. [Earlier price-only study](../decision-replay/README.md)

## What those Ethereum blocks would have cost

The archived gas inputs for the separate calls come from `d5b50c4`; the combined settlement study uses `2b748f7`. A subsequent change to the pool-state reader reduced a successful guarded funding transaction in the matched fixture from 167,485 to 166,886 gas. The settlement and claim costs used below reproduced on that build. [Current hook results](../../docs/floorrange/RESULT.md#underwriter-settlement-and-final-claim)

This post-hoc calculation replaces the illustrative 1 USDC gas bill with locally measured gas units priced at each term's historical Ethereum blocks. Every row assumes a successful guarded fill at 26.5%, 5% annual carry and the same fixed-depth dilution as above. Each includes one reusable ERC-20 approval across 14 terms. Net amounts are means per filled term in USDC. Each end of the interval uses its own dollar-profit-maximizing opening LP deposit, 1,471 or 1,650 USDC.

| Priority fee | Who pays permissionless settlement? | Mean writer gas cost | Best mean writer profit after gas |
| --- | --- | ---: | ---: |
| Zero | Another party | 0.07999 | +0.03499 to +0.06448 |
| Observed block median | Another party | 0.08694 | +0.02804 to +0.05753 |
| 0.1 gwei | Another party | 0.12570 | −0.01072 to +0.01877 |
| 1 gwei | Another party | 0.53710 | −0.42212 to −0.39263 |
| Zero | Writer | 0.13167 | −0.01669 to +0.01280 |
| Observed block median | Writer | 0.14869 | −0.03371 to −0.00422 |

With a third-party settler, the historical block-median tip clears both fee bounds. The flat-tip break-even lies between **0.0766 and 0.1411 gwei**, depending on the fee bound. Raising all local gas measurements by 25% leaves 0.0063–0.0358 USDC per term at observed median tips. At 50% higher gas the result spans −0.0154 to +0.0141 USDC. Existing approval saves 0.00067 USDC per term at median tips. These small historical surpluses cover little additional cost for hedging or selling delivered WETH.

The local node signed and mined each call separately. The writer paid **46,487 gas** for approval, **167,485** for guarded funding and **118,777** for the final claim after full exercise. A second path with both fee currencies, unspent escrow and no exercise measured **99,429** gas for the final claim. The separate settler used **36,215** gas after full exercise and **355,813** at unexercised expiry, which required removing the remaining LP position. The second path's above-range expiry proxies all 13 unexercised terms. The November 20 exercise uses the full-exercise measurements. Each local path used mock ERC-20s. Gas can vary with token implementation, calldata and storage. The LP pays to exercise. The calculation excludes LP costs, deployment, failed bids, liquidation and any charge by the third-party settler. [Signed local receipt summaries](local-writer-gas.json) · [Local measurement](meter_writer.py) · [FloorRange settlement and claim](../../src/floorrange/FloorRangeHook.sol)

Price a separate funding call in the first block at or after 01:33 UTC, settlement in the first block after the matched exercise or at/after midnight, and claim in the next block. The first term uses the preceding block for approval. Each cost multiplies gas used by its block's base fee plus the selected priority fee, then by that block's WETH price in USDC from the same pool. The observed tip is the 50th gas-weighted percentile of effective priority fees in the chosen block. Zero tip is an optimistic cost bound. Neither tip guarantees timely inclusion. Two public Ethereum endpoints agreed on all 56 block hashes and base fees. The modeled calls never occurred on Ethereum. Actual acceptance of a price guard and fee share, available liquidity, execution time and hedge prices remain unknown. [Block rates and pool marks](gas-marks.json) · [Historical fee calculation](price_gas.py) · [EIP-1559](https://eips.ethereum.org/EIPS/eip-1559)

## Paying settlement and collecting in one transaction

The same 14 paths include one term with a full exercise and 13 terms that expired with their LP shares intact. Two local branches start with the same writer portfolio. The first puts the writer's separate `settleTerm` and `claim` into one block as two signed transactions. The second mines one signed `settleAndClaim` from that writer at the same height, timestamp and base fee. The events, final term state, and both tokens in the writer and hook match. [Signed sibling-branch measurements](atomic-writer-gas.json) · [Local meter](meter_writer.py)

| Exit path | Separate settlement | Separate claim | Combined call | Gas saved |
| --- | ---: | ---: | ---: | ---: |
| All shares exercised before expiry | 36,251 | 118,870 | 124,857 | 30,264 |
| No exercise, remove residual position at expiry | 355,849 | 99,522 | 401,704 | 53,667 |

The table below keeps each day's recorded Ethereum base fee, median priority fee and WETH/USDC mark. Every strategy pays for the same guarded funding action and one initial approval amortized over 14 terms. The net bounds include the same 5% simple carry and depth dilution, at the respective **1,471 and 1,650 USDC** optimal opening LP deposits. “Exit+1” is the first block after the recorded exercise or expiry exit. A later quote of gas is conditional on inclusion at that block. [Observed block marks](gas-marks.json) · [Offline arithmetic](price_atomic.py)

| Writer-paid strategy | Mean gas, USDC per term | Mean net at low / high fee bounds, USDC |
| --- | ---: | ---: |
| Original separate calls at exit+1 and exit+2 | 0.14869 | −0.03371 / −0.00422 |
| Current separate calls at exit+1 and exit+2 | 0.14874 | −0.03376 / −0.00427 |
| Current separate calls, both priced at exit+1 | 0.15309 | −0.03811 / −0.00862 |
| Combined at exit+1 | 0.13693 | −0.02195 / +0.00754 |
| Current separate calls, both priced at exit+2 | 0.14913 | −0.03415 / −0.00466 |
| Combined at exit+2 | 0.13393 | −0.01895 / +0.01054 |
| Another party pays settlement, writer claims at exit+2 | 0.08697 | +0.02801 / +0.05750 |

Using the same exit+1 price for both structures isolates a saving of **0.01616 USDC per term** from combining calls. Against the current separate calls on successive blocks, the saving was **0.01181 USDC**. Only the upper fee bound crosses break-even with the writer paying for settlement. A different party paying for this action would reduce the writer's own cost further. These estimates assume funded terms and timely transactions. No closing transaction in this model was sent to Ethereum.

## Reproduce

From the repository root, run Python with public access to an archive-capable Ethereum mainnet JSON-RPC service. The default uses Tenderly's public gateway. The script requests logs in 1,000-block chunks, limits concurrent workers to four, caches immutable block-number queries and verifies an anchor block hash and the ordered event digest. The full check used roughly 300 cached responses. Changing providers for an independent replication requires a fresh cache.

```sh
python3 research/v4-term-replay/replay.py
python3 research/v4-term-replay/replay.py --json
python3 research/v4-term-replay/price_gas.py
```

Each daily record contains exact block numbers, marked prices, escrow, matched LP ending values, fee bounds, exercise, liquidity checks and funding duration. [Machine-readable results](results.json)

To remeasure the signed gas-unit samples, run the command below with a new output path. It uses the [local demo’s Foundry and solc dependencies](../../demo/floorrange/README.md).

```sh
python3 research/v4-term-replay/meter_writer.py /tmp/floorrange-writer-receipts-new.json
```


To reprice the atomic comparison using the committed receipts and block marks, run `python3 research/v4-term-replay/price_atomic.py`. To remeasure the sibling branches locally, run `python3 research/v4-term-replay/meter_writer.py --atomic /tmp/floor-writer-atomic.json` with a fresh output filename. Local account and transaction hashes can change on each run.
