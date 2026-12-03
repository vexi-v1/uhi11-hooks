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

BackStop is the closest prior winner to FloorRange. Its removal hook compares the entry and exit pool
prices, computes an IL measure and triggers a reserve payout above a threshold. Its swap premium depends
on realized volatility. FloorRange instead specifies in advance how many quote tokens the underwriter
must put up, then lets the LP deliver actual base inventory at an agreed floor. The fee share is set by
the underwriter accepting an auction offer. Both designs pay an underwriter from swap economics. The
inventory delivery, escrow transfer and identical swap deltas in the plain pool are the distinctions
we can demonstrate. [BackStop removal logic](https://github.com/youssef-jeddi/backStop/blob/77c0120047a08790def43d31ec8c6c9da56b62cb/contracts/src/BackstopHook.sol#L194-L223)
and [premium calculation](https://github.com/youssef-jeddi/backStop/blob/77c0120047a08790def43d31ec8c6c9da56b62cb/contracts/src/BackstopHook.sol#L322-L330).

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

## Finalist decision

**Lead with FloorRange.** The question for the LP is whether to exchange a known share of future
fees for a minimum price on the base still in the position. The LP can size that trade directly from
the exercise receipt. The same receipt identifies who bought the base and exactly where the quote
came from. A matched plain LP can exit in the same block. This makes the trade-off visible in one
transaction even to someone who has never seen the protocol.

| Official criterion | How the team weighs the evidence |
| --- | --- |
| Originality · 30% | RangeCall has the stronger claim to an unusual right over a working sell range. FloorRange has the closer insurance precedent. Its distinct claim is physical delivery from a working LP position against fully reserved quote at an auctioned fee share. |
| Implementation distinctiveness · 25% | Both use real v4 positions and preserve swap amounts. FloorRange integrates the exact inventory removed, prior fee accrual and escrow settlement in one LP action. RangeCall additionally demonstrates an atomic cap latch and guarded physical purchase. |
| Impact · 20% | FloorRange addresses a measurable LP loss and shows who absorbs it. Both products still need evidence of a willing counterparty. The ETH replay makes the dependence of RangeCall's value on holder behavior especially clear. |
| Functionality · 15% | Both have mined local transactions, exact withdrawal controls, conservation checks, tests for both token orders, official swap quote comparisons and deployable production bytecode. |
| Pitch · 10% | FloorRange can demonstrate the LP's downside, its counterparty and the baseline in one side-by-side exit. RangeCall must also explain residual inventory, the cash claim and a right that can expire unused. |

**When would each participant actually choose this?**

- A FloorRange LP that needs quote on a drawdown can pay with a fraction of *earned* fees, keep the
  remainder, and choose when to convert the base. An LP willing to carry the base through a rebound
  may prefer the plain range. Exercising fixes the exit and gives up that recovery on the delivered units.
- A FloorRange underwriter must value the fees and the opportunity to acquire base enough to lock quote
  and accept the LP's choice of timing. A standing limit buy fills according to market orders. Here the
  LP decides whether and how much to deliver. A writer who expects thin flow, fee dilution from competing
  liquidity or a deep drop can rationally decline even a fully collateralized term.
- A RangeCall seller with a sell-range inventory target can earn premium while waiting and tolerates
  giving up part of the rally. A buyer can reserve the right with a small upfront payment and fund the
  strike later. The inventory shrinks as the price rises. A buyer who needs guaranteed physical quantity
  by a fixed date has an incomplete hedge. The minimum-fill guard prevents an unwanted fill but cannot
  create inventory. On the two ETH samples a scheduled exercise policy failed to cover the example ask
  before gas. In 2025 the same policy averaged 36.14 bp across 351 eligible terms, below the 51.01 bp
  modeled price in every quarter but above the 20.40 bp reserve on the full-year average. A later
  auction fill at a lower price remains economically possible. [Paired price replay](../research/decision-replay/README.md)
  and [full-year challenge](../research/annual-replay/README.md).

A change in evidence can change the lead. A funded RangeCall buyer showing executable bids for a
specified inventory target and expiry would strengthen RangeCall. If a comparable v4 range generates
too little fee income for a FloorRange writer's conditional loss, cost of capital and execution costs,
the coverage auction has no demonstrated source of supply. An unfilled auction and a filled auction
at an assumed price are different outcomes. The evidence here supports a technical finalist and an
explicit test for demand.

## Could the LP just keep more quote?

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

## What the underwriter can do with purchased base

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
