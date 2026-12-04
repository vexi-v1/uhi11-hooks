# Would a buyer pay because the evening order might disappear?

On the selected November 15 path, **neither the original 20-bp auction nor the previously fitted 134-bp auction makes both participants better off at any probability of order confirmation**. At 20 bps the buyer wants the right and the writer receives too little. At 134 bps the writer gains and the buyer prefers ordinary spot. The buyer can spend 25 USDC before learning demand. In each terminal state both alternatives deliver exactly the required WETH. [Predeclared comparison](PROTOCOL.md)

A subsequent check covers every affordable intermediate reserve, allowing losses on cancellation to be offset by gains on confirmation and vice versa. With the holder exercising at the selected close and risk-neutral accounting, all 127 reserves fall short for every order-confirmation probability on this one market path. [Exact bounds, signed storage changes and independent verifier](intermediate/README.md)

### One morning decision for two possible outcomes

The order requires 0.75 WETH if confirmed and zero WETH if cancelled. Each row commits to one morning strategy and then takes its cheaper executable closing action. With 1,975 USDC released at close, these were the lowest-cost early allocations within each auction. Costs include the signing account's ETH gas at the dated rates. Negative costs mean the wallet made a cash profit.

| Morning strategy | Buyer cost if cancelled (USDC) | Buyer cost if confirmed (USDC) | Writer gain over ordinary LP, either outcome (USDC) |
| --- | ---: | ---: | ---: |
| Wait | 0.000000 | 1,377.133922 | |
| Buy ordinary WETH with 25 USDC | −1.254447 | 1,375.817383 | |
| Buy the 20-bp right for 3.760085, put the remaining 21.239915 into WETH | −21.072399 | 1,355.460050 | −19.755837 |
| Buy the 134-bp right for 24.484533, keep the remaining 0.515467 in cash | 0.727320 | 1,377.274860 | +0.968611 |

For a risk-neutral buyer who assigns confirmation probability *p*, multiply the cancellation column by *1−p* and the confirmation column by *p*. The **same** ordinary strategy, buying 25 USDC of WETH early, beats waiting at both endpoints. Relative to it, the 20-bp buyer saves 19.817952 USDC on cancellation and 20.357333 on confirmation. The 134-bp buyer pays 1.981767 and 1.457477 USDC more. The market path is fixed in this exercise. Neither the probability of receiving the order nor the distribution of future prices was observed. [Signed morning and confirmed outcomes](../README.md) · [All state-contingent choices](results.json)

On cancellation, selling the ordinary buyer's 0.014427608395294334 WETH returned **26.482487 USDC**. The 20-bp holder exercised for 0.683634796190046459 WETH and sold it together with its early WETH for **1,277.192118 USDC**. Those tokens were worth 1,276.451500 USDC at the ordinary v4 mark. The 134-bp holder sold just the exercise inventory for **1,254.697901 USDC**, versus a mark of 1,253.967714. All three selected the canonical v3 100-pip pool from five direct size-specific quotes. Each signed minimum filled to the atom. The 20-bp holder finished with 2,021.761598 USDC, the 134-bp holder with 1,999.782848 USDC, and both with zero WETH. The separate owner paid ETH gas. These sales realized gains on one rising path even when the order disappeared. [Closing quotes, actual transfers and signed transactions](sales.json.gz)

### What the LP receives

With full exercise, the covered writer redeemed 1,810.333464 USDC at 20 bps or 1,831.057912 USDC at 134 bps, with zero WETH. The ordinary twin returned 0.683634796190046459 WETH and 576.142859 USDC. Its closing mark was 1,834.265489 USDC/WETH. The canonical spot sale takes place outside that twin, so it does not change the twin's inventory or fees. If the holder took only cash, the writer kept the twin's WETH quantity plus 575.493976 or 596.218424 USDC respectively. Those cash-exercise outcomes were −0.641890 or +20.082558 USDC relative to the plain LP after each writer's deposit and redemption gas. A standalone curator also spent 0.134556 USDC opening the lot. The writer collected the escrowed premium on redemption. [Signed writer and ordinary redemptions](../evening.json.gz)

### What if a cancelled order releases no evening cash?

The direct Safe must pay a 1,234.839488-USDC strike net of its 4.408968-USDC claim **before** selling the delivered WETH. That requires **1,230.430520 USDC** at the closing call. The 20-bp spend strategy had zero USDC left. Its funded cancellation used the staged evening release. Removing that transfer made the same private full exercise revert. The Safe kept its right, nonce and morning WETH. The signer paid the failed transaction’s gas. The 134-bp hold strategy had 0.515467 USDC left and would need another **1,229.915053 USDC** for this direct full sale.

With no release the ordinary buyer still sold for 26.482487 USDC. Its first USDC receipt into the empty wallet added 17,100 gas, giving a net profit of **1.248951 USDC**. The 20-bp holder that had spent the premium change could take its cash claim and sell its early WETH in one transaction. It ended with 26.908414 USDC and earned **1.234911 USDC** after both morning trades and its closing transaction. Under this split-entry policy a confirmation probability above **0.068918%** covers the small standalone cancellation shortfall. The 20-bp writer loses at either endpoint. The 134-bp holder that kept its change could collect its claim without additional funding, finishing with 4.924435 USDC and paying **20.536221 USDC** in net costs. A different contract holder has previously exercised and sold within the callback to self-finance the strike on the ordinary twin. It required different custody from the bid onwards. [Zero-release signatures and rollback](sales.json.gz) · [Callback evidence and deployment costs](../../../../../cashless/README.md)

The normal wallet also allows bidding and spending the displayed-ask change in **one** Safe transaction. At 20 bps it spent 21.236905 USDC on the early spot order, retained 0.003010 USDC after the cheaper fill and held 0.012255913697675615 WETH. With no later funding, a signed cash exercise and sale left **26.908235 USDC**, a **1.296641-USDC** gain after 444,076 morning gas and 483,103 closing gas. That beats the same ordinary cancellation by 0.047690 USDC even at zero confirmation probability. The everyday wallet can therefore reverse the split-entry buyer's small loss in this state. The writer still received the same cash-exercise outcome. [Original atomic bid](../entry-batch/README.md) · [State and cost reconciliation](results.json)

### Could a different exercise fraction rescue either price?

At 20 bps the premium is below the cash claim on every exercise, even if the buyer takes zero WETH. The strike is below the closing mark, so every additional unit delivered costs the writer more. Giving the writer free RangeCall execution, crediting the entire ordinary deposit and withdrawal gas bill and granting two atoms for strike rounding still leaves it **at least 0.370980 USDC behind**. At 134 bps, grant the buyer free RangeCall gas and funding, the most favorable morning marginal price, an optimistic late purchase cost and an unlimited sale at the best closing marginal rate. The same 25-USDC ordinary strategy still beats this buyer by **at least 0.909165 USDC for any p**, even when cancellation releases no cash. The inequalities cover arbitrary early allocations and state-dependent partial deliveries at each of these two reserves. Their five-percent annual carry sensitivities still reject the two offers. Intermediate reserve prices under demand uncertainty remain untested. [Bounds and assumptions](limit.py) · [Rounded results](limit.json)

Each morning and evening action uses its own authenticated Ethereum observation and historical gas rate. The 25-USDC buyer already had its Safe and USDC grants. Sales prefunded the router with the exact WETH and needed no WETH approval. The release is the buyer's later funding in this example. The baseline charges its measured trade gas and no borrowing or setup fee. The uncertainty experiment adds cancellation to the existing fixed-demand hard-budget study. Earlier cancellation evidence used a morning wallet with 2,000 USDC, a different ordinary pool and one reserve. [Earlier cancellation study](../../../../../order/README.md) · [Multi-date procurement risk](../../../../../../rangecall-procurement-risk/joint/README.md)

### Reproduce

With Python 3 and Foundry installed, run from the repository root. Only the final command needs the built contracts and Ethereum archive access. It signs on private chain 31337.

```sh
p=research/rangecall-fork/entry-budget/venues/close/both/demand
python3 "$p/sales.py" "$p/sales.json.gz"
python3 "$p/compare.py" | cmp - "$p/results.json"
python3 "$p/limit.py" | cmp - "$p/limit.json"
python3 "$p/sales.py" --mine /tmp/new-demand-sales.json.gz
```
