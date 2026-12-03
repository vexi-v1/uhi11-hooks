# Does my share of the auction premium justify keeping or adding this LP position?

Set a **personal minimum in raw QUOTE**. The writer planner computes what this LP could claim if the whole lot sells at the earliest remaining bid second or the final admissible second. It reads `sharesOf(id, lp)` and `receipt(id).liquidity` and uses the same integer formula as `claimPremium`: `floor(wholeLotPremium * lpShares / totalLiquidity)`. The amount is net of share allocation only. It excludes gas, swap fees, later settlement gains or losses and funding costs. [Writer planner](../../script/RangeCallWriterWindow.s.sol) · [Hook premium distribution](../../src/rangecall/RangeCallHook.sol)

Run for an existing LP with `ADDITIONAL_LIQUIDITY=0` and `MAX_BASE_IN=0`. To consider joining or adding, supply the desired **liquidity units**, a maximum BASE-token input in raw units and the actual LP address. The script reads the opening event at its exact block and validates it against the series receipt. Its local Foundry fork starts at the explicit observation block.

```sh
FOUNDRY_PROFILE=rangecall forge script script/RangeCallWriterWindow.s.sol:RangeCallWriterWindow \
  --rpc-url "$RPC_URL" --fork-block-number "$OBSERVATION_BLOCK" \
  --sig 'run(address,uint256,uint256,uint256,address,uint128,uint256,uint256)' \
  "$HOOK" "$SERIES_ID" "$OPENING_BLOCK" "$OBSERVATION_BLOCK" "$LP" \
  "$ADDITIONAL_LIQUIDITY" "$MAX_BASE_IN" "$MINIMUM_QUOTE"
```

The script reports two independent choices. **Keep** uses the actual shares at the observation block. **Add** attempts the production deposit on the private fork as that LP, using the wallet's real BASE balance, allowance and input limit. If it succeeds, the script reads the resulting shares and total liquidity and re-quotes the larger lot. If it fails, the output retains the keep result and returns the hook's revert data. The deposit branch is restored before the script returns. Both scenarios use the hook's own timed quote and check the distance requirement with the existing buyer planner. [Bid window and pinned-event lookup](BID-WINDOW.md)

- **All remaining eligible bid seconds meet the minimum.** Even the last possible bid pays the LP's specified floor.
- **Only early bids meet the minimum.** The script gives the last qualifying Unix second, inclusive, accounting for both auction-price and LP-share rounding.
- **Below minimum.** Even the earliest admissible future bid would pay this LP too little. The script also identifies a wallet with zero shares, a lot below the funded auction minimum, and a frozen pool price or remaining time that permits no later bid.

The LP minimum is a decision aid. Submitting a deposit does not set a price floor on the auction. Other LPs can change the lot before opening, price can cross the entry threshold and future blocks may skip modeled seconds. If nobody bids, **LP premium is zero**. An ordinary held position's eventual outcome still depends on the pool path.

The hook admits withdrawals only while the series is Open and the observed timestamp is **strictly before** `auctionStart − WITHDRAW_CUTOFF`. At exactly that cutoff, withdrawal is already closed. The script distinguishes the pinned second from the next possible second. A positive read at one second before the cutoff leaves no later timestamp at which a fresh withdrawal can land. Deposits can still be accepted during the withdrawal freeze up to, but excluding, auction start. A simulated deposit at the last pre-auction second cannot be included at any later timestamp.

A curator opening a new series can choose a reserve and size cap that preserve the writer's minimum through a later sale. The calculator checks both token orders, share rounding and the buyer's ceiling at supplied blocks. [Curator terms and signed late claims](../../research/rangecall-writer-window/DEDICATED-FLOOR.md).

## Two ways to choose a minimum

**Preselected personal minimum.** In the two-LP local example, LP A chose **3 QUOTE** before running the planner. Keeping its existing position gave a highest remaining share of **2.414121916684854745 QUOTE**. Adding the specified liquidity cost **167.722258633906159165 BASE** and raised its opening share to **3.783004331978008509 QUOTE**, while a final-second sale would pay only **0.946539208896997545 QUOTE**. In both token orders the actual opening bid paid 9.649643254662953212 QUOTE. The two LPs subsequently claimed 3.783004331978008509 and 5.866638922684944702 QUOTE, leaving one raw QUOTE atom from rounding. The preselected minimum appeared in the local decision only. [Independent mined deposits, bid and claims](../../research/rangecall-writer-window/README.md)

**Retrospective economic floor.** The existing November 15 Ethereum-fork example had a separate Safe buyer targeting 0.75 WETH, and one writer owning the whole enrolled position. The original 20-bps series opened at **14.450284 USDC** and sold for **3.760085 USDC**. Relative to its matched ordinary LP, the full-share writer would have required **23.537194 USDC** before gas if the ordinary LP exited first, or **23.808164 USDC** if the ordinary buyer traded first. The writer planner at the local deposit block returned **14.450284 USDC** for the next admissible bid and **3.615582 USDC** for the final second. Even the highest ask missed both thresholds. Those comparison amounts depend on a price path and execution sequence known after the sale. They illustrate how an LP could reject a lot under a supplied floor; the planner does not forecast a fair premium. [Signed two-sided fork comparison](../../research/rangecall-fork/joint/README.md)

To repeat that specific example, run `python3 research/rangecall-writer-window/finalist.py` with Foundry and the pinned submodules. It needs archive access for the historical Ethereum fork. The script feeds the local deposit block, opening event and full-share LP address to the writer planner, then checks the subsequent signed bid on the private fork. [Pinned fork setup](../../research/rangecall-fork/README.md)

## Reproduce the boundary checks

```sh
FOUNDRY_PROFILE=rangecall forge test --match-path test/rangecall/RangeCallWriterWindow.t.sol
```

Both BASE token orders exercise the true production deposit, cutoff, auction bid and premium claim in a local EVM. The tests check the two LPs' rounded allocations, the last qualifying second and the following second, no-sale settlement and restoration of account balances, allowances, shares, lot liquidity and timestamps after both accepted and rejected hypothetical deposits. [Integration tests](../../test/rangecall/RangeCallWriterWindow.t.sol)
