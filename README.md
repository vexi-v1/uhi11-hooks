# uhi11-hooks

Proof-of-concept Uniswap v4 hooks written for the Uniswap Hook Incubator cohort 11 hookathon
(theme: Active Management and Curated Liquidity). Every file in this repository is original,
MIT-licensed code that depends only on the official `Uniswap/v4-core` and `Uniswap/v4-periphery`.

**Status: prototypes. Not audited. Do not use with real funds.**

| Hook | Folder | What it is |
| --- | --- | --- |
| RangeCall | `src/rangecall` | An LP sells a purchase right over a sell range that stays in the pool. |
| FloorRange | `src/floorrange` | An LP pays for a fully funded price floor under its position with a share of the swap fees it earns. |

Each hook has a specification under `docs/<hook>/SPEC.md` and a result note under `docs/<hook>/RESULT.md`
(what the prototype proves, what it does not, a scenario table and gas numbers).

`docs/rangecall/LP-RESEARCH.md` reports what we measured on real pools about whether a hook can make passive
LPs better off (position-by-position rebuilds, bars fixed before measuring, independent re-derivation), the
mechanisms that failed, and what RangeCall does and does not claim.

| Hook | Tests | Hook permissions | Runtime size |
| --- | ---: | --- | ---: |
| RangeCall | 275 passing | `beforeInitialize`, `afterSwap` (0x2040) | 24,423 B |
| FloorRange | 204 passing | `beforeInitialize`, `afterSwap` (0x2040) | 22,718 B |

Both run against the real `PoolManager`, in both token orders, with a static fee, no return-delta permission,
no owner and no price oracle.

The full suite has 484 tests, including three shared fixture tests and two V4Quoter integration tests.
The latter exercise exact-input and exact-output quotes in both swap directions with a sold RangeCall
series and an underwritten FloorRange term.

## Build and test

Requires [Foundry](https://book.getfoundry.sh/).

```bash
git submodule update --init --recursive
FOUNDRY_PROFILE=common forge test       # fixture smoke test
FOUNDRY_PROFILE=rangecall forge test
FOUNDRY_PROFILE=floorrange forge test
forge test                              # everything
```

Each hook has its own Foundry profile with its own output and cache folders.

## Layout

```
src/common/BaseHook.sol     minimal hook base (callback guard, permission check)
src/<hook>/                 the hook and its interfaces
test/common/HookTest.sol    fixture: real PoolManager, official test routers, two mock tokens
test/<hook>/                tests for the hook
docs/<hook>/                specification, progress notes, results
```

## Partner integrations

None.

## License

MIT. See [LICENSE](LICENSE).
