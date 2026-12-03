# How often must the writer find a buyer?

The follow-up prices opening, auction recovery and each sold exit at its historical block. Its November non-calibration threshold is **5.08%**, or **19.58%** including the pilot, under an equal fill probability. October did not break even even if every eligible offer sold. The 21.77% estimate below isolates the earlier pilot-fee assumption. [Dated costs and measured exits](dated/README.md)

A writer listing the original one-WETH RangeCall each day needed a buyer on **21.77% of November's 27 non-calibration offers** to cover the measured listing and unfilled-exit costs at pilot gas prices, assuming equally likely eligible fills and zero incremental sold-exit cost. The early half needed 50.94%, the late half 14.21%. In the preceding October cohort, equal-probability participation lost money at every fill rate. The auctions were modeled. Neither cohort observed a paying bidder or estimates how often one would arrive. [Prespecified experiment](PROTOCOL.md) · [October daily transfers](../../v4-october/call/results.json) · [November terms and pilot](../../rangecall-reserve/README.md)

## What an unfilled listing costs

The curator used 147,834 gas to open the pilot series. The covered writer spent 31,117 more gas than the ordinary LP to deposit identical capital. These costs apply to every listed offer. At auction end the Safe spent 247,391 gas to close and redeem in one transaction, compared with 167,653 to withdraw the same ordinary liquidity. The unfilled route added **79,738 gas** over ordinary withdrawal. Closing and redeeming separately added 163,477 gas. All three withdrawals paid the same wallet amounts. Amounts below include curator and writer together and measure incremental USDC expenditure versus ordinary liquidity. [Ethereum opening fees](../fees/observations.json) · [Auction-end receipts](auction-end-fees.json.gz)

| Pilot fee assumption | Create series | Deposit difference | Total if unfilled, one batch | Total if unfilled, two transactions |
|---|---:|---:|---:|---:|
| Historical gas-weighted median | 0.134556 | 0.028322 | 0.245261 | 0.331777 |
| Flat 1 gwei | 0.261671 | 0.055078 | 0.454633 | 0.599434 |

The two WETH approvals consumed 94,337 and 77,237 gas. They used nonces 0 and 1 on the same Safe. The first transaction paid for initializing the Safe nonce, giving the two sequential approvals a 17,100-gas difference. The comparison excludes both approval transactions and Safe creation. [Signed Safe paths](receipts.json.gz)

The opening block was 26,416,669 with 114 receipts, a 0.514215617 gwei median all-in rate and a contemporaneous pool mark of 1,770.035495 USDC/WETH. Block 26,417,267 was the first block after the auction deadline at 02:00:11 UTC. Its parent was at 01:59:59. Its 301 receipts gave 0.597484718 gwei and the mark was 1,729.202322 USDC/WETH. Each median includes the base fee plus the gas-weighted median priority fee and reconciles to Ethereum fee history. Both scenarios convert gas at the block of the corresponding action. These are pilot fee sensitivities applied to each day. A writer who receives a subsidy for opening can exclude that leg with the calculator. [Opening block](https://etherscan.io/block/26416669) · [Auction-end block](https://etherscan.io/block/26417267)

## Break-even and selective fills

Gross is the covered writer's marked option transfer relative to an identical ordinary LP exiting at the same time. An unfilled offer earns zero premium. Each date starts with the original one WETH. The table uses the batched recovery and an assumed zero incremental exit cost on sold offers. The break-even columns assume that every eligible day independently has the same probability of filling. The final column instead fixes the fill count and shows the least to most profitable selection of that many dates, valued at historical median gas. All dollar figures are **USDC per listed offer**, including dates with no sale.

| Dates | Eligible / listed | Gross if every eligible offer fills | Break-even at median | Break-even at 1 gwei | Net if all eligible fill, median | Net at fixed fill count, median |
|---|---:|---:|---:|---:|---:|---:|
| Oct 8–21 | 13/14 | −4.542 | No rate | No rate | −4.711 | 7 fills, −7.000 to +2.418 |
| Oct 22–Nov 4 | 13/14 | −7.897 | No rate | No rate | −8.065 | 7 fills, −10.258 to +2.298 |
| Oct 8–Nov 4 | 26/28 | −6.219 | No rate | No rate | −6.388 | 13 fills, −8.833 to +2.199 |
| Nov 5–18 excluding pilot | 13/13 | +0.399 | 50.94% | 84.67% | +0.236 | 7 fills, −1.990 to +2.322 |
| Nov 19–Dec 2 | 14/14 | +1.644 | 14.21% | 25.52% | +1.481 | 7 fills, −0.384 to +1.620 |
| Nov 5–Dec 2 excluding pilot | 27/27 | +1.044 | 21.77% | 38.45% | +0.882 | 14 fills, −1.254 to +2.032 |
| Nov 15 calibration only | 1/1 | −19.777 | No rate | No rate | −19.940 | 1 fill, −19.940 |

Which offers a buyer accepts matters. In October at median gas the best sets with **2–22 fills among 28 listings** could pay for the program. Its worst set lost money at every fill count. In November's 27 non-fit offers, two favorable fills could cover the program, but it took **23 fills** to cover costs for every selection of that size. Buyers choosing only certain dates could therefore invalidate the equal-probability threshold. These bounds sort realized payoffs retrospectively. They assign no foresight to the writer or buyer. The calculator gives the ranked dates and both limits for every integer fill count.

The two October offers that entered their range before the scheduled bid (October 20 and 24) can close earlier and may hold a different mix of tokens. Each still incurs opening and deposit overhead. Assigning the pilot unfilled-exit cost to both is a proxy. Setting their incremental recovery cost to zero increases the October median-gas pooled result by 0.005885 USDC per listing and still leaves every equal fill rate below break-even. Actual filled exits can require different transactions for lapse, cap or exercise. They can also save gas compared with ordinary withdrawal. With an additional 0.25 USDC of net cost on each sold exit, the early November half loses even at full participation. The model accepts a distinct signed cost for each outcome. Liquidity restrictions, approval changes, gas priorities, altered order routing and slippage differences beyond the matched LP marks remain outside this estimate.

## Reproduce

For each possible filled date the calculator adds the daily covered-minus-ordinary transfer, subtracts the chosen sold-exit cost and credits the avoided unfilled recovery overhead. The starting value charges every listing its opening and deposit overhead and every unfilled listing its relative recovery cost. Sorting those daily increments gives sharp lower and upper limits at fixed fill count. Weighting them by a common fill probability gives the expected result. The numerator always covers all listed dates.

The first command verifies the fee observations and reads the gas used by the signed local pilot paths. The default input is the signed Safe example shipped beside the calculator. To refetch the historical observations, set an archive-capable Ethereum endpoint in `UHI_ARCHIVE_RPC`; the default endpoint is the public Tenderly gateway. The opening observation must match the previously archived transaction receipts exactly.

```sh
python3 research/rangecall-fork/unsold/economics.py --signed research/rangecall-fork/unsold/receipts.json.gz > /tmp/unsold-economics.json
jq '.scenarios.p50.batch.groups.novAllExFit' /tmp/unsold-economics.json
python3 research/rangecall-fork/unsold/economics.py --signed research/rangecall-fork/unsold/receipts.json.gz --sold-exit lapse=0.25 --sold-exit latch=0.25 --sold-exit exercise=0.25
python3 research/rangecall-fork/unsold/economics.py --fetch-rates /tmp/auction-end-fees.json.gz
```
