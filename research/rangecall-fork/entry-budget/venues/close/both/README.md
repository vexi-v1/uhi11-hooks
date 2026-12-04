# Can a buyer with 25 USDC available this morning pay a willing LP?

**Neither sampled auction price paid both parties on November 15.** A Safe with exactly 25 USDC could buy either right. At the original 20-bp reserve, its cheapest strategy saved **20.357333 USDC** against ordinary spot, while the writer earned **19.755837 USDC less** than the matched ordinary LP. At the previously fitted 134-bp reserve, the writer gained **0.968611 USDC**, but its buyer paid **1.457477 USDC more** than ordinary spot. All amounts include each party's own gas at the historical marks. Seven budget/auction pairs could enter. None of their 28 sampled paths beat both ordinary alternatives, even before charging the curator. [Frozen comparison](PROTOCOL.md) · [Five-venue quotes](quotes.json) · [Recompute every route](compare.py)

For the 25-USDC case, we also bounded every affordable auction price and every intermediate delivery quantity at these same markets. Even a freely negotiated premium cannot make both parties whole in tokens on this date. [Full premium and delivery bounds](frontier/README.md)

### How the 25-USDC buyer spent the money

The Safe initially held zero WETH and 25 USDC. Its 1,975 USDC of later funding became available at the close. The 20-bp auction showed 3.763095 USDC and charged 3.760085 in the signed next-block bid. The 134-bp auction showed 24.490253 and charged 24.484533. Each purchase minted one right. Spending the remainder at 20 bps bought 0.012257650952870534 WETH, leaving zero USDC until the evening. Spending the 0.515467-USDC remainder at 134 bps bought only 0.000297478598364784 WETH. It saved 0.030690 USDC in gross token costs, and the extra morning transaction reversed that gain after gas. [Signed morning bids, spot trades and caps](morning.json.gz)

| 25-USDC morning decision | Evening WETH from the right | Evening WETH from spot | Final USDC in Safe | Total token cost | Total including dated gas (USDC) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Spend 25 on ordinary spot | 0 | 0.735572391604705666 | 624.414581 | 1,375.585419 | 1,375.817383 |
| 20 bp, keep cash after bidding | 0.683634796190046459 | 0.066365203809953541 | 643.967207 | 1,356.032793 | 1,356.550394 |
| 20 bp, spend remaining 21.239915 | 0.683634796190046459 | 0.054107552857083007 | 645.231747 | 1,354.768253 | **1,355.460050** |
| 134 bp, keep cash after bidding | 0.683634796190046459 | 0.066365203809953541 | 623.242759 | 1,376.757241 | **1,377.274860** |
| 134 bp, spend remaining 0.515467 | 0.683634796190046459 | 0.066067725211588757 | 623.273449 | 1,376.726551 | 1,377.418350 |

Every row ends at exactly 0.75 WETH. The successful 20-bp spend route used 324,109 gas to bid, 174,866 gas to buy early WETH and 557,123 gas to exercise and top up. Its closing transaction paid a 1,234.839488-USDC strike, received a 4.408968-USDC cash claim and bought the final WETH for 99.337733 USDC. The ordinary purchase used 174,866 morning and 162,649 evening gas. The 134-bp hold route used 324,123 and 574,223. The owner paid gas in ETH outside the Safe's USDC limit. Each eligible pair also signed a bid capped one micro-USDC below its next-block premium. All seven reverted with the Safe's token balances, right, allowance and nonce restored. [Evening purchases and writer redemptions](evening.json.gz)

The 10-USDC wallet could not afford the 134-bp offer. In a separate failure control it actually signed the 24.490253-USDC ask as a cap with a 2,000-USDC hook allowance, so the price limit permitted the 24.484533-USDC next-block payment. USDC rejected the transfer for insufficient balance. The outer signer paid 278,350 gas. The wallet kept its 10 USDC, zero rights, allowance and Safe nonce; the funding inventory stayed in place. [Actual underfunded receipt and token failure](underfunded.json.gz)

### Where the two sides disagree

| Morning limit (USDC) | Reserve | Buyer's cheapest sampled use of the right | Buyer saving vs ordinary spot (USDC) | Writer gain vs ordinary LP (USDC) | Writer gain if it pays to open (USDC) |
| ---: | ---: | --- | ---: | ---: | ---: |
| 10 | 20 bp | Spend remainder, physical | +20.358735 | −19.755837 | −19.890393 |
| 10 | 134 bp | Auction exceeded budget | — | — | — |
| 25 | 20 bp | Spend remainder, physical | +20.357333 | −19.755837 | −19.890393 |
| 25 | 134 bp | Keep remainder, physical | −1.457477 | +0.968611 | +0.834055 |
| 100 | 20 bp | Spend remainder, physical | +20.351827 | −19.755837 | −19.890393 |
| 100 | 134 bp | Spend remainder, physical | −1.608062 | +0.968611 | +0.834055 |
| 500 | 20 bp | Spend remainder, partial physical | +13.787497 | −13.614322 | −13.748877 |
| 500 | 134 bp | Spend remainder, partial physical | −7.814264 | +6.775506 | +6.640950 |

The comparator spent its available morning budget on ordinary WETH and bought the shortfall at close. For a holder, the signed alternatives also include taking cash and sourcing the whole shortfall on spot. At 500 USDC the holder needed less than the 0.683634796190046459 WETH in inventory. With 20 bps it took exactly 0.463629268156284993 WETH. The writer received 0.220005528033761466 WETH and 1,412.940711 USDC. With 134 bps the holder took 0.475588474446733764 WETH, and the writer received 0.208046321743312695 WETH and 1,455.266898 USDC. Both buyers met their target without reselling surplus WETH.

The ordinary twin deposited the same liquidity, saw the same prices and fees, and withdrew 0.683634796190046459 WETH plus 576.142859 USDC. At a 25-USDC limit the covered writer redeemed 1,810.333464 USDC at 20 bps or 1,831.057912 USDC at 134 bps. Its net asset comparisons use the common 1,834.265489-USDC closing WETH mark. The curator separately spent 147,834 gas, worth **0.134556 USDC**, to open either lot. A transfer at a fixed early allocation cannot establish a clearing auction price, since a higher premium reduces what the buyer can spend on morning WETH.

### Evidence and reproduction

Contracts and ordinary markets were exercised on private Anvil forks of two authenticated Ethereum blocks. Morning and closing prices came from the canonical v4 pool and four v3 fee tiers. The five markets retained their historical states through funding. Each evening counterpart carried the corresponding morning WETH, lifetime USDC less morning spending, matching Safe nonce and right, with the range pools replayed on the existing private auction clock. Morning and evening buyers, writer entry and writer exit use their respective historical fee observations. All seven eligible morning pairs, four independent ordinary closes, 28 holder closes and 28 writer redemptions have signed receipts. This is one preselected exercise day, two reserve prices and the stated allocations; the comparison does not measure a real LP's willingness to write. [Dated blocks and fee measurements](../../../../fees/README.md) · [Earlier reserve calibration](../../../../v3/README.md)

Python 3 and Foundry suffice to verify the stored receipts offline. Re-mining needs the standard repo build and an Ethereum archive endpoint. The public archive default can be overridden with `UHI_ARCHIVE_RPC`. Each re-run creates disposable signers. Signature byte differences can slightly change gas.

```sh
p=research/rangecall-fork/entry-budget/venues/close/both
python3 "$p/morning.py" "$p/morning.json.gz"
python3 "$p/morning.py" --underfunded "$p/underfunded.json.gz"
python3 "$p/evening.py" --verify "$p/evening.json.gz"
python3 "$p/compare.py"
git submodule update --init --recursive
forge build
python3 "$p/price.py" /tmp/new-hard-budget-prices.json
cmp /tmp/new-hard-budget-prices.json "$p/quotes.json"
python3 "$p/morning.py" --mine /tmp/new-hard-budget-morning.json.gz
python3 "$p/morning.py" --mine --underfunded /tmp/new-underfunded.json.gz
python3 "$p/evening.py" --out /tmp/new-hard-budget-evening.json.gz
```
