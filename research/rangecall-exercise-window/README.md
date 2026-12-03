# Would earlier exercise deliver WETH at a lower cost?

**Earlier exercise increased full 0.75 WETH deliveries from one to five in 28 offers.** For a buyer who can wait until 23:59, it increased the mean modeled acquisition cost by **2.692202 USDC per offer** versus the original late option policy. Keep the late comparison in the finalist demo. An earlier purchase could serve a buyer who genuinely needs the asset sooner. Independent demand for that delivery time has not been observed.

The rule was fixed before calculating its outcomes. It observes the original 200-tick series each block after the 01:59 UTC bid. As soon as physical inventory plus cash saves the paid premium and a reference gas charge against same-time spot, it freezes the desired quantity, minimum cash, maximum strike and maximum spot input. The order gets one attempt after the *following* block's observed swaps. A failed guard returns the buyer to the 23:59 policy. The 28 dates had already informed earlier studies. [Decision rule and assumptions](PROTOCOL.md) · [Original late policy](../rangecall-reserve/README.md)

| 2026 UTC window | Signals / early fills | Full 0.75 dates, late → early policy | WETH delivered by range, late → early | Buyer vs same-time spot | Timing vs 23:59 spot | Buyer vs 23:59 spot | Buyer vs 01:59 fully funded spot | Buyer vs original late option | Writer vs matched plain LP |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Nov 5–18 | 1 / 1 | 0 → 1 | 0.683635 → 0.750000 | −0.201040 | +1.085091 | +0.884052 | +31.681369 | −0.158015 | +0.201040 |
| Nov 19–Dec 2 | 5 / 4 | 1 → 4 | 1.381845 → 3.000000 | −1.465160 | −5.404887 | −6.870047 | −1.933411 | −5.226388 | +1.465160 |
| All 28 | 6 / 5 | 1 → 5 | 2.065480 → 3.750000 | **−0.833100** | **−2.159898** | **−2.992998** | +14.873979 | **−2.692202** | **+0.833100** |
| Excluding demo date Nov 15 | 5 / 4 | 1 → 4 | 1.381845 → 3.000000 | −0.951867 | −2.802534 | −3.754401 | +17.496603 | −2.709979 | +0.951867 |

Monetary columns are mean USDC per offer at observed marginal prices before gas, spot fees, slippage or financing. Positive buyer numbers mean less spent and positive writer numbers mean higher proceeds. All strategies end with 0.75 WETH on every date. The funded 01:59 buyer carries WETH exposure throughout the day. Every buyer is assumed to have the cash necessary for its chosen policy. The table values the ordinary LP at the same withdrawal time, liquidity and ticks as the covered writer. Pre-withdrawal fees match on that counterfactual. Same-time buyer and writer transfers cancel at the common marginal mark. A writer who would have kept making markets beyond the modeled early withdrawal faces a different benchmark.

## Two of the six missed visits produced delivery

The original late holder lapsed on 24 dates, six after price had visited the range. Three of the six reached the precommitted signal. On November 23, at blocks 26,478,275 → 26,478,276, the cash claim fell from the frozen 0.302744 USDC minimum to 0.050297 USDC. The guard would reject the attempt, preserve the right and leave it to lapse. The buyer still owes the costs of an included reverted transaction. November 11, 19 and 20 did not reach the signal. November 12 jumped to its cap before any qualifying early observation and still paid cash only.

| Two new deliveries | Physical WETH | Buyer vs same-time full spot | Buyer vs original late option | Buyer vs 01:59 full spot |
| --- | ---: | ---: | ---: | ---: |
| Nov 27 | 0.750000 | +9.450661 | **−44.505034** | −19.466618 |
| Dec 1 | 0.750000 | +1.796097 | **−27.272097** | −33.217441 |

On those two dates buying early exchanged waiting risk for assured inventory. Each purchase beat marginal spot at its execution block; the price then fell before 23:59. On the other three early fills the late strategy would already have exercised. Their earlier acquisition improved November 22 by 0.144170 USDC and worsened November 15 and 21 by 2.212217 and 1.536469 USDC. The sample includes no partial early fills and no cap displaced by an early fill. Those two early purchases contributed 1.50 WETH of the 1.684520 additional WETH delivered.

## Did full-size market quotes change the answer?

At the five modeled physical execution blocks we obtained **25 official exact-output quotes** for 0.75 WETH across the same five Ethereum pools as the prior reserve study. All five early fills obtained the entire target from the range, so that branch needed no outside purchase. The other 23 dates used an identical late 0.75 WETH spot order in both same-time strategies. The previous 27-date study and the November 15 fork provide the separate late-block controls. The quotes check the frozen strategy after selection. They did not influence its signals or submission guards.

| 2026 UTC offer | Best same-block public pool | Full spot quote | Whole right cost | Saving vs same block | Saving vs late spot |
| --- | --- | ---: | ---: | ---: | ---: |
| Nov 15 | v3 100 ppm | 1,361.696951 | 1,358.134225 | +3.562726 | +18.941932 |
| Nov 21 | v3 500 ppm | 1,247.284844 | 1,242.393133 | +4.891711 | +19.875121 |
| Nov 22 | v3 100 ppm | 1,292.588487 | 1,290.707550 | +1.880937 | +0.000218 |
| Nov 27 | v3 100 ppm | 1,297.255958 | 1,293.385729 | +3.870229 | −47.061629 |
| Dec 1 | v3 100 ppm | 1,278.092971 | 1,277.812466 | +0.280505 | −31.452628 |

Across all 28 offers the chooser paid **0.954699 USDC more per offer** than buying spot at the same execution block, **2.889810 more** than waiting for ordinary late spot, and **2.672421 more** than keeping the original late option policy. That last comparison uses public quotes for each policy's required spot quantity. None of the five early right purchases or historical outside quotes were filled in this study. On Dec 1 the reference buyer gas differential also exceeds the observed 0.280505 USDC same-block saving. [25 block-hash-pinned quotes](quotes.json) · [Earlier 27-date public quotes](../rangecall-reserve/finite/README.md)

## Gas and execution boundaries

The trigger uses 689,185 incremental gas units at 1 gwei, converted at the signal's observable pool mark. The reference comes from the Safe's signed bid (324,109) plus its signed physical/top-up transaction (569,831), less a signed full ordinary spot purchase (204,755). The hook's cash claim and strike match the signed demo receipts at the original close. The five historical early fills are modeled. They needed no spot top-up, so their actual calldata and gas would differ from the split transaction.

As a sensitivity, apply those reference gas amounts at each strategy's own action time, use the published 517,422-gas cash/spot route as a proxy for the cap's claim and spot swap, and charge the signed 563,887-gas failed Safe transaction for the November 23 guard failure. For a lapse, assume the buyer only bids and buys ordinary spot, with expiry cleanup paid by another participant. This gives −1.607737 USDC per offer against same-time marginal spot, −3.768224 against late spot, +14.103630 against pre-funded bid-time spot, and −2.772601 against the original late option. These are illustrative buyer gas costs. Production fees, block inclusion, caller arrangement and seller/curator gas will differ. [Metered Safe branches](../rangecall-fork/SAFE-ENTRY.md) · [Atomic rollback receipt](../rangecall-fork/safe-rollback.json)

## Reproduction

Run from the repository root with Python 3. The baseline and early chooser use every recorded swap in the same two 14-day Ethereum histories, including intrablock cap crossings. The compact file contains 1,132 relevant end-of-block prices, with the lowest constituent swap tick for each retained block. Inactive blocks cannot create a trigger. If the price leaves the range, the first such block is retained to evaluate a pending next-block order. The input builder recomputes each complete original event digest and the 8,257 and 7,358 swap counts before comparing the compact inputs. A block-level model assumes the buyer can execute after that next block's historical swaps, with no competition, market feedback or inclusion failure.

```sh
python3 research/rangecall-exercise-window/replay.py
python3 research/rangecall-exercise-window/replay.py --json
python3 research/rangecall-exercise-window/finite.py
python3 research/rangecall-exercise-window/finite.py --refresh /tmp/early-exercise-quotes.json
python3 research/rangecall-exercise-window/inputs.py --first-cache "$FIRST_CACHE" --second-cache "$SECOND_CACHE"
```
