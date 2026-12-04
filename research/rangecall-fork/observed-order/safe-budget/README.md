# Sign the observed sell budget from a Safe

A holder with one right and **1,396.239915 USDC** can sign either choice through the normal wallet CLI. The comparison reuses a real CoW seller's limit of at least 0.757276858299182323 WETH for 1,400 USDC. The disposable holder funded its own right with a prior **3.760085 USDC** premium. Both branches begin with the same Safe, nonce, balance, active right, block and historical ordinary v4/500 pool. The Ethereum observation was parent 26,419,988. The signed purchases below ran on private chain 31337. The original CoW order was filled independently for 0.765171137863897650 WETH. [CoW transaction](https://etherscan.io/tx/0xbabef634fab6d7daacef674b4c616d905545b07dd5b28abecfcffd377a19e3b9) · [Frozen specification](PROTOCOL.md)

| CLI route | WETH from right | USDC sent to spot | WETH from spot | WETH received | Wallet USDC after | Success gas | Gas on one-atom rejection |
|---|---:|---:|---:|---:|---:|---:|---:|
| `inventoryPlusSpot` | 0.750033424724760461 | 44.213585 | 0.024159849656571664 | **0.774193274381332125** | 0 | 570,238 | 569,094 |
| `cashPlusSpot` | 0 | 1,398.987940 | 0.757329035796335794 | **0.757329035796335794** | 0 | 540,290 | 509,934 |

Both delivered the exact wallet amounts from the previous revision’s read-only CLI, which was run against the same pinned state alongside the new signing CLI. Inventory delivered 0.016864238584996331 WETH more than cash-plus-spot. Cash-plus-spot cleared the actual signed limit by 0.000052177497153471 WETH. Spending only the remaining wallet balance at this v4 pool while retaining the right was quoted at 0.755855744042104298 WETH, below the limit. In the separate five-venue study, the v3/100 residual leg delivered 0.774206646672683047 WETH including inventory, **0.000013372291350922 WETH more** than the v4 inventory route. No public CoW order or solver authorization enters the fork transactions. [Earlier five-venue exact-input study](../SELL-BUDGET.md) · [Signed v4 receipts](observed.json.gz)

The inventory strike was 1,354.774355 USDC and the claim was 2.748025 USDC. In a sibling test, the Safe approved exactly **1,352.026330 USDC** to the hook and **44.213585 USDC** to Permit2 and via Permit2 to the router. It delivered the same 0.774193274381332125 WETH. The cash branch used zero hook allowance for payment and spent the claim plus the full available wallet budget on spot. The holder signed a minimum inventory quantity, maximum gross strike, minimum claim, fixed spot input, and minimum spot output. At this mark the signed wallet debit equals the budget. If exercise still succeeds with a larger claim or lower strike, the spot input stays fixed and the wallet keeps the improvement in USDC.

The program also ran both plans on a pair of local 18-decimal test tokens with BASE as currency0, against the same deployed Ethereum v4 PoolManager, Universal Router and Safe infrastructure. From an 800 QUOTE budget and a 700 BASE minimum it delivered 787.438091971932461910 BASE via inventory or 772.105986905459704102 via cash. The inventory alone covered the minimum there, so its spot leg used a zero minimum. Joining both routes on the observed Ethereum pair checks the other currency order and the 6-to-18 decimal conversion. [Opposite-order receipts](opposite.json.gz)

With the optional direct-venue selector, a signed cash-first purchase delivered **0.764784164430570017 WETH** and inventory-first delivered **0.774206646672683047 WETH**. Both spent the original daily budget including premium. The larger cash purchase saved 18,762 gas and received 0.007455128634234223 more WETH than v4 alone. [Five venues and signed sibling trades](venues/README.md)

## Reproduce

```sh
python3 research/rangecall-fork/observed-order/safe-budget/mine.py --verify research/rangecall-fork/observed-order/safe-budget/observed.json.gz
python3 research/rangecall-fork/observed-order/safe-budget/mine.py --verify research/rangecall-fork/observed-order/safe-budget/opposite.json.gz
```

The verifier needs Python, `cast` and local `anvil`. It recovers the signed Safe owner and outer signer, rebuilds both calls from the original read-only comparison, checks the exact-input swap direction and amounts against PoolManager's event, and reconciles ERC-20 transfers separately on each side of exercise and swap. Actual CLI execution and independently encoded execution produced the same signed bytes on sibling snapshots. Reversing route evaluation order reproduced the same two transaction hashes.

A user minimum one atom above the quote, a wallet one atom short, or a revoked ERC-20 allowance to Permit2 prevented the CLI from returning a signing payload. In a separate negative control the harness deliberately signed a spot minimum one atom above the quote. The hook leg returned and the router rejected that delivery. The outer transaction reverted with empty logs, consuming signer gas at 1 gwei. The Safe nonce, right, receipt, allowances, tokens and spot state matched the pre-execution reads. At revision `dd35711`, requesting either fixed-budget signing plan failed before submission. The captured baseline records its source hash and both CLI errors.

To regenerate, use Foundry 1.3.5, initialized contract dependencies, a source checkout containing `dd35711`, and the same Ethereum archive settings as the main fork rehearsal. The output filenames must be new. Quotes and signatures use disposable local Safes.

```sh
forge build --quiet
python3 research/rangecall-fork/observed-order/safe-budget/mine.py --mine observed --out /tmp/observed-budget.json.gz
python3 research/rangecall-fork/observed-order/safe-budget/mine.py --mine opposite --out /tmp/opposite-budget.json.gz
```
