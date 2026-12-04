# Can this lot still deliver my minimum?

A buyer needs 100 BASE. At the opening of the example auction, this lot can deliver **1,198.016133099329708315 BASE**. If the buyer takes the right and the pool later trades to tick +650 with base as currency0, the range holds only **96.700834249041182844 BASE**. A guarded request for 100 would fall short by **3.299165750958817156 BASE** and revert. The auction-opening premium for the entire right is 9.777731537808241172 QUOTE in this fixture. [Local capacity example](../../test/rangecall/RangeCallCapacity.t.sol)

## Run the example locally

From the repository root with Foundry and the pinned submodules, run the following command. It starts a funded auction against the real v4 PoolManager in the local test EVM and prints the report. Change `Base0` to `Base1` for the opposite order and its equivalent negative stress tick.

```sh
FOUNDRY_PROFILE=rangecall forge test --offline \
  --match-contract RangeCallCapacityBase0Test --match-test test_printAuctionCapacityAtTick650 -vv
```

## Inspect a series at a known block

Use an RPC endpoint with state at `OBSERVATION_BLOCK`. Set the hook address, series id, positive target in raw base units and signed **pool** tick. For a token with 18 decimals, 100 BASE is `100000000000000000000`. The final `--` allows a negative stress tick. The script reads the series and quote without a wallet, transaction or deployment. [Fork script](../../script/RangeCallCapacity.s.sol)

```sh
forge script script/RangeCallCapacity.s.sol:RangeCallCapacity \
  --rpc-url "$RPC_URL" --fork-block-number "$OBSERVATION_BLOCK" \
  --sig 'run(uint256,address,uint256,uint128,int24)' -- \
  "$OBSERVATION_BLOCK" "$HOOK" "$SERIES_ID" "$MIN_BASE_RAW" "$STRESS_POOL_TICK"
```

Tick represents raw currency1 per currency0 price, approximately `1.0001^tick`. The calculation uses v4's exact encoded sqrt price at the tick. Moving towards the cap increases this price when base is currency0 and decreases it when base is currency1. Tick +650 in the example with base as currency0 corresponds to −650 in the reversed fixture. The stress input may lie outside the range. At the all-base end the result saturates at the funded lot size, and at the cap end it reaches zero.

The reader takes current delivery from `hook.quote`. The maximum and stress case use current receipt liquidity, lower and upper ticks, and v4's removal rounding. The maximum can differ from the original rounded-up deposit by one raw unit. If the full lot can meet the target, the reader finds the last integer `sqrtPriceX96` towards the cap that can still deliver it. The two token orders give opposite inclusive boundaries for 100 BASE in the example.

| Pool ordering | Last deliverable sqrtPriceX96 | First price that misses |
| --- | ---: | ---: |
| Base is currency0 | 81839665750852470795078223507 | 81839665750852470795078223508 |
| Base is currency1 | 76699992330079821475708710762 | 76699992330079821475708710761 |

At a pinned pre-exercise block of the signed demo, the current v4 quote was **715.107539176110524758 BASE**. The currency0 boundary above agrees exactly with its mined failed exercise, where one additional square-root-price unit left the holder one base atom short. The dual-order tests swap to the boundary and one unit on each side, then attempt a real guarded purchase, both for 100 BASE and for the entire removable lot. [Signed short-fill receipt](../../demo/rangecall/example-stale-receipt.json) · [v4 removal math used by the hook](../../src/rangecall/RangeCallMath.sol)

Open lots can change through additional deposits and permitted withdrawals. An auction quote applies only at its observation block, and a later bid also depends on the distance to strike, an untouched lot, auction timing and other bidders. A stress price describes inventory **if the holder already owns a live right and no earlier swap latched the cap**. Once the cap latches, a price reversal cannot restore delivery. On a hook deployed with a floor (`floorBps > 0`, SPEC section 0), a latched right can still buy only the escrowed floor at the strike, and only before expiry. On such a hook the reader adds the escrowed floor to the maximum lot, the current base and every stress figure, because swaps never reach it. For a target at or below the floor the reader reports the cap itself as the last deliverable price, and the floor stays deliverable after a knock-out until expiry; above the floor, the boundary is computed for the target minus the floor. [Floor capacity tests](../../test/rangecall/RangeCallCapacityFloor.t.sol) The reader accepts Open, Auction and Live phases, and prints a premium only in Auction. The on-chain exercise enforces the holder's chosen minimum at inclusion. [Auction and exercise rules](SPEC.md)
