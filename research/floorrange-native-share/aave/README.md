# What did the FloorRange writer give up by moving USDC out of Aave?

An Ethereum Aave V3 Core USDC supplier would have earned a simple annualized **1.9185%–6.4214%** during the 27 actual escrow intervals. Replacing the previous flat 5% with those returns lowers pooled carry from **0.10477 to 0.07852 USDC per scheduled day**. At the original Dutch fee share of 26.5916%, the writer still loses **0.33336–0.33539 USDC per scheduled day** after the modeled gas and payouts. All three windows have an empty feasible fee-share interval, even if the writer pays zero gas. [Predeclared comparison](PROTOCOL.md) · [Original observations and controls](../README.md) · [Window and per-date calculations](results.json)

The writer supplies the escrow of a 1,000-USDC LP portfolio. The LP requires downside results at least as good as both the full ordinary LP and the ordinary LP plus its original cash reserve. The writer requires nonnegative average net income. Magnitudes below use the two original fee-growth paths and both token-rounding bounds. Every scheduled day receives equal weight, including the unfunded November 23 pass.

| Window | Foregone Aave income, USDC/day | Writer minimum, original gas | Writer minimum, zero gas | Highest share meeting both LP hurdles | Common share with Aave, either gas case |
| --- | ---: | ---: | ---: | ---: | --- |
| Nov 5–18 | 0.095083–0.095084 | 47.8981%–48.6678% | 36.2853%–36.8685% | None, even at zero share | None |
| Nov 19–Dec 2 | 0.061957–0.061958 | ~62.4462% | ~52.3061% | 50.0000% | None |
| All 28 dates | 0.078520–0.078521 | ~56.2059%–56.5898% | 45.4342%–45.7446% | 10.2320%–10.4618% | None |

Shares within 0–50% use exact contract pips and per-token fee rounding. Above-cap values are theoretical before fee-token rounding. Giving both hook participants the high fees and both ordinary controls the low fees still produces no common share in any window.

- **Early window.** The LP's cash alternative wins even with free insurance. Paying for the writer's gas or lending income cannot close that LP gap.
- **Late window.** At a 50% fee share the writer can spend **0.032308548 USDC/day** on gas and foregone income combined. With zero gas this permits at most **1.58018%** simple annual carry, compared with **3.03029%** on the observed time- and escrow-weighted Aave exposure. Even the smaller wallet-rounding cost exceeds the budget by **0.0296480 USDC/day**. With idle USDC the gas bill must be at most **24.78%** of its measured 0.130364674 USDC/day. If **both** gas and carry are zero, 47.4870%–50.0000% clears both sides. Idle USDC with the original gas still yields no deal.
- **Pooled dates.** At the highest share acceptable to both LP controls, post-protection writer revenue is **−0.317736 to −0.315948 USDC/day** before interest or gas. Even the optimistic cross-endpoint test is negative at **−0.282281 USDC/day**. At the 50% cap, a zero-gas writer could clear its own hurdle, but the LP would choose its ordinary-plus-cash alternative.

## What was redeemable?

Both markets use the same native, six-decimal Ethereum USDC. At every funding block the reserve held at least **118,989,508.077917 USDC** physically at the aToken and **118,956,889.307523 USDC** in virtual liquidity. Each of the 27 requested escrows was between **864.151737 and 990.389458 USDC**. The reserve was active, unfrozen and unpaused. USDC reported that transfers were unpaused and the aToken was not blacklisted. These observations establish pool capacity at each funding snapshot. A particular supplier also needs sufficient aUSDC, a permitted recipient and a healthy collateral position after withdrawing. This models unencumbered aUSDC. Pending transactions, redemption/supply gas and the cost of any later resupply remain outside the measured gas figure. No Aave funds were moved. [Pool withdrawal interface](https://aave.com/docs/aave-v3/smart-contracts/pool) · [Historical deployment and liquidity checks](indices.json)

The Ethereum address book identifies the Core Pool proxy, provider, USDC and aUSDC. The capture calls their linkage in both directions at each funding and exit hash. On **November 11 at 14:04:35 UTC**, block **26,392,162** upgraded the Pool implementation from `0x728a138a4823392c2efa55e028d434f526fe03cf` to `0x4295fe69b3e978eb511e4558b4407ad871612fcb`, revision 11 to 12. The proxy and USDC reserve remained the same. aUSDC retained revision 5 and implementation `0xadc45df3cf1584624c97338bef33363bf5b97ada`; native USDC retained its implementation. The proxy upgrade event and historical implementation storage/code hashes are in the capture. [Pinned Ethereum address book](https://github.com/aave-dao/aave-address-book/blob/82568b54f20e3e6affb53e9d760fe241471b7eb9/src/AaveV3Ethereum.sol) · [Pool upgrade transaction](https://etherscan.io/tx/0x92d593767fddcb90f69d9c816dbeca54046ff2afe66e5fdb348da43f52560ffe)

## From the income index to actual USDC

For escrow of `E` USDC atoms, an exact withdrawal burns `B = ceil(E × 10²⁷ / entryIndex)` scaled aToken units. An aToken balance is `floor(scaledBalance × index / 10²⁷)`. At the exit index the marginal value of the removed shares, less the originally withdrawn USDC, therefore lies between `floor(B × exitIndex / 10²⁷) − E` and `ceil(B × exitIndex / 10²⁷) − E`, depending on the wallet's other shares. At every funding point the isolated burned shares were initially worth exactly E. The two exit bounds differ by **one USDC atom per funded term**. The output also lists ideal unrounded interest. At every block the independent onchain total supply agreed with the scaled total supply converted at the observed index. [Aave token math](https://github.com/aave-dao/aave-v3-origin/blob/8305565ae342f1773c42cd2e4593f175fe5968a0/src/contracts/protocol/libraries/helpers/TokenMath.sol) · [Withdrawal implementation](https://github.com/aave-dao/aave-v3-origin/blob/8305565ae342f1773c42cd2e4593f175fe5968a0/src/contracts/protocol/libraries/logic/SupplyLogic.sol)

Three exercises use the existing confirmed exercise block. The other 24 funded terms use the first Ethereum block allowing expiry, **11 seconds after contractual midnight** in every case. November 23 has no escrow or interest. Each APR below annualizes that single interval without compounding. It describes past returns; the price of a future commitment would have to be agreed before its final index was known. Funding and exit block numbers and hashes are available with each index pair. [Full archive observations](indices.json)

| Funding date (UTC) | Funding income index (ray) | Exit income index (ray) | Simple APR |
| --- | ---: | ---: | ---: |
| 2026-11-05 | 1192590218773351364070606188 | 1192719104690780968285889123 | 4.2170% |
| 2026-11-06 | 1192728972615747538936246974 | 1192847088773048254010878096 | 3.8642% |
| 2026-11-07 | 1192853775516449873063712090 | 1192953315919646101785143983 | 3.2561% |
| 2026-11-08 | 1192960551711184362488072766 | 1193069454164959879136279024 | 3.5620% |
| 2026-11-09 | 1193077296643825246331756861 | 1193192068374253890866545899 | 3.7537% |
| 2026-11-10 | 1193200255294022385594582763 | 1193318908591422446368272481 | 3.8802% |
| 2026-11-11 | 1193327498978103223085341851 | 1193459983630524630136010518 | 4.3321% |
| 2026-11-12 | 1193471958034677748317231045 | 1193626372566236952206040319 | 5.0485% |
| 2026-11-13 | 1193638720445381436740217376 | 1193799842914622453931140679 | 5.2671% |
| 2026-11-14 | 1193813496142704745803773306 | 1193821809727062579308569899 | 6.4214% |
| 2026-11-15 | 1193968105079773938441925606 | 1194104465176988359043895297 | 4.4564% |
| 2026-11-16 | 1194112506825625812134725401 | 1194242146094749860991307517 | 4.2362% |
| 2026-11-17 | 1194250614104962672383312424 | 1194408958993779550938145809 | 5.1736% |
| 2026-11-18 | 1194419088869887285441283608 | 1194609552205159138808636689 | 6.2222% |
| 2026-11-19 | 1194622736216680439504825450 | 1194742344182090251130810691 | 3.9068% |
| 2026-11-20 | 1194746157824830093147990386 | 1194792472169855244956957397 | 1.9185% |
| 2026-11-21 | 1194812187922074381837407284 | 1194818514537586538267595705 | 2.3586% |
| 2026-11-22 | 1194891408931347834984276922 | 1194968051518210292756139744 | 2.5028% |
| 2026-11-24 | 1195057352674181721391569699 | 1195138340687460315477193633 | 2.6444% |
| 2026-11-25 | 1195143956945726123231628565 | 1195228143373787238122558862 | 2.7486% |
| 2026-11-26 | 1195234647326444511766345157 | 1195327283202469126514389016 | 3.0242% |
| 2026-11-27 | 1195333621246351816530206063 | 1195426277052079468226918162 | 3.0246% |
| 2026-11-28 | 1195432733395584195308537705 | 1195524953887221689808840987 | 3.0102% |
| 2026-11-29 | 1195531285990844599905695948 | 1195623190792773242001059133 | 2.9996% |
| 2026-11-30 | 1195629604250738185447779097 | 1195722351575284689647871298 | 3.0269% |
| 2026-12-01 | 1195728703363180863319702073 | 1195840491629587761359975807 | 3.6480% |
| 2026-12-02 | 1195848492033296141551943936 | 1195962124924637746058827452 | 3.7078% |

At 2,500 USDC, measured across the same 27 funded dates as the original 1,000-USDC lots, spreading gas over more escrow brought the writer close to the 50% cap. The LP still valued this protection at only 10.23–10.46% of fees versus its cash reserve. [Five lot sizes, actual capacity and same-date controls](../size/README.md)

## Reproduce

With Python and Foundry's `cast`, rebuild the portfolio comparison from the captured indices entirely offline. To refresh the observations, supply an Ethereum archive with EIP-1898 state calls, storage, code and filtered logs. The default gateway receives only public reads. Its per-request on-disk cache can be replayed offline after population.

```sh
study=research/floorrange-native-share/aave
python3 "$study/compare.py" > /tmp/floor-aave-economics.json
cmp "$study/results.json" /tmp/floor-aave-economics.json
python3 "$study/capture.py" --cache /tmp/floor-aave-rpc > /tmp/floor-aave-indices.json
cmp "$study/indices.json" /tmp/floor-aave-indices.json
```
