# How much downside did the RangeCall premium actually cover?

On the six worst ordinary LP days, writing the original 20 bp RangeCall improved the LP's return by **21.31 bp** on average. The LP still lost **5.67–5.68%** of its starting capital on those days. Selling a little WETH for the same upfront USDC and retaining a smaller ordinary position improved the return by **1.25 bp**. The same six dates are the worst six for all three strategies under every admissible fee estimate.

The price paid for this buffer shows up on the ordinary LP's six best days, when the writer gave up **48.78 bp** on average. Across the 27 dates the writer beat the matched ordinary position 25 times, averaging **+5.70 bp** or **+1.044422 USDC** per one-WETH offer, assuming a buyer accepted every bid-block ask. The writer's edge over selling WETH for cash averaged **0.995–0.996 USDC** before incremental execution costs. The whole-period sample includes one cap, two exercises and 24 lapses. These daily returns measure same-day marked losses and gains. Each date starts again with one WETH, so the figures cannot be interpreted as a compounded investor drawdown series. See the [prespecified selection](PROTOCOL.md) and the earlier [buyer and writer transfer comparison](../README.md).

## Same-exit returns

Each return below is in basis points of one WETH valued at the original 01:59 bid-block ordinary v4 pool mark. Policies use the same original ticks. Each LP exits at the same cap swap, exercised close or pre-expiry block. All ranges bound fees on unchanged historical flow. The paired columns cancel common fees where possible, which gives a tighter result than subtracting independent NAV bounds.

| Dates | Group | Ordinary LP | Write RangeCall | Sell WETH for cash + smaller LP | Writer minus ordinary | Cash buffer minus ordinary |
|---|---|---:|---:|---:|---:|
| Early ex Nov 15 (13) | Mean | -191.47 to -190.66 | -189.72 to -188.92 | -191.06 to -190.26 | 1.75 | 0.40 |
| Early ex Nov 15 (13) | Worst 3 | -703.27 | -682.03 | -701.79 | 21.25 | 1.49 |
| Early ex Nov 15 (13) | Best 3 | 197.40 to 200.07 | 134.13 to 136.80 | 196.97 to 199.64 | -63.27 | -0.43 |
| Late (14) | Mean | -35.33 to -30.38 | -25.96 to -21.01 | -35.25 to -30.32 | 9.36 | 0.06 to 0.08 |
| Late (14) | Worst 3 | -345.93 to -341.23 | -324.63 to -319.93 | -345.20 to -340.51 | 21.30 | 0.73 to 0.74 |
| Late (14) | Best 3 | 258.58 to 267.06 | 224.27 to 232.75 | 258.03 to 266.49 | -34.32 | -0.57 to -0.55 |
| Pooled ex Nov 15 (27) | Mean | -110.51 to -107.55 | -104.81 to -101.85 | -110.27 to -107.33 | 5.70 | 0.22 to 0.23 |
| Pooled ex Nov 15 (27) | Worst 6 | -589.14 to -588.61 | -567.82 to -567.29 | -587.89 to -587.36 | 21.31 | 1.25 |
| Pooled ex Nov 15 (27) | Best 6 | 238.52 to 244.09 | 189.74 to 195.31 | 238.01 to 243.57 | -48.78 | -0.52 to -0.51 |
| All incl Nov 15 (28) | Mean | -86.48 to -82.83 | -85.06 to -81.40 | -86.30 to -82.66 | 1.43 | 0.17 to 0.18 |
| All incl Nov 15 (28) | Worst 6 | -589.14 to -588.61 | -567.82 to -567.29 | -587.89 to -587.36 | 21.31 | 1.25 |
| All incl Nov 15 (28) | Best 6 | 318.87 to 328.19 | 247.51 to 256.83 | 318.19 to 327.49 | -71.36 | -0.70 to -0.67 |

Early covers November 5–18, late November 19–December 2. Pooled excludes the November 15 film calibration. The best/worst date memberships coincide across all three matched-exit strategies. The following UTC dates retain their membership even at the opposite extremes of the fee bounds.

| Dates | Worst days in November | Best days in November | Positive writer minus ordinary | Positive cash buffer minus ordinary |
|---|---|---|---:|---:|
| Early | 05, 08, 14 | 12, 16, 17 | 12/13 | 9/13 |
| Late | 20, 24, 27 | 21, 22, 25 | 13/14 | 7/14 |
| Pooled | 05, 08, 10, 13, 14, 20 | 12, 16, 21, 22, 25, 29 | 25/27 | 16/27 |
| All | 05, 08, 10, 13, 14, 20 | 12, 15, 21, 22, 25, 29 | 25/28 | 16/28 |

## November 12 changed sign when the ordinary LP stayed in the pool

At the bid, one WETH was worth **2,047.343842 USDC**. A sale produced **4.364196 USDC**. The ordinary alternative obtained the same cash by selling **0.002130163731154758 WETH** on v3/100. When the cap was first reached at block 26,398,978, the ordinary LP's range principal had converted to **2,148.486724 USDC**. The writer kept **2,100.855145 USDC** after premium and the **51.995775 USDC** claim. Adding either strategy's identical fees leaves the writer **47.631579 USDC behind**, or −232.65 bp. The first cap swap paid USDC fees only. Fees earned on the subsequent same-block reversal belong to an LP that remained active.

By 23:59 the ordinary range was back in WETH, worth **2,017.683002 USDC** before LP fees. The writer who kept the cap cash led the continued ordinary LP by **79.98–83.17 USDC**, or +390.66 to +406.24 bp after the fee bounds. The cash-buffer LP that stayed in its ticks led the continued ordinary LP by just +0.29 to +0.32 bp. The writer had already converted to cash through the closing rule. A discretionary re-entry with those proceeds would be a different trade.

Only this date changes the ordinary holding policy. Keeping ordinary liquidity through the scheduled close on an early cap yields the following writer-minus-ordinary comparisons. The best/worst comparisons use the ordinary LP's own date set at this horizon.

| Dates | Mean, bp | Worst ordinary days, bp | Best ordinary days, bp | Writer ahead |
|---|---:|---:|---:|---:|
| Early | 49.70 to 50.89 | 21.25 | 21.35 | 13/13 |
| Late | 9.36 | 21.30 | -34.32 | 13/14 |
| Pooled | 28.78 to 29.36 | 21.31 | -6.46 | 26/27 |
| All | 23.69 to 24.24 | 21.31 | -28.99 | 26/28 |

For the 27-date hold-to-close policy the writer's own best six averaged **189.74–195.31 bp**, compared with **168.33–172.57 bp** on the ordinary LP's own best six. The ordinary LP's best-six dates replace November 12 with November 30. On those same six ordinary dates, the writer lagged by **6.46 bp**. Worst-date memberships and results are unchanged. Both policies' complete daily NAVs, principal-only returns, paired bounds, and date sets are available through the offline command below.

## What the spot alternative costs

All 28 historical asks fit the original 10 USDC limit and all reached the bid with a WETH-only position that had earned zero fees. Fresh WETH could fund either policy from the bid on the original ticks. Allocating the smaller position at opening and reserving idle WETH through the bid is economically equivalent over this fee-free interval. There are no extra contributed tokens. The calculation rounds up the WETH needed to mint, rounds down the burn and leaves remaining wei with the owner. An owner reducing an already-minted full position may need an additional one-wei principal rounding adjustment and the gas of that modification.

The five official exact-output quotes at each pinned bid priced a fixed **3.439912–5.152210 USDC**. The lowest WETH input across venues ranged from **0.0021073921 to 0.0021670656 WETH**, leaving **99.7833–99.7893%** of the original liquidity. The cheapest quoted venue was v3/100 on 17 dates, v4/500 on 8 and v3/500 on 3. In the eight winning v4 swaps, selling WETH moves the price farther away from those still-single-sided ticks and earns no fees for the writer’s ordinary alternative on its own swap. Relative to the ordinary v4 spot mark the price difference ranged from −0.00333 to +0.00265 USDC before network costs. The seller also gives up the LP fee rights on the removed units, at most **0.01724 USDC** per matched-exit date under the recorded bounds. The tiny spot sale provides similar upfront cash and retains most of the upside, yet still bears nearly all of a subsequent WETH decline. A larger cash allocation would carry a different exposure and produce more upfront cash. A cash-motivated owner can obtain the studied amount on demand from their own assets without finding an option buyer.

### Fee attribution and execution limits

The two prior archive windows contain 15,615 ordinary pool swaps and zero donations. The capture rechecks their digests and the 3,240 core position modifications since pool initialization. For each original range the fee-growth bounds use global growth on wholly in-range segments and the nearest available nested tick intervals on crossing blocks. Cap accounting distinguishes the first crossing swap and the rest of the block. The cap fee ceiling also limits each token to total possible swap input fees up to that event, including step-wise rounding.

Both LPs are counterfactual additions to the ordinary pool. On a step with historical liquidity H and LP fee F, a lot of size q would earn F × q/(H+q) if flow and fees were held fixed. For a daily range the capture sums the lowest observed liquidity of each existing position that fully spans those ticks. This floor on H supplies a conservative dilution factor Hmin/(Hmin+q) for the lower historic growth bound. The undiluted marginal growth caps the upper bound. At the cap, only the lower bound through the preceding block can be unambiguously earned. For different-size positions on the same fee stream the fee gap is bounded by the growth on the removed liquidity, with atomic-unit rounding slack. The analyzer checks that even the maximum possible number of swap steps cannot accumulate a full position-fee atom from Q128 growth truncation. Exact future flow in pools with different liquidity cannot be inferred. Snapshot quotes include venue fees and price impact. Gas, discretionary routing across multiple venues, opportunity cost and the probability of a funded bidder are outside the return figures. None of the quote calls publishes a trade.

## Reproduce

Python 3 reads the compressed historical inputs offline. The archive capture additionally uses Foundry `cast` and a public Ethereum archive supporting EIP-1898 calls. Run from the repository root.

```sh
python3 research/rangecall-reserve/writer-buffer/analyze.py > /tmp/writer-nav.json
python3 research/rangecall-reserve/writer-buffer/capture.py --cache /tmp/uhi11-writer-archive > /tmp/writer-observations.json
python3 research/rangecall-reserve/writer-buffer/analyze.py /tmp/writer-observations.json > /tmp/writer-nav-fresh.json
cmp /tmp/writer-nav.json /tmp/writer-nav-fresh.json
```

The inputs include each quote, block hashes, both growth bounds in token order, original and reduced integer liquidity, original holder settlement and the two cap horizons. Official sources cover the [Uniswap v4 Ethereum deployments](https://developers.uniswap.org/docs/protocols/v4/deployments) and [Uniswap v3 Ethereum deployments](https://developers.uniswap.org/docs/protocols/v3/deployments/v3-ethereum-deployments).
