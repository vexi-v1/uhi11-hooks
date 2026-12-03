# What the two hooks add to a v4 LP position

## What UHI11 evaluates

Atrium's December 1, 2026 judging email assigns 30% to the idea's originality, 25% to the implementation's
distinctiveness, 20% to impact, 15% to functionality and 10% to the pitch. The current theme is
[Active Management and Curated Liquidity](https://atrium.academy/sponsors).
The comparisons below are our interpretation of those criteria. Atrium's directory identifies prize recipients
and describes their projects. Individual judges' scores and reasons are unavailable.

**We would enter RangeCall.** The Safe's purchase shows the LP's range serving swaps after the sale. On this ETH fork the writer
retained the same 0.288071 USDC of swap fees as an ordinary LP, while giving up 19.777109 USDC of
marked value. FloorRange lets an LP sell its WETH to the funded underwriter at the floor.
For seven-day terms, a fee share of 34.4764%–50% met both parties’ criteria across the eight
pooled marginal-liquidity cases when the ordinary LP held to weekly expiry. No single share
passed in both four-week periods. [Weekly LP and writer comparisons](../research/floorrange-week/README.md).

| Official criterion and weight | Team assessment and evidence |
| --- | --- |
| Original Idea · 30% | OpSwap already sold collateralized American options. RangeCall sells a right over a specific sell range that keeps trading. BackStop already insured LPs against loss. FloorRange's distinction is delivering actual inventory against prefunded quote. |
| Unique Execution · 25% | In RangeCall the holder exercises against what remains after intervening swaps. Previously sold inventory generates a cash claim, and a cap-crossing swap funds the final claim. FloorRange measures the LP's delivered base, pays the escrowed floor and accounts for earned fees on exit. [RangeCall receipt and fee reconciliation](../research/rangecall-fork/SAFE.md) · [FloorRange signed exit](../demo/floorrange/README.md). |
| Impact · 20% | Getting exactly 0.75 WETH saved an existing holder 22.030079 USDC before gas on the matched pool. The writer bore a measurable cost. Independent paired bids are outstanding. FloorRange's underwriter could not break even at a fee share the modeled LP would accept in both windows. [Buyer entry choices](../research/rangecall-fork/SAFE-ENTRY.md) · [Underwriting economics](../research/floorrange-share/README.md). |
| Functionality · 15% | Both hooks settle against the official PoolManager in both token orders. One USDC atom of slippage beyond the Safe's signed limit reverts both legs and preserves the right. [Tests, bytecode and reproduction](../README.md) · [Successful and reverted transactions](../research/rangecall-fork/SAFE.md#if-the-top-up-exceeds-the-signed-maximum). |
| Presentation Pitch · 10% | The live demo shows how a Safe can obtain 0.75 WETH when its range holds only 0.683635. The reviewer chooses range inventory or all spot and sees the selected transaction mined first. Two fresh Ubuntu runners went from checkout to offline verification in 104 and 103 seconds. [Presenter guide](finalist-demo.md) · [Both receipts](../research/rangecall-fork/hosted/README.md). |

### Closest prize recipients

| Prior Uniswap Prize recipient | What the prior project did | What a reviewer can check here |
| --- | --- | --- |
| [OpSwap, UHI6](https://github.com/AtriumAcademy/UHI-Hook-Data/blob/9c2faeb267778f07de8430ea0ca98b29134df630/hook_directory.md#L20639-L20658) | The team describes fully collateralized American options. Its v4 hook prices the purchase and mints ERC-20 option tokens for cash. | RangeCall auctions a right over a particular deposited range. The same LP position continues trading and earning fees after the sale. Swaps determine how much base can still be delivered. |
| [Voltaire, UHI8](https://github.com/AtriumAcademy/UHI-Hook-Data/blob/9c2faeb267778f07de8430ea0ca98b29134df630/hook_directory.md#L33628-L33648) | Enabled European option purchases through swaps. | RangeCall auctions a single transferable purchase right over tokens the LP deposits into a sell range. The position continues to serve swaps. The strike, remaining inventory and premium reconcile against the final LP and holder balances. |
| [Paradox Fi, UHI8](https://github.com/AtriumAcademy/UHI-Hook-Data/blob/9c2faeb267778f07de8430ea0ca98b29134df630/hook_directory.md#L21236-L21247) | Split future LP fees into fixed and floating income. | In RangeCall, the buyer pays the premium upfront. In FloorRange, accrued position fees pay a funded underwriter. The scenario tests track who pays and who receives each amount. |
| [BackStop, UHI9](https://github.com/AtriumAcademy/UHI-Hook-Data/blob/9c2faeb267778f07de8430ea0ca98b29134df630/hook_directory.md#L2887-L2916) | Matched LPs and underwriters for impermanent-loss insurance. | FloorRange sets a price for base tokens delivered on exercise. The underwriter escrows the maximum quote payout before coverage begins. An LP may still lose money relative to the original deposit or to holding. |

**OpSwap already offered vault shares alongside its option.** Atrium lists a UHI6 Uniswap Prize and links the project repository without pinning a commit. Its September 19, 2025 source shows WETH vault depositors receiving ERC-4626 shares. The hook initializes a separate cash/option-token pool. On purchase it mints an amount of the external option token, takes cash and settles the tokens through the PoolManager. A separate contract in the repository accounts for fees by cell. The reviewed purchase path supplies no link from those cells to delivery from a particular live WETH/USDC tick range. [Atrium award](https://blog.atrium.academy/uniswap-hook-incubator-2025-wrapped) · [Vault deposits](https://github.com/lababidi/op-hook/blob/dadbdcf58c0eb353624fe3f75fa78af135bd7cae/packages/foundry/contracts/OpHook.sol#L367-L379) · [Pool currencies](https://github.com/lababidi/op-hook/blob/dadbdcf58c0eb353624fe3f75fa78af135bd7cae/packages/foundry/contracts/OpHook.sol#L330-L359) · [Purchase and resale](https://github.com/lababidi/op-hook/blob/dadbdcf58c0eb353624fe3f75fa78af135bd7cae/packages/foundry/contracts/OpHook.sol#L248-L266) · [Fee accounting](https://github.com/lababidi/op-hook/blob/dadbdcf58c0eb353624fe3f75fa78af135bd7cae/packages/foundry/contracts/OptionPool.sol#L125-L141).

At the author's Unichain test block **27,503,100**, the referenced option reported a WETH call with USDC consideration, a 4,500 strike and September 26, 2025 expiry. The hook's vault asset was the same WETH. GreekFi describes exercise as paying strike consideration for collateral. The historical reads verify the terms and asset. The issuer’s payout on an actual exercise of this series remains unverified here. [Test block and option address](https://github.com/lababidi/op-hook/blob/dadbdcf58c0eb353624fe3f75fa78af135bd7cae/packages/foundry/test/OpHookUniDeployed.t.sol#L124-L143) · [Vault address](https://github.com/lababidi/op-hook/blob/dadbdcf58c0eb353624fe3f75fa78af135bd7cae/packages/foundry/test/OpHookUniDeployed.t.sol#L165-L175) · [Historical block](https://uniscan.xyz/block/27503100) · [Issuer design, p. 1](https://greek.fi/greekfi.pdf#page=1).

**RangeCall binds one transferable right to one working v4 range.** Exercise closes that range, delivers up to the smaller of the requested amount and remaining base principal, and allocates the position's accrued fees to its LPs. At the far boundary, the hook removes the position and reserves the holder's cash claim. In the signed 0.75 WETH example the range delivered 0.683634796190046459 WETH, the holder received 4.408968 USDC, and ordinary spot supplied the remainder. [Single right](../src/rangecall/RangeCallRight.sol#L63-L82) · [Exercise and fee allocation](../src/rangecall/RangeCallHook.sol#L1049-L1084) · [Cap settlement](../src/rangecall/RangeCallHook.sol#L931-L946) · [Signed purchase](../research/rangecall-fork/SAFE-ENTRY.md).

BackStop is the closest prior winner to FloorRange. Its removal hook compares the entry and exit pool
prices, computes an IL measure and triggers a reserve payout above a threshold. Its swap premium depends
on realized volatility. FloorRange instead specifies in advance how many quote tokens the underwriter
must put up, then lets the LP deliver actual base inventory at an agreed floor. The fee share is set by
the underwriter accepting an auction offer. Both designs pay an underwriter from swap economics. The
inventory delivery, escrow transfer and identical swap deltas in the plain pool are the distinctions
we can demonstrate. [BackStop removal logic](https://github.com/youssef-jeddi/backStop/blob/77c0120047a08790def43d31ec8c6c9da56b62cb/contracts/src/BackstopHook.sol#L194-L223)
and [premium calculation](https://github.com/youssef-jeddi/backStop/blob/77c0120047a08790def43d31ec8c6c9da56b62cb/contracts/src/BackstopHook.sol#L322-L330).

BackStop's own Sepolia broadcasts also settle part of the prior-art question. Eight deposits by two addresses supplied mock reserve tokens. All 182 premium events matched actual PoolManager token transfers, and three underwriter withdrawals returned mock tokens. No IL claim event appeared across those addresses in the scanned blocks. FloorRange's demonstrable difference is the auctioned fee share and transfer of the actual LP inventory into one term's fully funded bid. [Original deposits, receipts and withdrawal](../research/floorrange-backstop/README.md).

### Concentrated-liquidity options outside UHI

Stryke's Dopex CLAMM V2 already sold expiring American-style rights over concentrated liquidity,
charged an upfront premium and supported partial exercise with a caller-selected swapper. On purchase
the handler withdraws the allocated v3 liquidity. Exercise supplies the opposite asset to restore
that liquidity and releases the surplus. Panoptic V1 shorts add range liquidity and longs remove it.
Longs pay streaming premia related to forgone fees and utilization. Its positions are perpetual and
can be force-exercised in specified conditions. Panoptic V2 also implements options on Uniswap v4.
Its v4 position manager adds liquidity for a short leg and removes it for a long leg.
[Stryke option mint and exercise](https://github.com/stryke-xyz/clamm/blob/5c270f88cfc94e8ab126eaba80464053921873cc/src/DopexV2OptionMarketV2.sol#L260-L473) ·
[Stryke liquidity handler](https://github.com/stryke-xyz/clamm/blob/5c270f88cfc94e8ab126eaba80464053921873cc/src/handlers/UniswapV3SingleTickLiquidityHandlerV2.sol#L697-L835) ·
[Panoptic V1 roles and settlement](https://github.com/panoptic-labs/panoptic-v1-core/blob/df4dc38dee4fe29fd889cffaa8097dccc561e572/README.md#L61-L88) ·
[Panoptic V2 v4 liquidity changes](https://github.com/panoptic-labs/panoptic-v2-core/blob/7db40a3ce3a4f7b2099ed5c9474c3eec3c8388bd/contracts/SemiFungiblePositionManagerV4.sol#L1067-L1075) ·
[V2 deployment manifest](https://github.com/panoptic-labs/panoptic-v2-core/blob/7db40a3ce3a4f7b2099ed5c9474c3eec3c8388bd/deployment-info-v4.json).

One Stryke market gives an observed comparison. On July 1, 2024, the Arbitrum WETH/USDC market
recorded 150 call opens and 95 put opens in 101 transactions, all with positive upfront premia.
The first call buyer paid 0.003626 WETH in premium plus 0.001233 WETH in fees to use 1.810845 WETH
drawn from five pre-existing positions. The buyer received the option NFT. This shows paid demand
for the Stryke terms. Those five positions gave up liquidity on sale, while the RangeCall position
keeps serving swaps. Neither the Stryke price nor the mint count establishes a RangeCall clearing
price or independent customers. [Selected Arbitrum transaction](https://arbiscan.io/tx/0x79da90779ee273ea54fc26efc569258d584772f3dd490398cf5093aa5a6ef00a) ·
[Full-day events, method and receipt](../research/stryke-premium/README.md).

Following the same 150 paid calls through seven days after the last expiry, the holders exercised
zero. All settled after expiry. The 491 underlying option legs ended with zero remaining liquidity.
The cohort paid 0.369746 WETH in premia plus 0.125714 WETH in protocol fees. The same market recorded
806 exercise events for options outside this cohort during the window. The purchases support willingness
to pay for Stryke's optionality. What a RangeCall buyer would pay for physical WETH remains open.
[Cohort, settlement receipt and verifier](../research/stryke-premium/lifecycle/README.md).

Opyn provides a physical-delivery comparison. Across eleven officially listed Ethereum ETH-call series, seven saw exercise. The first exercising wallet had previously bought its options on Uniswap. It paid 1 USDC, burned one option and received 0.004 native ETH. These transactions establish paid physical exercise. The buyer’s motive and its willingness to accept an LP’s variable remaining inventory are unknown. [Purchases, exercise and wallet balances](../research/physical-call-precedent/README.md).

On the supply side, the same-month Ethereum v3 USDC/WETH 0.05% pool had 21 WETH-only
additions that met RangeCall's opening geometry. Seventeen could each supply 0.75 WETH at
deposit. In the first such case, 7.046082 WETH entered an existing ordinary position that
remained funded for the next 24 hours. Eighteen of the 21 additions shared a single core
owner. The v3 results identify LPs already funding these ranges and give them a measurable
ordinary alternative. Their willingness to move to v4 and sell a right remains unobserved.
[All deposits, price checks and selected holding period](../research/rangecall-new-v3-ranges/README.md).

An LP with a matching ordinary v4 NFT can withdraw the liquidity and enroll it at the same
ticks in one Safe transaction. For a 0.021485 WETH position the signed migration saved
63,028 gas and preserved the original position when the last deposit failed. Its local auction
paid the LP just 0.107857 USDC. [Position, price, costs and withdrawal controls](../research/rangecall-existing-ranges/migration/README.md).

FloorRange has a different supply constraint. An ordinary v4 position at its original ticks
could supply 1,000 USDC of opening principal on 27 of 28 dates. Underwriting it would have
required 864.15–990.39 USDC in escrow. No position matched the fixed ±840 ticks of the earlier
payoff experiment, so that experiment's fee-share break-even cannot price the native ranges.
[LP funding, timing and collateral](../research/floorrange-existing-ranges/README.md).

Repricing the actual LP ticks gave the writer a pooled break-even share of **58.54–58.94%**.
The LP's worst-six-day comparison with an ordinary position holding 3.414368% in cash
supported only **10.23–10.46%**. The later fortnight came closest: the LP could pay 50%,
but only 0.03231 USDC per scheduled day was available for the writer's gas and capital,
against 0.23258 USDC in modeled costs. A quote from a funded writer able to operate
within that budget could change our assessment for those later conditions.
[Native terms, fee growth, exit marks and joint price intervals](../research/floorrange-native-share/README.md).

RangeCall's distinct behavior is visible **after the bid**. The same sell range stays deposited. It
earns ordinary position fees when price trades inside it, and those swaps determine how much base
remains deliverable. The holder can buy that base and collect the cash claim on inventory already sold.
If a swap finishes through the far bound, the hook closes the position inside that swap and funds the
cap claim even if a later swap reverses. Four reads of the same PoolManager position show its
liquidity surviving both the bid and an ordinary trader's swap. It earns the same **0.248883 QUOTE**
as the matched plain range and closes on exercise. [Position reads, fees and executed purchase](../demo/rangecall/README.md#the-buyers-decision) ·
[Cap and plain-pool checks](../test/rangecall/RangeCallLatch.t.sol).

A conventional 100 BASE call at the same strike has a gross exercise value of 2.019968 QUOTE
in the demo. The signed RangeCall delivers the same 100 BASE plus a 4.853393 QUOTE cash claim,
for a gross value of 6.873361. The comparison reverses when a conventional call promises the
entire original lot: price has already converted some of RangeCall's inventory. A bespoke OTC
contract could reproduce these terms. [Fixed-quantity and full-lot comparison](../research/rangecall-sizing/VANILLA.md).

## RangeCall — deciding whether to sell the right

A seller posts 1,000 base tokens. The auction clears at **5.101001 quote tokens**. If the range is never
reached, the seller finishes that path **5.101001** ahead of an otherwise identical LP. If the buyer makes
a full purchase inside the range, the seller finishes **11.249887** behind the same-close LP. The holder
gains the corresponding **11.249887**, after the premium. At the cap the range is removed in the crossing
swap. Run the [scenario](rangecall/RESULT.md#scenario-table-z1) to see the buyer's balance, the seller's
balance and the comparison position on each path. Liquidity, strikes and premium are fixture inputs.

An LP deciding whether to add inventory previously saw only the whole-lot ask. The writer planner
now simulates an optional deposit from the LP's funded wallet and shows its personal premium at
each end of the auction. One LP with a 3 QUOTE minimum could receive at most 2.414122 on its
existing shares. It added 167.722259 BASE, and an opening bid paid it 3.783004 QUOTE. A bid after
the 993rd second would pay less than 3 QUOTE. The wallet's threshold informs deposit or withdrawal
while those actions are open. The auction can still clear below it. The finalist's original
one-writer lot offered at most 14.450284 USDC, below both retrospective ordinary-LP break-evens.
[Wallet funding, signed claims in both token orders and finalist replay](rangecall/WRITER-WINDOW.md).

The operational questions are how much base is still deliverable, how much quote the holder needs,
and which amounts should cause the exercise to revert if state changes before inclusion.
The [holder quote](../src/rangecall/RangeCallExerciseLens.sol) and its [execution tests](../test/rangecall/RangeCallExerciseLens.t.sol)
answer these with raw token amounts. The holder can specify the minimum base delivery independently
of the maximum strike payment and minimum cash claim. If inventory drops below that minimum before
execution, the transaction reverts and the holder keeps the right. A successful exercise consumes the right, including on a partial purchase.

## FloorRange — pricing coverage and using it

The example LP starts with **82.2564** of marked value. An underwriter escrows **77.2513 quote tokens**
for a **26.5%** share of earned swap fees. On the flat path the LP ends with **83.5833** versus **84.0618**
without the floor. When base falls to 0.75 and the LP exercises, it ends with **78.4836** versus **64.6918**.
The underwriter loses **13.7917** on the second path. If the LP exercises before a rebound to 1, the LP
ends at **78.6732**, below the unprotected position's **84.3146**. These are simulated terminal marks.
They do not establish how often exercise will occur or what any real underwriter will bid.
[Complete ledger for both currency orders](floorrange/RESULT.md#scenario-table).

For a partial exercise, the LP receives principal on the shares being exercised and accrued fees on the
entire pre-exercise balance. The [account preview](../src/floorrange/FloorRangeLens.sol) separates the
two token inflows and the principal protected by the minimum-quote parameter. The
[differential tests](../test/floorrange/ExerciseReceipt.t.sol) compare the preview to wallet balance changes.

## Reproduce the evidence

With Foundry, Python 3 and the Git submodules installed, a single command reruns both scenario tests and
compares the positions in quote tokens. The optional weight controls the mix of two specified FloorRange
paths. With the fixture's premium, the RangeCall seller breaks even relative to the plain position at a
31.2% weight on the full-purchase path. FloorRange's two paths give a break-even near 3.35% on the drop
to 0.75 for each party. These are sensitivity thresholds for the stated exercise decisions and fee volume;
the weights are illustrative and the calculation excludes gas and funding costs.

```sh
python3 scripts/compare_scenarios.py --downside-weight 0.05
```

For the eight RangeCall paths, all four FloorRange outcomes and the quote-to-swap comparisons:

```sh
FOUNDRY_PROFILE=rangecall forge test --match-test test_I18_I9_scenarioTable -vv
FOUNDRY_PROFILE=floorrange forge test --match-test test_scenarioTable -vv
forge test --match-path test/QuoteCheck.t.sol -vv
```

The quote tests use the official V4Quoter and a real v4 PoolManager in a local EVM. The cap-crossing
test observes a live RangeCall series after quoting and a closed one after the actual swap.
The simulations measure conditional payoffs. Demand, executable auction prices in live markets and
routing by a public Uniswap interface require separate evidence.

## Finalist decision

**Select RangeCall.** A Safe can use its right to a still-trading v4 range and finish an exact 0.75-WETH purchase in one transaction. It leaves 22.030079 USDC more in the wallet than claiming cash and buying on the matched ordinary pool. The writer redeems 19.777109 USDC less than an ordinary LP at the same mark. The presenter can show the inventory, the smaller spot purchase and both withdrawals from fresh signed fork controls. [Replay the transaction](finalist-demo.md) · [Reconcile the two outcomes](../research/rangecall-fork/offline/README.md).

In a separate 28-day sample with a 2,000-USDC lifetime budget, 10- and 20-bp rights each let the buyer complete 14 orders. Waiting or buying 25 USDC early each completed 12. Both extra deliveries came from funded cash claims after a local v4 swap reached the cap. On both dates none of the four v3 comparison pools reached that cap and v4 returned below it in the same block. There were no physical deliveries in this sample. The 10-bp reserve remains an offer to test with prospective participants. [Funding on all 28 dates](../research/v4-september/FUNDING.md) · [The five cap observations](../research/v4-september/cap-marks/README.md) · [Signed 10-bp auction](../research/rangecall-reserve/wallet-holdout/preference/minimum/README.md).

A FloorRange underwriter seeking WETH earned 1.54–1.60 USDC more per week than a funded ordinary v4 limit range across eight native LP offers, with dated gas and both portfolios marked at each weekly close. On November 12 the LP could have delivered 0.497694 WETH by exercise, while only 0.100888 WETH entered the ordinary pool from its first touch through that block. The insured LP averaged 13.23–13.37 USDC less than ordinary liquidity over the eight weeks. [Weekly portfolio comparison and observed flow](../research/floorrange-week/standing/economics/late/standing-bid/README.md).

On 55 other dates we fixed the buyer’s morning wallet at 25 USDC and its confirmed purchase at 0.75 WETH. The buyer beat waiting and ordinary early buying on seven eligible dates. The writer beat the plain LP on the other 46. Under both preselected bidding strategies the favorable dates for the two sides did not overlap. On October 13 the buyer took 0.741954 WETH from the live range in one private closing transaction. It spent 3.734131 USDC more than the ordinary early buyer after gas. The writer gained 2.856154 USDC before gas. [Complete sample, signed counterexample and baseline funding](../research/rangecall-reserve/wallet-holdout/README.md).

The demonstrated use case is execution for an existing holder. A prospective buyer with only 25 USDC available in the morning could afford both auction reserves tested on the filmed date. The 20-bp seller lost against ordinary liquidity, while the 134-bp buyer lost against buying ordinary spot. Allowing the evening order to disappear, immediately selling surplus WETH and varying the assumed probability of confirmation from zero to one did not pay both sides at either reserve. The same ordinary buyer could buy WETH with 25 USDC early in either future. Across the 127 affordable integer reserves, a later bound also allows the writer to lose in one demand outcome and recover in the other. No reserve pays both parties in expectation on this price path for a risk-neutral holder exercising at close. No participant's confirmation probability was observed. [All affordable reserves and both demand outcomes](../research/rangecall-fork/entry-budget/venues/close/both/demand/intermediate/README.md). [Signed confirmed and cancelled orders](../research/rangecall-fork/entry-budget/venues/close/both/demand/README.md).

FloorRange did make entry cheaper for an existing LP. One signed partial migration of a 1,000-USDC lot saved 83,649 gas, and the original NFT retained more than four fifths of its liquidity. At eight selected standing LP ranges, however, even a late underwriter receiving 39.5916% of the fees lost 0.76–0.78 USDC per scheduled week at the signed funding cost. Choosing it for the final would need a funded provider and LP quoting acceptable terms on the same future range. [Native-range economics](../research/floorrange-week/standing/economics/late/README.md) · [Signed migration](../research/floorrange-week/standing/migration/README.md).

The preceding 28 dates sharpened the choice. RangeCall's five cash settlements financed all five winning procurement dates. Even the one full physical delivery could be obtained 3.466484 USDC cheaper by waiting for ordinary spot once the premium was counted. A writer with a strong preference to soften its worst days could still choose to sell, while another seeking average same-exit proceeds would reject the October offers. The signed November 15 film demonstrates an existing holder's decision. A buyer paying for that right in advance is the commercial hypothesis. [Both sides on October terms](../research/v4-october/README.md) · [November counterexample](../research/rangecall-procurement-risk/joint/README.md)

How much comes specifically from the right to take WETH? Holding the same cash entitlement and premium fixed, the original physical choice reduced the 0.75-WETH buyer’s cost on three of 53 eligible dates outside the pilot. It saved 24.359762 USDC across those dates, before gas. The writer gave up 23.925845 USDC in marked value relative to cash-only settlement. On the other 50 eligible dates the endpoints had identical token cost. This limits the claim we can make about the frequency and source of the filmed benefit. [Paired holder and writer portfolios on 56 dates](../research/rangecall-reserve/physical-entitlement/README.md)

October 13 verifies a second holder decision. Taking the full 0.75 WETH directly from the range saved an existing holder 1.687447 USDC before gas versus its cash claim plus the best spot purchase. The trade used no spot allowance. For the writer, no-bid recovery fell from 331,130 gas to 247,391 in one Safe transaction. At dated gas prices the November writer needed an average 5.08% equal-probability fill rate excluding the pilot, or 19.58% including it. October still lost money at full take-up. Actual willingness to bid remains unknown. [Signed full delivery and ordinary LP](../research/v4-october/call/physical/README.md) · [56 dates of listing costs](../research/rangecall-fork/unsold/dated/README.md)

For FloorRange we considered letting the LP elect automatic physical delivery on any first floor touch. Over 56 dates this would settle 12 terms instead of three. In both 28-day intervals the LP lost wealth at the common day-end mark relative to keeping the current exercise choice, even before charging any additional swap gas. The underwriter gained from receiving WETH on transient dips that reversed. Retain the LP's choice and keep FloorRange as the comparison project. [First-touch and matched ordinary positions](../research/floorrange-first-touch/README.md)


**Lead with RangeCall.** A buyer reserves the right to buy inventory from an LP that continues to
quote swaps. A single guarded exercise shows the actual base delivered, the cash claim, the strike
and the price the LP accepted for selling the right. The same-close withdrawal of a plain LP identifies
the cost borne by the seller.

For a writer worried about losing money on WETH, the original premium softened the ordinary LP's six worst days by 21.31 basis points on average. Selling WETH upfront to retain the same USDC cash softened them by 1.25 bp. The writer gave up 48.78 bp on the ordinary LP's six best days. Across the 27 non-demo dates the advantage over setting aside cash averaged 0.995–0.996 USDC per one-WETH offer before incremental costs, assuming every offer found a buyer. [Same capital, fee bounds and alternative exit times](../research/rangecall-reserve/writer-buffer/README.md)

The best observed alternative for a patient buyer was a free limit order. Across 28 daily windows, 37 CoW fills bought 0.70–0.80 WETH with native USDC. Two orders were registered by the daily bid. On November 12 the range had already sold all its WETH when the customer filled. A separate signed holder could claim 51.995775 USDC against its 4.364196 USDC premium. Its writer lost the same 47.631579 USDC against a matched ordinary LP. On November 20, spending 3.730125 USDC on the right would have left the first partial fill of the standing order short by exactly that amount. Neither customer paid a RangeCall premium. [Signed limits and funding](../research/call-demand/cow-buyers/bid-window/README.md) · [Price and cash at both fills](../research/rangecall-fork/observed-order/STANDING.md)

A solver can instead own the right before its customer arrives. The independent fork solver needed just 3.760085 USDC at entry and zero USDC at settlement to fill a 1,400-USDC order. GPv2 collected a new customer's signed payment, then the solver used it for the inventory and shortfall. The LP and opener needed 19.352972 USDC to match ordinary liquidity and costs at the historical rates. The solver could afford 18.877391 USDC, leaving a 0.475581 USDC gap. The real customer used ordinary CoW. [Customer and protocol receipts, plus same-solver ordinary spot](../research/rangecall-fork/observed-order/solver/order-funded/README.md)

A writer with an existing 7.046082 WETH v3 addition could reserve 1.513622 WETH and keep 5.532460 WETH ordinary. The ask fell from 33.244909 to 7.141589 USDC, fitting the buyer’s 10 USDC cap and delivering 0.75 WETH at the prescribed stress tick. Waiting for spot still won on the actual price path. For FloorRange, an unlevered USDC supplier giving up the observed Aave return would have needed 52.3061% in the most promising fortnight even with free gas. The LP accepted at most 50%. [RangeCall signed partial lots](../research/rangecall-new-v3-ranges/first-offer/PARTIAL-LOT.md) · [FloorRange historical capital costs](../research/floorrange-native-share/aave/README.md)

**Use the 0.75 WETH Safe order for the final pitch.** The holder's need exceeds the remaining
0.683635 WETH. One standard Safe batch exercises for that inventory and buys the shortfall.
The same Safe also executes the cash-and-all-spot alternative on the same-depth ordinary twin.
It saves 22.030079 USDC before gas on the exercise route, which uses 52,409 extra gas in the
published example. The writer ends 19.777109 USDC behind a plain LP at the common mark. A
one-atom tighter spot limit returns the entire batch to its pre-exercise token state. This
decision makes the inventory constraint visible using WETH, USDC and standard deployed contracts.
The 100 BASE demonstration remains reproducible with a local EVM and no archive endpoint.
[Safe decision and signed controls](../research/rangecall-fork/SAFE.md) · [Offline 100 BASE demonstration](../demo/rangecall/README.md).

A Safe owner can now generate both inner calls from a block-pinned quote. The CLI previously
returned a guarded exercise and the price of the missing WETH. With the added Safe route it
produced the entire unsigned batch, including the maximum spot payment. In the fork sample,
executing exactly those bytes used 569,831 gas. Submitting the same two calls separately used
648,791 gas and left the second fill dependent on its own inclusion. A hand-built atomic
transaction had identical signed bytes and gas. [Unsigned wallet plans and actual Safe fills](../research/rangecall-fork/SAFE-PREPARED.md).

For the filmed path, the answer also changes with the buyer’s independent upfront spending limit. At 10 USDC its signed two-step spot route cost 22.079578 USDC more than buying the right, before gas. At 500 USDC the same ordinary strategy was 6.604500 cheaper. The first advantage of one USDC atom occurred at 385.119174 USDC, using the closing price known in hindsight. [Signed budget comparisons and exact boundary](../research/rangecall-fork/entry-budget/README.md)

**Would the Safe have bought the right in the first place?** With a confirmed order and 2,000 USDC
available, buying the entire 0.75 WETH at auction time cost 1,305.171413 USDC, **50.829415 less**
than buying the right and taking delivery later. The right kept 1,301.411328 USDC available for
22 hours, worth only 0.163419 USDC at 5% annual interest. With initial spending capped at the
3.760085 USDC premium, the right beat an equally sized early spot purchase plus a later top-up by
**21.499915 USDC after gas**. All three wallets ended with exactly 0.75 WETH. An initial spending
limit or an uncertain future order is a customer hypothesis. [Three signed Safe strategies](../research/rangecall-fork/SAFE-ENTRY.md).

**What if the customer cancels?** On the filmed price path the Safe could exercise and sell the
delivered WETH in one transaction. It ended with zero WETH and a 15.678731 USDC profit after
the premium and gas. Buying the inventory early and selling it on cancellation earned 66.893485
USDC. Early purchase also cost less when the customer confirmed. Across the 27 other dates, even
choosing each day's order outcome to favor the right left the 20 bp buyer at least 1.002901 USDC
behind waiting per offer, before gas. This test used the fixed late decision and five quoted
venues. [Signed cancellations and the 27-date comparison](../research/rangecall-fork/order/README.md).

The holder CLI can now prepare both cancellation choices at one block. An existing funded Safe
earned **16.352557 USDC more after gas** by exercising and selling than with the directly signed
cash-only exercise. The ordinary pool paid exactly the quoted 1,251.444900 USDC for the delivered
WETH. A sale minimum one atom above the fill reverted the exercise too. This three-call route
requires enough QUOTE to pay the hook before selling the BASE. [Both currency orders, pre-existing balances and signed limits](../research/rangecall-fork/order/PLANNED.md).

**What if the buyer can never front the strike?** In a separate signed auction the Safe started
with exactly 3.760085 USDC. It spent that premium and minted the right directly to its own local
test contract. At exercise both held zero WETH and USDC. The contract sold the delivered WETH
inside the hook's existing callback, paid the 1,230.430520 USDC exercise debt from that sale and
transferred 21.014380 USDC to the Safe. Including the premium, trading gas and the test contract's
deployment, the first use gained **13.979531 USDC**. An equally funded early spot purchase resold
at close lost 0.477464 USDC after gas. The covered writer remained 19.777109 USDC below the
matched plain withdrawal. Keep the standard Safe procurement demo as the lead. This alternative
requires picking contract custody when bidding and answers the separate cancellation question.
[Exact cash flows, owner gas, failed direct sale and signed withdrawals](../research/rangecall-fork/cashless/README.md).

A buyer may care more about its largest procurement overruns than average savings. We priced a
known 0.75 WETH order at five venues at the bid block each day and used that cost as its budget.
In the second fortnight the original right lowered the average of the buyer's three worst overruns
from 2.6836% to 2.1980%. With initial spending limited to the premium, the right beat the
equal-spend spot strategy when the buyer gave those worst days over 19.81% weight. The writer
also gained 1.643659 USDC per offer before incremental costs. In the first window, where every
one of the three worst ordinary overruns coincided with a lapse, the right raised the worst-three
average from 0.4209% to 0.7057%. Buying all the WETH upfront fixed the budget in both windows
for buyers able to spend 1,217–1,823 USDC immediately. [405 entry and top-up quotes, daily budgets and risk weights](../research/rangecall-procurement-risk/README.md).

FloorRange led after the first signed demos because its protected exit is easy to explain. The
14-term replay changed our choice. In the sampled v4 pool the writer had positive expected gross
income *in the sample at marginal size*. At 5% carrying cost, accounting for the observed starting
liquidity and a hypothetical 1 USDC lifecycle gas cost eliminated that margin at every tested size.
The most the model supported was 0.115–0.144 USDC per term. Pricing the measured calls at the
historical blocks' base fees and median effective tips changes the conclusion for low-cost fills:
the modeled writer clears roughly **0.028–0.058 USDC per filled term** if another party pays settlement.
With the original two-call exit, paying for settlement itself removes that margin. A combined
underwriter settlement and claim saves **30,264 gas** after full exercise and **53,667 gas** on
unexercised expiry against the current separate calls. Repricing at the same historical settlement
blocks gives a modeled writer outcome of **−0.02195 to +0.00754 USDC per term**. Only the upper fee
bound covers its own costs. RangeCall uses the assets the LP already
placed in the range, vests the premium upfront, and has the more distinctive treatment of live
inventory. This is the team's choice for the competition. Neither auction has demonstrated a willing
bidder for the actual right. [Matched onchain replay and capacity limits](../research/v4-term-replay/README.md).

A second 14-day window in the same Ethereum pool further narrowed the case. From November 5–18 the
fixed-quantity RangeCall buyer at 01:59 lost **0.44 bp** before gas, compared with **17.57 bp lost**
from November 19–December 2. With all remaining inventory, the earlier window appeared profitable
at +6.34 bp. The 26.5% FloorRange writer in the earlier window lost **0.40–0.60 bp** even before
financing and gas. The fee share needed to cover its marginal expected payout and 5% financing in
that sample was **36.24%–38.03%**, before gas. Those rates would also cost the covered LP more.
[Prespecified holdout and pricing assumptions](../research/v4-holdout/README.md).

We exercised the November 15 right on a private fork of the existing Ethereum v4 PoolManager.
For 0.08347133 WETH, the buyer paid **150.124154 USDC** including the premium. Two signed spot
alternatives cost **153.213527** in the same-depth ordinary twin and **153.374330** in the
historical Ethereum pool. Both debits matched the official Quoter. The writer finished **2.984426
USDC behind** the matched plain LP before gas. This was the only physical exercise in that holdout.
At the point of exercise, the same ordinary wallet could instead take cash and buy WETH in the twin.
Both signed alternatives delivered the exact quantity and retired the right. Taking physical delivery
cost **2.440490 USDC and 29,971 gas less**. [Fork and five signed transactions](../research/rangecall-fork/README.md).

Previously a holder had to read the exercise lens, price the same quantity in an ordinary pool
and reconcile the cash claim by hand. One read-only command now compares the two routes at the
same block and checks whether the holder can use them. On the 100-BASE demo it returned 97.166639
versus 99.257961 QUOTE in both token orders. On the WETH/USDC fork it returned 146.364069 versus
148.804559 USDC. Those four prices matched the signed wallet debits. The spot leg still needs
router authorization and execution at the quoted price. [Holder tool and repeatable check](../tools/rangecall-holder/README.md).

When the right held just 36.308192 BASE of a 100 BASE order, buying the remainder in an ordinary
pool saved the EOA holder 1.542739 QUOTE before gas, or **1.372120** at 1 gwei and 3,000 QUOTE
per native token. With one BASE atom left, taking cash and buying the whole 100 was cheaper even
before gas. In the full-size 2025 study this extra route was never needed. With a one-sixth lot
it changed the late-bid procurement choice on 13 of 365 days. [Signed partial deliveries and ordinary fills](../research/rangecall-topup/README.md) ·
[Fixed-quantity historical comparison](../research/requested-quantity/README.md#when-a-smaller-lot-needs-an-ordinary-spot-top-up).

Would a higher minimum entry price help a FloorRange underwriter choose better terms? Requiring
WETH to hold its opening price admitted 10 of 28 offers. At a fixed 1,000 USDC position size,
those fills lost the writer an average **0.7871–0.8120 USDC each** after financing and its own gas.
Of the 18 declined terms, one LP gave up 0.5142–0.5176 USDC of net protection and the other 17
kept their fees. The guard gives the underwriter control over entry. It did not identify profitable
fills in these windows. [Both entry rules and all 28 offers](../research/floorrange-entry/README.md).

A covered LP also competes with an investor who keeps some USDC available. A 1,000 USDC investor
holding 34.14 USDC idle matched the covered LP's three-worst-day average in the first fortnight.
We fixed that cash amount for the next fortnight. The cash investor then finished about **0.34–0.36
USDC ahead per term on average** and 0.48–0.49 ahead on the three worst days. On November 14,
in the first fortnight, the contractual floor protected **2.78–2.87 USDC more** than holding cash.
The value proposition for an LP depends on those individual deep losses and the value it puts on
staying fully invested. [Same total liquidity, three portfolios and all fee assumptions](../research/floorrange-cash/README.md).

**Could both parties beat waiting to trade on ordinary v4?** On the 0.75 WETH Safe path, the
original auction's highest ask, 14.450284 USDC, was below the writer's break-even. After seeing
the path, we opened a separate series with a 134 bp reserve. The Safe actually paid
24.484533 USDC on the same auction second. At 1 gwei, it saved 0.6583–0.8879 USDC versus
buying at the close, and the writer gained 0.7762–1.0472 USDC versus ordinary liquidity.
Both parties paid their own gas. The range reflects whether the spot buyer traded before or
after the ordinary LP withdrew. This calibration uses one realized price path. A separate
LP supplied the pool for the buyer's spot top-up. [Paired transactions and ordinary LP proceeds](../research/rangecall-fork/joint/README.md).

With four existing v3 pools, the historical v4 pool and the local ordinary v4 twin, the Safe could buy the
full order on the existing v3 0.05% pool for 1,377.076157 USDC. The cheapest shortfall fill
was still the ordinary v4 twin. At the fitted premium, buying the right and taking that
v4 top-up saved 0.350881 USDC in tokens but cost **0.959205 USDC more after gas at 1 gwei**,
or 0.107562 more at the historical median fees. At the original premium the buyer saved
19.765247 after gas at 1 gwei, while the writer lost roughly 19.68 against ordinary liquidity.
The equal-depth v4 control isolates the hook, and the outside venues test a buyer's choice.
[Six pool quotes and signed purchases on the private fork](../research/rangecall-fork/v3/README.md).

Opening that series also cost the curator 147,834 gas. At 1 gwei, the six-pool buyer's maximum
premium exceeded the writer's minimum by only 0.087963 USDC. Opening cost 0.271167 USDC, leaving
a **0.183204 USDC shortfall** however the parties split that bill. At historical median fees,
0.726493 USDC remained to split. If the writer covered opening, its minimum was 23.650478 USDC
and the buyer's maximum was 24.376971. The actual 24.484533 USDC premium exceeded that ceiling.
[Opening transaction and fee assumptions](../research/rangecall-fork/v3/README.md).

Increasing the LP's deposit from 1 to 10 WETH while keeping the background liquidity fixed made
the fitted reserve viable against a buyer who deferred the entire purchase. At 1 gwei the writer
gained 9.302001 USDC after opening costs, and buying 7.5 WETH through the right saved 2.706466
USDC against the best tested direct spot fill at close. But a buyer who spent the same
244.845314 USDC on spot at entry and purchased the rest later saved **11.591779 USDC more**.
Buying the whole order at entry saved 764.231149 USDC versus the right. Even at the writer's
minimum premium, two ordinary purchases still beat the right. The finalist therefore keeps
the 0.75 WETH holder decision. The larger order demonstrates when liquidity and user timing
can support the terms on this one historical path.
[Signed transactions and the cost of first use](../research/rangecall-fork/scale/README.md).

We kept the 134 bp reserve as an experiment. Excluding the date used to fit it, a 0.75 WETH
buyer accepting all offers lost **22.958104 USDC per offer** at 134 bps versus **1.044422 USDC**
at 20 bps. Twenty-four of the 27 rights lapsed. With the fitted Safe's 24.484533 USDC bid limit,
only 13 of the 27 higher-priced offers were affordable. The historical replay values each
ordinary purchase at the same marginal price and cannot measure a finite-size routing advantage
on those days. [Both reserves, bid limits and per-day outcomes](../research/rangecall-reserve/README.md).

We then obtained exact-output quotes for the required quantities at each purchase block,
choosing among five existing Ethereum v3/v4 pools. The 134 bp buyer still spent **22.918506 USDC
more per offer** than late spot before gas. On 25 dates both strategies bought the same 0.75 WETH
at the same time. Only the two physical exercises changed the spot order size. The quotes
improved the modeled buyer outcome by just 0.039599 USDC per offer. These are archived contract
quotes for this order size. [All 140 quotes and the 27-day cost comparison](../research/rangecall-reserve/finite/README.md).

**Keep the original 200-tick opening distance.** We tried 100 ticks to give a 0.75 WETH buyer
more opportunities for delivery. Across the two fortnights, including the filmed date, lapses
fell from 24 to 20. Both distances still produced only three physical deliveries, one in full.
The closer range sold more WETH into the market before exercise, leaving **1.656742 WETH** for
buyers across all offers versus **2.065480 WETH** under the original terms. Three offers also
lost bid eligibility. Each writer was compared with a plain LP at its own identical ticks and
liquidity. [Preselected distances, ordinary LP balances and daily outcomes](../research/rangecall-distance/README.md).

**Would an earlier exercise solve the shortfall?** We kept the 200-tick range and gave the holder
one earlier attempt after the observed discount covered its premium and a reference gas charge.
Five of six attempts passed their guards at the next block. Full 0.75 WETH deliveries increased
from one to five across 28 offers. Using historical quotes for the spot legs, a buyer free to wait
until 23:59 would have paid **2.672421 USDC more per offer** under the early policy than under the
original late policy. An earlier delivery requirement could justify that difference. The finalist
keeps the late exercise. [Fixed trigger, guard failure and 25 same-block spot quotes](../research/rangecall-exercise-window/README.md).

In the **100 BASE offline trade**, we executed the
spot buyer and ordinary LP together on one hookless pool, reversing their transaction order in a
second run. At a common closing mark, the buyer's maximum and LP's minimum premium overlapped by
just **0.0649–0.0733 QUOTE** before gas. The 6.1111 QUOTE paid in the demo was below both writer
minimums. At 1 gwei and 3,000 QUOTE per native token each interval disappeared. For a sale before
the price move, the buyer and LP must value the possible outcomes differently enough to cover their
costs. The field test is to obtain independent bid and ask prices for the same quantity, lot,
expiry and gas terms. Scaling both liquidity and target quantity by 10× still left a gap. At 100×,
a signed bid of **690.348587 QUOTE** and subsequent 10,000 BASE delivery left the buyer and writer
ahead by at least **2.2967 and 2.3993 QUOTE**, respectively, after their own gas. We selected the
bid timestamp with knowledge of the price path. The result shows a feasible auction price on that
path. It leaves the real participants' advance willingness to pay unmeasured.
[Both transaction orders, signed scale test and thresholds](../research/rangecall-sizing/JOINT-PREMIUM.md).

**When would each participant actually choose this?**

- A FloorRange LP that needs quote on a drawdown can pay with a fraction of *earned* fees, keep the
  remainder, and choose when to convert the base. An LP willing to carry the base through a rebound
  may prefer the plain range. Exercising fixes the exit and gives up that recovery on the delivered units.
- A FloorRange underwriter must value the fees and the opportunity to acquire base enough to lock quote
  and accept the LP's choice of timing. A standing limit buy fills according to market orders. Here the
  LP decides whether and how much to deliver. A writer who expects thin flow, fee dilution from competing
  liquidity or a deep drop can rationally decline even a fully collateralized term.
- A RangeCall seller with a sell-range inventory target can earn premium while waiting and tolerates
  giving up part of the rally. The seller also gives up its freedom to withdraw that enrolled range
  once the pre-auction cutoff has passed and while the right is live. That matters for a market maker
  who expects to change ticks or take inventory off the venue before expiry. In 28 historical
  sale-to-close windows in the ordinary WETH/USDC pool, we observed 15 reductions on nine days.
  None of the 39 position changes used a width accepted by RangeCall. Those withdrawals show why
  flexibility can matter, but do not price the commitment of an eligible seller.
  [Pool events, eligibility and transaction links](../research/rangecall-lp-exits/README.md).
- We also reconstructed positions that never changed during the study. One funded position
  met the current width and price-distance rules on 27 bid days. It held 0.021485 WETH, just
  2.86% of the 0.75 WETH demo order. Raising the maximum width from 960 to 1,010 ticks would
  still cover at most 5.45%, even pooling different strikes. Buying every eligible cash claim
  on the original position would have cost its buyer at least 0.140474 USDC more than it paid
  out, even at the contract's lowest reserve and zero gas. The finalist keeps its existing
  range limits and treats attracting new LP inventory as a market hypothesis.
  [All outstanding positions, StateView checks and premium bounds](../research/rangecall-existing-ranges/README.md).
- A RangeCall buyer can reserve the right with a small upfront payment and fund the
  strike later. The inventory shrinks as the price rises. A buyer who needs guaranteed physical quantity
  by a fixed date has an incomplete hedge. The minimum-fill guard prevents an unwanted fill but cannot
  create inventory. On the two ETH samples a scheduled exercise policy failed to cover the example ask
  before gas. In 2025 the same policy averaged 36.14 bp across 351 eligible terms, below the 51.01 bp
  modeled price in every quarter but above the 20.40 bp reserve on the full-year average. A later
  auction fill at a lower price remains economically possible. [Paired price replay](../research/decision-replay/README.md)
  and [full-year challenge](../research/annual-replay/README.md).

Eight buyer-initiated vanilla ETH call trades totaling 84 ETH appeared in a prespecified one-day
window with roughly comparable strikes and time remaining. These fills show that someone paid for
short-dated upside. Vanilla exercise and settlement differ materially from RangeCall's dwindling
inventory and lapse, and a buy can close a short. They establish neither a RangeCall clearing price
nor distinct customers. The strongest reason to revisit FloorRange would be a funded offer from an
underwriter and an LP willing to surrender that fee share for the same floor, size and term.
[Observed ETH call prints and contract differences](../research/call-demand/README.md).

For RangeCall, collect two independent prices **before** the price path is known. Give both sides
the same pool, tick range, opening inventory, expiry and cap rule. Ask the buyer to state when it
learns its WETH requirement, how much USDC it can spend at entry, its maximum premium and how it
would buy any missing WETH. Ask the LP for its minimum premium to keep the range committed and
its ordinary plan for that inventory. Timestamp both prices before revealing either. An overlap
at a Dutch price that the buyer can actually take would support this pairing. Execution by both
funded parties would establish a sale. The local signers in this repository represent neither
party's market demand. [Prospective questions and matching rule](market-questions.md).

## Would ordinary traders use the live RangeCall pool?

At the same depth and fee, four signed spot orders paid the same token amounts in the live hook
and plain v4 pools. The hook used an extra 8,656 gas on three orders and 185,929 gas on a 10 WETH
order that crossed the cap. If the option actually induced the LP to add one WETH of opening
inventory, the ordinary alternative would have had less depth. In that case the 0.75 WETH spot
buyer saved **0.213732 USDC after gas** at 1 gwei. A 0.066365 WETH order still cost more through
the hook. Public router selection and incremental liquidity remain open market questions.
[Twelve spot executions and both liquidity controls](../research/rangecall-fork/routing/README.md).

We then replayed the first qualifying historical swap with a reproducible starting state. A trader
sold 0.035993483884664933 WETH. At that size, the option writer earned 0.000001636067449302 WETH
in additional fees on the private fork, verified by redemption. Its liquidity improved the trader's
gross output over background alone by 0.000517 USDC. The extra gas cost more, leaving the trader
0.007012 USDC worse off at the original fee rate. The local hook still beat the best of five existing
pools by 0.019241 USDC after gas, but the local pool had 8.65 times the historical pool's active
liquidity. The original Ethereum transaction contained eleven swaps.
[Original transaction, exact order and LP redemption](../research/rangecall-fork/routing/observed/README.md).

## Could the LP just keep more quote?

For a 1,000 USDC position, we tried every allowed fixed share of earned fees against two stated
decisions. A fully funded writer needed to recover payouts, carry and gas on average. An LP
concerned with downside needed its worst three days in each fortnight to average at least as much
wealth as ordinary liquidity with 3.414368% kept in cash. In the first fortnight the writer needed
62.15%–65.28% of fees, above the contract's 50% cap. In the second it needed 27.19%–28.55%, while
the LP could give up only 0.24%–0.25%. No permitted fee share met both criteria in either
fortnight. The LP comparison excludes each portfolio's own gas. Different LP
preferences or costs could change its decision. [28-day fee-share calculation](../research/floorrange-share/README.md).

We applied the same rule to the preselected 0.30% USDC/WETH pool. Across 28 days its 125 swaps
generated too little fee income for the fully funded writer. Even assigning all post-funding LP
fees to the 1,000 USDC position and paying the writer half, its modeled loss averaged at least
5.191413 USDC per term in the first window and 0.408981 in the second. The observed active
liquidity cost just 0.105–0.129 USDC to reproduce in the modeled range. Adding 1,000 USDC could
change both the flow and the price path. [Fee bounds, collateral and LP downside](../research/floorrange-share/tier3000/README.md).

A plain LP can also buy a put. Below the floor, its v4 range holds a maximum BASE quantity known
at entry. A put on that exact quantity and strike, exercisable at the same exit, matches the
gross downside protection. FloorRange's practical difference is the LP's ability to deliver its
actual tokens into funded quote at that time. In the 28-term study, a European put held to
midnight paid on one day and the modeled early FloorRange exercise paid on three. A nearby
listed put still traded at 20.13 USD per ETH shortly after one early exit, and its smallest
order was one ETH against an LP needing 0.582 WETH. The prints establish time value and a size
mismatch. They leave the executable cost comparison open.
[Same-position comparison and actual put trades](../research/floorrange-put/README.md).

An ordinary LP can also withdraw on the same signal and sell all its WETH. We priced the ordinary
principal and both LPs' WETH fees on five existing pools, and signed the spot exits for the three
trigger dates. On November 5 the ordinary LP could sell its WETH principal for 945.356267 USDC,
above the 939.579861 USDC available from escrow. The floor paid more on November 14 and 20.
Across 28 terms, including fees given up on the 25 untriggered dates, the covered LP lost
0.314–0.334 USDC per 1,000 USDC term before gas. Letting the LP surrender protection and take the
WETH on November 5 would improve its cash outcome by 5.7764 USDC and cost the writer essentially
the same amount. We kept the existing contract. [Three signed all-cash exits, fee bounds and exercise costs](../research/floorrange-spot/README.md).

In the original same-liquidity comparison, the covered LP starts with 82.2564 quote of value and
exits with 78.4836 in the 25% drawdown. A full plain LP exits with 64.6918. A second investor could
start with the same 82.2564, own only **21.48%** of that plain position and keep **78.52%** in quote.
Another LP owns the remainder, so pool liquidity, trades and fees in the comparison stay the same.
We chose these weights to match this specific drawdown and held them fixed on the other paths.

| Same opening capital | Covered LP | Fractional plain position plus idle quote | Covered minus alternative |
| --- | ---: | ---: | ---: |
| Market stays flat | 83.5833 | 82.6442 | +0.9391 |
| Falls to 0.75 and LP exercises | 78.4836 | 78.4836 | 0.0000 |
| Recovers to 1 after the LP exercises | 78.6732 | 82.6985 | −4.0253 |
| Recovers to 1 and the LP holds | 83.7691 | 82.6985 | +1.0706 |

This comparison identifies an LP with a reason to buy: one who wants the full range earning fees
and wants the choice to sell its remaining base for quote. Simply holding more quote also reduces
downside and avoids dependence on an underwriter. The match holds only at the chosen stress. The
calculation uses the measured plain position pro rata, assumes an existing allocation at inception
with zero interest on cash, and excludes entry and execution costs. Reproduce it with
`python3 scripts/compare_scenarios.py`.

An option-holding solver that lost the historical customer order could still close with zero WETH and zero USDC. It transferred its right to a callback holder, exercised, sold the received WETH to v3 and paid the hook from those proceeds in one signed transaction. It retained 19.356184 USDC, or 14.636917 after the original premium and dated bid and close gas. The matched writer gave up 15.529221 USDC over ordinary liquidity. After valuing both sides and the curator, the solver's highest sustainable premium still fell short by 0.955970 USDC. [Four sibling receipts, writer withdrawals and the cost of first use](../research/rangecall-fork/observed-order/solver/no-order/README.md).

## What the underwriter can do with purchased base

An underwriter wanting WETH could put the same USDC into an ordinary narrow v4 buy range. Across
the 28 offers, the model delivered WETH to the underwriter on three dates and left the ordinary
bidder with WETH on two. After repricing each side's measured gas at its relevant historical blocks,
underwriting trailed the ordinary bid by **0.120–0.147 USDC per term** overall. On November 14 the
ordinary range filled, then converted back into USDC before the next-block withdrawal. The LP
later delivered 0.529607 WETH to the underwriter. The ordinary buyer could still have bought that
same quantity on v3 with 2.743424 USDC left before gas. Added liquidity could change the price
path. [Signed controls, same-quantity spot quotes and required trading volume](../research/floorrange-standing-bid/README.md).

A second LP can keep a FloorRange term alive after the first LP exercises. The underwriter can now
pull the base it has already paid for on that partial exercise, while the quote needed for the
other LP's floor stays reserved. On a two-LP test, selling the 84.0205 base immediately returns
62.8256 quote. Waiting yields 41.8832 on a further decline or 83.7677 on recovery. Each alternative
is a real swap through a funded v4 position in a local EVM, starting from the same exercise. Early
collection adds an optional 89,789 gas at most in these two orders. The LP's exercise costs 22 gas
more. Underwriting still exposes the writer to the drop before exercise. [Contract and gas evidence](floorrange/RESULT.md).

The fee budget can also be measured. In one existing Ethereum v4 USDC/WETH pool on December 2, a
hypothetical position over the prescribed range earned **13.90–15.72 bp** of opening deposit value.
A 26.5% share translates to **3.92–4.43 bp of escrow** before costs. The interval accounts for an
intra-block move across an uninitialized virtual range boundary. Pool observations and exchange-price
replays describe different portfolios. Only bids for a live FloorRange term would establish its
clearing fee share. [Pool, blocks and fee reconstruction](../research/v4-fees/README.md).


## What the RangeCall buyer pays for timing

An initially funded 25-USDC buyer could afford either the original or the repriced whole lot. The 20-bp winner spent its remaining 21.239915 USDC on morning WETH. It saved 20.357333 USDC over ordinary purchases across the two historical markets, while its writer lost 19.755837 against the matched ordinary LP. At 134 bps the buyer kept the small change. The writer gained 0.968611 but the buyer lost 1.457477. None of 28 signed combinations across four morning budgets paid both parties their ordinary alternatives. [Bids, partial inventory deliveries and LP withdrawals](../research/rangecall-fork/entry-budget/venues/close/both/README.md).

The full-year buyer exercising for all remaining inventory averaged −14.30 bp per offered day at the hypothetical halfway fill. Waiting
until the last full minute of the same one-hour Dutch auction reduced premium paid by 28.80 bp per
offered day and reduced gross payoff by 1.04 bp. Net became +13.46 bp per offered day before costs,
with the matched sellers correspondingly behind plain LPs. Of 365 offered terms, the late policy
could fill 345 assuming no other buyer. The same late policy lost 8.07 bp per offered day in the
2026 fortnight. Execution timing, another buyer, gas, willingness to sell at the clearing price
and the need to fund physical exercise remain real constraints.
[Timing rules, late fills and distribution](../research/auction-timing/README.md).

The demo buyer needs only **100 of the initial 1,198.0161 BASE**. Fixing that request across the
same 365 days and buying any missing units on the market changes the late-bid mean from +13.46 to
**+3.46 bp of opening position value per offered day**, before expenses. Of 345 purchased rights, 50
beat their premium. Only 55 of the 365 procurement orders received physical delivery from the hook.
The large majority of gross value was cash (21.85 bp, including the cap), with only 1.87 bp from
physical delivery and 20.25 bp paid in premiums. The midpoint bid lost 24.87 bp per offered day.
The 2026 late-bid sample also lost 16.33 bp. The demo proves a specific existing holder's execution
choice. An ex-ante buyer also needs an affordable ask for the quantity it expects to use.
[Fixed-quantity procurement and plain LP reconciliation](../research/requested-quantity/README.md).

A buyer with a known requirement and cash available can buy immediately. In the signed demo, buying
100 BASE at the bid time cost **100.070039 QUOTE**, compared with **103.277721** for the complete
RangeCall route and **104.111354** for buying spot after the rally. The early buyer committed
93.958957 more quote upfront than the option premium and took the full price risk. The unresolved
customer question is how much a buyer would pay to defer that decision when its future need is uncertain.
[Three executed procurement alternatives](../demo/rangecall/README.md#if-the-buyer-already-knows-it-will-need-100-base).

An ordinary wallet can also spend just the **same premium-sized cash** at the bid and buy the rest
later. That signed two-swap strategy costs 0.584536 QUOTE more before gas on the demo path, but
0.829478 less after gas at 1 gwei and 3,000 QUOTE per native token. On the 365 late-bid ETH paths
the right reduced days more than 5% over the bid-time purchase budget from 35 to 8 versus split
spot, while increasing days more than 2% over budget from 85 to 160. Its worst late-bid overrun
was 17.91%. In the later 14-day window the right had the larger average overrun on its worst two
days. [Budget distributions and equal-capital controls](../research/requested-quantity/README.md#what-happens-to-the-buyers-budget-on-expensive-days).

Selling the right over a smaller part of the same total LP liquidity trades a lower premium for less
available inventory. At the original close, rights over all, half and one-sixth of the range all
delivered 100 BASE for 103.2777, 102.6489 and 102.2296 QUOTE including premium. At pool tick +600
the half-size right still had **108.9246 BASE** available, while the one-sixth right held only
**36.3082 BASE** and the original order reverted. Each split also added over 281,900 gas for the
writer with existing allowances. The demo retains the full position. The seller can choose a size
based on the buyer's required amount and price stress. [Nine executed sizing scenarios](../research/rangecall-sizing/README.md).

On the exact Ethereum pool and dates used for the underwriting comparison, all 14 terms passed the
market-price screen. The modeled buyer netted −38.60 bp per offered term at the midpoint and
−9.00 bp at the last full minute. Two physical exercises and zero cap latches account for those
outcomes. An unattended buyer lost the entire premium on every term. This venue check strengthens
the case for presenting a controllable inventory right with explicit costs. It weakens a claim that
simply waiting to bid makes buying the right profitable. [Matched v4 replay](../research/rangecall-v4/README.md).
