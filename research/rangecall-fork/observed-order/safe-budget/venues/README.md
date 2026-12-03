# Compare direct venues for a fixed-budget purchase

For the November 15 order parent, asking the holder CLI to compare four additional v3 fee tiers materially helped the **cash-plus-spot** choice. It delivered 0.007455128634234223 more WETH than the ordinary v4 route, used 18,762 less gas, and improved the holder's marked outcome by **13.652513 USDC**. Inventory-first had only 44.213585 USDC left to route. Comparing venues improved that choice by **0.024660 USDC**. Keep the selector as an optional closing decision. [Frozen comparison](PROTOCOL.md) · [Signed sibling receipts](observed.json.gz)

Every branch started from the same local Safe, nonce, existing right, 1,396.239915 USDC and archived ordinary markets at Ethereum block 26,419,988. The original 1,400 USDC full-day budget includes the already-paid 3.760085 premium. Each signed choice exhausted the closing budget and cleared the user's minimum of 0.757276858299182323 WETH. Source-chain liquidity was read at this parent. The signed Safe transactions were mined on chain 31337.

| Choice and spot budget | Default v4/500 WETH | Best quoted direct venue and WETH delivered | v4 gas → selected gas | Value of extra WETH | Net improvement at observed fee |
|---|---:|---|---:|---:|---:|
| Inventory + spot, 44.213585 USDC | 0.774193274381332125 | v3/100, 0.774206646672683047 | 570,226 → 570,046 | 0.024449 USDC | 0.024660 USDC |
| Cash + spot, 1,398.987940 USDC | 0.757329035796335794 | v3/100, 0.764784164430570017 | 540,278 → 521,516 | 13.630505 USDC | 13.652513 USDC |

The inventory path used 0.750033424724760461 WETH from the hook. Both paths received a 2.748025 USDC claim. The historical customer actually received 0.765171137863897650 WETH through CoW, exceeding the best modeled cash-plus-spot amount by 0.000386973433327633 WETH. The same v3/100 inventory output was independently signed in the earlier sell-budget study. All figures describe this single decision at its original mark. [Public customer transaction](https://etherscan.io/tx/0xbabef634fab6d7daacef674b4c616d905545b07dd5b28abecfcffd377a19e3b9) · [Prior full-day budget trade](../../SELL-BUDGET.md)

## What the spot legs could buy

These are the outputs for each exact USDC input, before adding any physical inventory. The CLI compares each input independently, ranks finite single-pool quotes by output and retains the specified v4 pool on a tie, then the lower v3 fee. Only the selected v3/100 and original v4/500 executions were signed.

| Direct venue | WETH for 44.213585 USDC | WETH for 1,398.987940 USDC |
|---|---:|---:|
| v4/500 | 0.024159849656571664 | 0.757329035796335794 |
| v3/100 | 0.024173221947922586 | 0.764784164430570017 |
| v3/500 | 0.024163656707066948 | 0.764571054553272011 |
| v3/3000 | 0.024099415849493004 | 0.762516595044649405 |
| v3/10000 | 0.023987164211474848 | 0.757217902235294107 |

The cash choice would miss the signed minimum via v3/10000. On the opposite currency-order fixture, every v3 fee tier was absent. Both opt-in choices fell back to v4 and reproduced the default's complete signed transaction bytes, balance changes and gas. Exact input exhaustion was checked from each selected pool's Swap and token transfers. Its feasibility elsewhere depends on the available liquidity. [Reverse-order receipts](opposite.json.gz)

## Gas and reproducibility

The parent's official StateView mark was **1,828.339365 USDC/WETH**. The actual order transaction in its immediate child paid **0.641557544 gwei** per gas. The block base fee was 0.218785839 gwei and its gas-weighted P50 priority fee was 0.457959816 gwei. At base plus P50 the respective net gains were 0.024672 and 13.653720 USDC. At the transaction's observed fee the extra outputs would cover up to 20,843 and 11,620,358 additional gas units, respectively. Both selected routes used less gas, so higher nonnegative gas prices favor the selected route under these fixed measurements. Local receipts charged 1 gwei on both paths. Repricing those units gives a historical scenario without promising inclusion at these fees or accessibility of the same prices later. [Original receipt and fee inputs](origin.json)

```sh
dir=research/rangecall-fork/observed-order/safe-budget/venues
python3 "$dir/replay.py" --verify "$dir/observed.json.gz"
python3 "$dir/replay.py" --verify "$dir/opposite.json.gz"
```

Both commands work offline with `cast`, `anvil` and Python. The verifier recovers the Safe and outer signatures, checks the forward QUOTE-to-BASE v3 path and its cumulative minimum, and reconciles exact USDC/WETH transfers between the Safe and each pool. A fresh local execution requires the parent study's build and archive prerequisites. Use new output paths.

```sh
python3 "$dir/replay.py" --mine observed --out /tmp/uhi-budget-venues-observed.json.gz
python3 "$dir/replay.py" --mine opposite --out /tmp/uhi-budget-venues-opposite.json.gz
python3 "$dir/reprice.py" /tmp/uhi-order-gas-origin.json
```
