# Two independent runs of the Safe demo

Two fresh Ubuntu runners started from the same source revision and historical Ethereum block
26,423,850. Each restored the same initial balances for its alternatives. The first purchase on
each runner was the route supplied at its prompt. Both Safes started with one right, zero WETH
and 1,996.239915 USDC. Each finished its selected purchase with 0.75 WETH and zero rights.
[Source revision](https://github.com/vexi-v1/uhi11-hooks/tree/45227b93d450530176ad1d756be046e40da6a223) · [Hosted run](https://github.com/vexi-v1/uhi11-hooks/actions/runs/47085220325).

| First route | First transaction on that runner's Anvil chain 31337 | Gas | USDC left | Checkout through verification |
| --- | --- | ---: | ---: | ---: |
| [Use range inventory and buy the shortfall](inventory-first.json) | `0x17d13afbeeed43d954a6478d4155d7c151bbea0e04b588e0d74f310e84d73ee2` | 569,819 | 643.999172 | [104 s](https://github.com/vexi-v1/uhi11-hooks/actions/runs/47085220325/job/144179341822) |
| [Claim cash and buy the whole order](cash-first.json) | `0xfc26f40a2ace219fd0965cf2f2606b6acd23847bdb598830be5e36aff4531ea7` | 517,410 | 621.969093 | [103 s](https://github.com/vexi-v1/uhi11-hooks/actions/runs/47085220325/job/144179341416) |

The USDC difference was 22.030079 before gas. In the inventory branch the writer redeemed
1,810.333464 USDC later. Its position was worth 19.777109 USDC less than the ordinary LP's
at the same closing mark. Both earned 0.288071 USDC in swap fees. Each runner also signed a
transaction with the spot limit one USDC atom too low. It reverted and preserved the holder's
tokens, right and Safe nonce.

The two JSON files are the exact receipt bytes from the hosted jobs. Their SHA-256 hashes in
the same order are `90b9954babbc84ee1b2cf1d6e341fab4a5245812eb3654cda7d353b05aff7137`
and `bff5cc4d206b37999bfe07475aa94863acf21c32b0b0b19e902e383dc7204874`. The respective
job summaries publish the same digests. From the repository root, with Python and Foundry's
`cast` on PATH, verify the bytes, signatures, token transfers and failed order offline.

```sh
shasum -a 256 research/rangecall-fork/hosted/{inventory-first,cash-first}.json
python3 research/rangecall-fork/run.py --verify research/rangecall-fork/hosted/inventory-first.json
python3 research/rangecall-fork/run.py --verify research/rangecall-fork/hosted/cash-first.json
```

## Verify the two purchase legs separately

A subsequent revision checks each ordered transfer against the corresponding exercise or spot swap, verifies the pool and its token ordering, and reconciles both LP wallets. Moving one wei from one leg to the other now fails verification even when the holder's total stays at 0.75 WETH. Two new hosted jobs ran this check from checkout through a fresh build, signed purchase and offline verification. Each job provides its receipt and transcript as an artifact. [Verifier revision](https://github.com/vexi-v1/uhi11-hooks/commit/4b0adf1403127fa126798739e6970e8891421227) · [Hosted artifacts](https://github.com/vexi-v1/uhi11-hooks/actions/runs/47111876595)

| First purchase on private chain 31337 | Time | Gas | SHA-256 of receipt JSON |
| --- | ---: | ---: | --- |
| [Range inventory and spot](https://github.com/vexi-v1/uhi11-hooks/actions/runs/47111876595/job/144272473135) | 122 s | 569,831 | `3dadc6a0367ca2332ecf489fd6590c5ce6517171c1723431ea8754f5f6196472` |
| [Cash and spot](https://github.com/vexi-v1/uhi11-hooks/actions/runs/47111876595/job/144272473739) | 99 s | 517,410 | `6b231736a7ce525198f9fd356222ffb449fa64ca416d525e1fc528b4744ad9ea` |

In the inventory-first purchase, receipt log 5 delivered 0.683634796190046459 WETH and log 6 delivered 0.066365203809953541 WETH. The separate spot swap used 121.810223 USDC. After downloading the receipt, use the same `--verify` command above with its path. These timings describe the two runners and include installing the pinned toolchain.

> Note (2026-12-04): the gas figures on this page were measured on the hook before the escrowed-floor change (commit 327616b). Token amounts are unchanged on the current hook at `floorBps = 0`; gas is lower on every successful path. See the top-level README for current figures.
