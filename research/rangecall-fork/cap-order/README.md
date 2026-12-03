# Fill a WETH order after the range has sold out

An existing holder still needs **0.75 WETH** after its RangeCall has hit the cap. The range has no WETH to deliver. Its **1.258477 USDC** cash claim is already funded and collectible after the original option expiry. The public holder CLI now prepares one unsigned Safe transaction: call `claim(1)`, then buy the entire requested quantity on ordinary v4 with an exact-output spending ceiling. The Safe can apply the proceeds of the first call to the second.

Previously the CLI displayed the cash-plus-spot quote, but its Safe builder rejected that route once the range was knocked out. A holder could sign a claim and then separately authorize its spot purchase. In the historical-sized replay both approaches delivered the same WETH at the same price. One signature and **66,911 gas** were saved by batching the calls. The replay used 1 gwei, equivalent to a **0.135005 USDC** reduction at the source closing mark of 2,017.683002 USDC/WETH. [Complete signed transactions and balances](historical.json)

| Safe route on sibling local snapshots | Starting wallet | After claim / before separate swap | Ending wallet | Gas |
| --- | --- | --- | --- | ---: |
| Claim and buy in one batch | 0 WETH + 1,524.533595 USDC | Inside the batch | 0.75 WETH + 0 USDC | 260,571 |
| Claim, then sign the spot transaction | Same | 0 WETH + 1,525.792072 USDC | 0.75 WETH + 0 USDC | 118,009 + 209,473 |
| Batch with spot maximum one USDC atom too low | Same | Claim rolled back | 0 WETH + 1,524.533595 USDC, claim still outstanding | 201,427 |

The full ordinary-pool price was **1,525.792072 USDC**. The Safe covered 1,524.533595 USDC itself. The writer had already funded the claim; its wallet balances stayed unchanged during each settlement. An owner paid native ETH for execution. The earlier local auction premium was 0.107857 USDC and had already been paid before the three alternatives. These figures describe a holder's closing decision. They do not establish a profitable auction strategy across the 28 observations.

## Historical amounts and local execution

The plain Ethereum WETH/USDC pool contained an LP with ticks **197960–198440** and **44,493,841,462,791 liquidity units**, equivalent to 0.021485377564724506 WETH on its sell side. The first observed entry on November 12, 2026 crossed both boundaries in one swap. The historical NFT stayed in the ordinary pool. Its holder did not sell a RangeCall in the source data. [Actual position observations](../../rangecall-existing-ranges/README.md) · [Historical crossing swap](https://etherscan.io/tx/0xcc9819654cab1f16d54e3134b0290e67662878c4c05fbc029d50e2dffd31ae0f)

The local chain-31337 replay forks Ethereum at the day's last pre-expiry block **26,402,309**. It creates an equivalent RangeCall position at the observed opening price, then moves its local hook pool through the observed bid and cap prices with actual swaps. The hook funds exactly 1.258477 USDC and reports a zero remaining physical purchase. After the local option expires, the existing historical ordinary pool supplies the spot order. Its last pre-expiry state is held fixed across the compared routes. The historical source block, locally shifted option clock, synthetic background depth and local transactions are recorded separately. This tests an executable order at that frozen price. Later mainnet execution would face its own price and liquidity. [Replay inputs](fixture.py)

The holder comparison is read-only. It validates the existing ERC-20 and Permit2 grants for the full spot amount, simulates the two calls from the Safe, and reports the earlier of the router deadline and Permit2 expiry. The original expiry still governs live physical exercise. For a capped series, the executable transaction contains the funded claim and a separately guarded router order. If the Safe's initial balance plus claim is even one quote atom too low, it reports the route as unavailable. A deliberately tightened signed router ceiling caused a full revert: the Safe nonce, manager claim credit, ERC-6909 right, claim-paid flag, allowances, ordinary pool state and both counterparties' token balances were preserved. The owner paid the failed transaction's gas. [Signed guard and receipt](historical.json)

The opposite currency order was also exercised on Ethereum-deployed Safe, PoolManager, router, Permit2 and Quoter runtimes using local test tokens. For an 800 BASE purchase, the combined transaction took **216,944 gas**, versus **275,331 gas** for two signatures. The trace confirms the same one-atom rollback. [Opposite-order signed replay](opposite.json)

## Reproduce

Use the ordinary holder CLI with `--safe-route cashPlusSpot` and a wallet that owns a funded cap right. The same entry point still handles a live right. [Holder CLI](../../../tools/rangecall-holder/README.md)

```sh
forge build --quiet
python3 research/rangecall-fork/cap-order/replay.py --order historical /tmp/fresh-weth-cap-order.json
python3 research/rangecall-fork/cap-order/replay.py --order opposite /tmp/fresh-base0-cap-order.json
python3 research/rangecall-fork/cap-order/verify.py research/rangecall-fork/cap-order/historical.json
python3 research/rangecall-fork/cap-order/verify.py research/rangecall-fork/cap-order/opposite.json
```

Fresh runs require an Ethereum archive RPC, Python and Foundry. `UHI_ARCHIVE_RPC` can select an alternative endpoint. The verifier works offline with local Foundry tools and recovers the Safe owner signatures and the signed outer transactions. Fresh local accounts can change transaction hashes and calldata gas.
