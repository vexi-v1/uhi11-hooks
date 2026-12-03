# A cap claim funded an exact 0.75 WETH purchase

A Safe with a lifetime limit of 2,000 USDC could buy exactly 0.75 WETH on September 23. The two registered ordinary strategies each ran short. The holder spent 2.924936 USDC in the morning and kept the remaining cash. The cap-crossing swap funded a 69.696341-USDC claim, which the Safe collected inside its evening purchase. The evening purchase used the ordinary Uniswap v3 0.01% pool for the full 0.75 WETH. The RangeCall writer earned 66.771405 USDC less than the matching ordinary LP before gas.

September 23 and 27 were the only qualifying days in the [28-date screen](../). The September 23 candidate had already appeared in the first 16 days when this specific test was registered. The replay establishes execution for the first qualifying date. It supplies no participant or willingness-to-pay evidence. [Selection protocol](PROTOCOL.md) · [Local v4 trigger and the four contemporaneous v3 prices](../cap-marks/README.md).

| Strategy | Morning action from 25 USDC | Evening cash before claim, after 1,975 USDC release | USDC needed on cheapest direct venue | Actual evening result |
| --- | --- | ---: | ---: | --- |
| 10 bp right, retain change | Bid up to 2.927278, paid 2.924936 USDC | 1,997.075064 | 2,013.725813 for 0.75 WETH | Claimed 69.696341, finished with 0.75 WETH and 53.045592 USDC |
| Wait | Kept 25 USDC | 2,000.000000 | 2,013.725813 for 0.75 WETH | Router rejected the 2,000 ceiling. Short 13.725813 USDC |
| Buy 25 USDC early | Received 0.009082752543210511 WETH on ordinary v4 | 1,975.000000 | 1,989.338071 for the remaining 0.740917247456789489 WETH | Router rejected the 1,975 ceiling. Short 14.338071 USDC |

Net lifetime cost was **1,946.954408 USDC**. The Safe's owner paid gas separately in ETH. The 324,261-gas morning bid and 259,079-gas evening purchase would cost about 0.056369 and 0.041177 USDC respectively at the corresponding historical block's base fee plus median priority fee and the v4 spot mark. The private receipts used 1 gwei. The two ordinary rejection receipts used 148,365 and 131,301 gas. A wallet that preflights those ceilings can skip submitting the failures.

## One Safe signature at close

Run the [holder CLI](../../../tools/rangecall-holder/README.md) with an exact BASE target, `--safe-route cashPlusSpot --spot-venues v3-and-v4 --scoped-spot-approval`. It reads the five direct pools at one block. The default command declined to build this case because both ordinary grants were 2,000 USDC and the router needed up to 2,013.725813. The opted-in command prepared and simulated the whole batch. The captured Safe signed its exact returned bytes and nonce. Its private transaction hash was `0xdc2d2a2a6792e05df7094445906d1d2a0281cb8278446a3fe9293939266872d5`.

The claim paid the Safe first. The batch replaced only the grants too small for the gross spot payment, bought the target and cleared the unused portion of each replacement. After settlement the v3 pool had received 2,013.725813 USDC and paid 0.75 WETH. The funded PoolManager claim fell from 69.696341 USDC to zero. Each row below started from a separate private branch.

| Initial ordinary grants | ERC-20 → Permit2 after | Permit2 → router after | Gas |
| --- | ---: | ---: | ---: |
| Both 2,000 USDC | 0 | 0 | 259,079 |
| ERC-20 2,013.849269, Permit2 2,000 | 0.123456 | 0 | 248,644 |
| ERC-20 2,000, Permit2 2,013.849269 | 0 | 0.123456 | 247,490 |

Replacing the Permit2 grant set its expiration to the batch deadline. When the existing Permit2 grant covered the payment, its original expiration was preserved. Its nonce stayed zero in all three cases. An existing nonzero ERC-20 grant was reset to zero before replacement. The CLI checks the Ethereum USDC proxy and implementation runtimes at the plan block before writing that grant. A previously sufficient ERC-20 grant requires no such replacement. [Independent USDC implementation history](../../floorrange-native-share/aave/indices.json) A signed control with the original allowances reached the router after the claim and reverted with `InsufficientAllowance(2000000000)`. A second control ran the scoped grants and tightened only the spot ceiling by one USDC atom. The router reverted with `V3TooMuchRequested()`. Both failures preserved the cash, right, claim backing, both amounts, Permit2 expiration and nonce, and the Safe nonce. The submitting owner paid gas.

## Matching LP and timing

At Ethereum block 26,037,056 (01:59:11 UTC) the morning branch used actual ordinary pool state. The cap was the first crossing recorded in the ordered pool events, at block 26,040,051, log 22 (12:02:23 UTC). The closing market was block 26,043,606 (23:59:11 UTC). The replay pinned separate historical morning and evening forks, reproduced the morning wallet state, and advanced the private term clock by the corresponding elapsed time. Synthetic hooked and ordinary pools on the official PoolManager reached the cap observation's exact square-root price. These private transactions have different absolute timestamps and hashes from Ethereum's observations.

Each LP deposited 0.999999999999999833 WETH for 2,190,443,555,907,348 liquidity at ticks 196420–196910. Both were entirely in QUOTE at the cap. The writer redeemed **2,814.550608 USDC** and the ordinary LP withdrew **2,881.322013 USDC**, with identical wallet WETH before and after. The difference equals premium minus claim. The recorded withdrawals used 106,386 and 147,742 gas respectively. A cap-triggering swap on the private path accrued 1.440661 USDC in fees for each position. The historical quote-fee bounds are 0.058377–10.502214 USDC, with an additional 0–0.000614474831657353 WETH. The matched private path demonstrates the transfer between writer and holder. Historical absolute LP proceeds depend on the full swap path. [Historical writer bounds](../writer.json.gz)

The ordinary pool held zero liquidity at the modeled exact tick pairs on the two budget-rescue dates. New funds or a change of range would be needed. At a 10-bp reserve, deposits of about 0.21 and 0.24 WETH could have funded the respective orders if the cap and closing spot executions had stayed the same. The latter leaves 0.002453 USDC before gas. [Existing positions and missing-claim shortfalls](supply/README.md) · [One-percentage-point sizing grid](SIZE.md).

## Reproduce

From the repository root, verify the fixture and Safe EIP-712 signatures offline using Python and Foundry.

```sh
python3 -B research/v4-september/budget-cap/verify.py
python3 -B tools/rangecall-holder/check_spot_venues.py
```

With the project's compiled fork artifacts and an Ethereum archive endpoint, repeat both clocks and verify the new signatures. The mining harness signs only on a disposable local Anvil chain with chain ID 31337. The public endpoint supplies historical reads.

```sh
python3 -B research/v4-september/budget-cap/settle.py --mine /tmp/sep23-fresh.json.gz
python3 -B research/v4-september/budget-cap/verify.py /tmp/sep23-fresh.json.gz
```

The [compressed capture](receipts.json.gz) includes the public cap log, the five close quotes, private raw signed transactions, Safe plans, per-leg permissions and wallet observations.
