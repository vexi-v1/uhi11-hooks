# What an active buyer changes in RangeCall

On 13 price-eligible daily ETH paths after our earlier study ended, an unattended RangeCall buyer received zero. The pool-price proxy never reached the cap. Two rights expired above the strike. A buyer prepared to exercise one minute before expiry would have received an average **12.73 basis points (bp)** of the opening base value, including the marked value of the base bought. The fixture's hypothetical mid-auction premium was **51.01 bp**. In a second, earlier sample the same policy received **43.01 bp**. These are conditional payoffs. Neither window establishes a bid, a profitable customer segment or a fair market price.

## Paired results

Every principal comparison uses a plain LP with the same liquidity range removed at the same time and marked at the same spot. One bp is 0.01% of the initial position value. Each daily term starts at equal normalized size. Every daily term has its own balance sheet. Successive days can share market conditions.

| RangeCall result | Nov 19–Dec 2, 2026 | Same dates, 2024 |
| --- | ---: | ---: |
| Eligible days / offered | 13 / 14 | 14 / 14 |
| Automatic cap latches if unattended | 0 | 2 |
| Unlatched rights expiring above strike | 2 | 1 |
| Manual purchases under scheduled policy | 2 | 1 |
| Earlier automatic-terminal-cash model, gross bp | 2.63 | 36.98 |
| Shipped right, unattended holder, gross bp | 0.00 | 36.15 |
| Shipped right, scheduled physical exercise, gross bp | 12.73 | 43.01 |
| Buyer net at 51.01 bp, scheduled policy | −38.28 | −8.00 |
| Seller gain over same-close plain LP, scheduled policy | +38.28 | +8.00 |

The gross column gives the equal-weight mean **break-even premium** for each buyer policy before costs. The seller receives the premium and gives up the buyer's gross exercise or latch value. On days without a buyer the right stays unsold and both sides' incremental transfer is zero against a matched exit. These records give no fill-rate estimate. The 2026 scheduled-policy payoff even fell below the example series' configured auction reserve of 20.40 bp. In 2024 the same reserve was below the mean payoff. A buyer's ability to monitor and fund physical exercise and the choice of window both change the result.

### What funding a floor would cost

FloorRange uses the same 14 paths per window, conditional on a funded term. An LP exercises at the next minute open after a below-floor close if that open is still below the floor. The counterparty comparison values delivered base at that same spot. The calculation does not establish that a buyer could liquidate that inventory at the mark. Initial escrow is **93.92% of the LP's starting deposit value**.

| FloorRange result | 2026 | 2024 |
| --- | ---: | ---: |
| Exercises under first-close policy | 1 / 14 | 0 / 14 |
| Mean extra principal received vs plain LP, bp of deposit | 0.34 | 0.00 |
| Mean corresponding underwriter loss before fees, bp of escrow | 0.36 | 0.00 |
| Gross range fees needed to cover that loss at a 26.5% share, bp of deposit per offered term | 1.29 | 0.00 |
| Perfect-timing upper bound on mean principal transferred, bp of deposit | 14.23 | 0.00 |
| Gross range fees corresponding to that upper bound, bp of deposit | 53.68 | 0.00 |

The upper bound was added **after** observing the single small exercise. It marks a full exercise at each day's lowest live trade, an opportunity known in hindsight. The largest transfer at such a trough was **2.12% of escrow**. The difference between 1.29 and 53.68 bp shows why a hurdle estimated from immediate exercise at a small floor breach cannot price protection for a holder who may wait. A gap beyond the sampled paths can produce a larger loss.

If a range earns total marked post-fill fees **F** through the matched exit and the floor transfers principal value **D**, the LP's incremental value is **D − 0.265F** and the underwriter's is **0.265F − D** before expenses. The fee threshold is **mean(D) / 0.265** for equal starting deposits. A required funding return on escrow adds to the underwriter's numerator. We did not observe the range's v4 fee growth or underwriter bids. Exchange trading volume supplies neither. The two small windows support publishing the funding hurdle and exercise receipts. A revenue or adoption claim would require measured range fees and quotes from willing counterparties.

## Design and provenance

- **Data.** Binance's official ETHUSDT spot one-minute OHLC archives, 1,440 consecutive bars per UTC day, 40,320 bars in total. The previous ETH daily replay ended November 15, 2026 and assumed an automatic terminal cash claim on uncapped paths. The main window starts November 19. The same dates in 2024 predate that study's ETH sample and provide a separate historical check. We fixed the market, dates, daily frequency, exercise rules and fixture parameters before computing these results. These retrospective samples are too short to estimate rare losses or independent probabilities. [Binance public data and file checksums](https://github.com/binance/binance-public-data) · [Archive directory](https://data.binance.vision/?prefix=data/spot/daily/klines/ETHUSDT/1m/)
- **Auction and timing.** The normalized spot starts at one at 00:00 UTC. RangeCall opens then with strike and cap at relative ticks +200 and +690, an auction from 01:00 to 02:00, a 20 bp reserve on strike notional and expiry at the next midnight. An assumed bid at 01:30 uses the midpoint of the fixture's Dutch price curve. We screen out prior bar highs touching the strike. At the bid, the floored pool tick must be at most +150, so prices strictly below tick +151 pass the distance test. The hypothetical pool mirrors exchange prints and uses a continuous normalized tick grid. On-chain grid alignment, stale fee growth, lot size, order sequencing and available liquidity may change eligibility. [RangeCall fixture](../../test/rangecall/RangeCallFixture.sol) · [Auction and settlement rules](../../docs/rangecall/SPEC.md)
- **Payoff.** A live cap touch locks the claim before expiry. In the earlier-model counterfactual an uncapped buyer receives the terminal cash claim, using the last trade as the boundary mark. In the shipped passive policy it lapses. The managed holder checks the 23:58 minute close and models a guarded full purchase at the 23:59 open if both prices exceed strike and no earlier cap latched. The holder receives the cash claim plus remaining base valued above its strike cost. A cap at the opening print takes precedence. A later cap can still latch if no purchase occurs. We approximate the hook's cash claim by quote collected less strike times base sold, bounded below by zero and above by the full-range cap. The model uses continuous token amounts and omits on-chain integer rounding. [RangeCall scenario and ledger assertions](../../test/rangecall/RangeCallScenario.t.sol)
- **Floor.** Range boundaries are relative ticks −840 and +840, with the lower price as the floor. Deposit at the opening spot and model an underwriting fill at 01:33 at the fixture's 26.5% fee split. Below the floor all principal is base, so the gross transfer at exercise equals the maximum base quantity times the difference between floor and spot. The fee hurdle uses marked fees, proportional to the fee split. A capital provider that holds acquired base past exercise incurs additional market exposure. [FloorRange scenario](../../test/floorrange/Scenario.t.sol) · [FloorRange specification](../../docs/floorrange/SPEC.md)
- **Scope.** The scheduled paths assume the holder can submit an exercise on time and meet its funding requirement. The common spot is a valuation mark. Execution timing, depth and liquidation cost on external venues are unobserved. The calculation excludes gas, slippage, trading costs, the cost of financing each side and market impact. The same-close plain LP comparison cancels common fees for RangeCall. A position held to another exit time has a different benchmark. Centralized exchange highs and lows do not verify individual pool swaps or fills. The actual Foundry scenarios separately verify deterministic hook execution. [Foundry scenario comparison](../../scripts/compare_scenarios.py)

## Reproduce

From the repository root, run the following with Python 3.9+.

```sh
python3 research/decision-replay/replay.py --daily
```

The first run retrieves 28 public ZIPs and their SHA-256 checksum files. Later runs use the local cache. Pass `--cache DIR` to choose a location. The script checks timestamps, daily coverage, OHLC consistency and each ZIP's checksum. A pinned hash of the ordered date/checksum pairs for each window detects later archive revisions. No credentials or third-party Python packages are required.
