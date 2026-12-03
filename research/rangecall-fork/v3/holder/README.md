# What can the holder save by pricing the spot leg separately?

The same Safe held one right and 1,996.239915 USDC. Taking the cash claim and then buying 0.75 WETH through the best quoted direct venue left the Safe **1.603633 USDC more** than using the matched v4 pool. The signed replacement used 392 less gas. Taking the remaining range inventory first still selected the same v4 pool for its smaller top-up. Its wallet amounts, Safe transaction bytes and outer signature were identical to the original. [Frozen scope](PROTOCOL.md) · [Signed sibling branches and revert](receipts.json.gz)

| Holder’s choice | Spot venue | Net USDC paid | Gas used | Gas in USDC at the historical child |
|---|---|---:|---:|---:|
| Cash plus full purchase, original | Matched v4/500 | 1,374.270822 | 517,422 | 0.290869041 |
| Cash plus full purchase, venue comparison | v3/500 | 1,372.667189 | 517,030 | 0.290648678 |
| Inventory plus shortfall, both modes | Matched v4/500 | 1,352.240743 | 569,831 | 0.320330787 |

Every successful branch delivered exactly 0.75 WETH, consumed the right and used the same Safe nonce. At the observed fee of 0.306471726 gwei and mark of 1,834.265489 USDC/WETH, the cash route saved **1.603853363 USDC including gas**. Within this set of four v3 tiers and the matched v4 pool, taking the inventory still saved 20.426446 USDC over the improved cash alternative before gas. The film's 22.030079 figure compares the two routes restricted to the same v4 pool. The 56-date entitlement study compares against a different v4 pool, the actual historical pool. [Five historical venues across dates](../../../rangecall-reserve/physical-entitlement/README.md)

Both modes began at the same private Ethereum-fork parent and original 20-bp series. The v3 Factory and QuoterV2 use the Ethereum deployments, and setup converts through the separate v2 pool. On the reverse-order BASE/QUOTE pair, all four v3 pools were absent. The tool showed each absent tier and prepared the same Safe transactions as the original v4-only routes. A one-atom tighter maximum on the WETH cash purchase reached the v3 router after the hook paid its claim. The router reverted, leaving no logs. The Safe retained its right, nonce and wallet balances. The outer signer paid 520,108 gas.

## Reproduce

From a checkout with Python and Foundry, the first two commands check the encoders, metadata, signatures and actual transfers offline. The last command mines fresh evidence using the pinned Ethereum archive and a built checkout. The private transactions run on chain 31337. [Wallet command and output fields](../../../../tools/rangecall-holder/README.md#compare-the-spot-leg-across-v3-and-v4)

```sh
python3 tools/rangecall-holder/check_spot_venues.py
python3 research/rangecall-fork/v3/holder/replay.py --verify research/rangecall-fork/v3/holder/receipts.json.gz
python3 research/rangecall-fork/v3/holder/replay.py --output /tmp/uhi-fresh-holder-venues.json.gz
```
