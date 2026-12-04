# Can the seller reserve just enough WETH for the order?

The writer can pledge **1.513622 WETH** of the observed 7.046082 WETH addition and leave
5.532460 WETH in an ordinary position. At the original bid second, the production hook
charged the Safe **7.141589 USDC**, within its 10 USDC premium ceiling. That lot still
delivered the entire **0.75 WETH** order at the preselected midpoint. The smaller
3.538660 USDC lot covered the opening order, then missed it at the midpoint.
[Study design](PARTIAL-LOT-PROTOCOL.md) · [Original deposit, auction time and outside quotes](README.md).

| Fixed lot | WETH pledged at opening | WETH left ordinary | Ask at 01:59:11 UTC | WETH removable at tick 198700 | Signed bid under 10 USDC |
| --- | ---: | ---: | ---: | ---: | --- |
| Entire original addition | 7.046082 | 0 | 33.244909 | 3.491336 | Reverted |
| Minimum for 0.75 at opening | 0.750000 | 6.296082 | 3.538660 | 0.371625 | Filled |
| Minimum for 0.75 at midpoint | 1.513622 | 5.532460 | 7.141589 | 0.750000 | Filled |

For WETH as currency1, the quantity at an in-range price is
`floor(L × (sqrtPriceX96 − sqrtLowerX96) / 2^96)`. The opening calculation uses the
upper boundary. The midpoint uses tick 198700. The minimum integer liquidity values
are 1,009,850,467,428,679 and 2,038,041,899,743,469. One fewer liquidity unit would miss
the target by 494 WETH wei at opening or 10 WETH wei at midpoint, respectively.

In the midpoint stress branch the first Safe's minimum-fill transaction reverted with
`BaseBelowMin()`. It retained its right and token balances. The second Safe received
0.75 WETH and a 31.434716 USDC cash claim against the 1,699.916273 USDC gross strike.
A price further toward the cap can leave even this lot below the order minimum.
Each Safe used disposable local funds. The observed market never reached that midpoint
in the ordinary v4 pool, whose minimum tick for the day was 199147.

## What each side gained or spent at the scheduled close

At 23:59:11 UTC both lots held enough WETH and had zero cash claim. Each Safe successfully
executed a guarded 0.75 WETH purchase for **1,699.916273 USDC** on a separate branch.
The same order was available for **1,677.374982 USDC** on ordinary v3, confirmed by the
existing signed spot control. With the premium already spent, letting the option lapse
and using spot saved **22.541291 USDC** over exercising. [Scheduled spot receipt](spot.json).

| Outcome before gas | Opening-sized | Midpoint-sized |
| --- | ---: | ---: |
| Buyer pays over spot-only if it buys the right, lets it lapse, and uses spot | 3.538660 USDC | 7.141589 USDC |
| Buyer pays in total if it takes the right and exercises | 1,703.454933 USDC | 1,707.057862 USDC |
| Writer premium received over a same-depth ordinary v4 allocation on lapse | 3.538660 USDC | 7.141589 USDC |
| Displaced v3 fees valued at the scheduled mark, holding observed fee growth fixed | 0.417488 USDC | 0.842556 USDC |
| Writer premium less those displaced fees | 3.121172 USDC | 6.299033 USDC |

The local comparison keeps total liquidity, ticks, background and price path equal. The writer
placed the unsold units in an ordinary position with no attached series in the same v4 pool.
Neither the scheduled close nor the selected ordinary v4 path put these ranges in the money.
The all-ordinary control returned 7.046081896204048868 WETH and zero USDC. Each split returned
one WETH wei less in aggregate principal because v4 rounds each removal down separately.
The seller received its premium in the redemption transaction. The lapse branch and the
guarded exercise branch start from the same pre-close state.

The v3 comparison values historical fee growth separately for the whole addition and for
the unpledged units. Moving the pledged units would displace 211,284 USDC atoms and
92,206,137,265,587 WETH wei for the smaller lot, or 426,404 atoms and
186,086,927,938,207 wei for the larger one. The scheduled v3 mark was 2,236.332441 USDC/WETH.
Moving actual liquidity could change marginal fee growth, routing and price impact.
The measurement omits migration, sale execution costs for WETH, and future changes in volume.
No historical LP or buyer placed an option order.

## Gas paid by each participant

For both lots the Safe used **324,149 gas** for its bid. A first-time hook approval added
103,819 gas. A buyer who lets the right lapse and makes the same ordinary purchase incurs
that extra 427,968 gas on top of the spot route. The outside Safe purchase used 213,263 gas
plus 138,526 for first-time ordinary approvals. At 1 gwei and the closing mark the extra
427,968 gas alone costs approximately 0.957 USDC. The guarded exercise branch used
436,919 gas, in addition to the hook approval and the bid.

The ordinary v4 writer used 399,986 gas for one allowance, deposit and removal. The split
writer used 699,614 or 699,626 gas for both allowances, both deposits and both withdrawals
including the premium. The additional 299,628 or 299,640 gas costs about 0.670 USDC at the
same illustrative gas price. Series creation consumed a separate 147,834 or 147,846 gas.
The closer used 194,811. Local WETH wrapping and test funding are excluded. The ordinary
control and the split have equal total liquidity. These figures measure new v4 positions;
a holder leaving its already funded v3 position in place avoids re-entry transactions.

## Reproduce

With Foundry installed, run the offline verifier from the repo root. It recovers the Safe
and transaction signatures and checks the actual token transfers. The output includes
raw amounts, gas and the fixed integer liquidity tests.

```sh
study=research/rangecall-new-v3-ranges/first-offer
python3 "$study/partial.py"
```

To repeat with fresh disposable wallets, initialize pinned submodules and compile.
The mining command signs exclusively on two private Anvil forks of Ethereum
block 26,352,093 and reads public fee growth at 26,359,249. Signer addresses and some
calldata gas can change with each run.

```sh
git submodule update --init --recursive
FOUNDRY_PROFILE=default forge build
python3 "$study/partial.py" --mine /tmp/uhi-partial.json.gz --cache /tmp/uhi-partial-fees
python3 "$study/partial.py" --verify /tmp/uhi-partial.json.gz
```

The two successful historical-price fills demonstrate deliverability and affordability
under the fixed premium limit. The selected close gave the buyer a lower-cost alternative;
buyer willingness to pay for that protection remains unmeasured.
