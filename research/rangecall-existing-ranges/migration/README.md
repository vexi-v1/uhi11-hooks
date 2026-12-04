# Move an existing ordinary LP position into RangeCall

An LP who already owns their position through a Safe can move **all 44,493,841,462,791 units of liquidity in one signed Safe transaction**. A full decrease on the official Ethereum PositionManager pays both tokens into the Safe. A bounded WETH approval and RangeCall deposit add the same liquidity at the same ticks. If the final deposit fails, the ordinary NFT retains its liquidity and fees. The gas payer still pays for a mined failure. This uses the deployed Safe MultiSendCallOnly. [Uniswap v4 deployments](https://developers.uniswap.org/docs/protocols/v4/deployments) · [PositionManager actions](https://developers.uniswap.org/docs/protocols/v4/guides/position-manager)

## Whose inventory moved?

The existing-position screen found one all-WETH position in the specified width band. On its first qualifying opening, November 6, 2026, the canonical USDC/WETH 0.05% ordinary pool held NFT **406821**'s range [197960, 198440]. Block 26,352,078 closed at tick 199202. The experiment read its liquidity and replicated the same range and size by minting NFT **498848** to a disposable one-owner Safe on chain 31337. The historical position retained its original liquidity. A new RangeCall series started at the same mark. At migration the ordinary NFT lost 44,493,841,462,791 units and the Safe gained exactly that many shares backed by the same new pool position. Both ranges were inactive at that mark. The empty ordinary NFT remained in the Safe. [Screen](../README.md) · [Source block](https://etherscan.io/block/26352078) · [Signed fork evidence](local.json)

To measure fee ownership, a separately funded local trader moved the ordinary pool to tick 198200 with **7,719.425976 USDC**, receiving 3.295524567903221989 WETH. It then sold 3.297585558877520454 WETH for 7,714.601318 USDC to restore the opening mark. Both signed trades are in the capture. The new ordinary NFT earned these fees before the migration decision. Future volume at the hook remains a separate adoption question.

| Safe inventory on the fee-bearing branch | WETH wei | USDC atoms |
| --- | ---: | ---: |
| Loose tokens before extraction | 0 | 0 |
| Ordinary NFT principal withdrawn | 21,485,377,564,724,506 | 0 |
| Ordinary NFT fees withdrawn | 5,406,949,803,186 | 13,196 |
| RangeCall deposit | −21,485,377,564,724,507 | 0 |
| Loose tokens after migration | **5,406,949,803,185** | **13,196** |

v4 rounds principal down on removal and rounds the new deposit up. With no fees and zero loose WETH, the atomic transaction reverted on WETH transfer and the ordinary position survived. Adding **one WETH wei** made the same batch succeed. WETH allowances to the hook and Permit2, and the Permit2 amount for the PositionManager, were zero at the end in both successful controls. The Safe owner paid ETH gas separately.

| Starting from the same fee-bearing NFT | Signed outer transactions / Safe authorizations | Gas in saved run | Result |
| --- | ---: | ---: | --- |
| Full atomic migration | 1 / 1 | 416,993 | New shares, liquid fees retained |
| Split full decrease, then approve and deposit | 2 / 2 | 205,124 + 274,897 | Same shares and token balances |
| Atomic deposit cap one wei too low | 1 / 1 | 429,140 | Reverted, source liquidity and Safe nonce intact |
| Split with that cap | 2 / 2 | 205,124 + 272,645 | Decrease committed, NFT empty, tokens in Safe, deposit reverted |

Batching saved **63,028 gas (13.13%)**. A too-tight cap triggered the hook's `BaseInAboveMax()` in both cases. In the split branch the Safe ceased earning source fees or participating in price movements after the first transaction, and still had to fund a successful replacement deposit.

## Does the small LP earn enough?

The range contained **0.021485377564724506 WETH**, worth about $48.01 at the opening mark. A separate funded local bidder bought the 20 bp reserve series 50 seconds before auction end. The premium was **0.107857 USDC** against 51.812455 USDC of strike notional. The LP collected the entire premium through its Safe in 110,159 gas. Outside bids and the LP payout after exercise remain unmeasured here.

At the fork's fixed 1 gwei and opening mark of 2,234.575558 USDC/WETH, the atomic migration alone cost **0.931802 USDC**. Repricing that gas at the opening Ethereum block's base fee plus gas-weighted median tip (0.103810480 gwei) gives **0.096731 USDC**, leaving **0.011126 USDC** before collection and option performance. Immediate collection priced at the historical bid block's 0.050494652 gwei and 2,237.095557 USDC/WETH costs another **0.012444 USDC**, putting the illustrative balance at **−0.001318 USDC**. The LP can instead collect unclaimed premium in terminal redemption, which has its own gas cost. Leaving the existing NFT alone would incur zero entry gas. Larger qualifying supply, actual bids, future fees and terminal upside given up still need evidence. [Historical bid block](https://etherscan.io/block/26352673) · [Redemption implementation](../../../src/rangecall/RangeCallHook.sol)

These marginal costs assume a prepared Safe, funded owner, existing ordinary NFT and an open compatible series. Private fixture costs included 236,464 gas for Safe creation, 129,056 for bounded mint permissions, 274,249 for minting the NFT and 147,846 for curator opening. The hook deployment cost 5,429,374 gas. The price-moving trader spent 316,648 + 308,567 gas separately from the LP. The supply captured here covers under 3% of the finalist's 0.75 WETH order.

## Replay or prepare

With Python and Foundry, verify the saved outer signatures, Safe authorization digests, receipts, liquidity modifications, balance deltas, failure controls and simulated calldata offline:

```sh
python3 research/rangecall-existing-ranges/migration/verify.py
python3 research/rangecall-existing-ranges/migration/verify.py --require-standing research/rangecall-existing-ranges/migration/standing-grants.json.gz
```

To run again with fresh keys, use a checkout of commit `c5a04ce`, initialize the pinned dependencies and compile. The study needs that commit because it deploys the hook as it was before the escrowed floor (nine constructor arguments) and its preview calls `receipt(uint256)` on the hook, which the current hook no longer has. The replay needs an Ethereum archive serving the source block and its fee history. The default endpoint or `UHI_ARCHIVE_RPC` supplies reads. All signed calls run on a private Anvil. Use a new output path. Token results are deterministic, while signature calldata changes gas by small amounts.

```sh
git submodule update --init --recursive
FOUNDRY_PROFILE=default forge build
python3 research/rangecall-existing-ranges/migration/study.py --mine /tmp/rangecall-migration.json
python3 research/rangecall-existing-ranges/migration/verify.py /tmp/rangecall-migration.json
```

For a Safe that already owns a matching ordinary NFT, give the preview the **intended, trusted RangeCall hook** (deployed from commit `c5a04ce` or earlier, because the preview calls `receipt(uint256)` on it), series, and a read-only RPC for that deployment. It pins the block, checks the ordinary NFT, series phase, ticks, both price boundaries and the Safe deployment, then simulates the full-position batch. A successful preview prints the unsigned transaction with its nonce, a two-minute decrease deadline, an exact WETH approval and a maximum deposit. The fork evidence includes an exact byte match between this preview and the successful signed batch. A failed or indeterminate simulation returns no signing payload. The simulation covers the inner calls at that block. Inclusion, guard behavior, owner authorizations and future state can change the outcome. This entry point supports Ethereum USDC/WETH 500, tick spacing 10, WETH as token1 and a standard Safe 1.4.1. The experiment ran the RangeCall deployment on its private fork.

```sh
python3 research/rangecall-existing-ranges/migration/prepare.py \
  --rpc "$RPC_URL" --safe "$LP_SAFE" --nft "$TOKEN_ID" --hook "$RANGECALL_HOOK" --series "$SERIES_ID"
```

The preview also displays the existing WETH allowance, any new approval in the batch and the
expected remaining hook allowance. If the current grant covers the deposit, the plan spends it
directly. In a signed comparison from the same Safe state, a grant of the deposit plus 123 wei
left exactly 123 wei authorized. The older plan first overwrote the grant and left zero. Reusing
the grant cost 415,515 gas versus 414,993 for overwriting it, a 522-gas difference including
the storage refund. Both moved the same liquidity and left the same wallet balances. A grant one
wei below the required deposit was raised to the exact amount and finished at zero. A standing
unlimited grant remained unlimited under Ethereum WETH's transfer rules. [Signed cases and
fee-bearing NFT withdrawals](standing-grants.json.gz).
