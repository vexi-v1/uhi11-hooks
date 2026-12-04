# Mine a guarded RangeCall exercise

A buyer needs 100 BASE at the current pool price. What does it cost to exercise a previously purchased RangeCall, and what would the same 100 BASE cost on the spot market? This demo mines both transactions from the same parent block, then shows what the RangeCall writer and a plain LP can each withdraw.

With the submodules initialized, Foundry and Solidity 0.8.26 installed, and Python 3 available, run from the repository root.

```sh
python3 demo/rangecall/run.py --present
```

Press Enter after the quotes appear to mine the successful guarded exercise. The runner has already checked the failed fill on a separate local branch. For unattended playback, run `python3 demo/rangecall/run.py`. For exact integers, signed transaction inputs, receipts, gas and ERC-20 balances, run `python3 demo/rangecall/run.py --json`. The runner builds offline and starts a private Anvil chain on localhost with disposable accounts and an IPC socket. Cached runs took about 1.7 seconds each, plus any time spent at the prompt.

## The buyer's decision

To preserve the exact block hashes, signature and wallet balances of an interactive recording,
use a new output filename. The evidence file and on-screen exercise come from the same run.

```sh
python3 demo/rangecall/run.py --present --evidence rangecall-receipt.json
```

Both Uniswap v4 pools start at the same price with the same 0.05% swap fee, identical background liquidity and identical 1,198.016133099329708316 BASE deposits in ticks 200–690. The buyer pays the auction premium. A trader then moves both pools to approximately 1.0404 QUOTE per BASE. The runner checks the two Swap events agree on input, output, active liquidity and ending price.

The buyer's bid leaves the writer's sell range in the pool. The runner reads the **same position from PoolManager storage** before the bid, after the bid, after the trader's swap and after exercise. Its liquidity is respectively `50000e18`, `50000e18`, `50000e18` and `0`. The swap ends with `550000e18` active liquidity across the writer and background positions. The writer receives **0.248882889122647102 QUOTE** in trading fees from that post-bid swap. A fee-only collection preview on the ordinary twin returns exactly the same amount. The JSON result's `workingRange` records the deposit transaction, pool and position IDs, storage slot and fees. [Pinned v4 position storage layout](https://github.com/Uniswap/v4-core/blob/59d3ecf53afa9264a16bba0e38f4c5d2231f80bc/src/libraries/StateLibrary.sol#L279-L286)

| Buyer pays for 100 BASE | QUOTE |
| --- | ---: |
| Actual exact-output spot purchase on the hookless pool, including fee and price impact | 104.111353946834373219 |
| Auction premium already paid | 6.111082211130150733 |
| Gross strike payment | 102.020031989393413798 |
| Cash claim received | 4.853393356173407050 |
| Net payment in the guarded exercise transaction | 97.166638633220006748 |
| Total RangeCall cost, including premium | 103.277720844350157481 |
| Spot minus RangeCall, before gas | **+0.833633102484215738** |

The complete buyer comparison starts before the auction with **0 BASE, 250 QUOTE and zero rights**. On the spot-only branch the wallet skips the bid, keeps all 250 QUOTE until purchase, then ends with **100 BASE, 145.888646053165626781 QUOTE and zero rights**. Buying and exercising the right ends with **100 BASE, 146.722279155649842519 QUOTE and zero rights**. This 0.833633102484215738 QUOTE difference comes directly from the two ending wallets. The spot-only purchase uses nonce 2. The successful exercise uses nonce 3 after the wallet spent nonce 2 on its bid. [No-bid transaction and wallet record](example-no-bid.json)

The independent spot control for a wallet that already owns the right branches from the same pre-exercise block as physical delivery. Its first transaction uses the same nonce, starting balances, timestamp and base fee. The runner also checks the pre-bid and post-bid spot controls deliver the same 100 BASE on the hookless pool, at the same timestamp, price impact, fee and gas. At the initial pool mark 100 BASE is worth approximately 104.04 QUOTE. Both spot purchases debit 104.111353946834373219 QUOTE. Restoring the branches preserves the plain LP position for the writer comparison.

| Buyer gas measured from receipts | RangeCall | Spot |
| --- | ---: | ---: |
| Prior bid | 275,390 | 0 |
| Buy 100 BASE | 471,408 | 138,093 |
| Total with existing allowances | 746,798 | 138,093 |
| One first-use QUOTE approval | 46,487 | 46,487 |
| Total with first-use approval | 793,285 | 184,580 |

The buyer approves the hook once for both bid and exercise, or approves the official v4 test router once for spot. The fixture uses unlimited ERC-20 allowances and the measured router implementation. Each route is charged only its own approval. Pool deployments, the trader's common price move and subsequent LP withdrawals are outside the buyer's cost. Gas usage comes from local receipts. Gas price and the quote/native exchange rate below are illustrative inputs.

The lifecycle difference is **608,705 additional gas**. The 0.833633 QUOTE advantage before gas covers up to **0.456506 gwei at 3,000 QUOTE per native token**, or **1,369.52 QUOTE per native token at 1 gwei**. At 1 gwei and 3,000 QUOTE per native token, **spot costs 0.992481897515784262 QUOTE less** including gas. The formula subtracts `608,705 × gas price in native tokens per gas × QUOTE per native token` from the pre-gas difference. Additional chain-specific data charges and funding costs are outside this calculation.

### If the customer already owns the right

The holder can exercise for cash alone and then buy 100 BASE on spot. The runner mines both transactions on a separate snapshot branch. Cash-only exercise delivers **4.853393356173407050 QUOTE**, exactly the same claim as physical exercise, and consumes the right. The following spot trade delivers the same 100 BASE at the same 104.111353946834373219 QUOTE cost. Both strategies therefore end with 100 BASE and no outstanding right.

| Existing holder's route, ordinary wallet | Net QUOTE paid from the decision point | Gas |
| --- | ---: | ---: |
| Exercise for 100 BASE, net of cash claim | 97.166638633220006748 | 471,408 |
| Exercise cash only, then buy 100 BASE on spot | 99.257960590660966169 | 350,952 + 138,093 = 489,045 |
| Advantage for physical exercise | **2.091321957440959421** | **17,637 less** |

This comparison treats the earlier premium and bid gas as sunk on both paths. Buying spot at opening would carry BASE exposure for the intervening period. A path that leaves too little inventory for the 100 BASE minimum would revert the guarded exercise.

A contract wallet can batch cash exercise and the same exact-output spot purchase in one signed
transaction. In a separate matched test, this batch cost **457,811 gas**, while physical exercise
from that same wallet cost **474,145 gas**. The two wallets' trade economics agree on the
**2.091322 QUOTE** physical saving before gas. At 3,000 QUOTE per native token the 16,334 extra
gas of the physical smart-wallet path uses up its saving at 42.6783 gwei. [Batched wallet, allowances and signed receipts](../../research/rangecall-wallet/README.md).

### If the buyer already knows it will need 100 BASE

Starting from the same 250 QUOTE and zero BASE, a third buyer sends the spot order at **the auction bid time**. Its swap pays **100.070039020310315191 QUOTE** for exactly 100 BASE, uses **155,138 gas** and takes the price exposure immediately. It owns the full quantity even if the later rally exhausts the sell range. The runner moves the market to the common closing mark and verifies the buyer still holds 100 BASE and 149.929960979689684809 QUOTE.

On this rising path, buying early costs **3.207681824039842290 QUOTE less** before gas than buying and exercising the right. The buyer commits **93.958956809180164458 more QUOTE upfront** than paying the premium. RangeCall leaves the buyer a later choice if its procurement need changes, at the cost of that premium and uncertain physical supply. The demo compresses the price move into three seconds. Funding and the value of being able to decline depend on the actual term and buyer.

The early and late spot orders have identical signed bytes and distinct execution blocks, prices, gas and balances. A fresh `--json` run includes the early receipt under `buyerComparison.earlySpotControl` and the late receipt under `buyerComparison.noBidControl`.

### If the buyer can commit only the premium amount today

On another branch, the same wallet spends **6.111082 QUOTE** on the ordinary pool at the bid timestamp and receives **6.107952 BASE**. At the same closing mark and timestamp as exercise it buys the remaining **93.892048 BASE** for **97.751175 QUOTE**. Both routes start with 250 QUOTE, spend the same capital upfront and finish with 100 BASE. The split spot purchase costs **103.862257 QUOTE** in total, or **0.584536 more** than RangeCall before gas.

The two spot transactions use 154,443 and 121,017 gas. The bid and exercise use 746,798 gas together. Each route needs one equally priced allowance. At 1 gwei and 3,000 QUOTE per native token the split spot purchase costs **0.829478 QUOTE less** including gas. The break-even is 0.413388 gwei at that conversion rate. Both spot receipts and wallet balances appear under `buyerComparison.equalUpfrontSpotControl`. [Budget risk across the historical windows](../../research/requested-quantity/README.md#what-happens-to-the-buyers-budget-on-expensive-days)

## When the quote misses by one wei

On a separate local branch, one trader buys BASE from the hooked pool after the holder prepares the 100 BASE order. The swap ends at tick 648, below the cap at +690, leaving **99.999999999999999999 BASE**. The fresh cash claim is 25.410730881548356544 QUOTE and the gross strike for the remaining inventory is 102.020031989393413797 QUOTE. Both satisfy the holder's original cash limits.

The holder sends the **same signed exercise**. Block 33 records status 0, zero logs and the trace returns `BaseBelowMin()` (`0x81e6cb2e`). The holder pays **148,845 gas**, or **0.000148845 native tokens** at 1 gwei. The script verifies the holder's and writer's token balances, the holder's right, the live series, the writer's shares and claimable premium immediately before and after the failure. The right remains available for another decision.

This 100 BASE order is a partial purchase of the LP's lot. Its cash claim and available inventory
depend on pool state when the transaction lands. The quantity, minimum cash claim and maximum gross
strike limit what the holder accepts. A changed quote can leave the holder with a failed transaction
and less time before expiry. The team's original deployment analysis scoped first use to a
full-inventory purchase. [Design limits on partial exercise](../../docs/rangecall/RESULT.md#known-limits-spec-14-in-plain-words)

The successful and failed receipts share a transaction hash because the signed bytes are identical. Their block hashes and statuses distinguish the two branches. The [supplementary receipt](example-stale-receipt.json) records both block references and the failed receipt. Each fresh `--json` run includes the measurements under `staleFillControl`. Interactive playback stays on the successful exercise.

## The writer's proceeds

The exercise settles the original range in one transaction and makes the writer's proceeds redeemable. The LP's wallet changes on redemption. On the exercise branch the comparison LP withdraws its actual range from the hookless pool at the same closing price. The runner checks both sets of wallet transfers.

| Account or entitlement | Immediately before exercise | Immediately after exercise |
| --- | --- | --- |
| Holder wallet | 0 BASE + 243.888917788869849267 QUOTE | 100 BASE + 146.722279155649842519 QUOTE |
| Writer wallet | 801.983866900670291684 BASE + 0 QUOTE | 801.983866900670291684 BASE + 0 QUOTE |
| Writer entitlement | Active range and 6.111082211130150733 QUOTE in claimable premium | 615.107539176110524758 BASE + 601.043499089644361832 QUOTE redeemable, including premium |

| Actual withdrawal | BASE | QUOTE |
| --- | ---: | ---: |
| RangeCall writer | 615.107539176110524758 | 601.043499089644361832 |
| Matched plain LP | 715.107539176110524758 | 497.765778245294204351 |
| Writer minus plain LP | −100 | +103.277720844350157481 |

At the closing pool price, the writer finishes **0.762279 QUOTE below the plain LP** before gas. The writer comparison uses the price at withdrawal. The buyer's spot comparison includes the fee and price impact of actually buying 100 BASE.

The [example receipt](example-receipt.json) contains both signed local transaction inputs, the full receipts and the common parent block hash. The guarded exercise mined in block **32** with status **1** and hash `0x3bec9e959520b294795bc69a0fc53c1777cca3689ec23d9f862bd08ad1cef4d2`. The spot transaction on the alternative branch mined with hash `0xd028aab7daf25c3273a17c6dae5b2903615cc5839e21c39488101484192e74d3`. Fresh Anvil instances generate their own randomness for block headers. The transaction hashes, token amounts and gas usage reproduced across two independent runs.

This complete example is the original JSON produced by [GitHub Actions at revision 2d497f1](https://github.com/vexi-v1/uhi11-hooks/actions/runs/47053898624). It includes the before/after working-range reads, the same-capital spot purchases and the failed one-atom-short order. The two smaller supplementary examples came from earlier independent runs and have their own block hashes.

Verify the holder signature and transaction hash offline using the [335-byte signed exercise](example-exercise.hex). The decoded signer matches the holder in the receipt, the chain ID is 31337 and the recipient is the demo hook. A fresh `--json` run also exports the original signed bytes as `signedExerciseBytes`.

```sh
cast decode-transaction --json "$(cat demo/rangecall/example-exercise.hex)"
cast keccak "$(cat demo/rangecall/example-exercise.hex)"
```

> Note (2026-12-04): the gas figures on this page were measured on the hook before the escrowed-floor change (commit 327616b). Token amounts are unchanged on the current hook at `floorBps = 0`; gas is lower on every successful path (for example bid 275,390 → 230,273, exercise 471,408 → 377,733), but the failed stale-fill transaction uses more (148,845 → 175,621). The committed transaction hashes (including the exercise `0x3bec9e95…f4d2`), the signed bytes in `example-exercise.hex` and the hook address (`0xF79F…2040`) are also from that pre-floor hook and do not reproduce at the current commit: a fresh run mines the hook at a different address, so the hashes and signed bytes differ, while every token amount is the same. The statement above that hashes and gas reproduced across two runs refers to the pre-floor hook. See the top-level README.
