# One signature for the bid and an early WETH purchase

A Safe with 25 USDC can reserve the displayed auction ask and buy WETH with the rest. On the November 15 Ethereum fork, a single Safe transaction saved **59,711 gas (0.061358 USDC)** at either reserve compared with signing those same two calls separately. Both received the same tokens. Batching also let the buyer require both trades to succeed. When the spot order missed its minimum, the Safe kept all 25 USDC and the right remained unsold. [Preregistered comparison](PROTOCOL.md)

| Same 25-USDC Safe, 0.75-WETH goal | 20 bp reserve | 134 bp reserve |
|---|---:|---:|
| Maximum premium known before signing (USDC) | 3.763095 | 24.490253 |
| Premium actually paid one local block later (USDC) | 3.760085 | 24.484533 |
| Spot order fixed before signing (USDC) | 21.236905 | 0.509747 |
| WETH received with the right, at the pinned minimum | 0.012255913697675615 | 0.000294177801860398 |
| USDC retained with the right | 0.003010 | 0.005720 |
| USDC remaining if the buyer bids alone | 21.239915 | 0.515467 |
| Atomic gas / separate gas | 444,076 / 503,787 | 444,054 / 503,765 |
| Bid alone, gas | 324,121 | 324,123 |
| Break-even WETH mark for buying the change, including extra gas (USDC) | 1,742.85 | 2,151.71 |

Buying WETH outright with all 25 USDC delivered 0.014427608395294334 WETH and no right, using 174,866 gas. All four spot purchases (two sizes plus the standalone control at each reserve) chose the 100-ppm v3 USDC/WETH pool from one canonical v4 pool and four canonical v3 fee tiers. The earlier separate-spend rehearsal recalculated spending from the *paid* premium. In this comparison both strategies sign using the *displayed* premium. A lower clearing price stays in the Safe. [Earlier budget study](../README.md)

### When spending the change paid off

The bid-only control and the atomic purchase end with the same right. Subtract the cash spent on spot and the extra gas from the mark of the additional WETH. The common dated gas rate was 0.591831705 gwei and the entry mark was 1,736.263153 USDC/WETH. At 20 bps the additional purchase was **0.080676 USDC behind** retaining the change at entry and **1.120432 USDC ahead** at the later 1,834.265489 mark. At 134 bps spending 0.509747 USDC added 0.123238 USDC of gas. Its extra WETH was **0.122215 USDC behind at entry and 0.093385 USDC behind later**. The late mark records the value of WETH held, with no resale or additional transaction. These two reserve settings describe one selected morning. [Dated gas and market marks](../../../../../fees/README.md)

### What a failed minimum does

With the spot minimum raised by one WETH atom, the execution trace shows the hook's bid call succeeding with its clearing price in the return data before the router reverted. The failed atomic receipt has no logs. The auction state, original allowances, Safe nonce, spot pool balances, tick and liquidity all returned to their starting values. The Safe had 25 USDC, zero WETH and no right. Signing the two calls separately left the Safe with the right and the USDC shown in the bid-only row. The failed second transaction left its spot pool and allowances as they were after the bid. The relayer still paid the gas on failed transactions. [Signed receipts](receipts.json.gz)

### Reproduce

The ordinary markets used Ethereum block 26,417,262 (2026-11-15 01:59:11 UTC). Private chain 31337 replayed the auction's elapsed time after local setup. Each fee setting has its own decision parent. Its six branches restore that same parent, with matching nonces, market states, deadline, budgets and pre-existing 2,000-USDC approvals. Setup gas is excluded. Successful transactions consumed their respective allowances, with one Safe nonce used for the batch and two for separate executions. The owner paid gas in native ETH outside the 25-USDC wallet budget. The receipts identify both the private and historical hashes. Fresh local signatures can change calldata gas slightly. [Fork fixture](../../../../../README.md)

The public buyer CLI supplies the unsigned, positively simulated two-call plan. The verifier independently reconstructs its calldata, recovers both signatures, reconciles token and pool events and checks before/after balances and grants. Offline verification needs Python 3, Anvil and Cast. Re-mining also needs the normal compiled contracts and read access to an Ethereum archive.

```sh
p=research/rangecall-fork/entry-budget/venues/close/both/entry-batch
python3 "$p/witness.py"
git submodule update --init --recursive
forge build
python3 "$p/witness.py" --mine /tmp/new-entry-batch.json.gz
```
