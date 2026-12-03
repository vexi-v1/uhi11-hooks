# Buy 0.75 WETH in one Safe transaction

I already hold the right and want **0.75 WETH**. The range has **0.683634796190046459 WETH** left. My new one-owner Safe executes one transaction to exercise for all of it and buy the remaining **0.066365203809953541 WETH** from a plain v4 pool. In the matched pool, the batch spends **1,352.240743 USDC**, saving **22.030079 USDC** against taking the cash claim and buying all 0.75 WETH in one Safe transaction. [Focal signed receipt and alternative branches](safe-example.json)

This is a larger request than the original 0.083471 WETH demo on the same November 15 path. The owner authorizes the Safe batch with an EIP-712 signature and signs the outer Ethereum transaction. All four signed alternatives start from the same Safe, nonce, right, 1,996.239915 USDC wallet, mark and parent block. The owner pays native gas. The new RangeCall, bidders and trades run on private Anvil chain 31337 forked at Ethereum block 26,423,850. Only the source contracts and historical pool state came from Ethereum.

| Venue and single-transaction decision | Exercise strike | Cash claim | Ordinary spot debit | Net USDC spent | Gas | Ending USDC |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Matched twin · exercise + top-up | 1,234.839488 | 4.408968 | 121.810223 | **1,352.240743** | 569,831 | 643.999172 |
| Matched twin · cash + buy all | 0 | 4.408968 | 1,378.679790 | 1,374.270822 | 517,422 | 621.969093 |
| Historical pool · exercise + top-up | 1,234.839488 | 4.408968 | 121.914969 | 1,352.345489 | 574,565 | 643.894426 |
| Historical pool · cash + buy all | 0 | 4.408968 | 1,390.447720 | 1,386.038752 | 544,311 | 610.201163 |

Every branch ends with exactly 0.75 WETH and zero rights. The guard requires all the quoted physical inventory; the router caps the USDC payment at the official Quoter's exact-output price and enforces minimum WETH received. The matched twin has identical price, fees, active liquidity and deposits to the working range before exercise. The historical pool has less depth and charges a protocol fee. At 1 gwei and the common 1,834.265489 USDC/WETH mark, the twin saving including 52,409 extra gas is **21.933947 USDC**. The historical-pool saving is 33.637769 USDC. These are realized counterfactuals on one selected path with a willing buyer.

The Safe received 2,000 USDC directly from the fixture funder. The Safe itself paid **3.760085 USDC** in the auction, set itself as the receipt recipient and held the right before the decision. That premium is common and sunk for both holder choices. Creating the proxy used 236,464 owner-paid gas, the funder's token transfer used 62,248, the Safe's three approvals together used 165,662 and the Safe bid used 324,121. Approvals cap USDC at 2,000 for both the hook and Permit2; the Permit2 allowance to Universal Router is also 2,000 with a two-day expiration from setup. An existing funded and approved Safe avoids those setup operations. The owner signed the inner EIP-712 Safe transactions and the outer relay transactions, with no gas reimbursement from the Safe. No transfer of the right or owner-funded migration of an existing position was needed.

**Writer.** Exercise leaves its wallet unchanged at 1.000000000000000356 WETH and zero USDC. It can then redeem **zero WETH and 1,810.333464 USDC**, including the original premium, and the signed redemption delivers that amount. The ordinary LP on a snapshot of the same decision parent receives **0.683634796190046459 WETH and 576.142859 USDC**. This measures the ordinary withdrawal before the buyer's top-up moves the twin price. A second withdrawal after a batch on the separate historical pool reproduces the same tokens. Marked at the common price the writer gives up **19.777109 USDC** before gas against that plain LP. Remaining WETH, saved spot price impact and gas all matter to the buyer's different dollar result.

From the auction buyer's perspective, the original premium left the writer below break-even on
the November 15 path. A second executed auction tests what price could compensate both parties
if the ordinary buyer planned to purchase at close. A fully funded buyer with a known order
saved 50.829415 USDC before gas by buying all 0.75 WETH at entry.
[No-bid Safe and ordinary LP transactions](joint/README.md) · [Buy early or reserve inventory](SAFE-ENTRY.md).

### What moved in the focal transaction

```mermaid
flowchart LR
    safe["Holder's Safe"]
    hook["Exercise through RangeCall"]
    spot["Ordinary v4 swap through Universal Router"]
    safe -->|1,230.430520 USDC net| hook
    hook -->|0.683634796190046459 WETH| safe
    safe -->|121.810223 USDC| spot
    spot -->|0.066365203809953541 WETH| safe
```

The 4.408968 USDC cash claim reduced the 1,234.839488 USDC gross strike before collection.
Across both legs the Safe spent exactly 1,352.240743 USDC and received exactly 0.75 WETH.
The writer claimed its proceeds in a later transaction.

To decode the selected transaction from a new presenter run, use Foundry and jq. The hook event
encodes inventory, gross strike, claim and price. The PoolManager swap encodes the signed USDC
and WETH changes first. Amounts use six and eighteen decimals respectively. The normal
`--verify safe-demo.json` command also checks each transfer to or from the Safe against its
own leg, then prints the two log indices.

```sh
selected='.presentationSelection.route as $r | .receipts[$r].receipt.logs[] | select(.topics[0] == $topic) | .data'
exercise=$(cast keccak 'Exercised(uint256,address,uint256,uint256,uint256,uint160)')
swap=$(cast keccak 'Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)')
cast decode-abi 'eventData()(uint256,uint256,uint256,uint160)' "$(jq -r --arg topic "$exercise" "$selected" safe-demo.json)"
cast decode-abi 'eventData()(int128,int128,uint160,uint128,int24,uint24)' "$(jq -r --arg topic "$swap" "$selected" safe-demo.json)"
```

### Where the writer's 1,810.333464 USDC came from

The bid receipt contains no PoolManager liquidity change. At exercise the hook removed the same
1,756,134,539,890,967 liquidity units at ticks 200840–201330 as the ordinary LP control. Using
the exercise event's square-root price, the core withdrawal formula gives 0.683634796190046459
WETH and 575.854788 USDC of principal. The ordinary LP received that principal plus **0.288071
USDC in swap fees**. The covered LP received 575.854788 in sale proceeds, less the holder's
4.408968 cash claim, plus 1,234.839488 in strike payments, 3.760085 in premium and the same
**0.288071 USDC** of swap fees. Its remaining WETH went to the holder. The offline verifier
checks this decomposition against both signed withdrawals and the holder's exercise receipt.
[Focal and ordinary-pool receipts](safe-example.json).

### Who accounts for the holder's 22.030079 USDC saving?

Compare the same right settled two ways. In the inventory branch the Safe buys less WETH from the ordinary spot pool. The writer receives more USDC and keeps less WETH after redeeming. The following differences are **inventory minus cash**, at the closing price of 1,834.265489 USDC per WETH. They use actual wallet balances, the writer's signed redemptions, and the ordinary pool's Swap event in each local receipt.

| Participant | WETH difference | USDC difference | Change at the common mark (USDC) |
| --- | ---: | ---: | ---: |
| Holder | 0 | +22.030079 | **+22.030079** |
| RangeCall writer after redeeming | −0.683634796190046459 | +1,234.839488 | **−19.128226** |
| Ordinary spot pool | +0.683634796190046459 | −1,256.869567 | **−2.901853** |
| Total | **0** | **0** | **0** |

The spot pool supplied less WETH and took in less USDC on the smaller order. Its marked difference includes the fee and execution price of the changed spot flow. The calculation does not attribute it to any individual liquidity provider. The often-quoted **−19.777109 USDC** answers a different question: the inventory-route writer versus leaving the original range in ordinary v4. In the cash branch that writer would also have finished **0.648883 USDC behind** the same ordinary LP. The original premium was the same in both holder choices.

The holder's relayer paid an extra 52,409 gas for the inventory route in this offline fixture. The writer's redemption used 25,401 less gas. At 1 gwei and the common mark those differences cost the relayer 0.096132 USDC and saved the writer 0.046592 USDC. Gas is paid in native ETH, separately from the token transfers. Re-run the signed choices on independent copies of the same checkpoint and verify that both token columns sum to zero down to the atom:

```sh
python3 research/rangecall-fork/offline/replay.py compare --evidence spread-receipts.json
```

## Reproduce

From a checkout with Foundry and recursive submodules, run the commands below. The live run took 28.75 seconds after compilation using cached fork reads; an uncached archive may take longer. The verifier uses a fresh, non-forked loopback Anvil for the EVM signature-recovery precompile. It checks outer signed envelopes, EIP-712 owner signatures, Safe success events, the mint/burn, swap receipts and underlying token transfers. Signatures and exact gas can vary with fresh local addresses.

```sh
python3 research/rangecall-fork/run.py --safe > /tmp/safe-receipts.json
python3 research/rangecall-fork/run.py --verify /tmp/safe-receipts.json
```

The fork checks all five deployed runtime hashes. Three come from the [Safe 1.4.1 Ethereum manifests](https://github.com/safe-global/safe-deployments/tree/9884ff9a5d533f8676d032a6cc34100cfa80deb9/src/assets/v1.4.1). The verified [Universal Router runtime and source](https://repo.sourcify.dev/1/0x66a9893cC07D91D95644AEDD05D03f95e1dBA8Af) and [Permit2 runtime and source](https://repo.sourcify.dev/1/0x000000000022D473030F116dDEE9F6B43aC78BA3) match the published [Uniswap Ethereum deployments](https://developers.uniswap.org/docs/protocols/v4/deployments). The Safe calls the standard MultiSendCallOnly by delegatecall, with two regular calls, first to the hook and then to Universal Router. No custom wallet, swap router or settlement middleware handles the buyer decision.


## If the top-up exceeds the signed maximum

A fresh run used 121.810222 USDC as the spending limit when the ordinary twin quoted **121.810223 USDC** for the shortfall. The owner signed it from the same parent as a successful 0.75 WETH batch. The spending limit occurs twice in the transaction, in the swap and the settlement, and both were reduced by one USDC atom. Every other inner call byte matched.

The mined local trace shows the hook exercise finished, the router rejected the maximum and the outer Safe reverted with `GS013`. The receipt has status zero and no logs, including no Safe success or failure event. The Safe kept its one right, 0 WETH and 1,996.239915 USDC. Its nonce stayed 2; the outer signer’s transaction nonce went from 3 to 4. The owner spent **563,887 gas** (0.000563887 ETH at 1 gwei, about 1.034318 USDC). The deployed Safe was configured with zero reimbursement gas price and zero inner gas limit. These settings matter for the outer revert behavior. [Signed success and rejection from the same parent](safe-rollback.json)

`python3 research/rangecall-fork/run.py --verify research/rangecall-fork/safe-rollback.json` checks both signed envelopes, owner signatures, the successful spot payment, the one-atom change and the rejected receipt offline. A fresh `--safe` also verifies the mined local call trace and queries each wallet, pool, nonce and right before and after the rejected batch.

> Note (2026-12-04): the gas figures on this page were measured on the hook before the escrowed-floor change (commit 327616b). Token amounts are unchanged on the current hook at `floorBps = 0`; gas is lower on every successful path. See the top-level README for current figures.
