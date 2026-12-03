# RangeCall in under four minutes

My Safe needs 0.75 WETH. The range still has 0.683635 WETH. I can take that inventory and buy the difference, or collect cash and buy everything on spot. The cues below take about two minutes. Use an Ethereum archive endpoint with the pinned block available. The signer and all transactions are local to Anvil, chain 31337. Choose a new evidence filename for each run.

```sh
python3 research/rangecall-fork/run.py --safe --present --evidence safe-demo.json
```

| Live cue | Say or show |
| --- | --- |
| Start the runner | “My Safe owns a RangeCall and needs 0.75 WETH. The LP kept its range open to other traders after selling the right.” |
| At the prompt | Read both USDC quotes for the same 0.75 WETH. Both complete batches have been simulated for this Safe at the same block. Point to the recipient, nonce and unsigned transaction hash for the inventory route. |
| Press Enter | One Safe transaction executes both calls. Show the local receipt hash, gas and wallet balances. The owner authorizes a Safe message and signs the outer Ethereum transaction. |
| Compare the same holder’s choices | The same Safe could take the same cash claim and buy all 0.75 WETH. Read the matched-pool cost difference and extra gas from this run. The premium was paid before either choice. |
| Close with the LP | The writer’s wallet stays unchanged during exercise. A later redemption pays it. Compare the two LPs’ withdrawals at the same mark, including premium and fees. |

Setup, approvals, the bid and swaps to the closing mark precede the prompt. The holder CLI then
prepares both options using read-only calls. Enter authorizes the displayed Safe digest and
submits the inventory route first. After it is mined, the runner measures the other choices and
ordinary LP withdrawal on restored branches. Cancelling at the prompt leaves both choices unsigned.

To recover the signers and verify the saved receipts offline:

```sh
python3 research/rangecall-fork/run.py --verify safe-demo.json
```

The published sample leaves the Safe with 0.75 WETH in both branches. The exercise route spends 1,352.240743 USDC and the same-depth alternative spends 1,374.270822 USDC. The difference is 22.030079 USDC before gas. The writer is 19.777109 USDC behind the ordinary LP at the common mark. [Verified receipt and limits](../research/rangecall-fork/SAFE.md) · [Offline 100 BASE demonstration](../demo/rangecall/PRESENT.md).
