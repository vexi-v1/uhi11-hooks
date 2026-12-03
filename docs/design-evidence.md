# What the two hooks add to a v4 LP position

## What UHI11 evaluates

Atrium's December 1, 2026 judging email assigns 30% to the idea's originality, 25% to the implementation's
distinctiveness, 20% to impact, 15% to functionality and 10% to the pitch. The current theme is
[Active Management and Curated Liquidity](https://atrium.academy/sponsors).
The comparisons below are our interpretation of those criteria. Atrium's directory identifies prize recipients
and describes their projects. Individual judges' scores and reasons are unavailable.

| Prior Uniswap Prize recipient | What the prior project did | What a reviewer can check here |
| --- | --- | --- |
| [Voltaire, UHI8](https://github.com/AtriumAcademy/UHI-Hook-Data/blob/9c2faeb267778f07de8430ea0ca98b29134df630/hook_directory.md#L33628-L33648) | Enabled European option purchases through swaps. | RangeCall auctions a single transferable purchase right over tokens the LP deposits into a sell range. The position continues to serve swaps. The strike, remaining inventory and premium reconcile against the final LP and holder balances. |
| [Paradox Fi, UHI8](https://github.com/AtriumAcademy/UHI-Hook-Data/blob/9c2faeb267778f07de8430ea0ca98b29134df630/hook_directory.md#L21236-L21247) | Split future LP fees into fixed and floating income. | In RangeCall, the buyer pays the premium upfront. In FloorRange, accrued position fees pay a funded underwriter. The scenario tests track who pays and who receives each amount. |
| [BackStop, UHI9](https://github.com/AtriumAcademy/UHI-Hook-Data/blob/9c2faeb267778f07de8430ea0ca98b29134df630/hook_directory.md#L2887-L2916) | Matched LPs and underwriters for impermanent-loss insurance. | FloorRange sets a price for base tokens delivered on exercise. The underwriter escrows the maximum quote payout before coverage begins. An LP may still lose money relative to the original deposit or to holding. |

## RangeCall — deciding whether to sell the right

A seller posts 1,000 base tokens. The auction clears at **5.101001 quote tokens**. If the range is never
reached, the seller finishes that path **5.101001** ahead of an otherwise identical LP. If the buyer makes
a full purchase inside the range, the seller finishes **11.249887** behind the same-close LP. The holder
gains the corresponding **11.249887**, after the premium. At the cap the range is removed in the crossing
swap. Run the [scenario](rangecall/RESULT.md#scenario-table-z1) to see the buyer's balance, the seller's
balance and the comparison position on each path. Liquidity, strikes and premium are fixture inputs.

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
