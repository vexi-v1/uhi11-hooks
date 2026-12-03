# Mine a guarded RangeCall exercise

A holder asks for exactly **100 base tokens** from a live sell range. One transaction exercises the right, delivers the base, applies the cash claim against the strike payment, and fixes the writer's proceeds. An equally funded LP in a second, hookless Uniswap v4 pool provides the comparison.

From the repository root, with the submodules initialized, Foundry and Solidity 0.8.26 installed, and Python 3 available, run:

```sh
python3 demo/rangecall/run.py
```

The command builds the project, starts a fresh local Anvil chain (31337), uses its disposable accounts over a private IPC socket, and shuts it down after redemption. It requires no private key, RPC URL or external network during the run. A repeat run with cached build artifacts took about two seconds on the demo machine. To capture a new receipt with exact integers, transaction input, logs and wallet balances, use `python3 demo/rangecall/run.py --json`.

## What to show

1. **The outstanding right.** The hook and the plain pool start at the same price with the same 0.05% fee. Each comparison LP deposits **1,198.016133099329708316 base** into ticks 200–690, with identical background liquidity. The holder pays **6.111082211130150733 quote** in the auction. The writer can claim that premium while the original range still serves swaps.
2. **The mined exercise.** Both pools execute the same swap through the official v4 test router. The runner verifies their Swap events agree on input, output, active liquidity and ending price. The holder sends the lens-generated calldata directly to the deployed production hook. The minimum fill is 100 base, the gross strike is **102.020031989393413798 quote**, and the holder receives a **4.853393356173407050 quote** cash claim. The ERC-20 wallet changes by **+100 base and −97.166638633220006748 quote** in this transaction.
3. **The LP comparison.** The exercise creates a redeemable payout. The writer's wallet changes only when the writer redeems. The plain LP withdraws its actual range from the twin pool at the same closing price. The script checks both transfers against wallet balances.

| Account or entitlement | Immediately before the exercise | Immediately after the exercise |
| --- | --- | --- |
| Holder wallet | 0 base + 243.888917788869849267 quote | 100 base + 146.722279155649842519 quote |
| Writer wallet | 801.983866900670291684 base + 0 quote | 801.983866900670291684 base + 0 quote |
| Writer entitlement | Live range and 6.111082211130150733 quote in claimable premium | 615.107539176110524758 base + 601.043499089644361832 quote redeemable, including the premium |

| Actual withdrawal | Base tokens | Quote tokens |
| --- | ---: | ---: |
| RangeCall writer | 615.107539176110524758 | 601.043499089644361832 |
| Matched plain LP | 715.107539176110524758 | 497.765778245294204351 |
| Writer minus plain LP | −100 | +103.277720844350157481 |

At the closing pool price of approximately 1.0404 quote per base, the writer finishes **0.762279 quote below** the plain LP in this scenario. The premium offsets part of the value transferred to the holder. The mark excludes network gas.

The [example receipt](example-receipt.json) records the guarded exercise in block **31**, transaction **`0xbe657b7f60fa3a83a4404e32e3c9180bc26d7e9e28dbfc0be9fd0943fb893d1f`**, status **1**, gas **493,530**. This hash identifies the local Anvil transaction. The runner deploys the regular RangeCall hook using CREATE2 at an address with the required permission flags and executes each step through ordinary transactions, including the LP's redemption and the plain LP's withdrawal.
