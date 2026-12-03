# Can a larger RangeCall lot pay both sides?

**A 10 WETH lot can pay both parties against a buyer who waits until close. A buyer allowed to spend the same premium on spot at entry still does better with ordinary spot.** At the previously tested 134 bp reserve, the matched writer earned 9.302001 USDC after the entire series-opening bill. The buyer saved 2.706466 USDC against waiting and spent 11.591779 USDC more than the premium-budget spot strategy. All three buyers obtained exactly 7.5 WETH. These are private Ethereum-fork executions on the previously selected November 15, 2026 exercise path. [Study design](PROTOCOL.md) · [134 bp receipts](repriced.json) · [Ordinary spot receipts](budget-fills.json)

## The same price path at two sizes

The experiment scales the matched lot and customer's order by ten. Each pool retains its original background position of 17,561,345,398,909,670 liquidity units, funded with 30.792766455902330524 WETH and 17,060.592684 USDC. The hooked and plain LP each deposited 9.999999999999999852 WETH at ticks 200840–201330. Both pools followed the same three archived marks. Setup obtained 178,929.625456 USDC by selling 100 WETH on v2, leaving the four public v3 pools and public v4 pool at their pinned state. [1 WETH baseline](../v3/README.md) · [Pinned blocks and signed deposits](repriced.json)

| Single-series result at 1 gwei | 1 WETH lot, 0.75 WETH order | 10 WETH lot, 7.5 WETH order |
| --- | ---: | ---: |
| Buyer saving vs waiting, 20 bp | +19.765247 | +209.950920 |
| Buyer saving vs waiting, 134 bp | −0.959205 | +2.706466 |
| Room between buyer's maximum and writer's minimum, including curator, 134 bp | −0.183204 | +12.008467 |
| Same room at archived median fees | +0.726493 | +12.868328 |

The 10 WETH plain LP received 6.836347961900466931 WETH and 5,761.428600 USDC in both exit orderings. The full spot buyer used v3-500 independently of the plain LP's exit. The covered writer received 18,103.334627 USDC at 20 bp or 18,310.579100 at 134 bp, with zero WETH. The comparison marks residual WETH at the common closing pool price of 1,834.265489 USDC/WETH. The writer pays the hook deposit and redemption gas less the ordinary LP's deposit and withdrawal gas, plus all 147,846 gas for opening the series. Historical median fees use each corresponding bid, open, close and exit stage. [Fee method](../fees/PROTOCOL.md) · [20 bp receipts](original.json)

## What the buyer actually signed

The Safe began with 20,000 USDC, zero WETH and finite 20,000 USDC allowances. The original 20 bp and previously calibrated 134 bp auction terms had bid caps of 100 and 250 USDC. Both won at the original 01:59:11 UTC bid second. One closing Safe transaction exercised for 6.836347961900466931 WETH, paid 12,348.394878 USDC strike, collected 44.089692 USDC and bought the remaining 0.663652038099533069 WETH on v3-500 for 1,218.531538 USDC. The lens supplied the enforceable delivery floor and strike ceiling. The top-up transaction capped its input at the quoted debit. Finding a willing buyer at the assumed bid time remains an economic assumption.

| 7.5 WETH outcome | 20 bp | 134 bp |
| --- | ---: | ---: |
| Premium actually paid (USDC) | 37.600841 | 244.845314 |
| Safe USDC after bid | 19,962.399159 | 19,755.154686 |
| Safe USDC after closing transaction | 6,439.562435 | 6,232.317962 |
| Buyer gain vs best direct buy at close, after gas | +209.950920 | +2.706466 |
| Writer gain vs matched LP, after gas and opening | −197.942472 | +9.302001 |
| Buyer gain vs same entry cash spent on spot, after gas | +208.033417 | −11.591779 |
| Buyer gain vs buying all 7.5 WETH at entry, after gas | −556.986672 | −764.231149 |

At 134 bp the ordinary full closing purchase used 217,142 gas and cost 13,771.638152 USDC. The alternative 324,123-gas bid and 574,299-gas cover plus spot transaction together cost 13,767.682038 USDC before gas. The buyer saves 3.508261 USDC and the writer gains 9.360067 at the historical median. The full early buy cost 13,004.753234 USDC plus 188,413 gas on a private fork of the bid block. A signed early buy on the matched local twin cost 13,264.537545 USDC. Local approvals and funding cause a few seconds of fork-time advancement for the independent archived spot executions. [Early filled order](early.json) · [Historical spot quotes](spot.json)

With 244.845314 USDC available at entry, the ordinary buyer acquired 0.141298650692477110 WETH at v3-100. It spent 13,512.164961 USDC at v3-500 for the remaining 7.358701349307522890 WETH. These two trades spent 13,757.010275 USDC and 396,850 gas. Each leg was signed against its historical anchor using a fresh Safe. The closing leg began with zero WETH, which can increase its gas compared with a continuous holder. The venues differ and the early trade does not modify the closing venue. The 20 bp case also underpaid the LP when the buyer beat this strategy. [Per-leg reserves, min-out/max-in and transfers](budget-fills.json)

**The premium interval depends on the alternative.** Against a buyer waiting to close, a funded Safe could pay up to 247.551780 USDC at 1 gwei while the writer needed 235.543313. Both exit orderings passed at 134 bp. At every premium that pays this writer, an ordinary buyer may spend just 235.543313 at entry and keep the rest available. This signed ordinary strategy bought 0.135930633328407831 WETH at entry and the balance at close for a total of 13,757.565798 USDC plus 396,862 gas. The hook at the writer floor costs 13,758.380037 USDC before gas. Even gifting it the best tested tail split's 0.105735 USDC improvement at zero extra gas, the buyer loses about 1.63 USDC after gas. This bound uses the measured direct settlement's gas and payoffs. Only 20 and 134 bp were signed auction reserves. [Floor-budget receipts](floor-fills.json) · [Five-venue quotes at the floor](floor.json)

## Execution costs and market depth

- Both execution legs chose the cheapest quoted direct venue among the four public v3 tiers, the public v4 pool and the local v4 twin. With the matched LP present, that twin charged 13,890.911597 USDC for a full late buy. Withdrawing the LP first raised it to 14,020.317028. For both LP orderings, all 45 distinct pair-and-quarter allocations cost more than the best direct full order. The cheapest split cost 13,771.982757 USDC. For the tail, a 75% v3-100 / 25% active twin split quoted 1,218.425803, or 0.105735 less than v3-500 before incremental gas. The screen covers these direct venues and splits at 25%, 50% and 75%. Finer allocations, multihop routes and outside liquidity remain unmeasured.
- At 1 gwei, deploying the hook and lens cost 11.617662 USDC, or 5,428,545 and 905,141 gas at 134 bp. Their deployed runtime sizes were 24,495 and 3,941 bytes. The funded Safe's first hook-inclusive approval used 165,698 gas against 138,526 for ordinary spot. If the first round alone pays both deployments and the extra approval, its joint surplus against waiting falls to 0.340964 USDC before market-seeding expenses. Assign both deployments to the writer and its 9.302001 USDC margin turns into a 2.315661 USDC loss. New Safe creation used 236,464 owner gas, and its sponsor paid 62,260 gas to fund it. The full and staged spot alternatives also require a wallet and funds. All ordinary and hook execution/setup amounts are recorded in the sample.
- An external actor moved each local pool to the two archived marks. At the bid mark it sold 4.042062118408619793 WETH and received 7,082.466744 USDC per pool. At the closing mark it paid 26,139.874728 USDC and acquired 14.577050831639269631 WETH per pool. The original one-WETH experiment's closing move cost 20,954.588987 USDC. Those trades use outside capital and inventory, and their trading fees generate part of the marked LP return. Their signed gross flows are separate from buyer costs. Signed price-limit orders forced the reference marks in both local pools. A market with organic flow could follow a different path.

## Reproduce

With Python 3 and Foundry on PATH, verify both reserves, the early purchase, and the six ordinary entry/balance fills locally. This command recovers the Safe and outer transaction signatures, checks the pool events, validates the buyer's limits, reconciles token transfers and prints the buyer and writer comparisons.

```sh
python3 research/rangecall-fork/scale/verify.py
```

In a recursive checkout with archive access, sign a new 134 bp auction and compare both LP withdrawal orders. Supply an unused destination. Change the reserve to 20 to replay the original terms. The runner sends all transactions through a private chain-31337 IPC socket. A fresh mnemonic changes transaction hashes and can change calldata gas by a few units.

```sh
forge build --quiet && python3 research/rangecall-fork/scale/verify.py --mine 134 --output /tmp/rangecall-10weth-134.json
```

To refresh the outside controls independently, run the following commands with unused output paths. The close and bid anchor heights stay fixed.

```sh
python3 research/rangecall-fork/scale/spot.py --refresh /tmp/rangecall-scale-quotes.json
python3 research/rangecall-fork/scale/budget.py --refresh /tmp/rangecall-scale-budget-quotes.json
python3 research/rangecall-fork/scale/budget.py --floor --refresh /tmp/rangecall-scale-floor-quotes.json
python3 research/rangecall-fork/scale/early.py --mine /tmp/rangecall-scale-early.json
python3 research/rangecall-fork/scale/early.py --budget --mine /tmp/rangecall-scale-budget-fills.json
python3 research/rangecall-fork/scale/early.py --floor --mine /tmp/rangecall-scale-floor-fills.json
```
