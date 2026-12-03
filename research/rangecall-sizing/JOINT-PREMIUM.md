# Can the same premium work for both sides?

On the finalist's 100 BASE exercise path, the buyer's maximum premium and the writer's minimum overlap by **0.065–0.073 QUOTE before gas**. The auction actually collected **6.111082 QUOTE**, below the writer's minimum in both transaction orders. At **1 gwei and 3,000 QUOTE per native token**, neither order has a common break-even premium.

| No-bid pair on the same plain pool | Writer minimum, zero gas | Buyer maximum, zero gas | Width, QUOTE | Last gas price with an overlap at 3,000 QUOTE/native | Writer minimum / buyer maximum at 1 gwei |
| --- | ---: | ---: | ---: | ---: | ---: |
| Buyer buys first, ordinary LP withdraws second | 6.879848 | 6.944715 | 0.064867 | 0.036228 gwei | 6.844280 / 5.118600 |
| Ordinary LP withdraws first, buyer buys second | 6.873361 | 6.946646 | 0.073285 | 0.040922 gwei | 6.837793 / 5.120222 |

## One counterparty comparison at a time

Each branch begins with the same pre-bid accounts, allowances, ranges and background liquidity. The buyer holds 250 QUOTE and zero BASE. The enrolled writer and its matched ordinary LP each started with 2,000 BASE and deposited **1,198.016133099329708316 BASE** at ticks +200/+690. The control LP owns its v4 position and can actually withdraw it. The buyer uses the ordinary pool's public swap router. Both routes deliver exactly 100 BASE. These local accounts demonstrate access to the operations; they provide no evidence of an outside buyer or writer agreeing to trade.

The benchmark exercises the bought right and redeems the enrolled writer's actual proceeds. Each alternative instead skips the bid, reproduces both common price moves, and mines both parties' transactions consecutively on **one hookless pool**. When the buyer buys first the ordinary LP still participates in its trade and fees. When the writer exits first the buyer trades against the remaining background liquidity. The last column values the writer's tokens at the same external comparison mark of **1.0404 QUOTE/BASE**, fixed before either decision. The buyer's spot execution leaves that comparison mark fixed.

| Paired outcome | Buyer total QUOTE paid | Writer withdrawal, BASE | Writer withdrawal, QUOTE | Writer difference vs exercising the right at its actual premium, before gas |
| --- | ---: | ---: | ---: | ---: |
| Buy the right, exercise, redeem | 103.277720844 | 615.107539176 | 601.043499090 | 0 |
| Spot first, then withdraw | 104.111353947 | 706.016630085 | 507.230446786 | +0.768765878 QUOTE |
| Withdraw first, then spot | 104.113285133 | 715.107539176 | 497.765778245 | +0.762279156 QUOTE |

With 100 BASE delivered on all routes, the buyer ceiling is the measured spot debit less **97.166638633 QUOTE**, the physical exercise's strike net of its cash claim. The writer floor is the ordinary final wallet value less the exercised writer's final wallet value after removing the actual premium. Increasing the hypothetical premium by one QUOTE transfers that same one QUOTE from buyer to writer. This reprices the frozen path and quantities. The original auction charged its scheduled price.

## Who pays the gas?

| Signed local transactions by payer | Exercise route | Spot first, withdraw second | Withdraw first, spot second |
| --- | ---: | ---: | ---: |
| Buyer approval | 46,487 | 46,487 | 46,487 |
| Buyer bid | 275,390 | 0 | 0 |
| Buyer exercise or exact-output spot swap | 471,408 | 138,093 | 137,990 |
| **Buyer total** | **793,285** | **184,580** | **184,477** |
| Writer approval | 46,487 | 46,487 | 46,487 |
| Writer deposit | 232,125 | 195,797 | 195,797 |
| Writer redeem or ordinary LP withdrawal | 111,799 | 159,983 | 159,983 |
| **Writer total** | **390,411** | **402,267** | **402,267** |

For the two ordering cases, the buyer uses 608,705 or 608,808 additional gas while the writer saves 11,856. The two-party width shrinks by 596,849 or 596,952 gas times the quote value of one gas. With the actual premium at 1 gwei, the buyer trails spot by **0.992482 / 0.990860 QUOTE** and the writer trails the ordinary LP by **0.733198 / 0.726711 QUOTE**. Previously approved accounts have the same differences here, since each method requires one equally priced first-use approval per party.

The curator independently spent 147,841 gas to open the series. The common third-party swap used 182,857 gas on the sold hook and 173,966 on the hookless pool. In the no-bid controls the analogous swap on the unsold hook used 187,270. The participant intervals above assign these costs to their actual separate payers. A buyer or writer who subsidizes a curator or trader must add that expense to its own bill. Test token minting, deployment, background liquidity, financing and hedging are outside the comparison.

## What would establish demand?

This is an ex-post allocation of a known price path. Before bidding, the participants face future inventory, price and gas risk. A buyer with a delivery obligation and a writer with a different inventory or hedging objective may place different values on those outcomes. One favorable path cannot establish their valuations or an equilibrium auction price.

**Falsifiable sales test.** Before a live term opens, collect independently sized, time-stamped commitments from an unaffiliated buyer and writer for the same 100 BASE minimum and term. Compare the buyer's maximum with the writer's minimum using contemporaneous executable spot and LP alternatives and each party's funding, hedge and gas costs. An overlap at an auction price both will accept supports demand for that term. A gap rejects that pairing even if a later price path would have favored the buyer.

## Reproduce

```sh
python3 research/rangecall-sizing/joint-premium.py > /tmp/rangecall-joint.json
cmp /tmp/rangecall-joint.json research/rangecall-sizing/joint-premium.json
```

The runner shares the sizing study's signed local fixture and requires the original exercise transaction hash and payout to match. The [receipt summaries](joint-premium.json) include signer, transaction ID and block order for both spot sequences, gas totals, raw 18-decimal balances and unrounded interval calculations. Transaction IDs may repeat across alternative local branches when signed calldata and nonces match.
