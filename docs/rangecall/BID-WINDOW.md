# When does a RangeCall bid fit my budget?

Give the planner a maximum total premium in raw quote-token units. It returns the first auction second at or below that price, the first affordable second still ahead of the observed block and the exact calldata for `bid(id,maxPrice,recipient)`. It also shows the additional discount available at the last admissible second if the right survives that long. The script runs on a local fork and needs neither funds nor a wallet key. [Planner](../../script/RangeCallBidWindow.s.sol)

LPs can compare their own rounded claim before and after a funded hypothetical deposit. [Writer premium window](WRITER-WINDOW.md)

## Run

Use an RPC endpoint that serves the pinned block's state and the series-opening block's logs. Set `OPENING_BLOCK` to the block containing the hook's `SeriesOpened` event and `OBSERVATION_BLOCK` to the block whose pool and lot state you want to evaluate. Supply the intended hook, series id and nonzero rights recipient. For an 18-decimal quote token, a four-token premium limit is `4000000000000000000`.

```sh
forge script script/RangeCallBidWindow.s.sol:RangeCallBidWindow \
  --rpc-url "$RPC_URL" --fork-block-number "$OBSERVATION_BLOCK" \
  --sig 'run(address,uint256,uint256,uint256,uint256,address)' \
  "$HOOK" "$SERIES_ID" "$OPENING_BLOCK" "$OBSERVATION_BLOCK" "$MAX_PRICE" "$RECIPIENT"
```

The script filters canonical opening-block logs by the exact emitter, event signature and indexed series id. It cross-checks the curator, ticks and expiry against the hook receipt. On the frozen fork it varies only the timestamp, reading the hook's own integer quote between the opening second and `auctionEnd − 1`. A binary search returns the first second that fits. The separate pool-distance result comes from a local zero-budget bid simulation after the planner confirms the hook quoted a positive price. A price rejection means the current pool passed the distance check. The hook also reports when the strike is already too close. Any unexpected response fails the preview. [Hook ordering and Dutch auction](../../src/rangecall/RangeCallHook.sol) · [Contract price rounding](../../src/rangecall/RangeCallMath.sol)

Each quoted second assumes the observed pool and lot state persists. Before the auction, deposits or allowed withdrawals can change the lot. A subsequent strike touch, fee-growth change or another buyer can close the opportunity. A block must actually be included before the end, the sender needs the premium and allowance, and the current tick must satisfy the distance rule at bid time. Calldata always retains your exact budget. No calldata is printed when no affordable future second remains. [Eligibility and auction timing](SPEC.md)

## Mined local example

A buyer capped the premium at **4 QUOTE**. At observation block 29, the ask was **6.111082211130150733 QUOTE**. The planner returned Unix second **1800006462**, 1,037 seconds later. That cut the quoted premium by **2.112397417647322103 QUOTE**. Waiting to the final admissible second could have saved another **1.552214881627058286 QUOTE**, assuming the series remained available.

| Frozen lot and separate verification | Value |
| --- | --- |
| Anvil chain / quote decimals | 31337 / 18 |
| Production hook / deployed runtime | `0xF79F3acD87B37565CE4870e456f59cE10A8C2040` / 24,495 bytes (revision 2, before the floor) |
| Hook deployment transaction | `0x221afe7501b119b54a4215260a4d396b51933b0e5ab2a1a71888037f9014cb53` |
| Series 1 opening / block | `0xb80cce310bd542f4e0a6b3aad425f3730ea79c2f0766b9552e0c7e4d6571d58b` / 26 |
| Observation block hash | `0x597f4bd65c2676853c614bba792bc13262812956d4ca8f22521dbf1af4f4d4e0` |
| Auction UTC epoch seconds | 1800003625 inclusive to 1800007225 exclusive |
| Actual ask one second early | 4.000721820886538680 QUOTE. The funded wallet's simulated bid reverted with `PriceAboveMax()`. |
| Actual bid at the first affordable second | 3.998684793482828630 QUOTE, block 31, 275,078 gas |
| Local bid transaction | `0xfe849c31cd43fb399098a5fe6c867fe76eba2453c8a191b0b953c218aef3be01` |

The observation node stayed at block 29 while the planner ran. A separate local test mined the planner's calldata at its first affordable second. The Foundry suite checks this boundary against actual hook calls and covers a closer tick, a stale or sold series, a changing pre-auction lot, flat prices, the last permitted second and insufficient budgets. [Focused tests](../../test/rangecall/RangeCallBidWindow.t.sol)

```sh
FOUNDRY_PROFILE=rangecall forge test --match-path test/rangecall/RangeCallBidWindow.t.sol
```
