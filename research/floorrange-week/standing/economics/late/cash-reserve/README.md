# How much USDC would the LP need to keep aside?

**The rule fitted on the first four openings chose 0 USDC in cash per 1,000 USDC.** In that half, even the ordinary LP with all its capital in the range had more wealth on its own worst week than the protected LP had on its worst. We carried the zero-cash choice into the next four weekly openings. The protected LP then kept **18.496408 USDC more on the worst week**, while giving up **10.320255–10.520205 USDC of average closing wealth** per weekly lot. That is 0.5580–0.5688 USDC of weekly mean wealth per USDC of improvement in the sample minimum. These are the original eight opening-selected LPs at the late 39.5916% fee share. [Fixed comparison](PROTOCOL.md) · [Range terms, exercise and fees](../README.md)

### The choice available at the end of the first four weeks

For each policy, compare mean terminal USDC wealth and its own lowest weekly close. Values below use the original lower fee endpoint for each policy. The parenthesized date is the opening date of its worst week. A new lot starts each week. The same cash percentage applies to every lot, without conditioning on whether the LP eventually withdrew its original position.

| Sample | Ordinary with the frozen 0% cash, mean / worst | Protected LP, mean / worst | Protected minus ordinary, mean / worst |
| --- | ---: | ---: | ---: |
| First four, October | 1,000.673641 / 973.729842 (Oct 22) | 984.536692 / 970.439487 (Oct 8) | −16.136949 / −3.290355 |
| Next four, November | 946.274162 / 887.908578 (Nov 12) | 935.953907 / 906.404986 (Nov 12) | −10.320255 / +18.496408 |
| All eight | 973.473901 / 887.908578 (Nov 12) | 960.245299 / 906.404986 (Nov 12) | −13.228602 / +18.496408 |

Using the upper fee endpoint changes the mean differences to −16.217929, −10.520205 and −13.369067 USDC, respectively. Each policy’s worst wealth and worst date stay the same. The previous 3.414368% cash sleeve, computed at full published precision, also left the insured LP ahead on November's worst week by 14.669193 USDC but behind on its mean by 12.154653–12.345916 USDC. Holding 100% in idle USDC preserved the marked opening budget of about 1,000 USDC. [Weekly wallets, 0% / inherited / 100% controls and worst dates](results.json)

### Cash percentages attainable with the outcomes in hand

In October, **every percentage from 0% to 100%** matched or exceeded both protected wealth measures, at both fee endpoints. In November and over all eight offers, the complete interval was **16.501180197% to 100%** to the precision shown. The exact rational boundary is included in the results. The intersection also works in each four-week half independently. This threshold uses the November 12 outcome, which was unavailable when the first-four-week rule chose 0%.

| Retrospective cash policy per 1,000 USDC | November mean at low fees | November worst at either fee endpoint | Cash portfolio minus protected on worst week |
| --- | ---: | ---: | ---: |
| 165.00 USDC, 1,650 bp | 955.138925 | 906.403663 | −0.001323 USDC |
| 165.10 USDC, 1,651 bp | 955.144298 | 906.414872 | +0.009886 USDC |

The 1,651-bp portfolio cleared November's protected mean by 19.190391–19.348335 USDC. It also cleared both October thresholds. Thus a cash allocation can attain both ex-post sample targets, while the prespecified calibration would have left the November investor fully exposed. An LP required to deploy all its capital in the range cannot keep the reserve. The eight paths do not reveal whether a real LP would pay this price for a better worst week. The writer's separate choices are committing to buy the WETH, posting a funded ordinary order and holding USDC. [Funded underwriter comparison](../standing-bid/README.md)

### Accounting and reproduction

At opening, value the originally deposited raw USDC and WETH atoms at that week’s original pool mark to obtain capital C. Let O be the full ordinary position’s closing principal and fee value, and H the corresponding protected position’s value. A cash fraction f has closing wealth (1 − f) × O + f × C. For every week require this amount to exceed or equal the protected sample minimum. Apply a separate inequality to the two portfolio means. When cash underperforms ordinary liquidity an inequality can impose an upper bound. Intersect all constraints with [0, 1]. The training rule uses only the worst constraints before rounding the required lower bound up to one whole basis point. The 0% October choice satisfies every upper bound as well.

The command below reconstructs both portfolios before formatting any USDC number, checks them to the published ledger’s nine decimal places and solves every inequality with exact rational arithmetic. It preserves the contract’s token-atom and fee-growth rounding from the full-sized native lot. The fractional ordinary position is a proportional marked portfolio under the original price-taking model. Redistributing dual-token capital into USDC, traded slippage, fresh deposit rounding at the smaller size, changing pool depth, opportunity yield on idle cash and LP setup or withdrawal gas are outside the published LP wealth comparison. The 0.009886-USDC margin at the first whole basis point leaves little room for those costs. The underwriter’s funding gas belongs to its own comparison.

From this directory, run with Python 3.10+ and the public source tree. The result can be reproduced offline.

```sh
python3 study.py | cmp - results.json
```
