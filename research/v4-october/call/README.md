# Did buying the right help a buyer obtain 0.75 WETH?

On October 8–November 4 the original 20 bp RangeCall cost the buyer **6.196587 USDC less per scheduled day** than buying 0.75 WETH at the close. All five winning days were cash settlements. The buyer lost on 21 dates and was unchanged on two dates whose ranges had already been entered before the bid. Only October 13 delivered any physical WETH. On that day the right supplied the full 0.75 WETH, but buying ordinary spot at the close cost **3.466484 USDC less** once the morning premium was included. The one-WETH writer lost **6.219274 USDC per scheduled day** against a same-liquidity ordinary LP exiting at the same mark, before incremental charges. [Daily costs, transfers and worst dates](results.json) · [Registered comparison](../PROTOCOL.md)

| USDC per scheduled day, before gas | Oct 8–21 | Oct 22–Nov 4 | All 28 |
| --- | ---: | ---: | ---: |
| Buy all 0.75 WETH at the bid | 1,848.455262 | 1,734.992086 | 1,791.723674 |
| Buy all 0.75 WETH at the close | 1,840.498150 | 1,738.659557 | 1,789.578853 |
| Spend the premium budget on early spot, buy the rest late | 1,840.527988 | 1,738.644926 | 1,789.586457 |
| Buy the original right, finish procurement at the close | 1,836.001509 | 1,730.763024 | 1,783.382267 |
| Right-holder gain relative to waiting | +4.496640 | +7.896533 | +6.196587 |
| Writer gain relative to ordinary LP | −4.542015 | −7.896533 | −6.219274 |
| Physical / cash cap / lapse / skipped dates | 1 / 2 / 10 / 1 | 0 / 3 / 10 / 1 | 1 / 5 / 20 / 2 |

On October 13 the premium was 5.193591 USDC. At close, the holder could pay 1,871.189264 to take its target quantity and receive 0.039660 in cash, spending **1,876.343195 USDC** over the day. The best ordinary direct buy cost 1,872.876711 USDC at close, or 1,845.955842 USDC at the bid. Historical quotes are finite and include pool fees, whereas the writer's base is marked at the common pool price. This explains the small gap between the average buyer gain and the opposite writer result. All 26 eligible offers passed the original 10 USDC ceiling. The two skipped dates, October 20 and 24, show zero premium and the full late spot purchase. None of these holders, writers or ordinary orders is an observed participant. [Signed October 13 holder and writer balances](physical/README.md) · [Official Quoter return amounts](quotes.json.gz) · [Source-pool events and independent verification](../README.md)

## What happened on expensive procurement days?

A budget overrun is the amount spent above that day's executable early purchase cost, in basis points of that cost. Each strategy is ranked by its own overrun, including the skipped dates. The table shows mean / mean of the three worst dates per half, or six worst dates pooled. The fully funded early buyer sets the benchmark at entry and has zero overrun.

| Strategy, basis points | Oct 8–21 | Oct 22–Nov 4 | All 28 |
| --- | ---: | ---: | ---: |
| Buy all early | 0 / 0 | 0 / 0 | 0 / 0 |
| Wait | −40.30 / +160.72 | +24.93 / +359.55 | −7.68 / +260.13 |
| Premium-sized early spot | −40.14 / +160.46 | +24.83 / +358.52 | −7.65 / +259.49 |
| Buy the right | −62.86 / +176.44 | −22.38 / +217.82 | −42.62 / +202.87 |

The right increased the first half's worst-three overrun by 15.72 bp versus waiting. In the second half it reduced it by 141.73 bp. The November 15 pilot is separate. It was the sole physical exercise of that subsequent fortnight and its existing holder saved 22.030079 USDC in the matched twin by using inventory. A buyer who knew and fully funded that pilot order at the auction could buy early for 50.829415 USDC less over the day. Keep the signed transaction as evidence of execution and quote these separate intervals when discussing demand. [November 15 signed decisions](../../rangecall-fork/SAFE-ENTRY.md) · [November 5–December 2 excluding the pilot](../../rangecall-procurement-risk/README.md)

## Reproduce

The 540 quotes span the ordinary Ethereum v4/500 pool and all four USDC/WETH v3 fee tiers. All 540 returned a positive finite value. Archive queries bind the canonical block, timestamp, v4 slot0 and manager, and each v3 pool and factory. Exact-input early spot spends the accepted premium and exact-output spot fills exactly the remainder. A zero remainder needs no swap. The historical pool state at each decision is held fixed. Future market impact from a hypothetical morning trade and gas are outside the quote comparison.

```sh
p=research/v4-october/call
python3 "$p/replay.py" | cmp "$p/results.json" -
python3 "$p/replay.py" --refresh /tmp/uhi-oct-quotes.json.gz --cache /tmp/uhi-oct-call-quotes > /tmp/uhi-oct-call-results.json
cmp /tmp/uhi-oct-quotes.json.gz "$p/quotes.json.gz"
cmp /tmp/uhi-oct-call-results.json "$p/results.json"
```
