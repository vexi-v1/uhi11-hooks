# What size of LP lot funds a 0.75 WETH order on September 27?

Both private replays give the Safe 25 USDC in the morning and release another 1,975 USDC at close. Each keeps the original 10 bp auction, 2 WETH series capacity, opening ticks 196640–197130, background depth and observed cap. Only the position liquidity changes, identically for the writer and ordinary LP. Gross spot cost is 2,015.673997 USDC in all rows. The cap pays cash. All 0.75 WETH comes from the ordinary v3 0.01% pool.

| Share of original liquidity | Morning premium (USDC) | Cap claim (USDC) | Cash left against 2,000 USDC, before gas | Evidence |
| ---: | ---: | ---: | ---: | --- |
| 23% | 0.658098 | 15.681363 | −0.650732 | Integer contract model |
| 24% | 0.686711 | 16.363161 | +0.002453 | Signed bid and purchase |
| 25% | 0.715324 | 17.044959 | +0.655638 | Integer contract model |
| 26% | 0.743937 | 17.726758 | +1.308824 | Integer contract model |
| 27% | 0.772550 | 18.408556 | +1.962009 | Signed bid and purchase |
| 100% | 2.861293 | 68.179840 | +49.644550 | Original 28-date screen |

Each modeled lot floors the original liquidity times its percentage. Minting both private positions required 0.239999999999999567 WETH at 24% and 0.269999999999999744 WETH at 27%. The unsigned holder CLI at close used `--safe-route cashPlusSpot --spot-venues v3-and-v4 --scoped-spot-approval`. The Safe signed the returned transaction bytes. The claim funded the gross spot purchase, and both replacement grants cleared to zero. The wallet owner paid the two transactions’ fees separately in ETH.

| Signed lot | Morning bid | Evening purchase | Dated cost of both fees | Balance after charging fees against the same 2,000 USDC |
| --- | ---: | ---: | ---: | ---: |
| 24% | 323,981 gas / 0.045944 USDC | 259,053 gas / 1.376559 USDC | 1.422503 USDC | −1.420050 USDC |
| 27% | 323,981 gas / 0.045944 USDC | 259,065 gas / 1.376623 USDC | 1.422566 USDC | +0.539443 USDC |

The owner actually paid 0.000583034 ETH at 24% and 0.000583046 ETH at 27% on chain 31337. For historical comparison, each receipt's gas units are multiplied by the Ethereum observation block's base fee plus median priority fee and its v4 USDC/WETH mark. The 01:59:11 UTC bid block 26,065,663 had a combined fee of 0.052500000 gwei. The 23:59:11 close block 26,072,217 had 1.977484756 gwei. Even at zero priority fee, the 24% receipt pair costs 0.427709 USDC at those marks. The comparison covers the buyer's bid and close on an already deployed, funded Safe.

The 24% close transaction was `0xbd7f4790d10d168b4d316661e7e07c95ce66464049dd5db5f4645b22293d1ffb`. The selected 27% close was `0x1a3bd585e5f624e69fb06652d58478f70692adec4d977c3b5dd439ebcfe97f23`. Both hashes identify the disposable private forks.

The plain LP and writer reached the same cap observation at block 26,067,459 (08:00:11 UTC). At 24%, the writer redeemed 660.794323 USDC and the ordinary LP withdrew 676.470773 USDC, a writer shortfall of 15.676450. At 27%, payouts were 743.393613 and 761.029619 USDC respectively, a shortfall of 17.636006. Each difference equals premium minus claim before LP gas. Both ordinary purchasing controls reverted at their wallet ceilings in each replay. Waiting for all 0.75 WETH left a 15.673997 USDC shortfall. Buying 0.009255554970012750 WETH early for 25 USDC left a 15.798167 USDC shortfall on the residual.

The lot-size comparison reuses one historical day. The first feasible percentage including fees is conditional on applying the 24% gas costs to the intervening modeled points. The 27% transaction tests its own fees. Absolute private LP fees reflect a reconstructed price path. Historical willingness to supply the lot or pay the premium, and the persistence of the cap under added market liquidity, remain open. [Original 28-date screen](../../README.md)

## Reproduce

With Python and Foundry, verify both [24%](receipts.json.gz) and [27%](with-fees.json.gz) samples offline. The verifier recovers the Safe and outer signatures, checks both pool modifications, matched LP redemptions, both ordinary funding controls and conservation across the claim and spot purchase.

```sh
python3 -B research/v4-september/budget-cap/smaller/replay.py
```

The mining commands reuse the parent study’s private Anvil setup and Ethereum archive reads. Supply fresh output paths and the project's compiled fork artifacts.

```sh
study=research/v4-september/budget-cap/smaller/replay.py
python3 -B "$study" --mine /tmp/sep27-token.json.gz
python3 -B "$study" --anchor /tmp/sep27-token.json.gz --with-fees --mine /tmp/sep27-fee.json.gz
python3 -B "$study" --anchor /tmp/sep27-token.json.gz --funded /tmp/sep27-fee.json.gz
```
