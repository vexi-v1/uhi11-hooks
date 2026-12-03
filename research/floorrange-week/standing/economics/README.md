# Funding the existing weekly LP ranges

At the posted **26.5916% of post-funding fees**, a writer accepting all eight preselected 1,000-USDC lots lost **1.63–1.65 USDC per offer** after gas and Aave carry. The protected LP's worst weekly wealth improved by 15.09 USDC against a 3.414368% cash sleeve held to the common close, but mean weekly wealth fell by 13.29–13.41 USDC. None of the three groups met all criteria in both four-week halves. [Frozen protocol](PROTOCOL.md) · [Opening selection](../README.md)

Waiting for the [last auction minute](late/README.md) improved the writer’s mean but still left all eight native offers below break-even. The [prior-week liquidity rule](tenure/README.md) selected five offers using only information the parties could have known at opening.

Each cell below shows the writer's mean net at release and the protected LP's mean difference versus the cash sleeve, in USDC per offer. Both controls held their original allocations until the common weekly close. A pass also requires the protected LP to match or exceed the ordinary LP mean and both controls' own worst wealth. The table uses the low fee estimate and high carry. The fee and carry endpoints give the same decisions.

| Observed ordinary liquidity | October | November | Pooled |
|---|---:|---:|---:|
| All commitments, 4 + 4 | −2.790 / −15.116 | −0.501 / −11.454 | −1.646 / −13.285 |
| Enough through the policy's own release, 4 + 3 | −2.790 / −15.116 | −0.938 / −13.891 | −1.996 / −14.591 |
| Enough through scheduled expiry, 3 + 2 | +1.094 / −2.431 | **+0.279 / +6.339 (pass)** | **+0.768 / +1.077 (pass)** |

**What produced the positive result?** The five expiry-retained lots incurred one exercise, from the November 12 opening. At the common close their protected LP gained 2.118 USDC on average over ordinary liquidity. Their respective worst values were 906.830 and 887.909 USDC, versus 891.736 for the cash sleeve. If the ordinary controls also withdrew when protection was exercised and all portfolios were valued then, the same five-lot LP averaged **1.628 below ordinary and 2.541 below the cash sleeve**, with a worst-week difference of −2.997 versus the sleeve. The writer averaged +0.768, or +0.782 if the delivered assets and gas were valued at the canonical successor on exercise. These are historical marks. A writer selling delivered WETH would face a separate execution price and transaction cost.

The five-lot filter uses future withdrawals. It drops the October 29 and November 19 positions even though their ordinary liquidity survived until the strategy actually exercised. Including those two offers changes the writer's mean from +0.768 to −1.996. November 5 is the only selected position whose liquidity fell short before its own strategy release. The eight openings used five distinct positions. Repeated selections do not establish distinct depositors or underwriters.

| Exercised opening | Execution block | USDC paid to LP for its WETH | Value above the WETH mark | Writer fee value |
|---|---:|---:|---:|---:|
| October 29 | 26,301,277 | 972.627743 | 9.365668 | 1.934133 |
| November 12 | 26,414,513 | 904.387952 | 1.071879 | 0.882428 |
| November 19 | 26,458,331 | 926.316544 | 3.850144 | 1.262091 |

At exercise the writer receives the LP's WETH and its agreed fee share. At expiry without exercise, the writer receives its escrow back plus that fee share. Before funding, all fees accrue to the LP. Full escrow ranged from 890.151608 to 972.627744 USDC, deployed for 20.55 to 166.45 hours. Over eight separate offers the funded amounts summed to 7,445.628097 USDC. Ordinary liquidity could be withdrawn or used elsewhere, and original holders' migration decisions and migration gas are outside these marks.

**Reproduce.** The capture verifies the four ordered pool-event digests, opening liquidity and onchain tick endpoints. In 16 of 19 nonempty fee intervals both ticks stayed initialized, so the change in inside fee growth is exact. The remaining intervals retain the historical active/crossing-block bounds. The calculation reuses the existing lot's per-liquidity growth. The marked mint input includes a one-atom mint/withdraw rounding difference in each currency. Both LP controls start with the same capital. The writer pays dated funding and release gas, a first approval in each observed half and Aave USDC opportunity cost until release. Lower/upper estimates, all dates, individual balances, wallet marks and successor-block sensitivities are recorded in the results.

```sh
cd research/floorrange-week/standing/economics
python3 compare.py > /tmp/native-week-results.json
gzip -dc results.json.gz | cmp - /tmp/native-week-results.json
# Set UHI_ARCHIVE_RPC to an Ethereum archive with StateView, historical logs and fee history.
python3 capture.py --cache /tmp/uhi-week-archive > /tmp/native-week-observations.json
gzip -dc observations.json.gz | cmp - /tmp/native-week-observations.json
```
