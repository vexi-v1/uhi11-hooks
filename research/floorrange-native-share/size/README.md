# Does more native liquidity make a FloorRange fee share viable?

**No common fee share emerged at the five fixed sizes.** Raising the lot from 1,000 to 2,500 USDC spread the same writer gas over more capital on exactly the same 27 dates. In the pooled window the writer then needed approximately **49.74%–50.08%** of post-funding swap fees. The LP could surrender only **10.2320%–10.4618%** and still match the cash-sleeve downside control. Even with free writer gas, its counterparty needed **45.4342%–45.7445%**. At 5,000 USDC the available dates changed; all three dates that had paid protection disappeared. The largest qualifying ordinary position on any opening was only 9,122.93 USDC. [Precommitted rules](PROTOCOL.md) · [Calendar, common-date and daily amounts](results.json.gz)

## Available standing capital

Each amount is the opening marked LP principal. A single observed ordinary v4 core position had enough continuous units on every accepted date. The replay selects the published highest-capacity tick pair, then solves for the smallest integer liquidity that covers the lot. It debits the LP's rounded-up two-token deposit and the writer's independently rounded-up full USDC escrow. The deposit ranges below are marginal ranges across dates. Their endpoints can belong to different positions. Observed deposits, market prices, fee growth and Aave indices support a counterfactual offer; neither party accepted it. [Historical positions](../../floorrange-existing-ranges/results.json) · [USDC reserve snapshots](../aave/indices.json)

| LP principal in USDC | Eligible dates, early / late | Exercised | Actual writer escrow, USDC | LP deposit, USDC | LP deposit, WETH |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 500 | 14 / 13 | 3 | 432.08–495.19 | 25.61–435.80 | 0.03631–0.29290 |
| 1,000 | 14 / 13 | 3 | 864.15–990.39 | 51.22–871.59 | 0.07263–0.58581 |
| 2,500 | 14 / 13 | 3 | 2,160.38–2,475.97 | 128.05–2,178.98 | 0.18157–1.46451 |
| 5,000 | 8 / 0 | 0 | 4,320.76–4,527.75 | 1,728.02–4,119.82 | 0.36314–1.59630 |
| 10,000 | 0 / 0 | 0 | No eligible lot | — | — |

November 23 offered only 33.13 USDC of eligible starting capacity. The three smaller lots could fund November 5–22 and November 24–December 2. They exercised on November 14, 20 and 21. The 5,000 lot could fund November 5–12 only. On November 5 the original LP withdrew entirely before the modeled expiry. Historical fee growth until the withdrawal is known. For subsequent fees we retain the original zero-to-undiluted upper bound. The November 15 partial removal still left sufficient units for all accepted lot sizes. The script checks each funded lot against the position's intervening minimum and stops if its fee-bound dates differ from the archived range observation. [Position history](history.json) · [November 5 withdrawal](https://etherscan.io/tx/0xc97550a7e12b009772b15f5fec50e1863b0bf216f03477c3d91f4c81074e0217)

## Fee share required by the writer

Shares below are percentages of post-funding fees. Two endpoints reflect the November 5 fee uncertainty. Within the contract's 50% cap the table uses the first passing integer pip. Values above the cap are the unrounded fee requirement, since the contract cannot test a higher share. Each calendar pass holds the relevant principal at par, with zero writer cost or gain. A row with no fills yields no information about viable pricing.

| Principal | First 14, writer with gas | Last 14, writer with gas | All 28, writer with gas | All 28, writer with zero gas | All 28, LP maximum vs cash |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 500 | ~59.51–60.47% | ~72.59% | ~66.98–67.44% | 45.4344–45.7447% | 10.2318–10.4616% |
| 1,000 | 47.8982–48.6678% | ~62.45% | ~56.21–56.59% | 45.4343–45.7446% | 10.2320–10.4618% |
| 2,500 | 40.9304–41.5881% | ~56.36% | 49.7429%–~50.08% | 45.4342–45.7445% | 10.2320–10.4618% |
| 5,000 | 14.2806–14.8013% | — | 14.2806–14.8013% | 11.9061–12.3403% | None even at 0% |
| 10,000 | — | — | — | — | — |

For the three smaller lots, the first fortnight's LP could not match the cash control even retaining all fees. In the last fortnight it could relinquish up to 50%, but the Aave-funded writer needed approximately **52.3061% even at zero gas**. In the pooled 2,500-USDC series, choosing the favorable post-withdrawal fee endpoint yielded a writer surplus of only 0.007237 USDC per scheduled date at the 50% cap. The lower endpoint gave −0.002307 USDC. At the actual 26.5916% Dutch quote the same writer lost 0.651510–0.656586 USDC per scheduled date. Even crossing the highest possible hook fees with the lowest control fees lifts the pooled LP ceiling only to 13.3818%, below the writer's zero-gas requirement.

Gas uses the existing signed execution paths, with 167,485 units for guarded funding, 124,857 at full exercise, 401,704 for an unexercised close, and 46,487 for one approval at the first funded date in each half. These reference measurements are priced at the actual action blocks; the five lots do not have five separate fork receipts. On the three equal-coverage sizes the same 27 funded dates give 0.121253 USDC average writer gas per scheduled date, ranging from 0.042308 to 0.610394 per funded date. At 2,500 the pooled mean daily escrow carry was 0.196300 USDC, versus 0.078521 at 1,000. The model withdraws the escrow from existing Aave V3 Core USDC, burns scaled shares rounded up and computes both marginal terminal balance endpoints. At each of the matched funding and release blocks virtual and physical reserve liquidity exceeded the model escrow. A writer must still own sufficient withdrawable aUSDC. Lending transaction costs, LP migration gas and actual swap routing into a new pool remain unmeasured. [Writer gas receipts](../../v4-term-replay/atomic-writer-gas.json) · [Aave benchmark](../aave/README.md) · [Official Ethereum address book](https://github.com/aave-dao/aave-address-book/blob/main/src/AaveV3Ethereum.sol)

## Same-date comparison

No date could fund *all five* sizes. Each size was therefore also paired with the fixed 1,000-USDC control using only dates where both qualified, retaining the prespecified worst-three early/late and worst-six pooled tail counts, capped by sample size. On the eight dates common to 1,000 and 5,000, there was no exercise. The writer's minimum share fell from **23.7787–24.6458%** to **14.2806–14.8013%** with gas. At the Dutch share, its profit rose from **0.014262–0.021369** to **0.432074–0.467606 USDC per funded date**. The 5,000-USDC LP's early worst-three portfolio value at that share was **5.179631–5.262217 USDC below** the corresponding ordinary LP plus 3.414368% cash sleeve. Even retaining all fees could not match that sleeve. No late 5,000-USDC dates allow an out-of-window test. The 500/1,000/2,500 funded-only controls use the same 27 observations, including all three exercises. The complete file distinguishes calendar and funded-only averages and enumerates each common comparison.

## Reproduce

From the repository root, the first two commands rebuild all economic results offline. The capture independently replays Ethereum `ModifyLiquidity` events from pool initialization, verifies the original history digest and extracts the recorded units through each exit. It requires Foundry's `cast` and an archive endpoint or a previously filled cache.

```sh
p=research/floorrange-native-share/size
python3 "$p/compare.py" > /tmp/uhi-floor-size-results.json
gzip -dc "$p/results.json.gz" | cmp - /tmp/uhi-floor-size-results.json
python3 "$p/history.py" --cache /tmp/uhi-native-floor-cache > /tmp/uhi-floor-size-history.json
cmp "$p/history.json" /tmp/uhi-floor-size-history.json
```

The 1,000-USDC control checks both LP maxima, writer hurdle, pre-rounding percentage, permitted fee interval, net at the Dutch share and at the cap, average carry and gas. It compares all three windows, three fee-bound combinations, both aToken rounding endpoints and both gas settings with the published Aave numbers.
