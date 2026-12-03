# Should FloorRange let the LP commit to selling on first touch?

**Keep the LP's confirmed exercise decision.** Automatic physical delivery would have sold the LP's WETH on four October dates and eight November dates. The original policy exercised on zero and three, respectively. On all four October dates the same historical block recovered above the floor in a **different transaction** and WETH finished the day above the contractual floor. The standing instruction would have honored the transient price and sold too early for the LP's stated daily downside objective. [Prespecified experiment](PROTOCOL.md) · [All 56 portfolios, including ordinary same-point exits](results.json.gz)

| First October touch, UTC | Principal WETH sold | Floor paid, USDC | LP gross protection at the triggering pool mark | Writer's acquired WETH less floor paid at day end | Auto LP minus current LP at day end, USDC |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Oct 12](https://etherscan.io/tx/0x92b491533a3767603af7167b943792737fb69952262196485493828b3f145896) | 0.403007470587175040 | 939.375008 | +153.29 | +46.14 | −40.00 to −39.31 |
| [Oct 28](https://etherscan.io/tx/0x3976304d44489d91cb78b3b18eb0c71235c5c26e386eef5738d6e767a4a9336e) | 0.434458931598705347 | 939.515993 | +309.02 | +84.45 | −62.81 to −62.06 |
| [Oct 29](https://etherscan.io/tx/0x3be3c7f5606a0403514949f99852175469590714a52cb4f1f81859607309abc9) | 0.433191365522354288 | 939.589289 | +9.17 | +39.65 | −35.47 to −34.03 |
| [Nov 2](https://etherscan.io/tx/0x5c41a03b67c1c5ac277317c5dedeea15d14880927e97e457f7c9f722cd87e694) | 0.449354998859999461 | 939.246857 | +281.64 | +71.51 | −56.01 to −55.36 |

The trigger-mark figures apply the historical pool's instantaneous post-swap price to the full WETH principal. No customer acquired or sold that hypothetical position at the marked price. For example, on October 28 the first qualifying swap marked WETH at **1,451.22 USDC**, the floor was **2,162.50**, and the daily close was **2,356.87**. The model stops at the first qualifying swap even if another swap later that block reached a more extreme price. The capture binds each first observation, including the recovery transaction when present, to an Ethereum receipt and log index. [Token units, exact market observations and first-touch receipts](observations.json.gz)

### Effect of replacing the current policy

The table shows the change per scheduled 1,000-USDC term. It conservatively crosses fee endpoints between policies on the affected dates. The LP downside figure compares each portfolio's independently ranked worst three or six closes. Writer net includes collected fees, acquired WETH at the shared daily close, floor payment, measured writer gas and foregone Aave interest until the writer could settle. Additional trigger gas is initially priced at zero.

| Dates | Elective / automatic exercises | Writer net change, USDC | LP mean change, USDC | LP downside mean change, USDC |
| --- | ---: | ---: | ---: | ---: |
| Oct 8–21 | 0 / 1 | +3.27 to +3.29 | −2.86 to −2.81 | −13.34 to −13.10 |
| Oct 22–Nov 4 | 0 / 3 | +13.35 to +13.42 | −11.02 to −10.82 | −43.28 to −42.49 |
| **Oct 8–Nov 4** | **0 / 4** | **+8.31 to +8.36** | **−6.94 to −6.81** | **−28.62 to −28.11** |
| Nov 5–18 | 2 / 3 | +6.14 to +6.18 | −4.65 to −4.53 | −9.50 to −9.06 |
| Nov 19–Dec 2 | 1 / 5 | +23.60 to +23.68 | −17.67 to −17.46 | −35.32 to −34.84 |
| **Nov 5–Dec 2** | **3 / 8** | **+14.87 to +14.93** | **−11.16 to −10.99** | **−17.04 to −16.53** |

- **Simply exiting has a different payoff.** The ordinary same-point exit keeps the identical WETH principal after removal. At the daily close, the automatic LP trailed this matched exit by **8.97–9.00 USDC per October offer** and **15.38–15.42 per November offer**, using paired fee endpoints. The full ordinary LP that stayed through midnight also beat the automatic LP by **7.24–7.25** and **11.64–11.66** respectively. The same-point control is an ideal exit at the intra-block state. Every portfolio retains its own USDC/WETH amounts, including fees, until the same day-end mark. The results include the ordinary exit at the elective policy's decision as well. [Unit-level controls](results.json.gz)
- **No shared fee.** Search every allowable integer share through 50% with the original writer break-even and LP downside hurdles. Automatic delivery fails the LP's downside test even with a 0% fee, no writer expenses, the higher fee bounds credited to the hook and the lower fee bounds to the cash-sleeve control. At those favorable endpoints it trails that control by **28.67404 USDC** in October and **18.70198 USDC** in November. Every 14-day half also fails. The Aave, 5% and idle-cash variants, plus the individual ordinary timing controls, are in the output. [Cash-sleeve rule](../floorrange-share/PROTOCOL.md) · [Share boundaries and both financing endpoints](results.json.gz)
- **Who pays.** Earlier release reduces mean Aave carry from 0.10246 to 0.09884 USDC in October and 0.08650 to 0.07661 in November. Mean writer funding/claim gas rises from 0.43795 to 0.72100 in October because an early settlement can land in an expensive block. It falls from 0.23654 to 0.20750 in November. The original elective policy may additionally require the LP to send an exercise transaction on its three November dates. The frozen comparison omits LP execution expenses from both policies. A separate sensitivity reprices the existing signed **449,404-gas** LP exercise on those dates at 10.63, 2.93 and 1.41 USDC. No October elective exercise transaction would be saved. [Signed local exercise](../../demo/floorrange/example-receipt.json) · [Signed writer gas](../v4-term-replay/atomic-writer-gas.json)
- **Additional swap gas is unmeasured.** The current hook records the furthest tick toward the floor during a live term. An automatic alternative would have to remove liquidity, account for all participating LPs, move principal and settle deltas during the triggering swap. The existing LP exercise opens a PoolManager unlock, while that manager is already unlocked inside a swap. The modeled path would require new callback accounting. The initiating swap transaction would bear its extra gas absent a funded reimbursement mechanism. A zero lower bound already fails joint acceptance. Using 449,404 gas solely as a scale illustration costs **0.41, 0.13, 48.13 and 0.38 USDC** on the four October trigger blocks. **There is no measured finite upper bound for the new callback.** At paired fee endpoints the marked gains of the writer and LP *combined* relative to the current policy average 10.08–10.34 USDC per October trigger and 13.27–13.50 per November trigger. That figure assumes both parties hold the changed WETH exposure through close. The triggering trader receives no modeled payment from those balances. [Existing hook](../../src/floorrange/FloorRangeHook.sol) · [Version-pinned PoolManager unlock](https://github.com/Uniswap/v4-core/blob/59d3ecf53afa9264a16bba0e38f4c5d2231f80bc/src/PoolManager.sol#L104-L106)

### Evidence and reproduction

The historical chain supplied ordinary-pool liquidity, swaps, pool fee growth, timestamps, action-block gas prices and Aave indices. Each hypothetical portfolio uses the same ±840 ticks, actual 01:33 inclusion, matched integer liquidity, funded escrow and pre-funding LP fees. Eight of November's 28 terms touched the floor. In six of those eight first-touch blocks the price recovered within the block, including November 14 which eventually exercised later under the elective policy. No first-touch recovery in either cohort occurred within the actual triggering transaction. A new hook would change its pool, liquidity and potential routes. The calculations assume that the observed swap path continues after the modeled removal. They do not establish actual counterparty demand, unchanged order flow or willingness to pay the new transaction cost. [October market study](../v4-october/floor/README.md) · [November fixed-range methodology](../v4-term-replay/PROTOCOL.md)

For an intra-block exit with subsequent fee-generating events, the lower endpoint includes the guaranteed fees through the preceding block and the upper endpoint includes all eligible growth through the trigger block. When no later swaps or donations remain, the full block's range bounds apply. Every comparison recomputes the offered share with integer rounding per currency, preserves the escrow surplus and prices financing through the first modeled separate writer claim. The Aave option assumes the writer already holds aUSDC and omits Aave round-trip gas. The artifacts retain the first-touch and same-block recovery hashes, separate BASE and QUOTE balances, gas inputs, index reads and dates with no changes. No hooked pool, trigger transaction or wager was created. [Aave method](../floorrange-native-share/aave/README.md)

From the repository root with Python 3.11+, recompute offline. The calculation also checks all three event digests and reconciles the 56 original discretionary exercise decisions with the published datasets.

```sh
study=research/floorrange-first-touch
python3 "$study/compare.py" > /tmp/uhi-first-touch-results.json
gzip -dc "$study/results.json.gz" | cmp /tmp/uhi-first-touch-results.json -
```

For a fresh capture, install Foundry's `cast` and use an Ethereum archive supporting canonical historical calls, event logs and fee history. An empty cache fetches all source observations. A populated cache can run offline.

```sh
study=research/floorrange-first-touch
python3 "$study/capture.py" --cache "$(mktemp -d)" > /tmp/uhi-first-touch-observations.json
gzip -dc "$study/observations.json.gz" | cmp /tmp/uhi-first-touch-observations.json -
python3 "$study/compare.py" /tmp/uhi-first-touch-observations.json | cmp /tmp/uhi-first-touch-results.json -
```
