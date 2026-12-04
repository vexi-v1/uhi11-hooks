# Would the right pay on this v4 pool?

On the same 14 USDC/WETH pool days used for the floor study, a scheduled RangeCall buyer lost an
average **38.60 bp** per offered term at the 01:30 fill and **9.00 bp** at the 01:59 fill, before
gas and funding. On this venue and sample, waiting improved the price but did not produce a positive
average. In the 2025 exchange-price study the late policy gained 13.46 bp per offered term. These
contrasting results matter for a buyer deciding how much to pay.

| 14 hypothetical daily terms | 01:30 UTC | 01:59 UTC |
| --- | ---: | ---: |
| Terms passing the onchain price screen | 14 | 14 |
| Active physical exercises / cap payouts / unused lapses | 2 / 0 / 12 | 2 / 0 / 12 |
| Average premium, bp of opening base value | 50.85 | 21.25 |
| Scheduled buyer gross, bp | 12.25 | 12.25 |
| Buyer net, before expenses, bp | −38.60 | −9.00 |
| Seller vs same-close plain LP, bp | +38.60 | +9.00 |
| Net-positive buyer terms before expenses | 1 | 2 |
| Unattended buyer net, bp | −50.85 | −21.25 |

The scheduled policy bought the remaining inventory on November 21 and 22. The November 22 late buyer
beat the premium by just 0.045 bp before expenses. The late price alone cannot rescue an inexpensive
right that is allowed to expire unused. Both portfolios use the same ticks, liquidity, price path
and exit time for the control. This is a marginal position on the historical path. Pool events and
block times are observed; the auction, buyer, sell range, physical exercise and terminal liquidation
are modeled. Someone arriving first could have taken the right, and a large new position or sale
could change the path or execution price. The zero-sum comparison accounts for premium and
transferred inventory value. The actual transaction demos separately measure gas, fees and wallet
changes at the demonstrated size.

The calculation reuses the pinned Ethereum pool events and archive reads from the FloorRange study.
Actual block times determine the modeled Dutch price. WETH is currency1, so a declining raw pool
tick denotes rising WETH in USDC. A filled right would latch even on a swap reversed later in the
same block. The scheduled holder can act only on a confirmed block. All 14 days are retained.

```sh
python3 research/rangecall-v4/replay.py
python3 research/rangecall-v4/replay.py --json
```

[Protocol fixed before calculation](PROTOCOL.md) · [Daily blocks and amounts](results.json) ·
[Same pool and dates for FloorRange](../v4-term-replay/README.md) ·
[Exchange-price timing comparison](../auction-timing/README.md) ·
[November 21 exercise-mark block](https://etherscan.io/block/26466920) ·
[November 22 exercise-mark block](https://etherscan.io/block/26474101).
