# Which market reached the September caps?

**On both dates when cap cash brought the order inside 2,000 USDC, the local v4 pool crossed the threshold and came back within the same Ethereum block.** At each trigger all four comparison v3 pools were below the threshold. A holder's cash right responds to an individual swap in its own pool. The September budget result should be described as a payout contingent on that pool's price path. [Original four-policy comparison](../FUNDING.md) · [Predeclared mark comparison](PROTOCOL.md)

We checked every one of the five cap events in the 28-date schedule. None met the predeclared threshold of three out of four v3 midpoints confirming the crossing. September 11 was mixed. Its two low-fee v3 pools confirmed the mark, the best executable v3 ask exceeded the cap at all three block boundaries, and the v4 pool took 612 seconds to return below the cap. The other four dates had zero v3 midpoint confirmations and a cheaper v3 ask at all three boundaries. The observations cover these Uniswap venues only. [Raw v4 swap marks, ordered v3 observations and executable quotes](observations.json.gz)

| UTC date | Cap | v4 before → trigger → next swap | v3 mids at trigger (min–max) | Confirming v3 pools | Best v3 ask, parent / event / next | v4 return |
|---|---:|---|---|---:|---|---|
| Sep 11 | 2,612.36 | 2,606.00 → 2,618.04 → 2,631.82 | 2,594.04–2,618.76 | 2/4 | 2,619.59 / 2,614.56 / 2,620.08 | 51 blocks, 612 s |
| Sep 18 | 2,622.83 | 2,576.78 → 2,852.53 → 2,864.09 | 2,569.76–2,581.65 | 0/4 | 2,582.03 / 2,581.77 / 2,582.34 | Same block |
| Sep 20 | 2,824.27 | 2,577.65 → 4,259.74 → 4,292.90 | 2,578.99–2,589.31 | 0/4 | 2,579.97 / 2,580.88 / 2,581.25 | Same block |
| Sep 23 | 2,951.31 | 2,728.52 → 1,442,329.85 → 2,729.05 | 2,724.72–2,746.20 | 0/4 | 2,727.12 / 2,727.13 / 2,726.38 | Same block |
| Sep 27 | 2,887.09 | 2,714.35 → 2,933.62 → 2,938.96 | 2,693.34–2,717.85 | 0/4 | 2,718.51 / 2,717.90 / 2,717.70 | Same block |

Prices are USDC per WETH. Each ask is the total direct price for buying exactly 0.75 WETH divided by 0.75, including the venue fee and order-size impact. The four fee tiers are 100, 500, 3,000 and 10,000 pips. The v3 midpoint at the v4 event starts from its parent slot0 and incorporates earlier v3 swaps in that block. We reconcile the final v3 and v4 prices to block-end slot0. All 75 exact-size quotes across five venues and 15 block states returned positive results. Each same-block recovery occurred in a subsequent transaction; the Ethereum timestamp determines the block but cannot resolve seconds within it. [Reproducible calculations](check.py)

## Inventory and historical flow

On September 23 the observed swap took 32,408.008170 USDC and returned 8.780748852 WETH. Its average was **3,690.80 USDC/WETH**. The 1,442,329.85 figure was the pool's marginal mark *after* that swap. The matched ordinary LP would have converted essentially one WETH to 2,879.881352 USDC in principal on the stipulated unchanged price path. The observation establishes the input of the existing trade. How adding the hypothetical lot would have changed the path and payout remains unknown. [September 23 block](https://etherscan.io/block/26040051) · [Opening and matched exit amounts](../writer.json.gz)

| UTC date | Observed v4 USDC in | Observed v4 WETH out | Added lot USDC principal increase | Added lot WETH principal decrease |
|---|---:|---:|---:|---:|
| Sep 11 | 770.188590 | 0.294679584 | 128.265554 | 0.049159360 |
| Sep 18 | 12,902.996542 | 4.808476296 | 932.559343 | 0.358717926 |
| Sep 20 | 70,199.397723 | 24.874491260 | 2,755.919920 | 1.000000000 |
| Sep 23 | 32,408.008170 | 8.780748852 | 2,879.881352 | 1.000000000 |
| Sep 27 | 4,948.828754 | 1.759862879 | 2,817.218910 | 1.000000000 |

The last two columns use the original lot's actual liquidity and ticks. They compare rounded LP withdrawal principal at the observed pre-swap and post-swap marks, with price clamped to the range and fees excluded. Nine-decimal WETH figures round here; the replay retains wei. Tenderly supplied the primary historical state. PublicNode independently matched all five triggering events and the ordered v3 swap marks in those blocks. No transactions were sent.

```sh
p=research/v4-september/cap-marks
python3 "$p/check.py"
python3 "$p/check.py" --capture /tmp/uhi-cap-observations.json.gz --cache /tmp/uhi-cap-primary
python3 "$p/check.py" --corroborate --rpc https://ethereum-rpc.publicnode.com --cache /tmp/uhi-cap-independent
```
