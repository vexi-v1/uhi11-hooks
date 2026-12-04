# Does finite spot depth rescue the 134 bps reserve?

No. Across the 27 non-fit offers, a buyer accepting the 134 bps auction and procuring 0.75 WETH spent **37,886.372999 USDC** across the modeled alternatives. Waiting for late spot cost **37,267.573346 USDC** using the cheapest of the five fixed v3/v4 direct-pool quotes. The difference is **−22.918506 USDC per offer** before gas. Replacing marginal marks with finite quotes improves the buyer result by only **0.039599 USDC per offer**.

| UTC offers in 2026 | Count | Late spot | Option at 20 bps | Saving at 20 | Option at 134 bps | Saving at 134 |
|---|---:|---:|---:|---:|---:|---:|
| Nov 5–18, excluding fitted Nov 15 | 13 | 1,511.958967 | 1,512.358056 | −0.399090 | 1,536.602712 | −24.643746 |
| Nov 19–Dec 2 | 14 | 1,258.007627 | 1,259.574917 | −1.567290 | 1,279.324124 | −21.316497 |
| Pooled | 27 | 1,380.280494 | 1,381.285318 | −1.004823 | 1,403.199000 | −22.918506 |

Amounts are mean USDC per offer, with positive savings favoring the right. Each strategy gets exactly 0.75 WETH. The option total includes the fixed-time auction premium, actual-size modeled strike less funded cash and the quoted external spot shortfall. Both reserves beat late spot on two of 27 dates. These counterfactuals assume a funded buyer accepts every eligible bid.

**Only two dates change the savings.** On all 24 lapse dates the standing policy buys 0.75 WETH at the same late block in both alternatives, before the series expires. On November 12 the cap latched at block 26,398,978. Both strategies still obtain all 0.75 at the fixed late block 26,402,305. The option holder keeps the earlier cash until purchase at zero carry. Identical venue, amount and block give identical spot cost within each pair. In the first window these are the only outcomes.

| Exercise date at 134 bps | External winner for full / shortfall | Full 0.75 cost | External shortfall WETH | Shortfall cost | Whole option cost | Saving | Improvement vs marginal |
|---|---|---:|---:|---:|---:|---:|---:|
| Nov 21 | v3 100 ppm / v3 100 ppm | 1,262.268254 | 0.118154901155395536 | 198.833569 | 1,259.875145 | +2.393109 | +0.466430 |
| Nov 22 | v3 500 ppm / no spot leg | 1,290.707768 | 0 | 0 | 1,310.545770 | −19.838002 | +0.602735 |

The full order received its best direct quote from v3 100 ppm on 21 days and v3 500 ppm on six. The difference from the v4 marginal mark includes cross-venue prices, fees and size impact. As a sensitivity, restricting the outside option to the canonical v4 pool gives pooled savings of **+0.939612 USDC at 20 bps** and **−20.974070 USDC at 134 bps**. Allowing the prespecified alternatives changes the apparent pooled sign for 20 bps. The 134 bps buyer fails both windows under either venue universe.

## Evidence and limits

All **140 exact-output quotes** succeeded across five candidates for each full order and five for the one positive shortfall. Each call uses the official Ethereum Quoter at the same canonical late block hash for both alternatives; the two exercise dates both use 23:59:11 UTC. The capture checks the header number, hash, timestamp, archived v4 slot0, v4 PoolManager binding and v3 factory and pool bindings. The fictional RangeCall inventory and its cash and strike amounts come from the [original reserve replay](../README.md). These are end-of-block quotes. Next-block execution, gas, public order routing and buyer demand remain unobserved. The ordinary pools used for spot are external to the hypothetical writer. Their quotes cannot price the same-liquidity plain writer's portfolio or establish a joint buyer/writer surplus.

The [selection protocol](PROTOCOL.md) fixes the five venues, whole-order sizing and tie-break before capture. The [raw amounts](quotes.json) are integer USDC atoms for each amount in WETH wei. Recompute offline, emit all per-date costs, or capture fresh evidence to a new file. The historical capture also needs Foundry's `cast` and archive access. [Canonical v3 contracts](../../rangecall-fork/v3/README.md) · [Canonical v4 contracts](../../rangecall-fork/README.md)

```sh
python3 research/rangecall-reserve/finite/quote.py
python3 research/rangecall-reserve/finite/quote.py --json
python3 research/rangecall-reserve/finite/quote.py --v4-only
python3 research/rangecall-reserve/finite/quote.py --refresh /tmp/rangecall-finite-new.json
```
