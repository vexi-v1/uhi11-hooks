# Would a buyer with 25 USDC available in the morning pay a willing LP on other dates?

**The buyer and LP preferred the same offer on zero of 53 eligible dates before gas**, under either of two preselected morning strategies. The study excluded the November 15 demo. At the original 20-bp reserve, on seven dates the buyer beat both ordinary alternatives. On the other 46 the writer earned more than the matched plain LP. The 55 scheduled dates also contained two void auctions. Every compared purchase fit both the 25-USDC morning wallet and its eventual 2,000-USDC lifetime funding. [Predeclared rules](PROTOCOL.md) · [Daily costs, writer proceeds and selections](results.json.gz)

The buyer needs exactly 0.75 WETH at close. It can wait, purchase WETH with all 25 USDC early, bid for the right and retain the unused cash, or bid and purchase WETH with the change left after reserving the displayed ask. A cheaper auction fill stays in the wallet. At close a holder compares two executable amounts: take cash and buy the entire remaining requirement, or take the WETH it needs from available inventory and buy any shortfall. Six funded rights hit the cap, 44 lapsed and three delivered inventory. Each ordinary LP supplied equal liquidity over the same ticks and price path as its writer and withdrew at the same mark, including the actual triggering swap on cap dates. Common range fees cancel in that comparison.

### Fixed entry choices across the four periods

Each cell shows **mean buyer saving against early spot with 25 USDC / mean writer gain over the ordinary LP**, in USDC per scheduled date before gas. Positive numbers favor the right. The table preserves each morning choice across the window, including its ordinary fallback if an auction was void.

| UTC period | Eligible / scheduled | Bid and keep cash | Bid and invest the displayed-ask change |
| --- | ---: | ---: | ---: |
| Oct 8–21 | 13 / 14 | +4.595206 / −4.542015 | +4.525270 / −4.540235 |
| Oct 22–Nov 4 | 13 / 14 | +7.831492 / −7.896533 | +7.881978 / −7.896533 |
| Nov 5–18, excluding Nov 15 | 13 / 13 | +0.197085 / +0.399090 | −0.289995 / +0.399090 |
| Nov 19–Dec 2 | 14 / 14 | −1.494165 / +1.643659 | −1.559878 / +1.646989 |
| All scheduled dates | 53 / 55 | +2.829411 / −2.653460 | +2.692604 / −2.652159 |

In the November 5–18 row, both the holder that retained cash and its writer beat their respective early-spot and LP controls **on average**. The buyer nevertheless paid **0.399090 USDC more than waiting** on average in that period. Neither fixed holder strategy beat both fixed ordinary procurement strategies while also rewarding the writer in any of the four periods. Across all 53 funded rights, the bid-and-invest buyer saved **2.614179 USDC** versus waiting and **2.794212 USDC** versus early spot. Writers gave up **2.752241 USDC** per right. The stricter same-date count compares the buyer with both ordinary routes on each date. Selecting the cheaper ordinary route after seeing the close is a diagnostic hurdle. Genuine auction bids or fee preferences were not observed. [All window means and separate ordinary comparisons](results.json.gz)

### The three physical dates

The table shows the fixed bid-and-invest policy. Buyer savings are relative to the cheaper ordinary choice on that date. Dollar gains are before gas.

| Date | Buyer gain (USDC) | Writer gain (USDC) |
| --- | ---: | ---: |
| Oct 13 | −3.561504 | +2.856154 |
| Nov 21 | +21.217891 | −20.886432 |
| Nov 22 | −0.282452 | +0.793304 |

The closest same-date result over the 53 eligible offers was November 22. A 0.282452-USDC deficit on one side could be sensitive to who pays each transaction's gas. A real transfer or gas advantage would have to reach that buyer. The positive writer figure measures marked assets at matched withdrawal. It does not include a payment to the buyer. Averaging only the three deliveries gives a 5.791312-USDC buyer saving versus ordinary early spot and a 5.745658-USDC writer loss; conditioning on those dates would select on information unavailable to a morning bidder. [Earlier physical versus cash study](../physical-entitlement/README.md)

### Evidence and funding

The exact-size screen needed 273 orders at 110 canonical historical observations. It reused 56 previously priced sizes and added 217 missing sizes. All 1,085 new direct-v4/500 and direct-v3/100, 500, 3000 and 10000 quotes returned positive quantities. The capture pins calls by block hash and checks chain, pool, factory, timestamp and v4 price. All 55 waiting and bid-only branch costs reconcile to the previous finite study. The cheapest total token cost over all routes was 1,214.751723 USDC and the most expensive was 1,906.744743 USDC. ETH gas is separate from the staged USDC balance. These are two-clock price-taking observations. The earlier hypothetical trade does not change the historical evening pool. The offer, funding and buyer demand are modeled. [New archive quotes](quotes.json.gz) · [Inputs, auction arithmetic and matched exit marks](terms.py)

### One signed counterexample

The registered selection found no jointly positive date and chose the first fundable physical case, October 13. The same disposable Safe and signer were reconstructed on the two private snapshots. In the morning, one signature bought the right and spent **19.802251 USDC** on 0.008045827118530580 WETH. The displayed premium was 5.197749 USDC. The next local block charged 5.193591 USDC, leaving **0.004158 USDC** in the Safe. At the close, the buyer received its 1,975-USDC release and signed a single direct exercise. It took the remaining **0.741954172881469420 WETH**, finishing with exactly 0.75 WETH and 123.928241 USDC. The holder's closing transaction hash was `0x2a9cfef95c5798d50a4f710439288bfa71142e87fa810947ac055b0c49a71bab` on private chain 31337.

| Selected October 13 route | Token cost (USDC) | Dated gas cost (USDC) | Total (USDC) |
| --- | ---: | ---: | ---: |
| Bid and buy spot with displayed-ask change | 1,876.071759 | 0.263842 | 1,876.335601 |
| Early ordinary purchase with 25 USDC | 1,872.510255 | 0.091216 | 1,872.601471 |
| Wait until the close | 1,872.876711 | 0.042915 | 1,872.919626 |

The writer redeemed 0.232424295194085904 WETH and 1,920.264813 USDC. Its matched ordinary LP redeemed 0.974378468075555324 WETH and 63.995305 USDC. At the common close mark the writer gained **2.856154 USDC** in tokens and saved **0.004084 USDC** in incremental dated gas. A standalone curator spent another 0.036841 USDC. The holder paid **3.734131 USDC more** than the cheaper ordinary buyer after gas. Previously signed October 13 waiting and matched ordinary withdrawals were reused. The holder's new order and the ordinary 25-USDC route used the two dated canonical spot observations and the original auction clock. These are signed local fills; no real holder traded. [Signed wallet, writer and fee evidence](signed.json.gz) · [Original waiting and ordinary LP receipts](../../v4-october/call/physical/receipts.json.gz)

### Reproduce

From the repository root, run the screen with Python 3 and Foundry installed. The second pair of commands repeats the archive capture into new paths; completed blocks are cached. The archive service can be set with `UHI_ARCHIVE_RPC`.

```sh
p=research/rangecall-reserve/wallet-holdout
python3 "$p/screen.py" > /tmp/wallet-holdout.json
python3 "$p/signed.py" --verify "$p/signed.json.gz"
python3 -c 'import gzip,json,sys; assert json.load(open(sys.argv[1])) == json.load(gzip.open(sys.argv[2]))' /tmp/wallet-holdout.json "$p/results.json.gz"
python3 "$p/capture.py" /tmp/wallet-quotes.json.gz --cache /tmp/wallet-quote-cache
python3 "$p/screen.py" --quotes /tmp/wallet-quotes.json.gz > /tmp/wallet-recaptured.json
# Re-mine the selected case on a private fork after the usual submodule setup and forge build.
python3 "$p/signed.py" --mine /tmp/wallet-holdout-signed.json.gz
```
