# Would the right have helped the buyers who already had limit orders?

Two customers had registered their orders before the 01:59:11 UTC bid and later received between 0.70 and 0.80 WETH. One could have collected cash on an additional right. Neither had an economic reason to take physical inventory at the observed fill. Both got their original spot order without buying a right. [28-day census and signed orders](../../call-demand/cow-buyers/bid-window/README.md) · [Comparison fixed before pricing the two orders](STANDING-PROTOCOL.md)

| USDC for the customer's actual WETH quantity | November 12 | November 20 |
| --- | ---: | ---: |
| WETH received by the actual buyer | 0.750355990181121759 | 0.792716205931709319 |
| Maximum USDC at its signed ratio for that amount, rounded down | 1,500.711980 | 1,365.057306 |
| Standing order’s selected fill | 1,499.998198 | 1,364.984000 |
| Lowest ordinary exact-output quote at the 01:59 bid | 1,537.654970 | 1,373.354086 |
| Lowest ordinary exact-output quote at the settlement parent | 1,498.966630 | 1,365.141680 |
| RangeCall premium at the original 20 bp term | 4.364196 | 3.730125 |
| Cash claim available at the settlement parent | 51.995775 | 0 |
| WETH obtainable from the right for this order | 0 | 0.792716205931709319 |
| Premium, net strike and spot for the whole order, before gas | 1,451.335051 | 1,424.193054 |
| Extra USDC needed to preserve the actual wallet transfers through this fill after paying the premium | 0 | 3.730125 |

The limit-ratio row evaluates the actual WETH amount. The owner could never be debited more than the remaining signed USDC amount. On November 12 the whole order covered 1,500 USDC, and on November 20 only 1,364.984 USDC remained after the first fill. The parent quotes are the best single-pool fills among canonical v4/500 and the four v3 WETH/USDC pools. End-of-settlement-block ordinary quotes were 1,498.294451 and 1,364.382204 USDC. Those prices were visible after execution. The CoW settlement could use other routes. [Five quotes at each exact block](standing.json)

**November 12.** The owner held 5,874.580060 USDC and no WETH at the bid. The offer with ticks 199350–199840 had already crossed its cap when the order filled. Of 284 ordinary v4 swaps through settlement, the first crossing occurred in block 26,398,978. Removing the matched range at the cap left 51.995775 USDC for the right and zero WETH for physical delivery. If the same owner had also bought this right, leaving its existing order unchanged and claiming the cash would have reduced the net cost of the observed purchase from 1,499.998198 to **1,452.366619 USDC**, before gas. The matched writer would have finished **47.631579 USDC behind** a plain LP. The owner later sent all the WETH it received to another address before the series' scheduled expiry. [Cap-crossing transaction](https://etherscan.io/tx/0xcc9819654cab1f16d54e3134b0290e67662878c4c05fbc029d50e2dffd31ae0f) · [Ordinary fill](https://etherscan.io/tx/0xa663af6df5ca34c6b2f957f1c2f5467e4ba265c2552739d72247b7dc63566edd)

The transaction replay used the original one-WETH term. At the same cap mark the ordinary LP redeemed 2,149.561504 USDC and the writer redeemed 2,101.929925 USDC, each including 1.074780 USDC of fees. An independent first-time wallet paid 425,822 gas across approval, bid and claim. Its claim receipt shows the full 51.995775 USDC leaving the official PoolManager. [Signed claims and both LP redemptions](STANDING-CAP.md)

**November 20.** The original order permitted partial fills. The first exhausted the entire 5,301.016 USDC bid balance. Paying the morning premium from that wallet would have displaced **3.730125 USDC** from this fill. Another address supplied 20,333 USDC eight minutes later. A fresh purchase at the strike would have cost 1,420.462929 USDC before premium. Including the premium costs **59.209054 USDC more** than the actual final fill and exceeds the signed ratio. Taking no action was available. The daily term subsequently lapsed, so an unused right returned no QUOTE and the writer kept its 3.730125 USDC premium before gas. The modeled writer would have earned 57.809283 USDC relative to ordinary liquidity if the buyer had chosen the expensive physical exercise at the fill mark. [First fill](https://etherscan.io/tx/0xabb95f04e800aea3a89828ca8f731843174fd7761bddc5f7bd35e40ec441ffad) · [Actual final fill](https://etherscan.io/tx/0x9151e6e81801a347bb7c1f180f1c56d7657cb446e66bfb8644fe1638b75f710f)

Both series use the original daily 1 WETH lot with the actual bid and settlement timestamps. The range is modeled against the observed ordinary v4 price path. The two buyers' orders, transfers and receipts are public Ethereum history. The cash and inventory alternatives are counterfactual. The analysis identifies a funded advance buyer and measures what the right could have paid, without observing a premium payment or learning the customer's willingness to make one.

## Reproduce

Run from the repository root with Python 3 and Foundry. The archive must support hash-pinned state reads and filtered swap logs. After populating the cache, repeat with an unreachable local RPC to confirm identical output.

```sh
p=research/rangecall-fork/observed-order
python3 "$p/standing.py" --cache /tmp/uhi-standing-orders > /tmp/uhi-standing-market.json
cmp "$p/standing.json" /tmp/uhi-standing-market.json
```
