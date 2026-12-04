# Would adding my liquidity earn a 3 QUOTE premium?

Before observing any bid, LP A set a **3 QUOTE minimum for its own share of the premium**, before gas. The buyer in this test pays the opening ask. The current 12,345 × 10¹⁸ + 7 shares could earn at most **2.414121916684854745 QUOTE**. Adding 7,000 × 10¹⁸ + 5 shares costs **167.722258633906159165 BASE** and raises the personal opening premium to **3.783004331978008509 QUOTE**. LP B already holds 30,000 × 10¹⁸ + 13 shares. Both tokens have 18 decimals. [Pinned inputs, signed transactions and receipts](example.json)

| Local scenario | LP A's opening-second premium | LP A's final-second premium | Bids meeting 3 QUOTE |
| --- | ---: | ---: | --- |
| Keep the existing shares | 2.414121916684854745 | 0.604033421237189697 | None |
| Add the proposed liquidity | 3.783004331978008509 | 0.946539208896997545 | From auction open through open + 993 seconds |

At the last qualifying second, the hook's total ask implied a personal share of **3.000395310800057999 QUOTE** on the enlarged lot. One second later the quote implied **2.999607184897562580 QUOTE**. These two boundary values were read at local timestamps using the hook's funded curve. If nobody bids, both LPs receive zero premium.

For each BASE token order, the runner deploys the RangeCall hook at commit `c5a04ce` (before the escrowed floor) and v4 PoolManager on its own disposable Anvil. It funds test ERC-20 wallets and sets finite allowances before opening the series. The public Foundry planner then reads the actual opening event at a pinned observation block. Its private deposit preview leaves the source block hash, wallet balance, allowance, share count and lot liquidity unchanged. The runner next submits that deposit from LP A, mines the buyer's bid at the first auction second and mines both LP claims. The reduction of LP A's BASE wallet and allowance exactly matches the preview.

In both orders the buyer paid **9.649643254662953212 QUOTE**. LP A received **3.783004331978008509** and LP B **5.866638922684944702**. Their two independently rounded claims left one QUOTE atom in the lot. For BASE as currency0, the measured deposit, bid and LP A claim used 133,999, 295,337 and 95,283 gas respectively. For BASE as currency1 they used 133,167, 295,130 and 95,293 gas. The 3 QUOTE input measures gross premium attributable to LP A's shares. Execution costs, ordinary-LP opportunity cost and the covered position's eventual payout are separate considerations.

Run from a checkout of commit `c5a04ce` with initialized submodules, Python 3 and Foundry with solc 0.8.26 installed. The replay needs that commit because the runner deploys the hook as it was before the escrowed floor (nine constructor arguments, `receipt(uint256)` on the hook), and the current hook takes a tenth `floorBps` argument and serves receipts through `RangeCallExerciseLens`, so the deploy reverts on later commits; `--verify` only reads the saved file.

```sh
python3 research/rangecall-writer-window/replay.py --evidence new-writer-receipts.json
python3 research/rangecall-writer-window/replay.py --verify research/rangecall-writer-window/example.json
```

The two local markets took about three seconds to run with a cached build. Offline verification recovers the signed deposit, bid and both claim transactions for each order, then checks the executed calldata, hook events, token transfers and pro-rata rounding against the frozen figures. The example uses a cooperating local bidder and demonstrates settlement conditional on a sale. [Writer planner](../../script/RangeCallWriterWindow.s.sol)
