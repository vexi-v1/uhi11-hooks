# Can the fitted 134 bps reserve become a default?

The buyer fails the prespecified late-spot test in both windows, even before gas. Raising the auction reserve from 20 to 134 bps costs the buyer another 21.913682 USDC per eligible one-WETH offer across the 27 non-fit dates. The matched writer receives the same increment. November 15 was used to choose the higher price. The two surrounding windows offer a retrospective check on that choice.

| Fixed window | Offers | Buyer at 20 bps | Writer at 20 bps | Buyer at 134 bps | Writer at 134 bps | Buyer wins at 134 |
|---|---:|---:|---:|---:|---:|---:|
| Nov 5–18, excluding Nov 15 | 13 | −0.399090 | +0.399090 | −24.643746 | +24.643746 | 1/13 |
| Nov 19–Dec 2 | 14 | −1.643659 | +1.643659 | −21.392866 | +21.392866 | 1/14 |
| Pooled, excluding Nov 15 | 27 | −1.044422 | +1.044422 | −22.958104 | +22.958104 | 2/27 |
| Nov 15 calibration only | 1 | +19.777109 | −19.777109 | −0.947339 | +0.947339 | 0/1 |

Values are mean USDC per scheduled offer. All 27 non-fit offers cleared the historical path and distance checks, so each denominator also equals hypothetical sales **if the buyer accepts every ask**. Both prices won for the buyer on the same two dates. Twenty-four sales lapsed, one reached the cap, two exercised and zero were missed under that acceptance assumption. Exercise requires the previous block's signal before taking the following block's price. End-of-swap cap latching follows the original replay.

| Every non-fit cap or exercise at 134 bps | Ask USDC | Cash received USDC | WETH taken from range | WETH from spot | Buyer saving USDC |
|---|---:|---:|---:|---:|---:|
| Nov 12, cap | 28.418323 | 51.995775 | 0 | 0.750000 | +23.577452 |
| Nov 21, exercise | 22.399665 | 5.469144 | 0.631845 | 0.118155 | +1.926679 |
| Nov 22, exercise | 23.267188 | 0.080501 | 0.750000 | 0 | −20.440737 |

On Nov 22 the range still contained 0.956002 WETH. The holder only needed 0.75, leaving the remainder to the writer. The cap on Nov 12 produces the largest buyer gain. A Safe retaining the repriced demo's literal maximum of 24.484533 USDC would decline that day's 28.418323 USDC ask. Holding that maximum fixed across dates leaves **0/13** executable bids in the first window and **13/14** in the second. Counting misses as ordinary spot gives −10.181217 USDC per pooled offer. At the original 10 USDC maximum all 27 of the 20 bps bids could clear. A willing counterparty and sufficient funds and authorization for the premium, strike and remaining spot leg are still assumptions.

## What is measured

Each strategy ends with 0.75 WETH. Ordinary acquisition costs 0.75 times the late marginal USDC/WETH price. Option acquisition costs the actual integer Dutch ask plus strike for the WETH obtained from the range, less funded cash, plus the marginal cost of buying the shortfall. Lapse leaves the buyer with just the paid premium as an incremental cost. A cap can happen earlier; the holder keeps the cash until the late purchase at zero carry. The writer keeps common v4 liquidity fees and is compared at the same option exit to plain liquidity at identical ticks and size.

The scenario holds the marked execution price fixed for all spot quantities and excludes spot trading fees, slippage, trading-induced LP revenue, priority/order effects, gas, carry and external capital costs. Under these assumptions the buyer's difference and writer's difference cancel by construction. The [paired local fork](../rangecall-fork/joint/README.md) can produce two positive differences on the fitted day because the alternatives consume different quantities at finite depth. The 27-date test does not measure those execution effects or rule them out. To offset the 134 bps buyer deficit for these buyers would require average benefits of 24.643746 and 21.392866 USDC per offer in the respective windows before extra costs. No historical RangeCall sale or unobserved buyer valuation can be recovered from the ordinary v4 data.

## Reproduce

A follow-up replaced each required full or residual spot order with the lowest exact-output
quote from five existing pools. The 134 bp buyer still spent 22.918506 USDC more per offer
before gas. [Archived quotes and per-day outcomes](finite/README.md).

Run these commands from the repository root.

```sh
python3 research/rangecall-reserve/replay.py
python3 research/rangecall-reserve/replay.py --json
python3 research/rangecall-reserve/replay.py --check-rpc https://gateway.tenderly.co/public/mainnet
```

The offline run consumes the [Nov 5–18](../v4-holdout/results.json) and [Nov 19–Dec 2](../rangecall-v4/results.json) published 01:59 policies and the 28 additional terminal slot0 records in [marks.json](marks.json). Each record provides the date, first block at or after 23:59 UTC, block hash, timestamp and sqrtPriceX96. The optional archive check verifies chain ID, the previous block's timestamp and the terminal StateView value at the canonical block hash. The [protocol](PROTOCOL.md) fixes the selection, rules and success criterion. Integer auction amounts, exercise cash, physical WETH, residual WETH and strike on the fitted date are checked against the Safe examples. JSON suffixes USDC6 and Wei denote token atoms. Other USDC fields are high-precision marks.
