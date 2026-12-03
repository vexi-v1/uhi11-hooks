# Who already funded a WETH sell range of this size?

Over the same 28 days used for the standing ordinary v4 census, Ethereum's v3 USDC/WETH
0.05% pool recorded **21 additions** with enough WETH, the required tick width and the minimum
opening distance to fit RangeCall's geometric rules. **17 additions each held at least
0.75 WETH.** The first of those put 7.046082 WETH into a sell range and the core position
stayed funded for the next 24 hours. A seller evaluating RangeCall could compare it with
keeping that position trading in the existing v3 pool. [Predeclared rule](PROTOCOL.md)
· [Selected deposit on Ethereum](https://etherscan.io/tx/0x52061c68f56cd6bdfb0d1d8264921a35165d48ab719becdc118361038286558e).

| Pool Mint events, November 5 through December 2, 2026 | Count |
| --- | ---: |
| All additions, including top-ups to existing positions | 2,286 |
| Paid WETH only | 476 |
| WETH-only additions 480–960 ticks wide | 43 |
| Also at least 100 ticks from the upper boundary and at least 1 USDC strike notional | 21 |
| Large enough individually to supply the full 0.75 WETH at opening | 17 |

The 21 additions used 13 tick pairs in 12 transactions. Across the month they put in
198.750311 WETH. One addition accounted for 173.000000 WETH (87.04%). Eighteen additions
went to one core owner. The other three used the official NFT manager. Two were increases
to the same small NFT, and the third minted NFT 1409991 with the 173 WETH deposit. This is
gross flow. The same assets may be added again, and a core owner can hold assets for several
parties. No participant quoted or signed a RangeCall offer. [Qualifying additions](mints.json)
· [Large NFT mint](https://etherscan.io/tx/0xd8e97a241d11899dad881d299b956b584b7eb4c1972e8ea3f2e0ce0eb1e6e890).

## What happened to the first qualifying large deposit?

At 00:02:59 UTC on November 6, the LP paid **7.046081896204048869 WETH** and zero USDC.
The ordinary pool minted 9,487,318,795,229,879 liquidity units between ticks 198340 and 199060.
The spot tick immediately before the deposit was 199176. The holder already had liquidity there.
The core position went from 10,512,681,204,926,136 to 20,000,000,000,156,015 units and
had no additions or reductions in the next 24 hours. Among 4,489 subsequent swaps the
first range entry occurred 9 h 8 min 36 s later. None reached the far boundary. This
direct core owner did not use the official NFT manager in the selected transaction.
[First range entry](https://etherscan.io/tx/0xa1bffe52319ed314550eb6b96d43370425a218e0a9ff99f5e47eb0e4e8b5c712)
· [Range and NFT reconciliations](following-day.json).

The 7.046082 WETH addition earned **1.984960 USDC plus 0.000866255992674615 WETH** in
24 hours, worth **3.922593 USDC** at the end-of-window pool mark. Its fees were zero through
the block immediately before the first range entry. None of these new fees were collected
in this period. A 200.661150 USDC and 0.086178170816491077 WETH collection in the original
deposit receipt belongs to the LP's earlier liquidity. The calculation reconciles the prior
fee record, per-tick fee growth and both token transfers. A writer moving to a new pool would
need trading volume there to earn comparable fees. [Fee-growth reconstruction, integer rounding and receipts](v3-fees.json).

After selecting the primary deposit, we also traced all three eligible additions made through
the official NFT manager. The two 0.017 WETH additions were to NFT 1406933 in the same block.
NFT 1409991 retained its entire liquidity for 24 hours. A different NFT in that core range
did withdraw, so counting the pool-level withdrawal as a sale by NFT 1409991 would give the
wrong result. Owners and beneficial customers were not counted.

The earlier v4 result measures a **stock** of outstanding positions at scheduled bid blocks.
Here the question concerns the **flow** of v3 additions at the time someone committed capital.
The results identify a source of prospective inventory outside the current v4 pool. A v3
deposit does not guarantee the same auction would open or sell on v4. Migrating requires
the LP to accept the v4 pool's order flow, option obligations and withdrawal cutoff. Those
costs are material to its asking price. [Ordinary v4 stock and actual sizes](../rangecall-existing-ranges/README.md).

Using the original auction terms on the first large addition gives a **33.244909 USDC** ask
for the whole right. The finalist Safe's 10 USDC maximum rejected this order in a private
fork. At the scheduled purchase time that day, ordinary v3/100 supplied 0.75 WETH for
1,677.374982 USDC. An existing holder choosing to exercise would have paid 1,699.916273 USDC.
[Signed bid rejection, spot purchase and price path](first-offer/README.md).

## Reproduce from historical Ethereum state

Use Python 3.9+ and Foundry's `cast`. The cache stores public read responses. The first script
checks the factory, 2,286 Mint events, exact pre-Mint ticks, integer amounts and block hashes.
The second checks the selected receipt, subsequent swaps and changes to core and NFT liquidity.
The results use the official pool and position-manager event definitions. [v3 pool events](https://github.com/Uniswap/v3-core/blob/v1.0.0/contracts/interfaces/pool/IUniswapV3PoolEvents.sol)
· [NFT manager events](https://github.com/Uniswap/v3-periphery/blob/main/contracts/interfaces/INonfungiblePositionManager.sol).

```sh
python3 research/rangecall-new-v3-ranges/deposits.py --cache /tmp/uhi-new-v3-ranges > /tmp/uhi-v3-mints.json
cmp research/rangecall-new-v3-ranges/mints.json /tmp/uhi-v3-mints.json
python3 research/rangecall-new-v3-ranges/follow.py /tmp/uhi-v3-mints.json --cache /tmp/uhi-new-v3-ranges > /tmp/uhi-v3-day.json
cmp research/rangecall-new-v3-ranges/following-day.json /tmp/uhi-v3-day.json
python3 research/rangecall-new-v3-ranges/v3-fees.py --cache /tmp/uhi-new-v3-ranges > /tmp/uhi-v3-fees.json
cmp research/rangecall-new-v3-ranges/v3-fees.json /tmp/uhi-v3-fees.json
```

An owner can also split the large NFT between ordinary v3 and a matching hook series. A freshly minted private-fork NFT reproduced the historical ticks, and its Safe signed the minimum partial migration for 0.75 WETH at the midpoint. [Sizing, fee entitlements and one-versus-two-transaction comparison](nft-migration/README.md)
