# Executing the holder CLI's unsigned Safe transaction

The public CLI supplied both calls for a Safe that owned one live right, held **1,996.239915 USDC and zero WETH**, and wanted **0.75 WETH**. On the Ethereum fork it quoted **1,352.240743 USDC** to exercise the remaining inventory and buy the shortfall. The Safe executed that exact plan, received **0.75 WETH** and finished with **643.999172 USDC**. Both the Safe transaction digest and the raw outer transaction matched the independently hand-assembled batch mined from the same parent. [Unsigned plans and signed receipts](safe-prepared-example.json)

| Holder action | Range WETH | Spot WETH | Net USDC spent | Final USDC | Safe transactions | Actual gas | Owner paid ETH |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Prepared exercise and shortfall | 0.683634796190046459 | 0.066365203809953541 | 1,352.240743 | 643.999172 | 1 | 569,831 | 0.000569831 |
| Prepared cash exercise and full spot | 0 | 0.75 | 1,374.270822 | 621.969093 | 1 | 517,422 | 0.000517422 |
| Exercise and shortfall submitted separately | 0.683634796190046459 | 0.066365203809953541 | 1,352.240743 | 643.999172 | 2 | 648,791 | 0.000648791 |

The earlier holder CLI supplied the guarded exercise calldata. To obtain the full quantity, the user still had to construct one router call and either submit it separately or pack both calls into a Safe batch. The new CLI supplies both calls and the unsigned Safe transaction. A holder reviews and authorizes the batch through their own wallet. In this 1-of-1 fixture each executed Safe transaction has an owner EIP-712 signature and an outer transaction signature.

Submitting the old exercise individually cost 478,599 gas and left the Safe with 0.683634796190046459 WETH and 765.809395 USDC. The separate spot purchase cost another 170,192 gas in the next block. With no intervening trades, this produced the same tokens as the atomic batch and cost **78,960 gas more**. Separately submitted legs expose the holder to completion risk after exercise. The previously hand-packed atomic approach and the newly prepared atomic approach had **zero gas difference** when replayed with identical calldata, signer, nonce and parent. [Failed-second-leg batch rollback](safe-rollback.json)

The exact-output router deadline was two minutes from the observed local block. The series expired sooner, leaving 49 seconds until its last valid timestamp. The Safe had existing hook and Permit2 allowances. The pinned simulation exercised both calls through the Safe's own storage context. The separately mined signed transactions verify authorization, execution and the actual owner-paid gas for this disposable wallet at 1 gwei. Authorization and future inclusion remain wallet decisions.

## Authorize the selected plan live

`python3 research/rangecall-fork/run.py --safe --present --evidence live-plans.json` prepares both choices through the public holder CLI against the same local decision block. The terminal shows the receiving Safe, nonce, two net spends before gas and the selected unsigned Safe transaction digest. Press Enter to authorize the range-plus-spot batch on the disposable fork. A different response or an interrupted prompt ends the run before either closing batch is signed. After the focal receipt, the runner replays the comparison branches and LP settlement. The normal evidence verifier checks the prepared data against the signatures and settlement receipts.

## Reproduce

Run these commands from a checkout with the pinned submodules, Python 3 and Foundry.

```sh
python3 research/rangecall-fork/safe_prepared.py --evidence fresh-prepared.json
python3 research/rangecall-fork/safe_prepared.py --verify research/rangecall-fork/safe-prepared-example.json
```

The first command invokes the normal holder CLI with a block hash through a read-only local RPC bridge. All signatures and writes go through the disposable Anvil fork's IPC on chain 31337. The archive supplies the canonical contracts and prices from November 15, 2026. The hooked series, Safe, ordinary 500/5 twin and its liquidity were created locally. The replay took about 32 seconds with warm compiler and archive caches. Each run uses fresh keys, which can change calldata gas slightly. The second command checks the signed transactions, Safe transaction hashes, pool events, wallet transfers and gas locally. [Fork setup](README.md) · [Holder CLI](../../tools/rangecall-holder/README.md)

## Receiving currency0 in the same Safe batch

The opposite order uses two disposable 18-decimal ERC-20 tokens on the same official forked
PoolManager, Quoter, Safe, Universal Router and Permit2. BASE is currency0. The Safe needs
800 BASE, receives 715.107539 from the range and buys 84.892461 on spot. Its net debit is
813.079761 QUOTE with inventory and 829.120289 QUOTE with cash and all spot. Both branches
start at the same local parent and end with 800 BASE. The two mined transactions used 541,292
and 493,008 gas, respectively. [Currency0 unsigned plans and signed receipts](safe-order-example.json).

```sh
python3 research/rangecall-fork/safe_order.py fresh-currency0.json
python3 research/rangecall-fork/safe_order_proof.py research/rangecall-fork/safe-order-example.json
```
