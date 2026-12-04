# Would the first large v3 seller make a stronger finalist demo?

**Keep the existing four-minute demo.** The selected seller genuinely added 7.046081896204048869 WETH to a v3 sell range, enough to cover the 0.75 WETH order. A Safe using the finalist's original **10 USDC maximum** could not buy the corresponding whole-lot right. Even a holder who had already paid for it would have spent **22.541291 USDC less** buying ordinary spot at the scheduled close. [Historical v3 deposit](https://etherscan.io/tx/0x52061c68f56cd6bdfb0d1d8264921a35165d48ab719becdc118361038286558e) · [Selection and control rules](PROTOCOL.md)

The writer can also offer part of that deposit. Pledging 1.513622 WETH lowered the ask to **7.141589 USDC** and still delivered the full 0.75 WETH under a signed midpoint stress test. At the historical close the buyer would have preferred ordinary spot. [Partial lots, signed fills and displaced fees](PARTIAL-LOT.md)

## Could this range be offered?

The ordinary v3/500 position received 9,487,318,795,229,879 liquidity units at ticks 198340–199060 on November 6 at 00:02:59 UTC. The pre-Mint tick was 199176, 116 above the near boundary. At the midnight opening reference the v3 and v4 ticks were 199197 and 199202. Both cleared the 100-tick opening gate. At the 01:59:11 bid, those ticks were 199187 and 199190, both beyond the 50-tick bid gate. All 436 v3 swaps from the opening reference through the bid kept the pool above the range (minimum tick 199144). The ordinary v4 pool stayed above it throughout the day (minimum tick 199147). A real v3 deposit after midnight could supply a counterfactual v4 offer before the 01:00 auction. [Market capture](market.json)

The whole lot's strike notional was **15,970.332360 USDC**. The 20 bp reserve alone was **31.940665 USDC**. At auction second 3551, the actual hook quoted **33.244909 USDC**. On a private Ethereum fork a disposable writer deposited the exact size into a new hook using the deployed v4 PoolManager. The hook started at the v3 Mint block's closing mark. A separately funded local LP supplied 10¹⁵ background liquidity units over [198000, 200000], allowing an ordinary swap to align the hook with the actual v3 bid mark. This reproduces the pre-bid state relevant to the untouched range. The 436 historical v3 orders stayed in their original venue.

The disposable Safe owned 2,000 USDC and authorized the original 10 USDC bid maximum. Its signed bid reverted with `PriceAboveMax()` at the historical auction second, retained its entire USDC balance and Safe nonce, and acquired no right. The mined failure consumed 99,275 gas. An agent that reads the quote first can skip this transaction. The curator's opening consumed 147,846 gas and the writer's deposit 212,334 gas before any buyer existed. [Signed refusal and hook quote](bid.json)

## What if the buyer already held the right?

At all three predeclared executable observations the whole range again held 7.046081896204048868 WETH and zero USDC principal. A holder could purchase the full 0.75 WETH at strike for **1,699.916273 USDC**, with zero cash claim. The purchase was economically optional. The following quotes include pool fees and impact, before transaction gas. Each winner is the best directly quoted single pool among v3 tiers 100, 500, 3000, 10000 and canonical v4/500.

| Confirmed state | Ethereum block | Best outside 0.75 WETH purchase, USDC | Extra cost of exercising a right already held, USDC |
| --- | ---: | ---: | ---: |
| First block after the first recorded entry, 09:11:47 | 26,354,831 | 1,678.173364 | +21.742909 |
| Published 23:59 policy, confirmed fill state 23:59:11 | 26,359,249 | 1,677.374982 | +22.541291 |
| Final confirmed block before midnight, 23:59:59 | 26,359,253 | 1,677.403567 | +22.512706 |

At the scheduled close, buying the right and then letting it lapse would leave the buyer **33.244909 USDC behind** a no-bid buyer buying spot. Buying and forcing exercise would leave them **55.786200 USDC behind**, before gas. An independently funded ordinary Safe bought exactly 0.75 WETH for the quoted 1,677.374982 USDC from the canonical v3/100 pool on a private fork of that closing state. Its wallet moved from 2,000 USDC and zero WETH to 322.625018 USDC and 0.75 WETH. The transaction consumed 213,263 gas after a separate 138,526-gas approval. The signed bid and spot purchase are private controls. The historical seller did not offer an option or sign either transaction. [Signed spot purchase](spot.json) · [Closing Ethereum block](https://etherscan.io/block/26359249)

The first observed entry was real but had already reversed before its block closed. In block 26,354,830 the first two v3 swaps ended at ticks 198839 and 198834. A third transaction returned the pool to tick 199182. The block closed at 199185, and the following block closed at 199185. A decision based on a confirmed block could not act on either inside-range print. The entire 24-hour follow-up recorded no far-boundary touch. [First entry transaction](https://etherscan.io/tx/0xa1bffe52319ed314550eb6b96d43370425a218e0a9ff99f5e47eb0e4e8b5c712) · [Same-block reversal](https://etherscan.io/tx/0x2155aec281fb34d143c12fbcc377148c50a215be41d13cd7751a0571b1edb415) · [24-hour trace](../following-day.json)

## The writer's alternative

On either prescribed price path an ordinary v4 LP matched on ticks, liquidity and exit owns the same 7.046081896204048868 WETH principal at the close. With identical transaction flow, common fees cancel. On the original buyer rule there is no sale and no premium. If a different buyer paid 33.244909 USDC and let the right lapse, that premium is the writer's gross improvement against that matched ordinary LP, before setup, settlement or migration.

Remaining in the **actual v3** pool earned the incremental lot **1.984960 USDC and 0.000866255992674615 WETH** in fees from the mint through the scheduled close, approximately **3.922196 USDC** at the closing v3 mark. This uses core fee-growth deltas, rounded down for the incremental liquidity; the owner also had older capital in that core range. A v4 position following the observed canonical v4 path would earn zero range-swap fees because its price never entered. Whether a new hook could attract the historical v3 order flow is unobserved. [Exact source states and fee accounting](market.json)

## Reproduce

From the repository root with Python and Foundry, recover the outer and Safe signatures and check the recorded token movements and quote:

```sh
study=research/rangecall-new-v3-ranges/first-offer
python3 "$study/bid.py" && python3 "$study/spot.py"
```

To rebuild the market measurements and sign new private controls, use a checkout of commit `c5a04ce`: `bid.py --mine` deploys the hook as it was before the escrowed floor (nine constructor arguments), and the deploy reverts on later commits. Use an Ethereum archive serving the pinned November state. The default is the public Tenderly Ethereum gateway, overridable via `UHI_ARCHIVE_RPC`. Use new output paths. The archival quoter results are contract reads. Each signing process checks its separately created local Anvil chain ID, fork block and disposable signers. Calldata and gas may vary with the fresh addresses.

```sh
git submodule update --init --recursive
FOUNDRY_PROFILE=default forge build
study=research/rangecall-new-v3-ranges/first-offer
python3 "$study/compare.py" --cache /tmp/uhi-first-offer-reads > /tmp/uhi-first-market.json
cmp "$study/market.json" /tmp/uhi-first-market.json
python3 "$study/bid.py" --market /tmp/uhi-first-market.json --mine /tmp/uhi-first-bid.json
python3 "$study/spot.py" --market /tmp/uhi-first-market.json --mine /tmp/uhi-first-spot.json
```
