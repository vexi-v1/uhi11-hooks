# RangeCall in under four minutes

My Safe already owns a RangeCall. It needs 0.75 WETH, and the LP’s sell range still has 0.683635 WETH. From the finalist repo root, with Python 3.10+ and Foundry 1.3.5 installed, run the inventory choice.

```sh
python3 research/rangecall-fork/offline/replay.py inventory --evidence reviewer-inventory.json
```

Read the `Exercised` and `Swap` entries under the same receipt, then the `Holder` balances. The LP range supplied 0.683635 WETH and an ordinary pool supplied 0.066365 WETH. The Safe ends with 0.75 WETH and 643.999172 USDC. The separate writer withdrawal appears under `After redeem`. The 3.760085-USDC premium was paid before this decision. Use a fresh evidence filename each time.

An anonymous download and extraction of the [public source](https://github.com/vexi-v1/uhi11-hooks/archive/10e62fbabee9396069daa9c14323b614c5cb0bc0.tar.gz) followed by that command took **1.554 seconds** on a Mac with Python and Foundry already installed. Execution took 0.539 seconds with outbound TCP and UDP blocked. The saved fork uses chain 31337. The Safe owner authorized the choices when the checkpoint was built, and the reviewer’s new relayer signs the transaction that appears under `Mined`. [Compare the cash alternative and both LPs](../research/rangecall-fork/SAFE.md#who-accounts-for-the-holders-22030079-usdc-saving).

With Python 3.10+ and internet access on macOS or glibc Linux, use the [source with the temporary tool download](https://github.com/vexi-v1/uhi11-hooks/archive/16152930cf77719d08efca5a044800a5b76c15b7.tar.gz) and add `--fetch-foundry` to the same command. [Two signed cold starts](../research/rangecall-fork/offline/README.md#starting-with-python-alone).

## Live presentation with a fresh Safe owner signature

For the interactive version, prepare the [Solidity build and archive access](../README.md#finalist-demo). The audience chooses which route the Safe owner signs first. The speaking cues take about two minutes.

```sh
python3 research/rangecall-fork/run.py --safe --present --evidence safe-demo.json
```

| Live cue | Say or show |
| --- | --- |
| Start the runner | “My Safe owns a RangeCall and needs 0.75 WETH. The LP kept its range open to other traders after selling the right.” |
| At the prompt | Read both USDC quotes for the same 0.75 WETH. Both complete batches have been simulated for this Safe at the same block. Point to the common recipient and nonce, then the distinct unsigned Safe hash beside each quote. |
| Choose a route | Press Enter for range inventory plus spot, or type `cash` to claim cash and buy all 0.75 WETH on spot. One Safe transaction executes both calls. Show the local receipt hash, gas and wallet balances. The owner authorizes a Safe message and signs the outer Ethereum transaction. |
| Compare the same holder’s choices | The runner restores the same starting state and executes the other route. Read the matched-pool cost difference and extra gas from this run. The premium was paid before either choice. |
| Close with the LP | Show the inventory-route writer control. The writer’s wallet stays unchanged during that exercise. A later redemption pays it. Compare the two LPs’ withdrawals at the same mark, including premium and fees. |

Setup, approvals, the bid and swaps to the closing mark precede the prompt. The holder CLI then
prepares both options using read-only calls. The selected batch is the first transaction signed and mined after the prompt.
After its receipt and wallet balances appear, the runner restores the initial state for each
alternative. Type `cancel` or use Ctrl-D to exit with both settlement plans unsigned.

New evidence files identify the authorized route, Safe digest, outer transaction hash and
settlement order under `presentationSelection`. Offline verification checks the selected plan’s
nonce, calldata and signatures against the saved receipt. The sibling blocks share one parent.
To observe the actual signing and submission order for both choices and cancellation, run the
integration check with a fresh output directory.

```sh
proof=$(mktemp -d)
for answer in enter cash cancel; do
  python3 research/rangecall-fork/check_present_choice.py "$answer" "$proof" || exit 1
done
```

To recover the signers and verify the saved receipts offline:

```sh
python3 research/rangecall-fork/run.py --verify safe-demo.json
```

The published sample leaves the Safe with 0.75 WETH in both branches. The exercise route spends 1,352.240743 USDC and the same-depth alternative spends 1,374.270822 USDC. The difference is 22.030079 USDC before gas. The inventory-route writer is 19.777109 USDC behind the ordinary LP at the common mark. [Verified receipt and limits](../research/rangecall-fork/SAFE.md) · [Offline 100 BASE demonstration](../demo/rangecall/PRESENT.md).

A December 3 anonymous shallow clone at revision `aae2bd8` completed checkout, build, the default
Enter choice with saved evidence, and offline signature verification in **112.0 seconds** on Apple
Silicon. The stages took 48.2, 33.3, 29.8 and 0.8 seconds. Foundry 1.3.5 and Solidity 0.8.26 were
already installed, and Anvil used its default storage cache. The chosen transaction contained
the inventory transfer and the ordinary spot transfer at Ethereum block 26,423,850's fork state.
[Read the two events with cast](../research/rangecall-fork/SAFE.md#what-moved-in-the-focal-transaction).

Two fresh runners executed each audience choice first. Their signed JSON files can be verified
offline with the same command. [Inventory-first and cash-first receipts](../research/rangecall-fork/hosted/README.md).


A CoW customer signed a sell-kind order spending 1,400 USDC for at least 0.757277 WETH and received 0.765171 WETH. It was first recorded 15 seconds before settlement. An independent wallet on a private fork targeted that observed output and spent 1,383.473728 USDC including its earlier premium. The writer finished 15.529221 USDC behind a matched ordinary LP. The real buyer had zero USDC at the morning auction. [Fixed-budget replay of the customer’s signed limit](../research/rangecall-fork/observed-order/safe-budget/README.md) · [Output-matched replay](../research/rangecall-fork/observed-order/README.md) · [Two buyers who had already posted limit orders](../research/rangecall-fork/observed-order/STANDING.md).
