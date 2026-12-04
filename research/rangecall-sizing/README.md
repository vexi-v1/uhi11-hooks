# Sizing a RangeCall for a 100 BASE order

One LP supplies the same total liquidity and sells a single right over all, half or one-sixth of it. The same LP keeps the remainder in an ordinary v4 position at the same ticks in the hooked pool. Half the liquidity covers the 100 BASE order at both tested prices. One-sixth gives the lowest premium and buyer cost at the original close, but leaves only 36.308192 BASE at the higher price. The whole position gives the buyer a larger cash claim and the writer a larger lapse premium.

[Which premium covers both the buyer and writer on the same path?](JOINT-PREMIUM.md)

## What the buyer actually pays

Nine local Anvil runs use the RangeCall hook at commit `c5a04ce` (before the escrowed floor), the real v4 PoolManager and the official test routers. At the original close, the gross strike for the same 100 BASE is **102.020031989393413798 QUOTE** at every size. A separately mined exact-output spot swap from the same decision state costs **104.111353946834373219 QUOTE**, including the fee and price impact. Buyer lifecycle cost includes the auction premium plus the gross strike less the cash claim.

| Share sold | Opening BASE under the right | Remaining BASE at original close | Premium | Cash claim | Net QUOTE at exercise | Lifecycle QUOTE for 100 BASE |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| All | 1,198.016133 | 715.107539 | 6.111082 | 4.853393 | 97.166639 | 103.277721 |
| Half | 599.008067 | 357.553770 | 3.055541 | 2.426697 | 99.593335 | 102.648876 |
| One-sixth | 199.669356 | 119.184590 | 1.018514 | 0.808899 | 101.211133 | 102.229647 |

The stress path adds one buy to tick +600 after the original quote. The script sends the original 100 BASE guarded calldata. Spot then costs **106.256362 QUOTE** for 100 BASE.

| Share sold | Remaining BASE at +600 | BASE delivered | Cash claim paid | Lifecycle QUOTE for 100 BASE |
| --- | ---: | ---: | ---: | ---: |
| All | 217.849152 | 100 | 20.199647 | 87.931468 |
| Half | 108.924576 | 100 | 10.099823 | 94.975750 |
| One-sixth | 36.308192 | 0 | 0 | Unfilled |

The failed one-sixth transaction consumed 139,561 gas and returned `BaseBelowMin()`. In this branch the holder subsequently lets the right lapse and spends only the 1.018514 QUOTE premium plus transaction gas. A 3.366608 QUOTE cash-only claim was available immediately after the price move. Exercising for cash or purchasing BASE separately would be another decision.

## What the writer receives

The writer's proceeds combine both wallet transfers, including the premium. The independent plain LP removes all its liquidity at the same closing pool state. At the original price its withdrawal is **715.107539 BASE + 497.765778 QUOTE**. Writer differences below value BASE at the pool price at withdrawal and exclude gas.

| Share sold | Combined BASE + QUOTE at original close | Writer minus plain at original close (QUOTE) | Stress at +600 | No exercise, original price held to expiry |
| --- | ---: | ---: | ---: | ---: |
| All | 615.107539 + 601.043499 | −0.762279 | −18.251868 | +6.111082 |
| Half | 615.107539 + 600.414655 | −1.391124 | −11.207586 | +3.055541 |
| One-sixth | 615.107539 + 599.995425 | −1.810353 | +1.018514 after lapse | +1.018514 |

The opening wallet debit was exactly **1,198.016133099329708316 BASE** for every allocation. At the unchanged midpoint the all-plain position earned 0.248882889122647102 QUOTE in fees. The half allocation earned the same sum across its two positions. The one-sixth allocation earned 0.248882889122647101 QUOTE, one raw unit less. Keeping the rest of the liquidity ordinary preserved its fee participation. The largest separate-rounding difference at withdrawal was one BASE wei and two QUOTE wei.

## Transaction costs

The bid consumed 275,390 gas in every case. The original spot swap used 138,093 gas. The writer totals include that writer's initial approvals, liquidity deposits and actual withdrawals. The all-plain writer spent 402,267 gas in three transactions. The fixture's admin separately pays for series creation and closes a lapsed series; closure used 271,055 gas for the whole allocation and 280,971 gas for each split.

| Share sold | Buyer exercise gas | Writer transactions, first use | Writer gas, first use | Extra writer gas vs all, allowances already set | Buyer break-even gas price at 3,000 QUOTE/native | Spot minus right after gas at 1 gwei, 3,000 QUOTE/native |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| All | 471,408 | 3 | 390,411 | 0 | 0.456506 gwei | −0.992482 QUOTE |
| Half | 481,324 | 6 | 718,806 | 281,908 | 0.788031 gwei | −0.393385 QUOTE |
| One-sixth | 481,324 | 6 | 718,878 | 281,980 | 1.013926 gwei | +0.025844 QUOTE |

Both buyer routes need one QUOTE approval on first use, each measured at 46,487 gas. Each split requires a second writer allowance plus an ordinary deposit and withdrawal. The break-even calculation divides the measured pre-gas spot advantage by the additional buyer gas for bid plus exercise over spot. The exchange rate and gas price are illustrative. The half allocation fills both price paths but costs the buyer 7.044282 QUOTE more than the whole-position right at +600. It also leaves the writer with less premium if the right lapses. Each tested size has a tradeoff for at least one path.

## Reproduce

With initialized submodules, Foundry, cached solc 0.8.26 and Python 3, run from the repo root of a checkout of commit `c5a04ce`: the runner deploys the hook as it was before the escrowed floor (nine constructor arguments, `receipt(uint256)` on the hook), and the current hook takes a tenth `floorBps` argument and serves receipts through `RangeCallExerciseLens`, so the deploy reverts on later commits.

```sh
python3 research/rangecall-sizing/measure.py > /tmp/rangecall-sizing.json
cmp /tmp/rangecall-sizing.json research/rangecall-sizing/results.json
```

The runner creates nine fresh local chains over private IPC using the [signed demo primitives](../../demo/rangecall/run.py). Each run has 50,000 liquidity units at ticks +200/+690, 500,000 background liquidity at −6000/+6000, 0.05% swap fees, a 20 bp reserve and one auction bid 30 minutes after opening. The original swap brings the square-root price to 1.02 times its starting value. The lapse path makes the same swap and holds that price to expiry. The initial comparison fixed all and one-sixth before measuring them. Half was specified as a follow-up using the same three paths.

The whole-position original row reproduces the published demo’s signed exercise transaction hash and wallet amounts. The runner checks actual signed receipts, ERC-20 wallet deltas, equal Swap events, matching plain LP withdrawals and exact 100 BASE delivery or a mined minimum-fill failure. For ordinary LP positions it calculates the fee component by subtracting v4's rounded withdrawal principal from the actual wallet transfer. All parties use local test assets. These scripted paths measure the stated choices and do not establish buyer demand or an optimal allocation. The [raw results](results.json) include 18-decimal token amounts, transactions and gas by payer for every run.
