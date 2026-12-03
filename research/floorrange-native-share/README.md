# Can an existing LP and a FloorRange writer agree on a fee share?

**The largest eligible ordinary range supplied a 1,000-USDC lot on 27 of 28 dates. No allowed fee share met both parties' economic hurdles in either fortnight or in the full window.** The early writer could break even near the contract's 50% cap, but the LP obtained a better downside outcome by keeping 3.414368% in USDC. In the later fortnight the LP could give up 50% and still benefit, but a fully funded writer would have needed approximately 65.58%. [Decision rule fixed before measuring outcomes](PROTOCOL.md) · [Window and daily results](results.json)

| Window | Funded / dates | Writer minimum after gas and carry | LP maximum vs full plain | LP maximum vs plain + cash | Common share |
| --- | ---: | ---: | ---: | ---: | --- |
| Nov 5–18 | 14 / 14 | 49.1660%–49.9560% | None, even 0% is below by 0.00000133 USDC | None even at 0% | None |
| Nov 19–Dec 2 | 13 / 14 | ~65.5778%, above cap | 50.0000% | 50.0000% | None |
| All dates | 27 / 28 | ~58.5380%–58.9378%, above cap | 50.0000% | 10.2320%–10.4618% | None |

The writer requires average break-even. The LP compares the mean terminal value of its worst three dates per fortnight or worst six pooled, re-ranked separately at each share. Percentages within the cap use the contract's integer-pip grid and per-currency fee rounding. Above-cap percentages are theoretical before writer token rounding. On the early dates a zero-share hook loses about one USDC atom versus plain due to fee collection and LP accumulator rounding. The cash control beats free coverage by **0.97219–0.97463 USDC**, well beyond that rounding. Even giving the higher fees to both hook participants and the lower fees to both ordinary controls yields no common share in any window. [Per-currency fees and LP accounting](../../src/floorrange/FloorRangeHook.sol) · [Cash allocation source](../floorrange-cash/README.md)

Replacing the flat 5% capital cost with the actual Ethereum Aave USDC income index leaves the result intact. In the late window a writer with free gas needs **52.3061%**, above the LP’s 50% ceiling. [27 actual financing intervals, pool liquidity and wallet rounding](aave/README.md)

### The quote that the hypothetical writer could take

The first funding block after nominal 01:33 was 01:33:11 UTC on every date. The Dutch auction would have offered **26.5916% of subsequent fees**. These figures are USDC per 1,000-USDC opening portfolio across every scheduled date, including one cash-only pass on November 23. The capital was reused across independent days. Per scheduled date, the post-funding fee pot averaged **1.11802–1.12566 USDC**. The writer owed **0.43291 USDC** of protection and spent **0.10477 USDC** on carry and **0.12125 USDC** on gas. At the offered share the writer lost **0.37293–0.37503 USDC per hypothetical filled term**.

| Window | Writer mean after costs | Covered mean minus full plain | Worst-date mean, covered | Worst-date mean, plain | Worst-date mean, plain + cash |
| --- | ---: | ---: | ---: | ---: | ---: |
| Nov 5–18 | −0.22206 to −0.21800 | −0.00147 to +0.00259 | 971.18281–971.23513 | 971.45518–971.52645 | 972.42981–972.49864 |
| Nov 19–Dec 2 | −0.50122 | +0.26864 | 971.47920 | 968.99373 | 970.05240 |
| All dates | −0.36164 to −0.35961 | +0.13358 to +0.13561 | 967.83379–967.85995 | 966.87321–966.90884 | 968.00428–968.03870 |

Eight observed price paths touched the range's floor after activation. The frozen minute-confirmation strategy would have exercised on **November 14, 20 and 21**. The gross gain versus selling the same WETH principal at the exercise mark was **3.574431, 3.875487 and 4.671645 USDC**, respectively. These are modeled LP exercises on observed pool prices. The writer buys the WETH at the floor and receives its fees in kind. The calculation marks those assets at the matched closing price. [Daily amounts, marks and block hashes](observations.json)

### Where a pivot could work

The later fortnight comes closest. Charging 50% leaves the writer only **0.03231 USDC per scheduled day** after paying for exercises and before financing or gas. Its modeled gas was **0.13036 USDC** and 5% carry cost **0.10222 USDC**, leaving a **0.20027 USDC shortfall**. With both costs fully absorbed elsewhere the parties' later overlap is **47.4870%–50%**. The early and pooled samples still fail without writer costs. A real counterparty accepting a native range and disclosing how it can carry and execute for that budget would change the decision. The observed liquidity and fee growth do not establish that commitment.

### Which liquidity earned these fees?

- The 28 dates and original pool come from the [standing-position census](../floorrange-existing-ranges/README.md). At the last pre-funding block we selected the single tick pair with the most continuously available opening principal, subject to the 1,000-USDC minimum. Independently ranking all ordinary positions at the opening mark chose exactly the same range or pass on **28/28** dates. The 27 feasible lots belonged to six core keys, all held through PositionManager. The total initial escrow required of one writer for a selected lot was **864.151737–990.389458 USDC**. No actual LP or writer agreement was observed.
- The gross fees use historical v4 StateView growth inside the selected existing range. The 1,000-USDC lot is part of the ordinary pool's existing liquidity. A second demonstration deposit would dilute swap fees. Both full-size alternatives have identical prices, ticks, liquidity and exit marks. The cash control keeps a fixed fraction in USDC and applies the same historical per-unit economics to its smaller LP sleeve. Actual migration to a new hook would need sufficient flow, liquidity and willing LPs. The figures omit LP-side execution costs and yield on idle cash.
- On November 5 the ordinary LP fully withdrew before modeled expiry. For the remaining hours the lower bound gives a committed lot zero further fees. The upper bound credits its undiluted existing-range fee-growth estimate under the same historical price path and fee flow. Combining high and low bounds on that day cannot create an overlap. All **26 other** selected lots retained at least the modeled units through matched close. The holder's actual ability to exit at will and the cost of a hook lock remain separate adoption questions. [November 5 withdrawal](https://etherscan.io/tx/0xc97550a7e12b009772b15f5fec50e1863b0bf216f03477c3d91f4c81074e0217)
- Funding follows the funding block's swaps. LPs keep the earlier fees. Exercise requires a previously confirmed minute below the floor and a still-below closing mark under this strategy. On expiry the portfolios use the last pre-expiry mark, and the writer pays for closing in the first block at/after expiry. Writer costs use signed local gas units for approval, guarded funding and the relevant atomic close, priced at the actual action block's base fee, median tip and ETH/USDC. Carry is 5% on escrow from the funding block to exercise or expiry. LP migration, exercise gas, real execution ordering and realized conversion prices can differ. [Receipt gas units](../v4-term-replay/atomic-writer-gas.json) · [Standing-term rules](../../docs/floorrange/SPEC.md)

At that late-window 50% share, a writer paying zero gas could afford a maximum simple
annual capital charge of about **1.58%**, calculated as 5% × 0.032308548 / 0.102217427.
With free capital it could spend at most **24.78% of the measured gas cost**. These are
separate limits for the same observed lots and prices. A writer paying both costs must
fit their sum within 0.032308548 USDC per scheduled day.

#Two actual customers already had WETH limit orders at the 01:33 funding block. Neither could have received WETH principal from underwriting by its observed spot fill. One had extra cash for both decisions, and the other would have needed another 932.413810 USDC to preserve its earlier partial fill. [Wallet cash, LP exercise and settlement times](standing-orders/README.md)

## Reproduce

The portfolio comparison runs offline. To refresh observations use Python 3.10+, Foundry's `cast` and a canonical Ethereum archive RPC supporting block-hash state calls, event logs and fee history. The capture verifies both published 14-day event digests and the complete standing-position digest. It checks each exact range fee-growth interval against the pool's global growth and records the funding, closing and gas block hashes. As a separate check, replaying swap-by-swap range membership and crossing-block fee bounds matched both token growth values exactly for the pre- and post-funding portions of November 8, 14, 20 and 21.

```sh
python3 research/floorrange-native-share/compare.py > /tmp/native-share-results.json
cmp research/floorrange-native-share/results.json /tmp/native-share-results.json
python3 research/floorrange-native-share/capture.py --cache /tmp/uhi-standing-private-cache > /tmp/native-share-observations.json
cmp research/floorrange-native-share/observations.json /tmp/native-share-observations.json
```

The capture reuses the previous studies' pool reconstruction, native-range sizing, minute-confirmation rule and crossing-block fee bounds. Use `--rpc` to select an archive. Once populated, the cache can replay entirely offline. [Capture](capture.py) · [Integer fee-share search](compare.py)
