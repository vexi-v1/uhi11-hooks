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
