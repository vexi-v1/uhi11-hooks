# Would a buyer pay because its order might be cancelled?

The finalist Safe starts with 2,000 USDC. It learns at the close whether a customer needs 0.75 WETH. On the selected rising November 15 price path, owning the right beat waiting at **every** order-confirmation probability. Buying 0.75 WETH outright at entry beat the right at **every** such probability, even when the order was cancelled and the Safe had to sell all its WETH back. The buyer could afford that early purchase. Across the other 27 dates the same late-decision policy cost more on average than waiting even when each day's customer outcome was selected after seeing which one favored the right. [Prior selection and scope](PROTOCOL.md)

## Seven signed Safe transactions on the private fork

Each confirmed order finishes with exactly 0.75 WETH. Each cancellation finishes with zero WETH. All costs start at the same pre-bid 2,000 USDC balance. A negative cost is cash profit after the owner's gas. The ordinary alternatives trade on the matched v4 twin with the same opening depth and closing mark as the hook pool.

| Entry choice | Closing decision | Final Safe USDC | Final Safe WETH | Gas for the entire strategy | Cost including gas, USDC |
| --- | --- | ---: | ---: | ---: | ---: |
| Buy early | Confirmed, keep the WETH | 694.828587 | 0.75 | 204,755 | 1,305.546988 |
| Buy early | Cancelled, sell the WETH | 2,067.558410 | 0 | 362,502 | −66.893485 |
| Wait | Confirmed, buy at close | 621.320210 | 0.75 | 187,304 | 1,379.023355 |
| Wait | Cancelled, no trade | 2,000.000000 | 0 | 0 | 0 |
| Buy the right | Confirmed, exercise and buy the shortfall | 643.999172 | 0.75 | 893,940 | 1,357.640551 |
| Buy the right | Cancelled, exercise for cash alone | 2,000.648883 | 0 | 721,099 | 0.673804 |
| Buy the right | Cancelled, exercise and sell all delivered WETH | 2,017.254295 | 0 | 858,962 | −15.678731 |

The early buyer spent 1,305.171413 USDC at entry. On cancellation it sold the whole 0.75 WETH for 1,372.729823 USDC. An owner who paid the 3.760085 USDC premium instead could still exercise for the remaining 0.683634796190046459 WETH at the gross strike of 1,234.839488 USDC, collect the 4.408968 USDC cash claim and sell the WETH for 1,251.444900 USDC. This final atomic Safe call used 534,853 gas. Its cancellation profit is a realized trading gain on the rising path, available without any customer demand. The cash-only exercise forfeited that inventory value. The confirmed full-order wait cost includes its own exact-output price impact. It has no prior right or cash claim. [Signed envelopes, wallet states and receipt logs](sample.json)

If the order confirmation probability is p, form each strategy's expected cost as its cancellation cost times (1−p) plus its confirmation cost times p. Between p=0 and p=1 the right saves **15.678731 to 21.382804 USDC** versus waiting and costs **51.214754 to 52.093563 USDC more** than buying the inventory early. The differences at both ends have the same sign in each comparison, so neither has a break-even p inside the feasible interval. Early purchase exposes the full inventory to a price fall. This one rising path cannot price that downside or reveal a customer's risk tolerance. The right preserved 1,301.411328 USDC of entry capital for 22 hours, worth 0.163419 USDC at an illustrative 5% simple annual rate. [Capital calculation and bid-time choices](../SAFE-ENTRY.md)

Each strategy restores the same funded Safe and pre-bid parent. The full early purchase moves the ordinary pool. Subsequent external swaps move each pool independently to the fixed close mark, then compare the same depth and price. The buyer's gas expense uses 1 gwei and the common 1,834.265489 USDC/WETH closing mark. WETH sales prepay the Universal Router by transfer inside the atomic Safe batch and enforce the official Quoter's exact-input minimum output. No extra WETH allowance or separate transaction is required. Common funding, initial Safe creation and pre-existing USDC approvals are outside every route. The cloned contract state and two anchor price marks come from Ethereum. Bids, depth, moves and customer decisions are local counterfactuals on chain 31337. November 15 was the only physical-delivery date in the first 14-day sample.

## The remaining 27 offerings

The historical replay excludes November 15. Confirmed orders follow the existing 0.75 WETH policy at 23:59 UTC, using the best of five preselected public v3/v4 pools for the necessary spot purchase. At cancellation, 24 lapses earn zero, one capped right pays funded cash, and two rights still deliver WETH. For those two dates we obtained ten additional exact-input quotes at the same pinned block hashes, one per venue per sale. A cancelled-order holder compares cash alone against taking and reselling its entire deliverable inventory, including any quantity above the customer target. Premiums are charged even on lapses. These samples use equal offer weights and assume every eligible offer sells. [Finite confirmed-order quotes](../../rangecall-reserve/finite/README.md) · [Cancellation sale quotes](sell-quotes.json)

| Reserve | Offers | All cancelled | All confirmed | Worst daily demand pattern | Most favorable daily demand pattern |
| --- | ---: | ---: | ---: | ---: | ---: |
| 20 bps | 27 | −1.022061 | −1.004823 | −1.023984 | −1.002901 |
| 134 bps | 27 | −22.935744 | −22.918506 | −22.937666 | −22.916583 |

Values are average USDC savings per offer against waiting; negative values mean the right cost more. The last two columns allow demand to relate arbitrarily to the realized price path. For each date we take respectively the lesser and greater of the measured confirmed and cancelled savings, then average. Thus simply changing the order-confirmation probability cannot reverse the pooled outcome for these procurement policies. Under 20 bps the first 13 dates averaged −0.399090 USDC for any demand pattern, and the last 14 ranged from −1.604243 to −1.563583. November 21's best full-inventory exit was 1,062.917352 USDC for 0.631845 WETH. November 22's was 1,644.357623 USDC for 0.956002 WETH. Both used v3 100 ppm. The fixed late decision can leave intraday exercise value unrealized. Partial speculative resales, cross-venue split orders, selective auction participation and adaptive timing are outside this range. The 27-day figures are historical quotes and modeled claims before gas. Only the finalist date has the signed cancellations and matched early-purchase control above.

## Reproduce

From the repository root, with its pinned dependencies and Foundry available:

```sh
python3 research/rangecall-fork/order/replay.py --verify research/rangecall-fork/order/sample.json
python3 research/rangecall-fork/order/holdout.py
python3 research/rangecall-fork/order/holdout.py --json
python3 research/rangecall-fork/order/replay.py /tmp/new-order-receipts.json
python3 research/rangecall-fork/order/holdout.py --refresh /tmp/new-order-sale-quotes.json
```

The first three commands use local evidence. The fourth requires archival Ethereum reads and signs only on a fresh private fork. Its offline verifier checks the seven outer signatures, Safe signatures and success logs, directions and raw token amounts, sale minimums, common entry and closing states and the owner's native gas debits. The last command requests the ten historical quotes again and rechecks canonical hashes, deployed Quoter bindings and pool addresses. None of these observations establishes a public RangeCall auction fill.
