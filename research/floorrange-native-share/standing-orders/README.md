# Could a standing WETH limit buyer fund FloorRange?

**Both real buyers signed a high enough WETH purchase price. Neither would have received any WETH from FloorRange by the time CoW filled its order.** Only the November 12 wallet could also underwrite while preserving all of its observed transfers. That additional use of idle capital would have earned 0.286123 USDC after a first approval. The other customer would have needed more USDC before an earlier fill of the very same order. The two orders were the complete set of early, signed, selected-slice-funded buyers in the frozen 28-day census. [Selection protocol](PROTOCOL.md) · [28-day census](../../call-demand/cow-buyers/bid-window/README.md)

| At the 01:33:11 UTC funding block or the selected fill | November 12 | November 20 |
| --- | ---: | ---: |
| Customer wallet USDC / WETH / native ETH | 5,874.580060 / 0 / 0.020824 | 5,301.016000 / 14.362217 / 18.766733 |
| Signed sell order USDC / minimum WETH | 1,500 / 0.75 | 6,666 / 3.871080139372822299 |
| Signed maximum / contractual floor, USDC per WETH | 2,000 / 1,817.155052 | 1,722 / 1,603.643727 |
| Selected CoW purchase, USDC → WETH | 1,499.998198 → 0.750355990181121759 at 14:18:47 | 1,364.984000 → 0.792716205931709319 at 04:46:35 |
| Escrow required / additional USDC to preserve all observed payments until claim | 904.387953 / **0** | 932.413810 / **932.413810** |
| Maximum principal the entire lot could deliver, WETH | 0.497694432385821144 | 0.581434513247072510 |
| Principal or fee WETH available at the selected fill | 0 | 0 |
| Principal received at modeled claim, WETH | 0 at 00:00:11 the next day | 0.581434513247072510 at 19:15:23 |
| Selected purchase still missing after claim, excluding fee WETH | 0.750355990181121759 | 0.211281692684636809 |

Both GPv2 orders were already registered, EIP-712 signed, valid, unfilled and partially fillable at the exact funding blocks. Each buyer had a sufficient ERC-20 relayer allowance, received its own WETH and had sufficient native gas for the modeled writer operations. The original wallet had zero Balancer internal USDC and WETH. Its CoW approval applies to the CoW relayer. Signed sell fees and onchain Trade fee fields were zero. CoW's orderbook reports 2.025894 and 5.536503 USDC of execution fees over the respective **whole orders**. The calculations use actual customer debits and receipts, including any execution fee already reflected in them. Neither customer sent the original settlement transaction or paid an extra transaction fee to submit its offchain signature. [GPv2 settlement](https://github.com/cowprotocol/contracts/blob/53cc6b74d455d09d73dd8ae57e06d2a557d8000b/src/contracts/GPv2Settlement.sol) · [CoW API](https://api.cow.fi/docs/) · [Block hashes, receipts and chronological wallet flows](observations.json)

**November 12.** Earmarking the escrow would have left at least 3,470.193909 USDC free throughout the term. CoW filled nearly the full signed amount, then filled the remaining 0.001802 USDC the next day after the floor term had expired. The protected LP never exercised. If the customer had replaced the selected spot purchase, it would also have lacked the entire 0.750355990181121759 WETH it transferred away at 23:38:11. The wallet's modeled midnight claim would have returned its entire USDC escrow plus trading fees. [Selected settlement](https://etherscan.io/tx/0xa663af6df5ca34c6b2f957f1c2f5467e4ba265c2552739d72247b7dc63566edd) · [Wallet flows](observations.json)

**November 20.** The first fill spent all 5,301.016000 USDC at 04:35:35. A deposit of 20,333 USDC arrived at 04:43:35, then the selected fill spent 1,364.984000 USDC. The escrow would have cut spendable USDC to 4,368.602190 before the first fill. Even cancelling the second fill still requires a 932.413810 USDC top-up to preserve the first. Prior WETH and incoming USDC were separate assets and arrival times. Under the frozen LP policy the LP exercised at 19:15:11. WETH was then claimable by the writer and the modeled atomic claim in the next block delivered it 14h 28m 48s after the selected CoW fill. Only the LP can exercise. The writer could have claimed purchased principal early only after an exercise, and the pre-exercise full-share escrow had no releasable excess. [First settlement](https://etherscan.io/tx/0xabb95f04e800aea3a89828ca8f731843174fd7761bddc5f7bd35e40ec441ffad) · [Selected settlement](https://etherscan.io/tx/0x9151e6e81801a347bb7c1f180f1c56d7657cb446e66bfb8644fe1638b75f710f) · [FloorRange implementation](../../../src/floorrange/FloorRangeHook.sol)

### What each participant would receive

| At the original 26.5916% share, values in USDC unless specified | November 12 | November 20 |
| --- | ---: | ---: |
| Writer fee in USDC + WETH | 0.186039 + 0.000089208266560727 | 0.298149 + 0.000210589387682823 |
| Writer fee value at the claim mark | 0.366033 | 0.634456 |
| USDC paid to exercising LP / unused escrow returned to writer | 0 / 904.387953 | 932.413809 / 0.000001 |
| Writer's acquired WETH marked at claim minus floor paid | 0 | −3.875487 |
| Writer funding + settlement gas | 0.032529 + 0.038352 | 0.056952 + 0.553442 |
| Extra first approval gas | 0.009029 | 0.015808 |
| Foregone Aave USDC interest until claim | 0.117012–0.117013 | 0.036153–0.036154 |
| Writer net, idle USDC, existing approval / first approval | +0.295152 / **+0.286123** | −3.851425 / **−3.867233** |
| Writer net, Aave alternative, existing approval / first approval | +0.178139 / **+0.169110** | −3.887579 / **−3.903387** |
| Matched plain LP / protected LP at common exit mark | 989.545233 / 989.179198 | 931.091691 / 934.332720 |
| Protected minus plain LP, before LP gas | **−0.366035** | **+3.241030** |

For each 1,000-USDC opening position the LP controls use identical ticks, liquidity, price path and exit block. Both positions remained in the observed ordinary pool throughout the measurement, so the two fee bounds coincide. The JSON separates ordinary and protected LP fees, USDC and WETH principal, and the cash-sleeve benchmark. On November 12 the LP's loss exceeds the writer's fee by two USDC atoms and two WETH wei due to per-token collection and distribution rounding. LP execution gas is unmeasured. Writer gas uses signed local units at the original historical block's base fee plus median tip. Neither date owes an approval under the original fortnightly convention. The extra approval line prices a new spender authorization at funding. Native USDC in the wallets incurred no historical Aave cost. The optional Aave sensitivity uses the indexed return on the identical escrow up to the writer's actual modeled claim, excluding additional Aave transactions. The extra 12 seconds after the November 20 LP exercise add 0.000008 USDC versus ending carry at exercise. [Ordinary-pool model](../README.md) · [Aave index methodology](../aave/README.md) · [Aave Ethereum address book](https://github.com/aave-dao/aave-address-book/blob/main/src/AaveV3Ethereum.sol) · [Signed writer gas](../../v4-term-replay/atomic-writer-gas.json) · [Token-level results](results.json)

A different objective gives a different comparison. At the claim mark, the historical selected spot legs' WETH less their USDC cost was +13.982329 and −99.033391 USDC, respectively. Replacing those legs with underwriting changes that marked value by −13.813219 and +95.130004 USDC after first approval and Aave carry. On November 20 most of the apparent gain comes from postponing exposure during a market decline. The hypothetical buyer still misses the earlier delivery, needs an extra 932.413810 USDC to preserve its first fill, and receives less WETH at claim. The marks value the selected consideration only. On November 12 the owner had already spent its WETH. Neither mark is a realized liquidation price or evidence the observed customers wanted underwriting. [Scenario ledger and alternative marks](results.json)

### Reproduce

From the repository root with Python 3.11+:

```sh
study=research/floorrange-native-share/standing-orders
python3 "$study/compare.py" > /tmp/floor-standing-results.json
cmp "$study/results.json" /tmp/floor-standing-results.json
```

Refresh the study-specific Ethereum and CoW observations with Foundry `cast`, then compare the regenerated file with the frozen evidence. The captures pin contract calls to canonical block hashes, confirm every receipt, reconcile both token ledgers to exact selected-block and escrow-return balances, and include WETH9 wrap/unwrap events. The historical native LP, dated Aave input and initial 28-day selection have independent complete capture commands in their linked studies.

```sh
study=research/floorrange-native-share/standing-orders
python3 "$study/capture.py" --cache "$(mktemp -d)" > /tmp/floor-standing-observations.json
cmp "$study/observations.json" /tmp/floor-standing-observations.json
python3 "$study/compare.py" /tmp/floor-standing-observations.json | cmp "$study/results.json" -
```

The archive output contains real CoW fills and wallet transfers. Every FloorRange term, writer action and matched LP result here is counterfactual. USDC shortfalls hold every observed transfer in timestamp and log order through the indicated endpoint, including unrelated transfers. Replacing a fill removes only that transaction's authenticated customer payment and receipt. Negative entries quantify the additional assets needed, and the claim endpoint's flow ledger precedes the separate hypothetical escrow return and fees. No user was contacted and no order was placed.
