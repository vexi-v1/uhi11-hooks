# What changes when each listing pays its own block's gas price?

The November writer needed an equal fill probability of **5.08%** across the 27 non-calibration offers to cover its measured incremental gas. The earlier pilot-price estimate was **21.77%**. Using each date's fee and WETH mark explains most of the change. Adding signed writer/ordinary exit gas to the dated calculation raises the threshold from 4.98% to 5.08%. October had no break-even rate in either fortnight. These are thresholds conditional on acceptance of a modeled offer. Neither cohort supplies an observed fill probability. [Prespecified protocol](PROTOCOL.md) · [Original pilot comparison](../ECONOMICS.md)

| Dates | Eligible / listed | Pilot, zero sold-exit difference | Dated, zero sold-exit difference | Pilot, measured exits | Dated, measured exits | Dated net if all eligible fill, USDC/listing |
|---|---:|---:|---:|---:|---:|---:|
| Oct 8–21 | 13/14 | None | None | None | **None** | −4.612 |
| Oct 22–Nov 4 | 13/14 | None | None | None | **None** | −8.088 |
| Oct 8–Nov 4 | 26/28 | None | None | None | **None** | −6.350 |
| Nov 5–18 excluding Nov 15 | 13/13 | 50.94% | 11.15% | 60.05% | **11.93%** | +0.340 |
| Nov 19–Dec 2 | 14/14 | 14.21% | 3.56% | 14.74% | **3.60%** | +1.597 |
| Nov 5–Dec 2 excluding Nov 15 | 27/27 | 21.77% | 4.98% | 23.15% | **5.08%** | +0.992 |
| Nov 15 pilot | 1/1 | None | None | None | **None** | −19.885 |
| Nov 5–Dec 2 including Nov 15 | 28/28 | 64.01% | 18.45% | 76.56% | **19.58%** | +0.246 |

Each column includes the curator's series opening and the covered-minus-ordinary deposit cost on every listing. Unfilled positions use the matched Safe's batched close and redemption. If only the gas price assumptions change with measured exits held fixed, extrapolating the pilot's rates raises the November threshold by **18.07 percentage points**. Against the originally published pilot/zero-sold-exit estimate, the difference is **16.69 points**. The early November half including the pilot has no break-even fill probability under all four models. [Calculator](study.py) · [Signed unfilled recovery](../receipts.json.gz) · [Signed sold lifecycle branches](../sold/receipts.json.gz)

## Which action paid the fee?

At the fixed one-WETH pilot size, covered and ordinary Safe exit gas differed by **+144,679** on lapse, **-46,232** after a cap and **-98,547** after a physical exercise. A lapse requires closing and redeeming. After a cap or an exercise, the triggering swap or the holder's exercise already removed the liquidity. The writer then redeems the closed position. Costs charged to the swapper or holder are outside the writer's bill. These receipt gas units are applied to the same outcome classes across dates; wallet setup, storage, asset mix and transaction inclusion may differ in production.

We price opening and deposit at the published last block before midnight. A no-bid series is recovered at the first block at or after 02:00 UTC. A sold, expired series is recovered at the first block at or after the following midnight. For an exercise or cap, recovery uses the direct child of the triggering block. Token transfers and ordinary LP capital still use the previously published common mark, including the first cap-crossing swap. A real ordinary LP that waits for the child to remove its position may realize a different token mix or valuation. The child mark here converts native gas to USDC. The pilot/measured control values all sold exits at the pilot's physical closing child, the pilot's observed sold recovery horizon.

Unfilled recovery, including the universal opening and incremental deposit cost, averaged **0.053070 USDC** across November's 27 non-fit dates. The same receipts cost **0.245261** using the pilot rates. Across all 56 dates this dated expense ranged from **0.019782** on November 28 to **3.724888 USDC** on October 30, including 2.427146 at open and 1.297742 at 02:00 on the latter date. Three dates exceeded the pilot unfilled cost. October's first and second fortnight averaged **0.085765** and **0.375546 USDC** respectively.

One candidate listing rule used only the last two available UTC openings. Listing after a flat or falling day reduced the 55-date writer loss from 2.746 to 0.538 USDC per calendar day at full eligible fills, and still lost 0.321 USDC at 50% fills. None of its 28 eligible non-pilot offers beat the ordinary alternatives for both the writer after costs and the buyer before gas on the same date. [Prespecified listing rule and daily outcomes](opening/README.md)

## Fill timing and the two early voids

The calculator fixes the exact number of completed sales and ranks each eligible date by its measured writer transfer plus avoided unfilled recovery minus sold-exit cost. At the same fill count the October pooled range is **13 fills, −8.757 to +2.177 USDC per listing** and the November non-fit range is **14 fills, −1.096 to +2.174**. The worst selection is still negative with 21 of 27 November offers filled. At 22 fills it turns positive. A buyer selecting profitable rights can produce a different outcome than a common independent probability.

October 20 and 24 entered their ticks before the auction bid. The additional sensitivity values a refund at each first-entry block's direct child, 26,230,421 and 26,259,084. The operative input fee rates were 0.316401813 and 0.058327257 gwei there, versus 0.207190035 and 0.030000000 gwei at the corresponding auction deadlines. The ordinary and covered token mix at early entry can differ from the unfilled pilot. On the full October cohort the net with every eligible date filled was **−6.350024** per listing with the deadline proxy, **−6.350945** with that same recovery gas repriced at earliest confirmed entry, and **−6.348406** with zero incremental recovery on the two early voids. All three retain October's failure to break even at any equal fill probability. [October 20 first entry](https://etherscan.io/tx/0x012d4855876e2f716b3f30b17d1bf05014c01c4452048c217ab0af7068a97b0b) · [October 24 first entry](https://etherscan.io/tx/0xd5cc4b764091850c44c7ed8cbf99d0064dd5626514c4213ed169a665db3f4e16)

## Reproduce

The compact archive stores **168 distinct action blocks**, their hashes and parent hashes, contemporaneous StateView prices and header base fee plus gas-weighted P50 priority fee. Four prespecified half-window checks independently reaggregated **1,549 included transaction receipts**. The original pilot opening and cutoff prices reconcile to the earlier pilot fee capture. This measures historical inclusion costs for an already included transaction and gives no inclusion guarantee. [Compact fee observations](observations.json.gz) · [Archive capture](capture.py)

```sh
python3 research/rangecall-fork/unsold/dated/study.py > /tmp/dated-listing-costs.json
jq '.cases.datedMeasured.novAllExFit' /tmp/dated-listing-costs.json
python3 research/rangecall-fork/unsold/dated/capture.py /tmp/dated-archive.json.gz --cache /tmp/uhi-dated-fees
python3 research/rangecall-fork/unsold/dated/capture.py /tmp/dated-cached.json.gz --cache /tmp/uhi-dated-fees --rpc cache-only
cmp /tmp/dated-cached.json.gz research/rangecall-fork/unsold/dated/observations.json.gz
```
