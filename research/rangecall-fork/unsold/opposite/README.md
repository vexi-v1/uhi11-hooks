# Recover an unfilled call holding both tokens

A disposable Safe owned two thirds of the liquidity in a BASE-as-currency0 RangeCall fixture. Two signed spot swaps per pool carried the hooked and ordinary pools from their initial price through the lower tick, then back to tick 297, inside the same [200, 690] range. No bid was submitted. Both currencies had earned fees before the Safe requested recovery. Both mock tokens have 18 decimals and the replay assigns them no external exchange rate.

| Safe writer, token units | BASE | QUOTE |
| --- | ---: | ---: |
| Wallet before recovery | 902.645155867560388912 | 10,000.000000000000000000 |
| Quoted by the production recovery CLI | 637.802825487164982193 | 165.177185496862802900 |
| Signed close + redemption, actual wallet increase | 637.802825487164982193 | 165.177185496862802900 |
| Ordinary LP withdrawal, same wallet, ticks, liquidity and exit price | 637.802825487164982194 | 165.177185496862802900 |
| Pool fees earned by the entire two-writer hook position | 0.120798349527318474 | 0.248882889122647102 |

The Safe owner signed the exact MultiSendCallOnly digest returned by the existing `recover_unsold.py` command. The `Closed` event reported an unsold series. The `Redeemed` event, the underlying ERC-20 transfers and the Safe balance increases match the post-close portfolio quoted at the pinned parent. A separate minority writer then redeemed its own shares. Each received its floor-rounded share of each currency, and precisely one raw atom of each token remained as PoolManager claims for the hook. The ordinary Safe received one more BASE wei and identical QUOTE. [Signed parent-state branches and ERC-20 receipts](receipts.json.gz) · [Recovery CLI](../../../../tools/rangecall-holder/recover_unsold.py)

The same-parent split branch signed `close` and `redeem` separately. It returns the same tokens as the CLI batch. The checked-in batch used **388,674 gas**, compared with 325,602 + 139,299 = **464,901 gas** for separate Safe transactions. Combining the two saved **76,227 gas (16.40%)**. The direct ordinary withdrawal used 201,587 gas. The ordinary control withdraws its independently salted position in the official v4 PoolManager and bears its own execution cost. Gas counts may vary slightly with the disposable addresses and signature bytes.

## Reproduce

From the repository root, use Python 3.11+ and Foundry. The first command verifies the stored Safe EIP-712 signatures, signed outer transactions, pool swaps, close/redeem events, ERC-20 transfers and pro-rata accounting. Its temporary Anvil only supplies the local signature-recovery precompile. No archive is needed. The fresh replay forks Ethereum block 26,423,850 on local chain 31337, invokes the public CLI through a read-only bridge, then signs only on that fork.

```sh
study=research/rangecall-fork/unsold/opposite
python3 "$study/replay.py" --verify "$study/receipts.json.gz"

FOUNDRY_PROFILE=default forge build
python3 "$study/replay.py" /tmp/new-base0-recovery.json.gz
```

Use a new output filename for each replay. The ordinary router, hook, liquidity, Safe, writers and two tokens are local fixture state. The official Safe and PoolManager runtimes are verified on the fork. This fixture tests the opposite currency order and a two-token payout, without making a claim about demand or historical fee income.
