# Does a later bid pay both sides of the same native LP range?

**Waiting 26 minutes raised the writer's fee share from 26.5916% to 39.5916% and narrowed its eight-offer loss from 1.65 to 0.76 USDC per week.** At the higher share the November writer became profitable, earning 0.20–0.24 USDC per week, but its protected LP averaged 10.32–10.52 USDC less than ordinary liquidity held to the common weekly close. Neither half qualified both parties on all scheduled offers. [Frozen comparison](PROTOCOL.md) · [01:33 native results](../README.md)

Each row uses the original opening-selected NFT, native ticks, lot and floor. The columns show the lower fee endpoint and higher Aave carry, in USDC per included offer. The LP comparisons preserve each week's opening capital and liquidity. The cash sleeve holds 3.414368% of the initial capital in USDC and the remainder in ordinary liquidity.

| All offers | October four | November four | Pooled eight |
|---|---:|---:|---:|
| Writer mean net, 01:33 → 01:59 | −2.790 → −1.728 | −0.501 → +0.205 | −1.646 → −0.762 |
| Protected LP mean minus common-close ordinary, 01:33 → 01:59 | −15.139 → −16.137 | −9.620 → −10.320 | −12.379 → −13.229 |
| Protected LP mean minus common-close cash sleeve, 01:33 → 01:59 | −15.116 → −16.114 | −11.454 → −12.155 | −13.285 → −14.134 |
| Protected LP minus ordinary at the same exit, 01:59 | −0.702 | −0.904 | −0.803 |

At the common weekly close the late LP's worst wealth across eight offers still exceeded the ordinary LP's own worst by 18.496 USDC and the sleeve's own worst by 14.669. At the matching exit the late LP's mean and worst wealth were below both alternatives. All eight late offers had positive study inventory, cleared the native floor and landed at 01:59:11 UTC. Three also cleared the opening-price guard. An earlier bidder could have taken the offer before 01:59. Historical ordinary inventory documents available liquidity, not a funded insurance market.

**The funding time changed who received fees, while preserving every exercise.** Both entry rules reached the same three executions, at blocks 26,301,277 (Oct 29 opening), 26,414,513 (Nov 12) and 26,458,331 (Nov 19). Both saw two brief end-of-block price excursions during the Oct 22 term and one on Nov 19 recover before a confirmed exercise. Five terms expired. The late writer's eight-offer gross was +0.803 to +0.821 per week before dated gas (1.068) and foregone Aave income (0.496). Repricing release one canonical block later yields −1.024 to −1.006 net. Using 230,358 funding gas from the signed late fixed-range fixture in place of the common 167,485-unit estimate yields −0.782 to −0.764 at the exercise block. These are WETH marks for a hypothetical writer; liquidation and LP migration have their own costs.

| Which original positions kept enough liquidity? | Offers, Oct + Nov | October late writer | November late writer | Pooled late writer | Pooled LP vs common-close sleeve |
|---|---:|---:|---:|---:|---:|
| Through the policy's own release | 4 + 3 | −1.728 | −0.253 | −1.096 | −15.454 |
| Through scheduled calendar expiry | 3 + 2 | +2.211 | +1.000 | +1.726 | +0.186 |

The five positions retained to scheduled expiry pass the common-close LP mean and own-worst tests against both alternatives in November (two offers) and when pooled. This future information excludes two losing writer offers whose ordinary positions actually lasted until early exercise. Their exclusion was unknowable when underwriting. Even within these five, at the same exit the late covered LP averaged 2.520 below ordinary and 3.434 below the sleeve. No group or exit convention qualified both parties in both four-week halves. There was no observed payment or migration by a historical original holder.

The collection checks hashes from both published source ledgers and walks the same four ordered pool-event segments. Native tick liquidity certifies exact fees for 16 of 19 nonempty intervals; the other three use bounded active/crossing-block growth. The stored delta preserves distinct late entry blocks, native pre/post/remaining fees, and changed financing and release inputs. The results include paired per-week observations, normal and successor marks and higher funding gas. [Observations](observations.json.gz) · [Results](results.json.gz)

```sh
cd research/floorrange-week/standing/economics/late
python3 study.py compare | cmp - <(gzip -dc results.json.gz)
# UHI_ARCHIVE_RPC may point to an Ethereum archive supporting logs, calls and fee history.
python3 study.py capture --cache /tmp/uhi-native-archive | cmp - <(gzip -dc observations.json.gz)
```
