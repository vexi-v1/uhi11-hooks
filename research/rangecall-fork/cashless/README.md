# Can a holder with zero WETH and zero USDC realize a cancelled order's value?

**Yes, if the auction delivers the right to a contract that can sell inside the exercise callback.** A Safe started with exactly 3.760085 USDC, paid it all for the right and named its own test contract as recipient. The Safe, its signing account and the holder contract had zero WETH and zero USDC at the closing decision. One signed Safe call converted the right into **21.014380 USDC** for the Safe. A matched Safe that owned the right directly attempted the earlier funded sale and reverted when the hook collected the strike. Both owners had separate ETH for gas. All orders, receipts and newly deployed positions ran on private chain 31337, using Ethereum block 26,423,850 and the original November 15 price path. [Preselected question](PROTOCOL.md) · [Signed transactions](sample.json)

## What paid the strike?

| Transfer in the single focal transaction | WETH | USDC |
| --- | ---: | ---: |
| PoolManager delivers the range's inventory to the contract holder | 0.683634796190046459 | |
| Holder settles its exact-input sale into the ordinary v4 twin | 0.683634796190046459 | |
| PoolManager pays the holder the ordinary swap's proceeds | | 1,251.444900 |
| Hook collects from the holder into PoolManager | | 1,230.430520 |
| Holder pays the Safe the remaining proceeds | | **21.014380** |

The net collection equals the 1,234.839488 USDC gross strike less the 4.408968 USDC claim. The pre-decision official Quoter and the ordinary PoolManager swap agreed to the atom. The holder cleared its v4 swap delta and approved exactly the amount collected. It ended with zero tokens and zero QUOTE allowance. The Safe needed no new transfer, credit line or in-transaction capital injection. Its owner signed the EIP-712 request and the outer Ethereum transaction. The successful outer transaction used **545,052 gas**. A sibling required 21.014381 USDC net and reverted, consuming 614,787 gas. Pool state, token balances, allowance, right and Safe nonce survived. The outer sender spent gas and advanced its nonce. [Existing I19 semantics](../../../docs/rangecall/SPEC.md) · [Chain-31337 test actor](../../../test/rangecall/ForkCashlessHolder.sol)

The regular Safe in the sibling auction named itself as recipient, initially paying the same 3.760085 USDC. It could claim 4.408968 USDC for cash. Trying its full exercise and ordinary sale from the same closing parent used 506,413 gas and reverted at the USDC transfer for 1,230.430520. With sufficient USDC, the already published three-call Safe sale paid exactly 21.014380 USDC and used 534,841 gas. These two holders differ in custody. Their premium-funded wallets, quantity, auction second, ticks, initial liquidity, ordinary venue and closing price match. [Previously funded Safe and signed guard](../order/PLANNED.md)

## What did the buyer earn after costs?

All columns are realized USDC over the initial 3.760085 USDC, marked at 1 gwei and 1,834.265489 USDC per ETH. Each trade ends with zero WETH. A cash buyer could also keep its USDC idle and earn zero before any unrelated initial setup.

| Strategy | USDC received at close | Gas for entry and exit | Net after trade gas | Net after trade gas and any new holder deployment | Net including common Safe setup |
| --- | ---: | ---: | ---: | ---: | ---: |
| Mint to test holder, exercise and sell inside callback | 21.014380 | 864,361 | +15.668827 | **+13.979531** | +13.127724 |
| Mint to test holder, take cash only | 4.408968 | 748,421 | −0.723920 | −2.413216 | −3.265023 |
| Mint to Safe, take cash only | 4.408968 | 733,411 | −0.696387 | −0.696387 | −1.548195 |
| Buy WETH with 3.760085 USDC at entry, sell all at close | 3.968308 | 373,821 | −0.477464 | −0.477464 | −1.329271 |

The premium-sized ordinary buy received 0.002164524825544832 WETH. Each ordinary pool was independently moved to the same confirmed closing mark after this entry purchase. The buyer signed both ordinary swaps. Doing nothing requires no trading gas. Failed experimental siblings cost ETH only on their own branch.

The owner paid **920,966 gas** to deploy the dedicated actor, valued at **1.689296 USDC**. This single favorable conversion repaid the deployment relative to taking cash directly. Compared instead with an already-funded direct Safe sale, the new actor produced the same tokens, cost another 10,211 closing gas and also required deployment. Reuse cannot pay back those gas costs from a routing saving on this path. Its benefit is access to the sale when 1,230.430520 USDC is unavailable. The original Safe needs that balance at settlement; it need not reserve it for the previous 22 hours. The actor accepts new rights on its fixed hook for the same Safe. [Sale without the closing working-capital limit](../order/README.md)

Common setup in this fixture used 236,464 owner gas for the Safe, 62,248 sponsor gas to transfer the premium-sized USDC budget and 165,674 owner gas for the Standard Safe's original allowance batch. The last column charges all 464,386 gas to each example. A cash-only customer could omit the router approvals; an existing Safe can omit creation. The private study also deployed and populated ordinary and hooked pools, opened the term and moved both markets to the archived marks. These market-setup transactions are not buyer expenses. The buyer's regular closing rights were minted in a separate auction branch, so each alternative has its own genuine signature.

## What did the LP receive?

The covered writer redeemed 0 WETH and 1,810.333464 USDC after the conversion. At the same pre-sale mark the matched ordinary LP returned 0.683634796190046459 WETH and 576.142859 USDC, worth **19.777109 USDC more** before its own gas. If it supplied the ordinary pool through the holder's actual WETH sale, it returned 0.745783414025505228 WETH and 462.375141 USDC, worth **20.006456 USDC more** at the same reference mark. The liquidation changes the ordinary LP's inventory and fees. Both exits and the writer redemption are signed.

**Use this as supporting evidence.** It answers a different question from procuring the original 0.75 WETH. The user must choose contract custody at bid time. This test actor implements the previously specified callback in a chain-31337-only fixture; the standard Safe has no new fallback handler. Q13 leaves a production buyer contract outside the deliverable. The result depends on the sale clearing the exercise debt and the specified profit guard. One selected rising day cannot establish willing buyers or profitable writers.

From the root of a built checkout, recover the nine Safe and outer signatures, the holder deployment, setup and LP transactions offline, or sign a new run with disposable accounts:

The [dual-order Foundry tests](../../../test/rangecall/ForkCashlessHolder.t.sol) also verify the
test holder's exact proceeds against the official V4Quoter, preservation of existing tokens,
and successful retry after the one-atom minimum rejects settlement.

```sh
python3 research/rangecall-fork/cashless/replay.py --verify research/rangecall-fork/cashless/sample.json
python3 research/rangecall-fork/cashless/replay.py /tmp/new-cashless-receipts.json
```
