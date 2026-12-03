# How much did the buyer still have to spend that evening?

On the selected November 15 exercise day, a buyer with a **10-USDC morning limit** spent **20.166329 USDC less including gas** by buying RangeCall to secure 0.75 WETH. With a **500-USDC morning limit**, buying ordinary spot in two stages cost **9.035346 USDC less**. A buyer able to pay for the whole order in the morning saved **56.624663 USDC** over the right. All routes started from the same economic budget of 2,000 USDC and finished with exactly 0.75 WETH. The buyer's willingness or ability to release cash early is therefore material to this example. [Predeclared comparison](PROTOCOL.md) · [Morning receipts](../morning-receipts.json.gz) · [Evening receipts](receipts.json.gz)

| Morning decision | USDC paid in morning | WETH needed from evening spot | Evening USDC paid, net | USDC left in wallet | Total cost including dated gas (USDC) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Buy the 20-bp right | 3.760085 | 0.066365203809953541 | 1,352.272708 | 643.967207 | 1,356.550403 |
| Wait | 0 | 0.750000000000000000 | 1,377.076157 | 622.923843 | 1,377.133922 |
| Buy spot with the displayed premium | 3.763095 | 0.747828298036369282 | 1,373.088664 | 623.148241 | 1,377.088639 |
| Buy 10 USDC of spot | 10 | 0.744228949281221208 | 1,366.479847 | 623.520153 | 1,376.716731 |
| Buy 500 USDC of spot | 500 | 0.461459485988568457 | 847.266452 | 652.733548 | 1,347.515056 |
| Buy the entire order | 1,299.732556 | 0 | 0 | 700.267444 | 1,299.925739 |

The 20-bp lot cost 3.760085 USDC in the morning's signed next-block bid. At close it delivered 0.683634796190046459 WETH for a gross strike of 1,234.839488 USDC and credited 4.408968 USDC cash. Its signed top-up bought the remaining WETH for 121.842188 USDC on v3 at 100 pips. Claiming cash alone and buying all 0.75 WETH at close would instead have cost 1,372.667189 USDC net at that time. The timed holder route reuses the original signed 20-bp exercise and matches the morning bid's actual premium and buyer balances. [Signed holder close](../../../v3/original.json)

For each positive spot leg the public quotes cover the canonical 500-pip v4 pool and the four direct v3 fee tiers. Evening v3 at 500 pips won for waiting, spending the morning ask and spending 10 USDC. At 500 USDC spent early the smaller evening purchase went to v3 at 100 pips. Every selected evening swap executed for exactly the quoted input under that cap. The early full purchase required no evening trade. The right's residual also selected v3 at 100 pips across these five canonical markets. [All prices and block hashes](market.json)

The signed 10 and 500 USDC decisions bracket the change after gas. Four additional **unsigned** price samples narrow the token-cost comparison. A 300-USDC morning budget implied a total of 1,359.192701 USDC, **3.159908 more** than the right's token cost. At 400 USDC it was 1,353.227635, **2.805158 less**. These are sampled budgets. They do not identify the first crossing and carry no measured gas for those two sizes.

### What the receipts establish

Each stage uses its own historical market and gas mark. The 01:59:11 UTC bid observation had a 0.591831705-gwei median inclusion rate and a 1,736.263153 USDC/WETH ordinary v4 mark. At 23:59:11 UTC these were 0.175223017 gwei and 1,834.265489 USDC/WETH. A separate owner paid gas in native ETH, leaving the displayed Safe token balances intact. Gas for the new evening trades was paid at the stated evening rate. The earlier morning and holder receipts supply measured gas units repriced at the relevant observation. [Historical fee receipts](../../../fees/README.md) · [Morning Ethereum block](https://etherscan.io/block/26417262) · [Evening Ethereum block](https://etherscan.io/block/26423850)

| Decision | Morning gas | Evening gas | Combined gas in USDC |
| --- | ---: | ---: | ---: |
| Right | 324,121 | 574,199 | 0.517610 |
| Wait | 0 | 179,725 | 0.057765 |
| Morning ask | 179,654 | 162,637 | 0.236880 |
| 10 USDC | 179,654 | 162,649 | 0.236884 |
| 500 USDC | 188,353 | 171,302 | 0.248604 |
| Full immediately | 187,999 | 0 | 0.193183 |

This is a two-snapshot, price-taking comparison on private chain 31337. The original morning pool states price the early purchases. Each evening sibling reconstructs the exact remaining USDC, WETH, ordinary routing allowances and Safe nonce with a disposable holder. A separate v2 market supplied setup USDC, and newly funded private ETH was wrapped for the WETH. All five measured evening markets retained their historical pre-swap states. Morning hypothetical market impact is not carried into those historical states. Preparing and funding the Safe is excluded for both strategies. The signed option uses the existing reconstructed auction clock. These budget choices are research inputs on one selected exercise date.

### Reproduce

From the repository root, run the three offline checks with Python 3 and Foundry. The last one verifies the Safe and outer transaction signatures, recipients, price ceilings, balances, routed token transfers, remaining allowances and charged gas for all four evening trades. Reconstruct the historical quotes or mine new local receipts with the final three commands. `UHI_ARCHIVE_RPC` can select an Ethereum archive endpoint. Re-mining uses fresh private accounts, so signature bytes and small gas differences can vary.

```sh
p=research/rangecall-fork/entry-budget/venues/close
python3 "$p/../rehearse.py" --verify "$p/../morning-receipts.json.gz"
python3 "$p/../../../v3/replay.py" --verify "$p/../../../v3/original.json"
python3 "$p/execute.py" --verify "$p/receipts.json.gz"
python3 "$p/market.py" /tmp/nov15-staged-market.json
cmp /tmp/nov15-staged-market.json "$p/market.json"
python3 "$p/execute.py" --out /tmp/nov15-staged-evening.json.gz
```
