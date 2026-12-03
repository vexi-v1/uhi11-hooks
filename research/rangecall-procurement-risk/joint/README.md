# Would both parties take the same 20 bp offer?

**No fixed pair of downside-risk weights made both sides strictly prefer the original asks in both fortnights.** This failure comes from the buyer in the first 13 days. The writer preferred selling to both ordinary LP alternatives throughout the tested range of writer preferences. The second fortnight alone supported a mutually beneficial trade for an entry-cash-constrained buyer. The first and second windows share the same rule, one-WETH writer notional, 0.75-WETH procurement target and 20 bp reserve. Only the date and resulting market inputs change. All findings assume the proposed right can actually be sold. [Precommitted design](PROTOCOL.md)

The buyer weighs average procurement cost against the mean of their own strategy's three largest budget overruns in a fortnight. The writer independently weighs average wealth against their own three lowest returns. In the pooled 27-date sample each tail contains six days. Weight 0 is average-only and weight 1 is tail-only. Buyer cost is normalized by the executable-size bid quote for 0.75 WETH, writer wealth by the bid value of one WETH. The buyer alternatives are waiting and spending the exact same USDC premium on early spot, then buying the remainder. The writer alternatives are one full ordinary position and selling just enough WETH to raise the same cash, then funding the remaining ordinary position. A separately reported buyer can also purchase the full target early. Each row compares complete policies chosen before the later price is known. [Buyer cash and venue quotes](../README.md) · [Writer holdings, fee bounds and early exit](../../rangecall-reserve/writer-buffer/README.md)

| Dates | Restricted buyer weights that win | Fully funded buyer weights that win | Writer weights that win against both LPs | Joint result |
|---|---:|---:|---:|---|
| Nov 5–18, excluding Nov 15 (13) | None | None | All | No pair |
| Nov 19–Dec 2 (14) | Greater than 19.81%, through 100% | None | All | Restricted buyer only |
| All 27 dates pooled | Greater than 42.1550%, through 100% | 42.1550% to 43.0801%, both ends open | All | Pooled data conceal the early rejection |
| Both fortnights separately, same pair | None | None | All | No pair |

The first fortnight had 12 lapses and one cap. On every date the right-holder and the waiting buyer still had to buy the same 0.75 WETH at close. The cap paid on November 12, when late spot was already below the original budget. Against waiting, the right cost **2.35 bp more on average** and **28.48 bp more on its three worst days**. The entire line between those endpoints loses. The premium-sized early spot alternative also wins at both endpoints. Writer preferences, common fees and the weight placed on writer downside cannot overturn this inequality.

The second fortnight's restricted buyer gives up 11.80 bp of mean cost versus the premium-sized spot control and gains 47.79 bp on its worst three dates. A fully funded buyer who can buy early would require a buyer weight below 8.40% to prefer the right to the certain bid-time cost, incompatible with the restricted buyer's minimum 19.81%. The cash-buffer writer comparison binds first in the early sample, offering +1.35 bp at mean-only and +19.76 bp at tail-only. Subsequent cap reversal determines the relative value of exiting versus keeping an ordinary position, but the writer's yes/no decision at zero cost remains the same under both holding policies.

## How much cost could each party afford?

Each entry is the **same incremental USD cost per scheduled offer** that can be absorbed by that party while still beating both alternatives. These are risk-adjusted break-even costs. Strict preference requires spending less. A negative value is the minimum separate dollar subsidy needed just to reach the comparison. It is not an executable premium change. Repricing the right would require new equal-cash spot and reduced-liquidity quotes on both sides. No such change is assumed here.

| Buyer or writer tail weight | 14-day restricted buyer | 14-day writer | Restricted buyer, both windows | Writer, both windows |
|---:|---:|---:|---:|---:|
| 0% | −1.500 | 1.563–1.565 | −1.500 | 0.276 |
| 50% | 2.251 | 2.533–2.536 | −2.272 | 2.229 |
| 90% | 5.198 | 3.322–3.325 | −3.694 | 3.322–3.325 |
| 100% | 5.929 | 3.521–3.523 | −4.045 | 3.521–3.523 |

For example, in the second fortnight a 50%-tail buyer and a mean-only writer could absorb up to **2.251 USDC for the buyer and 1.563 USDC for the writer** on the lower fee bound, totaling 3.814 USDC subject to each side's own limit. With both weights at 50%, the corresponding amounts were **2.251 and 2.533 USDC**, totaling 4.784 USDC. Applying a single policy to both fortnights gives no positive joint overhead budget. Even allowing the buyer to choose their most favorable fixed preference, an external uniform relief of **more than 0.750064 USDC per offer** was needed to win in both periods, at approximately 9.82% buyer tail weight. This bound is identical with the fully funded alternative at that weight. A third-party transfer of that size would require a source of funding.

## Gas and carry

At 1 gwei, charging the option buyer the entire **324,109-gas signed Safe bid** on each date raises the second-window restricted buyer threshold to **27.06%**. At 50% buyer tail weight the buyer's remaining budget falls to **1.711 USDC** under this stress with 5% carry. The model costs the ordinary strategies at zero gas, giving them a favorable sensitivity. In the filmed fork the same Safe also spent gas when purchasing early spot or topping up at close. There is no all-path gas receipt for every date. [Signed Safe example](../../rangecall-fork/safe-entry-example.json)

A 5% simple annual cash charge over the roughly 22 hours between bid and delivery adds **1.256 bp** to a fully funded early buyer and roughly **0.0035–0.0036 bp** to either premium-sized entry. The restricted buyer and the right share the same early outlay. Carry does not restore a joint choice in either failed funded comparison. Charged together with the entire option bid, it raises the best-case cross-fortnight buyer relief to **1.371023 USDC**, at about 8.82% tail weight. These figures apply to bid cash committed until delivery. They grant no reinvestment yield on a possible early cap claim.

The writer and the ordinary LP commit the same initial one-WETH budget. Charging the whole position as incremental financing would double-count common capital. The equal-cash LP and writer also receive identical upfront USDC. As a concrete gas comparison, the November 12 private-fork writer's deposit and redemption used 239,368 and 106,386 gas. The matched plain LP used 212,553 and 148,837. The two writer legs saved 15,636 gas. Allocating the entire 147,834-gas series opening to this one writer instead gives **132,198 more gas** across those three incremental legs. Other roles and the cash-buffer LP's swap may incur separate costs. [Signed November 12 roles and receipts](../../rangecall-fork/observed-order/standing-cap.json.gz)

## Verify

From the repository root, run the following offline with Python 3 and Foundry on PATH.

```sh
python3 research/rangecall-procurement-risk/joint/study.py > /tmp/uhi-joint-risk.json
```

The script matches bid hashes and raw USDC premiums across both datasets and the two actual-size cash controls on every date. It intersects the preference inequalities in the two independent weights. For a dollar cost, it renormalizes each day at its own budget and recomputes worst-date selection before bisecting to the break-even fee. For the writer it cancels same-date common fees, conservatively bounds other fee terms and minimizes over every possible writer tail against the control's certified worst-date set. Outputs distinguish each fortnight, pooled dates and simultaneous separate-window feasibility. The November 15 film calibration is excluded throughout.
