# The preceding 28 dates on the same Ethereum v4 pool

The original RangeCall and FloorRange terms were fixed before this separate retrospective cohort was collected. Each day runs from the last Ethereum block before UTC midnight to the last block before the next midnight. The ordinary USDC/WETH pool supplied 15,731 swaps, 64 liquidity changes and zero donations from October 8 through November 4, 2026. Historical blocks bound the simulated offers and comparator positions. No participant bought either hook on Ethereum in this study. [Registered decisions](PROTOCOL.md) · [RangeCall procurement and writer results](call/README.md) · [FloorRange results](floor/README.md)

The archive collected every ordered pool event between blocks 26,143,955 (exclusive) and 26,344,898 (inclusive). Its SHA-256 event digest was `4720aeefcb14f41ccaae3b3daad150f30bf7cbc4e2a643ece61fefdfc2a1856d`. The capture compares slot0 by block number and canonical hash at every recorded RangeCall mark. In each half it checks a sampled swap against the successful transaction receipt and its precise log. On a second provider, PublicNode, the beginning, midpoint and end headers and the two sampled swap logs matched independently, including the hashes, per-block log indices, pool ID and raw event data. The second provider returned a null transaction receipt for the first sample. Its independent checks therefore use canonical block-hash log queries. [First sampled swap](https://etherscan.io/tx/0x8e0f413ac47f91f668d639b75b37fee67f185b4c99ec16332ed30927b8294894) · [Second sampled swap](https://etherscan.io/tx/0x284fb9bc33d40f110afaeff99a0757220f827c48715039ebe773034c99508982) · [Cross-provider results](corroboration.json)

Run the following from the repository root. Use separate caches for the two sources to keep their checks independent. The default primary source is Tenderly's public Ethereum gateway. The stored primary JSON expands to SHA-256 `d07ba470f79e766f8995a667b38969233f1e7e095e862227f1c7cb66a054b27b`.

```sh
p=research/v4-october
python3 "$p/market.py" --cache /tmp/uhi-oct-primary > /tmp/uhi-oct-market.json
gzip -dc "$p/market.json.gz" | cmp /tmp/uhi-oct-market.json -
python3 "$p/market.py" --rpc https://ethereum-rpc.publicnode.com --cache /tmp/uhi-oct-secondary --corroborate /tmp/uhi-oct-market.json | cmp "$p/corroboration.json" -
```

October uses the original 20 bp RangeCall reserve and the fixed ±840-tick FloorRange terms. A replay that treats every eligible auction as funded measures what each side *would have* received along the recorded prices. It does not measure demand, the cost of sourcing an actual bidder, native LP capacity for the fixed product or future profitability.
