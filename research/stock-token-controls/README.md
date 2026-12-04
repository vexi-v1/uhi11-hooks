# What the token issuers can do, and what the hook does about it

The stock tokens and USDG on Robinhood Chain are issuer-controlled. This note records which controls
exist, read from the chain on 2026-12-04 (block 129,749,907), and what a paused token does to a RangeCall
series, shown by tests on the official PoolManager.

**Result.** A pause does not lose or strand anything, and every blocked call works again when the pause
ends. But the hook has no rule for a pause and its clock keeps running: **a pause of the stock token that
lasts past expiry costs the holder the stock side of the right.** After a knock-out the holder still
gets the cash claim; the floor goes back to the writers.

## What was read from the chain

| Item | Reading |
| --- | --- |
| Stock tokens (NVDA, SPCX, QQQ, ANT) | Four small beacon proxies (283 bytes each) on **one beacon and one implementation**. A change to that beacon changes all four at once. |
| Controls in that implementation | `pause()` / `unpause()`, `mint(address,uint256)`, `burn(address,uint256)`, `adminBurn(address,uint256)`, `pauseOracle()` / `unpauseOracle()`, `updateMultiplier(...)`, `setMetadata(...)`. Not present: `freeze`, `blacklist`, `blocklist`, `forceTransfer`, `seize`. |
| State now | No token is paused. `uiMultiplier` is 1.001881931119260730 for NVDA, 1.000700791241405425 for QQQ and exactly 1 for SPCX and ANT. |
| USDG | An upgradeable proxy (`upgradeToAndCall`, `setFacet`). `pause()`, `freeze(address)` and `wipeFrozenAddress(address)` are routed to a facet. It is not paused and the PoolManager is not frozen. |
| Stock pools (NVDA, SPCX, QQQ, ANT against USDG, 0.05%) | Each pool's runtime code (22,142 bytes) equals the USDC/WETH 0.05% Uniswap v3 pool on Ethereum byte for byte, apart from its four address constants (factory, token0, token1, itself; 16 places). Their factory equals Ethereum's v3 factory apart from its own address. |

Function names are matched by 4-byte selector in the implementation's dispatcher. We did not read the
implementation's source, did not find who holds each role, and did not check what the oracle pause or a
multiplier update does to transfers. The multiplier scales the displayed balance (`balanceOfUI`); the hook
and the pool use raw `balanceOf` units, which a multiplier update does not change.

Evidence: [`evidence/check.json`](evidence/check.json). Re-run (reads only; needs `cast` and the two RPC
URLs in the environment as `CHAINSTACK_RPC_4663` and `CHAINSTACK_RPC_1`):

```
python3 research/stock-token-controls/check.py --out research/stock-token-controls/evidence/check.json
```

## What a pause does to a series

Four tests in [`test/rangecall/RangeCallFloor.t.sol`](../../test/rangecall/RangeCallFloor.t.sol)
(`test_P_*`), each in both token orders, on the official PoolManager. The pause is modelled by making the
token's `transfer` and `transferFrom` revert for every caller, the PoolManager included.

| Case | What happens |
| --- | --- |
| Stock paused after the knock-out, pause ends before expiry | The floor exercise reverts and changes nothing. One second before expiry, after the pause, it delivers the whole floor at the strike. |
| Stock paused after the knock-out, pause lasts past expiry | The holder can no longer buy the floor. The cash claim is paid in USDG and works during the pause. `redeem` reverts until the pause ends, then pays the writers their fees and the floor. |
| Stock paused while the series is live, pause lasts past expiry | A swap that buys the stock reverts, so the price cannot cross the cap and there is no knock-out. The live exercise reverts. `close` moves no tokens and works during the pause; the series lapses. After the pause the writers redeem the range and the floor. The holder gets nothing for the premium. |
| USDG paused after the knock-out | The exercise and the cash claim both revert and change nothing. Both work after the pause. |

```
FOUNDRY_PROFILE=rangecall forge test --match-test test_P_
```

## What this does not cover

- **A burn.** `adminBurn(address,uint256)` exists. The hook keeps its tokens in the PoolManager, so a burn
  from the PoolManager's balance would leave every v4 pool of that token short, not only this hook. Not
  tested.
- **A frozen USDG holder.** If the issuer freezes the holder's or a writer's address, that address cannot
  pay or be paid. Not tested.
- **An extension rule.** The hook could add the paused time to the expiry, but it has no general way to
  see a pause: `paused()` is not part of ERC-20. A token-specific version would be a new design decision
  and is not built.
