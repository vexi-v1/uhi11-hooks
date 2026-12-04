# How much BASE can a RangeCall holder buy?

A holder can compare the QUOTE cost of an exact BASE quantity or the BASE obtainable for a fixed QUOTE spend. Physical exercise delivers BASE and nets the cash claim against the strike. A cash-only route consumes the right with a cash-only exercise and uses an independent, ordinary Uniswap v4 pool to buy the same BASE. When part of the requested inventory remains, the tool also prices buying that inventory and filling the shortfall on ordinary v4. A positive `physicalSavingRaw` means physical delivery costs less QUOTE. A negative net cost means the holder receives QUOTE as well as BASE.

## Use a wallet and a block

Requires Python 3.9+, Foundry's `cast`, an existing RangeCallExerciseLens deployment and an HTTP(S) RPC supporting EIP-1898 hash-pinned reads. No key is required. Run from the repository root. Set `UHI_READ_RPC` to your read endpoint and the three address variables and series ID to the deployment you want to inspect.

```sh
python3 tools/rangecall-holder/compare.py \
  --holder "$HOLDER" --hook "$RANGECALL_HOOK" --lens "$EXERCISE_LENS" --series "$SERIES_ID" \
  --block latest --base 0.08 --spot-fee 500 --spot-spacing 10 --human
```

Drop `--human` for JSON. The series ID and fields ending in `Raw` are decimal strings so wallets can read every token atom exactly. Use `--base-raw` to specify the smallest token units directly. Token decimals are optional ERC-20 metadata. When missing, JSON reports `null` and the wallet summary labels the amount in raw token units. A decimal `--base` request requires BASE decimals. Pass the reported block hash to reproduce the exact observation. Every contract and bytecode read uses that hash with `requireCanonical: true`, and the tool rechecks the canonical block before returning. Use `--chain-id` to require an expected network. For a holder address with code, the output flags that its wallet's own authorization and execution path need separate verification.

On Ethereum the tool uses the canonical PoolManager and V4Quoter. Elsewhere, pass the trusted official `--quoter` deployment for that network. It must report the same immutable PoolManager as the hook. The ordinary PoolKey always uses the hook's two sorted currencies and a zero hook address. Fee and spacing default to the series pool's values. Specify the fee and spacing of the independent ordinary pool you want to compare. Pass its expected bytes32 ID with `--spot-pool-id` to reject a mismatched pair, fee or spacing. The cash-only exercise can remove liquidity from the hooked pool, so its pre-exercise depth cannot price this second route. [Ethereum deployments](https://developers.uniswap.org/docs/protocols/v4/deployments)

## Spend a fixed QUOTE amount at close

For a sell-kind order, specify the **net QUOTE to spend now** and optionally the minimum total BASE to receive. The output compares three choices at the same pinned block and on the configured ordinary v4 pool.

```sh
python3 tools/rangecall-holder/compare.py --rpc "$UHI_READ_RPC" --chain-id 1 \
  --holder "$HOLDER" --hook "$HOOK" --lens "$LENS" --series 1 \
  --quote-budget 1400 --min-base 0.757276858299182323 --human
```

- **Ordinary spot** spends the budget and keeps any existing right.
- **Cash plus spot** collects the live cash claim, or the funded cap claim even after expiry, then spends the budget plus that claim. A live zero claim cannot be collected on its own.
- **Inventory first, then spot** buys the largest physical quantity affordable at the contractual strike under the wallet budget and its current hook allowance. It consumes the whole right even when buying just part of the lot. It spends the remaining QUOTE, including unused cash claim, on ordinary spot. An exact match to the net strike has no spot leg. Other allocations between the hook and the pool can give different results.

`--quote-budget-raw` and `--min-base-raw` take token atoms. Decimal inputs require the respective token's decimals. All three alternatives target the same exact wallet debit. If the wallet lacks that much QUOTE the request is unavailable. A zero budget can use the claim. A spot leg remains conditional on router authorization and execution price. The minimum screens total BASE before gas. Each quoted route reports the outstanding minimum required from spot as `minimumSpotOutputRaw`.

JSON reports each route's `netQuoteRaw`, `exerciseBaseRaw`, `spotInputRaw`, `spotBaseRaw` and `baseReceivedRaw`. A `below_minimum` result keeps the observed output visible and excludes that route from the comparison. `closingBudgetPlusSeriesPremiumRaw` adds the original series premium to the requested wallet spend. A transferee can have a different acquisition cost. Ordinary spot retains a right that might have future value.

To prepare an unsigned transaction for a Safe that owns the right, select `--safe-route inventoryPlusSpot` or `--safe-route cashPlusSpot`. For example, a buyer who paid a 3.760085 USDC premium from a 1,400 USDC total budget has 1,396.239915 USDC available at close.

```sh
python3 tools/rangecall-holder/compare.py --rpc "$UHI_READ_RPC" --chain-id 1 \
  --block "$BLOCK_HASH" --holder "$SAFE" --hook "$HOOK" --lens "$LENS" --series 1 \
  --quote-budget 1396.239915 --min-base 0.757276858299182323 \
  --spot-pool-id "$ORDINARY_POOL_ID" --safe-route inventoryPlusSpot --human
```

The hook settles first. The selected spot leg spends the closing budget plus the quoted cash claim minus gross strike. Its minimum output covers the part of the total BASE minimum still due after guaranteed inventory. Omit `--min-base` to protect the selected route's entire pinned quote. An explicit `--min-base 0` allows a zero spot minimum. `safeBatch.minimumBaseRaw` records the signed total minimum and `expectedBaseRaw` the quoted delivery. A larger cash claim at inclusion can leave QUOTE in the Safe. Gas is paid separately.

A batch with spot requires existing QUOTE authorization to Permit2 and the router for the spot input, plus any net amount due to the hook. The cash claim is available before that spot payment. A fully inventory-funded purchase with zero spot input uses one direct hook call and checks only its net payment. Positive-input batches require a successful pinned Safe simulation.

The independent Ethereum fork delivered **0.776262416891167732 WETH** when the holder had 1,400 USDC to spend at close and had paid the 3.760085 USDC premium earlier. Limiting the entire day to 1,400 USDC left 1,396.239915 at close and yielded **0.774206646672683047 WETH**. That example compared five external pools and its winning spot leg used v3. The CLI defaults to the specified ordinary v4 pool. Add `--spot-venues v3-and-v4` to compare delivery across the four v3 fee tiers for that same spot input. [Signed fixed-budget fork outcomes](../../research/rangecall-fork/observed-order/SELL-BUDGET.md)

On that same order parent, letting the wallet route the fixed spend across v3 and v4 increased the cash-first purchase from 0.757329035796335794 to **0.764784164430570017 WETH**, saving 18,762 gas. Inventory-first rose from 0.774193274381332125 to **0.774206646672683047 WETH**. Both met the buyer’s minimum. The real CoW settlement delivered 0.765171137863897650 WETH. The wallet that submitted it had no USDC at the earlier rights auction. [Signed fixed-input venue selections, historical fees and both token orders](../../research/rangecall-fork/observed-order/safe-budget/venues/README.md)

## Compare purchases before paying the auction premium

A buyer who needs another 0.75 WETH can price three entry choices at one block. The CLI simulates a bid from the buyer with the current whole-lot ask as its ceiling. It also asks the ordinary v4 Quoter for the full exact output and for the exact input equal to that premium. Each spot row shows the additional BASE acquired now, the amount still needed and whether the buyer's QUOTE balance covers the spend. A bid acquires one right and delivers zero BASE immediately. The buyer may owe strike at exercise, and the lot can lose physical inventory or close. Future acquisition costs are unknown.

```sh
python3 tools/rangecall-holder/compare.py --before-bid --chain-id 1 --block latest \
  --buyer "$BUYER" --hook "$RANGECALL_HOOK" --series "$SERIES_ID" \
  --base 0.75 --spot-pool-id "$ORDINARY_POOL_ID" --human
```

Each alternative starts from the same wallet, block, and ordinary pool. The comparator shows token affordability before gas. A spot swap still requires an authorized router and a current inclusion price. An auction quote also checks the buyer's existing hook allowance and simulates the actual bid. After the auction, the full spot quote remains available. A missing ordinary pool produces an unavailable spot route. The ordinary pool ID fixes the comparator; equal liquidity in the finalist experiment comes from seeding both pools alike. [Pool construction and signed control](../../research/rangecall-fork/SAFE-ENTRY.md)

A buyer can supply its own spending limit with `--entry-budget-raw` alongside `--before-bid`. For a 10 USDC mandate, pass `--entry-budget-raw 10000000`. The additional spot quote spends at most the smaller of that limit and the actual wallet balance, and stops at the requested BASE amount. Zero requests no trade. The auction result reports whether its current premium fits the mandate independently of the wallet balance and its existing hook approval. All quotes use the same block. The final cost of buying the rest at a future date is unknown at entry.

Add `--spot-venues v3-and-v4` to the pre-bid command to compare the specified ordinary v4 pool with four Ethereum v3 fee tiers. The full target minimizes USDC paid. A limited entry spend maximizes WETH received. Each choice shows its own venue and how much WETH the buyer would still need. The premium buys the right and delivers zero WETH at bidding. At the November 15 morning observation, buying 0.75 WETH immediately cost 1,299.732556 USDC on v3/100 and 1,322.422350 USDC on ordinary v4. Both quotes became signed Safe purchases on the private fork. [Morning trades and all four budgets](../../research/rangecall-fork/entry-budget/venues/README.md)

The finalist Safe held 2,000 USDC and zero WETH before placing its bid. In the common parent block the whole-lot ask was **3.763095 USDC**. Buying all **0.75 WETH** immediately cost **1,305.171413 USDC**. Spending the ask on spot acquired **0.002166257839964270 WETH**, leaving **0.747833742160035730 WETH** to source. Both spot quantities and costs matched signed Safe fills on sibling fork snapshots. The next block's bid cleared at **3.760085 USDC** as the Dutch ask decayed. This is the entry size used by the separate equal-realized-outlay control. The fork verifies each transaction and reads the buyer's balances. Both BASE currency orders are also exercised locally with matched v4 liquidity.

```sh
python3 tools/rangecall-holder/check.py
python3 research/rangecall-fork/safe_entry.py fresh-entry.json
python3 research/rangecall-fork/run.py --verify fresh-entry.json
```

With an explicit entry budget the `spotWithBidChange` row first reserves the whole displayed auction ask. It quotes how much spot BASE the remaining wallet funds could buy, caps the spot purchase at the requested target and reports a maximum combined QUOTE payment. A lower execution premium leaves additional QUOTE in the wallet. An unfunded, unapproved or unfillable bid makes this combined choice unavailable. Add `--safe-route bidPlusSpot` to prepare a single unsigned Safe transaction that buys the right and executes the positive spot leg. The bid is capped at the displayed ask. Exact-input spot pays a fixed amount for at least the pinned output, and exact-output spot caps the payment for the requested target. The two calls must simulate successfully together. The router deadline and existing token authorizations apply alongside the requirement that the auction still be open when the transaction lands. A budget exactly equal to the ask leaves only the bid to place. On a 25-USDC wallet, the combined execution saved 59,711 gas. Failing the spot minimum restored the original balance and left the right unsold. [Signed transactions and both failed limits](../../research/rangecall-fork/entry-budget/venues/close/both/entry-batch/README.md).

For the 25-USDC example (six QUOTE decimals), provide the hook, series and Safe at an open auction block. The command also works against the private Ethereum fork with its chain ID and the canonical v4 Quoter supplied explicitly.

```sh
python3 tools/rangecall-holder/compare.py --rpc "$RPC" --chain-id "$CHAIN_ID" --block "$BLOCK_HASH" \
  --holder "$SAFE" --hook "$RANGECALL_HOOK" --series "$SERIES_ID" --quoter "$V4_QUOTER" \
  --base 0.75 --before-bid --entry-budget-raw 25000000 --spot-venues v3-and-v4 --safe-route bidPlusSpot
```

For a positive spot purchase, `spotWithBidChange.standaloneSpotCost.beforeGas` reports the mark at which the extra BASE would equal the QUOTE kept by bidding alone. Both choices buy the same right. The calculation divides the spot leg's QUOTE spend by its BASE delivery. An exact-input leg uses its fixed spend and minimum delivery. An exact-output leg uses its actual quoted spending cap and exact target. If token decimals are available, `quotePerBase` is a reduced fraction of whole QUOTE per whole BASE. `quoteAtoms` and `baseAtoms` are always exact integer strings. A zero spot leg or unavailable quote has no holding to price.

To include an estimated incremental fee or its upper limit, append `--bid-change-gas-quote-raw N` to the pre-bid command above. Supply the total extra cost of the complete bid-plus-spot transaction over a bid-only transaction for the same wallet, converted to QUOTE atoms. For a fee ceiling, round the conversion up. The optional `withGas` fraction adds N to the spot spend and keeps the same BASE quantity. Use `--human` for a rounded mark. A wallet fee estimate informs this comparison. The network still charges the actual transaction fee. The flag leaves the bid, swap limits and Safe transaction intact. This mark values the additional BASE on its own. Realizing it through a subsequent sale also incurs that sale's spread and gas. [Two signed fee comparisons](../../research/rangecall-fork/entry-budget/venues/close/both/entry-batch/README.md)


## Exit when an order is cancelled

Use `--liquidate` when the holder wants **zero additional BASE**. It compares the cash claim with exercising for every available BASE and selling that exact quantity in the specified ordinary pool. The sale uses the official exact-input quote at the same block. The JSON reports each consumed right's net QUOTE cost in `netQuoteRaw`. A negative cost is a payment to the holder. Holding the right takes no action and pays nothing immediately. Either exit can cost more than waiting.

```sh
python3 tools/rangecall-holder/compare.py --chain-id 1 --block "$BLOCK_HASH" \
  --holder "$SAFE" --hook "$RANGECALL_HOOK" --lens "$EXERCISE_LENS" --series "$SERIES_ID" \
  --liquidate --spot-fee "$FEE" --spot-spacing "$SPACING" --spot-pool-id "$ORDINARY_POOL_ID" \
  --safe-route exerciseAndSell --human
```

For a standard Ethereum Safe, `--safe-route exerciseAndSell` prepares three calls in one unsigned batch. The hook delivers at least the quoted BASE for a capped gross strike and a minimum cash claim. The Safe transfers exactly that BASE to the verified Universal Router. The router sells the exact input, settles from its own prefunded balance and pays the Safe at least the quoted QUOTE. The transfer and swap execute together. This route works with zero BASE spending approvals and creates none. The exact funding and settlement amounts preserve previously held BASE in the Safe and both starting balances in the router. The Safe needs the net strike in QUOTE and sufficient QUOTE allowance to the hook before any resale proceeds arrive. A stronger sale price can yield additional QUOTE. The router deadline, series expiry and Safe nonce limit execution.

To inspect cash alone, select `--safe-route cashOnly`. The liquidation comparison also returns the underlying `cashOnly.cashTransaction`, which the Safe can call directly. A live cash-only exercise with no claim is unavailable. Once the cap is funded, that cash claim remains collectible after the original expiry. A cash-only exit does not route a swap or include a router deadline.

On the finalist fork the Safe started with 1,996.239915 USDC, zero WETH and one right. The cash-only batch paid 4.408968 USDC and used 401,554 gas. The sale batch paid 21.014380 USDC and used 534,841 gas while retaining zero WETH. Calling the hook directly for cash used 396,990 gas. Against that direct cash control the executable sale earned **16.352557 USDC more** after gas at 1 gwei and the common 1,834.265489 USDC/WETH mark. A minimum sale price one USDC atom higher reverted the full transaction. These amounts cover the existing holder's closing decision. [Signed ETH and opposite-order controls](../../research/rangecall-fork/order/PLANNED.md).

## Take the full order directly from the range

When the Safe owns the right and the range still holds the whole order, pass `--safe-route physical` to prepare one Safe CALL to the hook. The hook fixes minimum BASE delivery to the exact request, minimum cash returned and maximum gross strike. When strike exceeds the claim, the Safe must already hold and have approved the net QUOTE due to the hook. This route requires no spot router approval. The CLI simulates the exact call from the Safe at the pinned block, and returns the unsigned payload and Safe transaction hash in `safeBatch`. The last valid timestamp is one second before series expiry. A request larger than the remaining inventory receives an unavailable result. [Signed examples in both currency orders](../../research/v4-october/call/physical/README.md)

```sh
python3 tools/rangecall-holder/compare.py --rpc "$RPC" --chain-id 1 --block latest \
  --holder "$SAFE" --hook "$RANGECALL_HOOK" --lens "$EXERCISE_LENS" --series "$SERIES_ID" \
  --base 0.75 --spot-pool-id "$ORDINARY_POOL_ID" --safe-route physical
```

## Prepare a Safe claim and spot purchase

After the range hits its cap, `--safe-route cashPlusSpot` can collect the funded claim and buy the full BASE target in one Safe transaction, including after the original expiry. The default two-call plan uses existing ordinary allowances for the full spot ceiling. [Signed after-expiry replay](../../research/rangecall-fork/cap-order/README.md)

**One-purchase approvals after a cap.** When a funded claim makes the purchase affordable but either ordinary allowance is insufficient, add `--scoped-spot-approval` to `--safe-route cashPlusSpot --base …`. The claim is collected first. Each insufficient grant is replaced with the exact quoted gross spot ceiling. ERC-20 grant replacement currently checks Ethereum USDC’s proxy, implementation slot and both runtime hashes at the pinned block. A different implementation requires a new verification. Recheck the plan after any upgrade before execution. Its existing nonzero grant is reset to zero first. With sufficient ERC-20 allowance, the batch can use an existing or replacement Permit2 grant for other supported tokens. A replacement Permit2 grant expires at the router deadline. After the swap the batch clears any unused amount from each replaced grant, including when the price improves. A sufficient unexpired grant is used normally and its remainder stays available. Permit2's nonce is unchanged by an approval. Review the original balances, expiration, nonce and per-layer replacement flags under `safeBatch.authorizations`. On failure the claim, Safe nonce and both grants roll back. Preparation requires a successful simulation of the entire batch. [Signed hard-budget purchase and per-layer controls](../../research/v4-september/budget-cap/README.md)

**Cap the net closing debit.** Add `--max-close-net-quote-raw N` to an exact BASE `--safe-route cashPlusSpot` command to set the largest net QUOTE debit, in token atoms, that the holder accepts before signing. The CLI compares `N` with the batch's worst case: the router's maximum QUOTE input for the spot leg minus the cash claim guaranteed by the first call. For a funded cap claim, the hook's receipt must show that exact claim unpaid. For a live right, the cash-only exercise must fix that claim as its minimum. A claim at or above the spot ceiling gives a negative maximum, which every limit, including 0, accepts. Gas is not included. To keep a gas reserve, subtract it from the remaining budget before passing the limit.

```sh
python3 tools/rangecall-holder/compare.py --rpc "$RPC" --chain-id 1 --block "$BLOCK_HASH" \
  --holder "$SAFE" --hook "$RANGECALL_HOOK" --lens "$EXERCISE_LENS" --series "$SERIES_ID" \
  --base-raw 750000000000000000 --spot-pool-id "$ORDINARY_POOL_ID" --spot-venues v3-and-v4 \
  --safe-route cashPlusSpot --scoped-spot-approval --max-close-net-quote-raw 1997804883
```

`safeBatch.closeQuoteLimit` reports `limitRaw`, `maximumSpotInputRaw`, `minimumClaimRaw`, `maximumNetDebitRaw` and `shortfallRaw`. Within the limit, the rest of the output is byte for byte the output of the same command without the flag. Over the limit, `safeBatch.status` is `unavailable`, and no `safeTransaction`, `safeTransactionHash` or `innerCalls` is returned. The reason states the exact shortfall:

```text
Maximum net closing debit is 1999310836 raw QUOTE, exceeding the 1997890786 limit by 1420050 raw QUOTE.
```

The CLI rejects the flag before any read for other routes, fixed QUOTE budgets, `--before-bid`, `--liquidate` and values outside 0 to 2^256 − 1. On the September 27 private replays, each holder passed 2,000 USDC less the morning premium, minus both transactions' fees at historical gas prices rounded up once. The 27% lot's batch fitted with 0.539442 USDC to spare. The 24% lot was refused 1.420050 USDC short. [Fork acceptance through this CLI](../../research/v4-september/budget-cap/net-limit/check.py) · [Results](../../research/v4-september/budget-cap/net-limit/results.json)

A Safe that owns a live right can prepare the entire acquisition in one unsigned transaction. Supply its address as `--holder`. Use the actual live hook, lens, series, desired BASE amount, ordinary pool fee and tick spacing. Specify `--safe-route partialPlusSpot` to take the remaining deliverable BASE and buy the shortfall, or `--safe-route cashPlusSpot` to take the claim and buy the full amount.

```sh
python3 tools/rangecall-holder/compare.py --chain-id 1 --block latest \
  --holder "$SAFE" --hook "$RANGECALL_HOOK" --lens "$EXERCISE_LENS" --series "$SERIES_ID" \
  --base 0.75 --spot-fee "$FEE" --spot-spacing "$SPACING" --spot-pool-id "$ORDINARY_POOL_ID" \
  --safe-route partialPlusSpot --deadline-seconds 120
```

The `safeBatch` object identifies the Safe, nonce, threshold, chain, pinned block and SafeTx digest. By default its two `innerCalls` specify a zero-value CALL to the RangeCall hook followed by a zero-value CALL to the Universal Router. The first fixes minimum BASE delivery, minimum cash claim and maximum gross strike. The second fixes exact BASE output to this Safe and caps QUOTE input at the official Quoter's pinned quote. The outer `safeTransaction` has operation 1 (DELEGATECALL) to the verified MultiSendCallOnly. Both calls succeed together or the entire batch reverts. All `Raw` amounts are decimal strings in the displayed token's smallest units.

Review the fields and unsigned payload in the owner's Safe signing workflow. The CLI only makes chain reads. It supplies no owner or relayer signature. The Safe transaction service and a relayer are outside this workflow. Run each alternative separately from the same block hash to compare its unsigned payload. They reference the same Safe nonce.

- **Deployments and authorization.** Preparation supports the standard Safe 1.4.1 singleton/proxy, MultiSendCallOnly, Universal Router, Permit2, PoolManager and Quoter at the pinned Ethereum addresses and runtime hashes. Chain 31337 supports testing those same deployments on an Ethereum fork. The holder must own the right and the chosen independent ordinary pool must quote the exact shortfall. The tool reads the Safe's QUOTE allowance to the hook, its ERC-20 allowance to Permit2, and Permit2's amount and expiration for the router. In the default flow, missing, inadequate or expired allowances suppress the unsigned transaction. Supply a trusted RangeCall hook and exercise lens, and standard ERC-20 assets. The swap direction is derived from the supplied pool's sorted currencies.
- **Time and price.** The router deadline is measured from the pinned block timestamp. `lastValidTimestamp` is the earliest of that deadline, Permit2 expiry and the last second before the live series expires. Inspect it against the current chain time before signing. A later price, inventory, balance, allowance or Safe nonce can invalidate this exact quote. A historical quote retains its historical deadline.
- **Simulation.** A successful `Safe.simulateAndRevert` confirms that both inner calls ran together in the Safe's context at that block. It omits owner signatures, Safe guards, relayer authorization and future inclusion. A known inner failure suppresses the batch. If a provider omits the structured revert bytes, `safeBatch.status` can be `prepared` with `simulation.status = unknown`. The data then remains available for inspection. Signing, guard checks and execution still take place in the actual Safe. The quoted amounts exclude buyer gas. [Safe simulation implementation](https://github.com/safe-global/safe-smart-account/blob/v1.4.1/contracts/common/StorageAccessible.sol)

The signed fork checks feed the CLI output to an existing Safe signer in both token orders. With WETH as currency1, the generated transaction matches the hand-assembled batch byte for byte. With BASE as currency0, two local test tokens on the canonical forked deployments exercise the opposite swap direction. Both the inventory-plus-spot and cash-plus-spot batches are simulated and mined in each order. The offline checks recover the signed messages and reconcile the actual token transfers. [Signed comparisons and rerun commands](../../research/rangecall-fork/SAFE-PREPARED.md) · [Encoder and allowance checks](check_safe.py)

## Compare the spot leg across v3 and v4

For a closing purchase, add `--spot-venues v3-and-v4` to the holder command. With an exact BASE target it minimizes QUOTE input. With a fixed QUOTE budget it maximizes BASE output. The tool queries the specified ordinary v4 pool and the four canonical Ethereum v3 fee tiers at the same block hash. It ranks venues separately for the full cash purchase and for the inventory top-up. The selected venue can differ between those two quantities. A tie keeps the specified v4 pool, followed by the lowest v3 fee tier. The ranking uses token input before gas. [Ethereum v3 deployments](https://developers.uniswap.org/docs/protocols/v3/deployments/v3-ethereum-deployments) · [QuoterV2 source](https://github.com/Uniswap/v3-periphery/blob/main/contracts/lens/QuoterV2.sol)

```sh
python3 tools/rangecall-holder/compare.py --rpc "$RPC" --chain-id 1 --block latest \
  --holder "$SAFE" --hook "$RANGECALL_HOOK" --lens "$EXERCISE_LENS" --series "$SERIES_ID" \
  --base 0.75 --spot-pool-id "$ORDINARY_POOL_ID" --spot-venues v3-and-v4 --safe-route cashPlusSpot
```

`spotVenue` identifies the selected venue. For fixed-input purchases it reports both the exact QUOTE input and quoted BASE output. `spotCandidates` contains every examined venue, including missing pools and reverted quotes. For the prepared transaction, `ordinaryPool` identifies the selected pool and `v4ReferencePool` identifies the v4 comparison fixed by `--spot-pool-id`. A selected v3 route uses the Universal Router with the Safe as recipient. An exact-output order fixes the maximum QUOTE payment. A fixed-budget order fixes the QUOTE input and minimum spot delivery required to meet the signed total BASE minimum. A tier whose quote reaches the v3 router price limit is excluded from the full-input ranking. The existing permissions, series and router deadlines and same-block simulation still apply. The default remains the specified v4 pool. Both modes use direct, single-pool quotes. Execution gas is paid separately by the relayer. [Universal Router v3 swaps](https://github.com/Uniswap/universal-router/blob/main/contracts/modules/uniswap/v3/V3SwapRouter.sol)

For the exact 0.75-WETH target, the signed November 15 cash route saved 1.603853363 USDC including historical gas; the smaller inventory top-up selected the same v4 pool as before. [Signed branches and reverse-order fallbacks](../../research/rangecall-fork/v3/holder/README.md)

## Read the decision

| Output | What the tool checked |
| --- | --- |
| `physical.status = simulated` | The wallet owns one right, the series is Live and the full requested amount is available. The tool asks the exercise lens for zero-tolerance calldata, validates its recipient, selector, series, exact minimum delivery, minimum claim, maximum strike and empty callback, then simulates the call from the holder. Returned amounts match the lens. The JSON includes `from`, `to`, zero `value` and `data` for wallet review. |
| `cashPlusSpot.status = conditional` | The same holder's zero-base exercise simulated successfully. The official Quoter supplied a full single-hop exact-output quote in the correct direction on the ordinary pool. The wallet's QUOTE balance plus the cash claim covers the quoted spot payment. |
| `partialPlusSpot.status = conditional` | The live right can deliver some of the request. The tool simulates taking all remaining BASE with exact minimum delivery, minimum cash claim and maximum strike, then quotes the precise shortfall on the ordinary pool. It checks the QUOTE remaining or received after the first leg against the cost of the second. |
| `unavailable` | The route failed a prerequisite or reverted. The output preserves the other route when only one is unavailable. The tool compares costs only when both routes cover the entire request and consume the right. |

The alternate route remains conditional on the wallet's spot router, its allowance or Permit2 authorization, and the price when its second transaction is included. The simulator sends no transactions and supplies no spot swap calldata. Quote and transfer amounts assume the standard ERC-20 behavior supported by RangeCall. The premium is already paid. Comparison amounts exclude gas. The Quoter's internal gas estimate omits wallet settlement and transaction overhead, so the tool does not use it as a buyer fee.

With zero claim, exercising for cash alone would revert. An ordinary spot purchase could leave the right in the wallet. The tool prices inventory plus spot whenever a live series has more than zero BASE and less than the holder wants. The optional `partialPlusSpotSavingRaw` equals the complete cash-plus-spot cost minus the complete inventory-plus-spot cost. Positive values favor using the inventory, and negative values favor taking cash. Both routes retire the right and have the same BASE target.

### When only part of the requested inventory remains

At the demo price of 1.0404, a holder needing **800 BASE** can take **715.107539 BASE** and use ordinary v4 to buy the remaining **84.892461 BASE**. The first transaction burns the right. Both currency orders produced these actual wallet balances on local Anvil, in separate runs from the same decision block. Amounts are rounded to six decimals. [Reproduce both routes](check.py)

| Route and point in time | BASE | QUOTE |
| --- | ---: | ---: |
| Holder before either route | 0 | 9,993.888918 |
| Inventory exercise | 715.107539 | 9,269.189371 |
| After buying the shortfall | 800 | 9,180.809157 |
| Cash-only exercise | 0 | 9,998.742311 |
| After buying all 800 BASE | 800 | 9,164.768629 |

Inventory plus spot cost **813.079761 QUOTE**, compared with **829.120289 QUOTE** for cash plus spot. The difference was **16.040528 QUOTE** before gas. With only one BASE atom left in the range, the same comparison for a 100-BASE order favored taking cash by **two QUOTE atoms** in both orders.

`exerciseBaseRaw` is all the first transaction delivers. `spotBaseRaw` still depends on a separate purchase. The default comparison supplies inventory-exercise calldata only when the full proposed route fits the wallet balance and the ordinary pool can quote the shortfall. A separate second transaction needs its own maximum input and router authorization. Eligible Safe holders can request the atomic batch above. Even after a successful first transaction, the second can revert or become more expensive. The tool leaves that risk, wallet execution and buyer gas visible to the decision maker.

### When a swap has reached the cap

A cap-crossing swap closes the range and funds the holder's QUOTE payout. Physical delivery ends. The tool reads the unpaid amount from the series receipt, simulates `claim(uint256)` from the current holder and quotes an ordinary exact-output swap. The JSON supplies `cashAction`, `cashClaimRaw` and the exact `cashTransaction` even if the spot pool cannot fill the order. The fixed claim remains collectible past the original expiry. A series that lapsed without crossing the cap has no such claim. [Claim and closure](../../src/rangecall/RangeCallHook.sol)

In the cap-crossing local check, an existing holder collects **30.312600414292586395 QUOTE** and spends **108.236620270543036335 QUOTE** to buy 100 BASE on ordinary v4. The net wallet cost is **77.924019856250449940 QUOTE** before gas. The guarded physical purchase is unavailable. Both token orders reproduce the wallet changes.

The [signed shortfall comparison](../../research/rangecall-topup/README.md) measures both separately
submitted legs and a single wallet batch. It includes the costs of a failed second leg, an atomic
revert and initializing a fresh wallet.

## Check the result

From a checkout with the pinned submodules and Foundry installed:

```sh
git submodule update --init --recursive
python3 tools/rangecall-holder/check.py
```

The check creates two disposable local Anvil chains using the pinned PoolManager and official V4Quoter bytecode. It places BASE on each side in turn, runs the CLI through HTTP, and executes the returned guarded call and the separate cash-plus-spot route from the same decision parent using local accounts. For the demo's **100 BASE**, both orders produce **97.166638633220006748 QUOTE** for physical delivery and **99.257960590660966169 QUOTE** for cash-only plus spot, a **2.091321957440959421 QUOTE** difference before gas. It also tests short inventory, zero claim, wallet authorization and historical reads. [Local integration check](check.py)

At the November 15 fork's exercise parent the same tool quoted **146.364069 USDC** for physical delivery of **0.083471330007296973 WETH** and **148.804559 USDC** for cash-only plus twin spot. The separately mined routes produced those exact debits. The closing mark and existing Ethereum contracts are historical. The RangeCall series, ordinary twin, wallet, and signed transactions are local to the fork. [Fork setup and receipts](../../research/rangecall-fork/README.md)

<a id="first-purchase-from-a-safe-with-zero-allowances"></a>

## First RangeCall purchase from a Safe

A first-time Safe can cap the auction payment, buy the right and clear the unused hook allowance in one transaction. If the holder later needs more BASE than remains in the range, it can buy the inventory and the shortfall in a second transaction. Both commands below prepare an unsigned Safe 1.4.1 batch and simulate it at one pinned block. Use the first during the auction and the second while the Safe owns the live right. Set `UHI_READ_RPC` to the Ethereum or private fork read endpoint. Supply trusted RangeCall hook and lens addresses and standard ERC-20 assets.

```sh
python3 tools/rangecall-holder/bounded.py --holder "$SAFE" --hook "$HOOK" --series 1 \
  --bid-cap-raw 10000000
python3 tools/rangecall-holder/bounded.py --holder "$SAFE" --hook "$HOOK" --series 1 \
  --base-raw 750000000000000000 --lens "$LENS" --spot-pool-id "$MATCHED_POOL_ID"
```

The example caps the premium at 10 USDC and targets 0.75 WETH. Set amounts in the actual tokens' smallest units. The second command uses the hookless pool matching the series currencies, fee and tick spacing. The Safe authorizes the guarded net hook payment, clears that approval, and prefunds the router in the same batch. Any excess from this swap returns to the Safe. Only the Safe's initial QUOTE allowance to this hook must be zero. Its existing ERC-20 grant to Permit2 and its Permit2 grant to the router retain their amounts, expiration and nonce. The `ordinaryGrant` output records those pinned values. A past expiry or a grant smaller than the spot payment is supported. To retain an existing allowance to this hook, use the standing-approval holder flow above. Each output contains the Safe nonce, digest, exact calls and simulated spending limits. Subsequent bids, wallet funding and execution prices can change between plan preparation and inclusion. [First-use costs, signed receipts and failure controls](../../research/rangecall-fork/allowances/README.md)

When the live range covers the full order, omit `--spot-pool-id`. The closing plan requests exactly the target from the range and consumes the right. A positive net payment produces a temporary hook approval. When the cash claim covers the strike, the batch contains only the guarded exercise. If there is a shortfall, the command asks for the matched ordinary pool ID before preparing a spot top-up. [Range-only executions in both token orders](../../research/rangecall-fork/allowances/README.md#an-order-covered-entirely-by-the-range)

## Move a slice of a Safe-owned v3 NFT

A Safe LP with an ordinary Ethereum USDC/WETH 0.05% NFT can preview the least liquidity needed to leave a requested WETH amount at the range midpoint. The planner checks both pool prices and an open, matching-tick RangeCall series at one block, then simulates a capped v3 decrease, collection and hook deposit as one Safe batch. It reports any one-wei funding need and the fees that will remain on the NFT. [Command, historical selection and signed comparison](../../research/rangecall-new-v3-ranges/nft-migration/README.md)

## Recover an unfilled series as a Safe writer

Use the trusted RangeCall hook address, the Safe that owns the LP shares, and a canonical Ethereum or Ethereum-fork block. The CLI resolves `latest` once when `--block` is omitted. It requires the Ethereum Safe 1.4.1 singleton/proxy, MultiSendCallOnly and official v4 PoolManager runtimes. It sends only read-only RPC requests. [RangeCall redemption rules](../../src/rangecall/RangeCallHook.sol)

```sh
python3 tools/rangecall-holder/recover_unsold.py \
  --rpc "$ETH_RPC_URL" --safe "$WRITER_SAFE" --hook "$RANGECALL_HOOK" \
  --series 1 --block "$BLOCK_HASH" --json
```

- In **Void**, the unsigned batch calls `close(series)` and then `redeem(series)` atomically. Expected BASE and QUOTE are the writer's pro-rata share after a separate, temporary `eth_call` that closes and reads the receipt. If that preview is unavailable, the expected amounts are `null`. The full Safe batch must simulate successfully regardless. The pre-close zero receipt is still unsettled. The preview requires the verified Ethereum Multicall3 runtime. [Multicall3 deployment](https://etherscan.io/address/0xca11bde05977b3631167028862be2a173976ca11#code)
- In **Unsold**, the batch contains only `redeem(series)`. Its projected return is checked against an `eth_call` from the Safe and the stored receipt. If someone closes the series before the Void batch is included, its first call reverts. Prepare again at a new canonical block and sign the new payload. A Safe with zero remaining shares, an earlier phase, or an already sold series gets no payload.
- Outputs include BASE/QUOTE token addresses in the hook's original currency order, raw expected amounts, the pinned block, Safe nonce, inner calls and Safe transaction hash. Estimates apply at that block. The contract exposes no minimum-output or deadline parameter for redemption. A changed pool price before a Void close can change proceeds. The simulation covers the inner calls with the Safe as caller. Future inclusion, owner signatures and Safe guards are outside that simulation.

The callable is `prepare_recovery(rpc, safe, hook, series, block="latest")` in [recover_unsold.py](recover_unsold.py). Run the offline regression checks with `python3 tools/rangecall-holder/check_recover_unsold.py`.
